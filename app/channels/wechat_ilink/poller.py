from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.channels.wechat_ilink.client import (
    ILinkApiError,
    RateLimitedError,
    SessionStaleError,
    TokenRevokedError,
    WeChatILinkClient,
)
from app.channels.wechat_ilink.cursor_buffer import CursorBuffer
from app.core.security import SecurityManager
from app.models.base import utcnow
from app.models.binding import WechatBinding
from app.models.dedup import InboundDedup

logger = logging.getLogger(__name__)

ERR14_COOLDOWN_SECONDS = 3600
ERR14_MAX_STREAK = 3


@dataclass(frozen=True)
class QueuedInboundEnvelope:
    binding_id: int
    user_id: int
    ilink_user_id: str
    base_url: str
    bot_token: str
    typing_ticket: str
    message_id: str
    context_token: str
    raw_msg: dict[str, Any]


async def handle_err14_session_stale(
    session_factory: async_sessionmaker[AsyncSession],
    ilink_user_id: str,
    cooldown_seconds: int = ERR14_COOLDOWN_SECONDS,
) -> tuple[str, int]:
    """Apply errcode -14 session guard state transition.

    Returns (new_poll_status, new_err14_streak).
    """
    async with session_factory() as session:
        row = (
            await session.execute(
                select(WechatBinding).where(WechatBinding.ilink_user_id == ilink_user_id)
            )
        ).scalar_one_or_none()
        if row is None:
            return "token_revoked", ERR14_MAX_STREAK

        new_streak = (row.err14_streak or 0) + 1
        if new_streak >= ERR14_MAX_STREAK:
            row.poll_status = "token_revoked"
            row.cooldown_until = None
            row.err14_streak = new_streak
        else:
            row.poll_status = "cooldown_err14"
            row.cooldown_until = utcnow() + timedelta(seconds=cooldown_seconds)
            row.err14_streak = new_streak
        await session.commit()
        return row.poll_status, new_streak


async def mark_token_revoked(
    session_factory: async_sessionmaker[AsyncSession],
    ilink_user_id: str,
) -> None:
    async with session_factory() as session:
        await session.execute(
            update(WechatBinding)
            .where(WechatBinding.ilink_user_id == ilink_user_id)
            .values(poll_status="token_revoked", cooldown_until=None)
        )
        await session.commit()


