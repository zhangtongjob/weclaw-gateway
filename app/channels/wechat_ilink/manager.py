from __future__ import annotations

import asyncio
import logging
import time
from datetime import timedelta
from pathlib import Path

from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.billing.service import BillingService
from app.channels.wechat_ilink.client import WeChatILinkClient
from app.channels.wechat_ilink.cursor_buffer import CursorBuffer
from app.channels.wechat_ilink.poller import QueuedInboundEnvelope, TenantPoller
from app.core.security import SecurityManager
from app.models.base import utcnow
from app.models.binding import WechatBinding
from app.models.dedup import InboundDedup
from app.models.user import User

logger = logging.getLogger(__name__)


class TenantPollerManager:
    """Manages active TenantPoller tasks and periodic maintenance jobs."""

    def __init__(
        self,
        *,
        session_factory: async_sessionmaker[AsyncSession],
        ilink_client: WeChatILinkClient,
        security: SecurityManager,
        cursor_buffer: CursorBuffer,
        inbound_queue: asyncio.Queue[QueuedInboundEnvelope],
        billing_service: BillingService,
        media_tmp_dir: str | Path,
        hibernate_inactive_days: int = 7,
        media_ttl_seconds: int = 3600,
    ):
        self._session_factory = session_factory
        self._ilink = ilink_client
        self._security = security
        self._cursor_buffer = cursor_buffer
        self._queue = inbound_queue
        self._billing = billing_service
        self._media_tmp_dir = Path(media_tmp_dir)
        self._hibernate_days = hibernate_inactive_days
        self._media_ttl = media_ttl_seconds
        self._pollers: dict[str, tuple[TenantPoller, asyncio.Task[None]]] = {}
        self._maintenance_task: asyncio.Task[None] | None = None

    def active_count(self) -> int:
        return sum(1 for _, task in self._pollers.values() if not task.done())

    def is_running(self, ilink_user_id: str) -> bool:
        entry = self._pollers.get(ilink_user_id)
        return entry is not None and not entry[1].done()

    async def start_all(self) -> None:
        async with self._session_factory() as session:
            stmt = (
                select(WechatBinding)
                .join(User, User.id == WechatBinding.user_id)
                .where(
                    User.status == "active",
                    WechatBinding.poll_status.in_(["running", "billing_limited", "cooldown_err14"]),
                )
            )
            bindings = (await session.execute(stmt)).scalars().all()

        for binding in bindings:
            await self.start_tenant(binding)

        if self._maintenance_task is None or self._maintenance_task.done():
            self._maintenance_task = asyncio.create_task(
                self._maintenance_loop(), name="tenant-maintenance"
            )

    async def start_tenant(self, binding: WechatBinding) -> None:
        await self.stop_tenant(binding.ilink_user_id)
        poller = TenantPoller(
            binding=binding,
            session_factory=self._session_factory,
            ilink_client=self._ilink,
            security=self._security,
            cursor_buffer=self._cursor_buffer,
            inbound_queue=self._queue,
        )
        task = asyncio.create_task(poller.run(), name=f"poller-{binding.ilink_user_id}")
        self._pollers[binding.ilink_user_id] = (poller, task)

    async def wake_tenant_by_user_id(self, user_id: int) -> None:
        async with self._session_factory() as session:
            binding = (
                await session.execute(
                    select(WechatBinding).where(WechatBinding.user_id == user_id)
                )
            ).scalar_one_or_none()
        if binding is None:
            return
        if binding.poll_status in {"running", "billing_limited"} and not self.is_running(binding.ilink_user_id):
            await self.start_tenant(binding)

    async def stop_tenant(self, ilink_user_id: str) -> None:
        entry = self._pollers.pop(ilink_user_id, None)
        if not entry:
            return
        poller, task = entry
        poller.stop()
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass

    async def stop_all(self) -> None:
        if self._maintenance_task and not self._maintenance_task.done():
            self._maintenance_task.cancel()
            try:
                await self._maintenance_task
            except asyncio.CancelledError:
                pass
        ids = list(self._pollers.keys())
        await asyncio.gather(*(self.stop_tenant(uid) for uid in ids), return_exceptions=True)
        await self._cursor_buffer.flush_dirty()

    async def _hibernate_inactive_billing_limited(self) -> None:
        cutoff = utcnow() - timedelta(days=self._hibernate_days)
        async with self._session_factory() as session:
            rows = (
                await session.execute(
                    select(WechatBinding).where(
                        WechatBinding.poll_status == "billing_limited",
                        WechatBinding.last_inbound_at.is_not(None),
                        WechatBinding.last_inbound_at < cutoff,
                    )
                )
            ).scalars().all()
            ids = [r.ilink_user_id for r in rows]
            if ids:
                await session.execute(
                    update(WechatBinding)
                    .where(WechatBinding.ilink_user_id.in_(ids))
                    .values(poll_status="hibernated")
                )
                await session.commit()
        for uid in ids:
            await self.stop_tenant(uid)
            logger.info("Hibernated inactive billing_limited tenant %s", uid)

    def _cleanup_expired_media(self) -> None:
        if not self._media_tmp_dir.exists():
            return
        cutoff = time.time() - max(self._media_ttl, 600)
        for path in self._media_tmp_dir.iterdir():
            try:
                if path.is_file() and path.stat().st_mtime < cutoff:
                    path.unlink(missing_ok=True)
            except OSError:
                pass

    async def _cleanup_old_dedup(self) -> None:
        cutoff = utcnow() - timedelta(days=7)
        async with self._session_factory() as session:
            await session.execute(delete(InboundDedup).where(InboundDedup.created_at < cutoff))
            await session.commit()

    async def _maintenance_loop(self) -> None:
        tick = 0
        while True:
            try:
                await asyncio.sleep(60)
                tick += 1
                released = await self._billing.reap_expired_holds()
                if released:
                    logger.warning("Reaped %s expired billing hold(s)", released)
                if tick % 5 == 0:
                    await self._cursor_buffer.flush_dirty()
                    self._cleanup_expired_media()
                if tick % 60 == 0:
                    await self._hibernate_inactive_billing_limited()
                if tick % 1440 == 0:
                    await self._cleanup_old_dedup()
            except asyncio.CancelledError:
                break
            except Exception:
                logger.exception("Error in tenant maintenance loop")
