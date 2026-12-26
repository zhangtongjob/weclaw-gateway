from __future__ import annotations

import asyncio
import logging
from typing import Awaitable, Callable

from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.channels.wechat_ilink.client import WeChatILinkClient
from app.channels.wechat_ilink.poller import QueuedInboundEnvelope
from app.models.dedup import InboundDedup

logger = logging.getLogger(__name__)

EnvelopeHandler = Callable[[QueuedInboundEnvelope], Awaitable[None]]


async def run_typing_keepalive(
    ilink_client: WeChatILinkClient,
    base_url: str,
    bot_token: str,
    to_user_id: str,
    typing_ticket: str,
    stop_event: asyncio.Event,
    initial_delay: float = 1.0,
    interval: float = 5.0,
) -> None:
    """Send 'typing...' status if processing exceeds 1s and refresh every 5s."""
    if not typing_ticket:
        return
    try:
        await asyncio.wait_for(stop_event.wait(), timeout=initial_delay)
        return
    except asyncio.TimeoutError:
        pass

    while not stop_event.is_set():
        try:
            await ilink_client.send_typing(
                base_url=base_url,
                bot_token=bot_token,
                to_user_id=to_user_id,
                typing_ticket=typing_ticket,
                status=1,
            )
        except Exception as exc:
            logger.debug("send_typing failed for %s: %s", to_user_id, exc)
        try:
            await asyncio.wait_for(stop_event.wait(), timeout=interval)
            return
        except asyncio.TimeoutError:
            continue


class MessageConsumerPool:
    """Worker pool consuming queued WeChat inbound messages without blocking pollers."""

    def __init__(
        self,
        *,
        queue: asyncio.Queue[QueuedInboundEnvelope],
        handler: EnvelopeHandler,
        session_factory: async_sessionmaker[AsyncSession],
        worker_count: int = 8,
    ):
        self._queue = queue
        self._handler = handler
        self._session_factory = session_factory
        self._worker_count = max(worker_count, 1)
        self._tasks: list[asyncio.Task[None]] = []

    def start(self) -> None:
        if self._tasks:
            return
        for idx in range(self._worker_count):
            task = asyncio.create_task(self._worker_loop(idx), name=f"msg-consumer-{idx}")
            self._tasks.append(task)

    async def stop(self) -> None:
        for task in self._tasks:
            task.cancel()
        if self._tasks:
            await asyncio.gather(*self._tasks, return_exceptions=True)
        self._tasks.clear()

    async def _set_dedup_state(self, message_id: str, state: str) -> None:
        async with self._session_factory() as session:
            await session.execute(
                update(InboundDedup).where(InboundDedup.message_id == message_id).values(state=state)
            )
            await session.commit()

    async def _worker_loop(self, worker_id: int) -> None:
        while True:
            envelope = await self._queue.get()
            try:
                await self._set_dedup_state(envelope.message_id, "processing")
                await self._handler(envelope)
                await self._set_dedup_state(envelope.message_id, "done")
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("Consumer worker %s failed on message %s", worker_id, envelope.message_id)
                try:
                    await self._set_dedup_state(envelope.message_id, "failed")
                except Exception:
                    pass
            finally:
                self._queue.task_done()