class TenantPoller:
    """Single-tenant long-polling worker that strictly decouples fetching from slow business execution."""

    def __init__(
        self,
        *,
        binding: WechatBinding,
        session_factory: async_sessionmaker[AsyncSession],
        ilink_client: WeChatILinkClient,
        security: SecurityManager,
        cursor_buffer: CursorBuffer,
        inbound_queue: asyncio.Queue[QueuedInboundEnvelope],
    ):
        self.binding_id = binding.id
        self.user_id = binding.user_id
        self.ilink_user_id = binding.ilink_user_id
        self.base_url = binding.base_url
        self.bot_token = security.cipher.decrypt(binding.bot_token_enc)
        self.typing_ticket = binding.typing_ticket or ""
        self._session_factory = session_factory
        self._ilink = ilink_client
        self._cursor_buffer = cursor_buffer
        self._queue = inbound_queue
        self._stop_event = asyncio.Event()
        self._cursor_buffer.set(self.ilink_user_id, binding.updates_buf or "", mark_dirty=False)
        self._cooldown_until: datetime | None = binding.cooldown_until

    def stop(self) -> None:
        self._stop_event.set()

    async def _ensure_typing_ticket(self, context_token: str = "") -> None:
        if self.typing_ticket:
            return
        try:
            cfg = await self._ilink.get_config(
                base_url=self.base_url,
                bot_token=self.bot_token,
                ilink_user_id=self.ilink_user_id,
                context_token=context_token,
            )
            ticket = str(cfg.get("typing_ticket") or "")
            if ticket:
                self.typing_ticket = ticket
                async with self._session_factory() as session:
                    await session.execute(
                        update(WechatBinding)
                        .where(WechatBinding.id == self.binding_id)
                        .values(typing_ticket=ticket)
                    )
                    await session.commit()
        except Exception as exc:
            logger.debug("Could not fetch typing_ticket for %s: %s", self.ilink_user_id, exc)

    async def _persist_and_enqueue(self, msg: dict[str, Any]) -> None:
        msg_id = str(msg.get("message_id") or msg.get("client_id") or "").strip()
        if not msg_id:
            return
        context_token = str(msg.get("context_token") or "")
        # Ignore outbound echoes from bot itself if echoed
        if msg.get("message_type") == 2:
            return

        async with self._session_factory() as session:
            session.add(InboundDedup(message_id=msg_id, user_id=self.user_id, state="queued"))
            try:
                await session.commit()
            except IntegrityError:
                await session.rollback()
                logger.debug("Duplicate inbound message %s skipped", msg_id)
                return

        if not self.typing_ticket:
            asyncio.create_task(self._ensure_typing_ticket(context_token))

        envelope = QueuedInboundEnvelope(
            binding_id=self.binding_id,
            user_id=self.user_id,
            ilink_user_id=self.ilink_user_id,
            base_url=self.base_url,
            bot_token=self.bot_token,
            typing_ticket=self.typing_ticket,
            message_id=msg_id,
            context_token=context_token,
            raw_msg=msg,
        )
        await self._queue.put(envelope)

    async def _sleep_interruptible(self, seconds: float) -> bool:
        try:
            await asyncio.wait_for(self._stop_event.wait(), timeout=max(seconds, 0.0))
            return False
        except asyncio.TimeoutError:
            return True

    async def run(self) -> None:
        backoff = 2.0
        logger.info("Poller started for tenant %s (user_id=%s)", self.ilink_user_id, self.user_id)
        try:
            while not self._stop_event.is_set():
                # Respect any persisted -14 cooldown window before probing again
                if self._cooldown_until is not None:
                    cd = self._cooldown_until
                    if cd.tzinfo is None:
                        cd = cd.replace(tzinfo=timezone.utc)
                    remaining = (cd - utcnow()).total_seconds()
                    if remaining > 0:
                        logger.info("Tenant %s cooling down for %.0fs due to errcode -14", self.ilink_user_id, remaining)
                        if not await self._sleep_interruptible(remaining):
                            break
                    self._cooldown_until = None

                buf = self._cursor_buffer.get(self.ilink_user_id, "")
                try:
                    data = await self._ilink.get_updates(
                        base_url=self.base_url,
                        bot_token=self.bot_token,
                        get_updates_buf=buf,
                        timeout=35.0,
                    )
                    backoff = 2.0
                    new_buf = data.get("get_updates_buf")
                    msgs = data.get("msgs") or []

                    if msgs:
                        # Update cursor & last_inbound_at immediately on real messages
                        if isinstance(new_buf, str):
                            self._cursor_buffer.set(self.ilink_user_id, new_buf, mark_dirty=True)
                        async with self._session_factory() as session:
                            await session.execute(
                                update(WechatBinding)
                                .where(WechatBinding.id == self.binding_id)
                                .values(
                                    last_inbound_at=utcnow(),
                                    err14_streak=0,
                                    cooldown_until=None,
                                    updates_buf=self._cursor_buffer.get(self.ilink_user_id, buf),
                                )
                            )
                            await session.commit()
                        for msg in msgs:
                            await self._persist_and_enqueue(msg)
                    elif isinstance(new_buf, str) and new_buf != buf:
                        # Empty poll: keep cursor in memory only, flushed periodically
                        self._cursor_buffer.set(self.ilink_user_id, new_buf, mark_dirty=True)

                except httpx.ReadTimeout:
                    # Normal long-polling timeout, continue loop immediately
                    continue

                except SessionStaleError:
                    new_status, streak = await handle_err14_session_stale(
                        self._session_factory, self.ilink_user_id
                    )
                    logger.warning(
                        "Tenant %s hit errcode -14 (streak=%s -> %s)",
                        self.ilink_user_id,
                        streak,
                        new_status,
                    )
                    if new_status == "token_revoked":
                        break
                    self._cooldown_until = utcnow() + timedelta(seconds=ERR14_COOLDOWN_SECONDS)

                except TokenRevokedError as exc:
                    logger.error("Tenant %s token revoked: %s", self.ilink_user_id, exc)
                    await mark_token_revoked(self._session_factory, self.ilink_user_id)
                    break

                except RateLimitedError as exc:
                    logger.warning("Tenant %s rate limited: %s", self.ilink_user_id, exc)
                    if not await self._sleep_interruptible(min(max(backoff * 2, 10.0), 120.0)):
                        break
                    backoff = min(backoff * 2, 60.0)

                except (httpx.HTTPError, ILinkApiError) as exc:
                    logger.warning("Tenant %s poll error: %s (retry in %.0fs)", self.ilink_user_id, exc, backoff)
                    if not await self._sleep_interruptible(backoff):
                        break
                    backoff = min(backoff * 2, 60.0)

                except asyncio.CancelledError:
                    break
                except Exception:
                    logger.exception("Unexpected error in poller for %s", self.ilink_user_id)
                    if not await self._sleep_interruptible(backoff):
                        break
                    backoff = min(backoff * 2, 60.0)
        finally:
            try:
                await self._cursor_buffer.flush_one(self.ilink_user_id)
            except Exception as exc:
                logger.warning("Failed flushing cursor for %s: %s", self.ilink_user_id, exc)
            logger.info("Poller stopped for tenant %s", self.ilink_user_id)
