from __future__ import annotations

import logging
from typing import Any

from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models.binding import WechatBinding

logger = logging.getLogger(__name__)


class CursorBuffer:
    """In-memory buffer for get_updates_buf to avoid SQLite writes on empty long-polls."""

    def __init__(self, session_factory: async_sessionmaker[AsyncSession]):
        self._session_factory = session_factory
        self._latest: dict[str, str] = {}
        self._dirty: set[str] = set()

    def get(self, ilink_user_id: str, fallback: str = "") -> str:
        return self._latest.get(ilink_user_id, fallback)

    def set(self, ilink_user_id: str, buf: str, mark_dirty: bool = True) -> None:
        if buf == self._latest.get(ilink_user_id):
            return
        self._latest[ilink_user_id] = buf
        if mark_dirty:
            self._dirty.add(ilink_user_id)

    async def flush_one(self, ilink_user_id: str) -> None:
        buf = self._latest.get(ilink_user_id)
        if buf is None:
            return
        async with self._session_factory() as session:
            await session.execute(
                update(WechatBinding)
                .where(WechatBinding.ilink_user_id == ilink_user_id)
                .values(updates_buf=buf)
            )
            await session.commit()
        self._dirty.discard(ilink_user_id)

    async def flush_dirty(self) -> int:
        if not self._dirty:
            return 0
        pending = list(self._dirty)
        self._dirty.clear()
        count = 0
        async with self._session_factory() as session:
            for ilink_user_id in pending:
                buf = self._latest.get(ilink_user_id)
                if buf is None:
                    continue
                await session.execute(
                    update(WechatBinding)
                    .where(WechatBinding.ilink_user_id == ilink_user_id)
                    .values(updates_buf=buf)
                )
                count += 1
            await session.commit()
        return count

    def snapshot(self) -> dict[str, Any]:
        return {"tracked": len(self._latest), "dirty": len(self._dirty)}
