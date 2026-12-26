from __future__ import annotations

import asyncio
import logging
import time
from typing import Any, Awaitable, Callable

import httpx
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.billing.service import BillingService
from app.channels.wechat_ilink.client import WeChatILinkClient
from app.channels.wechat_ilink.consumer import run_typing_keepalive
from app.channels.wechat_ilink.media_processor import (
    WeChatMediaProcessor,
    format_outgoing_text_with_links,
    split_text_chunks,
)
from app.channels.wechat_ilink.poller import QueuedInboundEnvelope
from app.core.config import BillingConfig
from app.core.limiter import InMemoryRateLimiter
from app.core.log_sanitize import sanitize_for_log
from app.core.security import SecurityManager
from app.extensions.contract import HandlerResult, MessageContext
from app.extensions.registry import resolve_handler
from app.memory.store import InMemoryConversationStore
from app.models.message_log import MessageLog
from app.pipeline.system_commands import handle_system_command

logger = logging.getLogger(__name__)

SYSTEM_COMMANDS = {"/redeem", "/balance", "/web", "/clear", "/help"}


def parse_command(text: str) -> tuple[str | None, str]:
    stripped = (text or "").strip()
    if not stripped.startswith("/"):
        return None, stripped
    parts = stripped.split(None, 1)
    cmd = parts[0].strip()
    args = parts[1].strip() if len(parts) > 1 else ""
    return cmd, args


class PipelineEngine:
    """8-stage message & pre-freeze billing pipeline."""

    def __init__(
        self,
        *,
        billing: BillingService,
        security: SecurityManager,
        limiter: InMemoryRateLimiter,
        memory: InMemoryConversationStore,
        ilink_client: WeChatILinkClient,
        media_processor: WeChatMediaProcessor,
        outbound_client: httpx.AsyncClient,
        billing_cfg: BillingConfig,
        public_base_url: str,
        session_factory: async_sessionmaker[AsyncSession] | None = None,
        on_wake_tenant: Callable[[int], Awaitable[None]] | None = None,
    ):
        self._billing = billing
        self._security = security
        self._limiter = limiter
        self._memory = memory
        self._ilink = ilink_client
        self._media = media_processor
        self._outbound = outbound_client
        self._billing_cfg = billing_cfg
        self._public_base_url = public_base_url
        self._session_factory = session_factory
        self._on_wake_tenant = on_wake_tenant

    async def _send_text(
        self,
        env: QueuedInboundEnvelope,
        text: str,
        delivery_log: list[dict[str, Any]] | None = None,
    ) -> bool:
        chunks = split_text_chunks(text, max_len=1800)
        if not chunks:
            return True
        all_ok = True
        for idx, chunk in enumerate(chunks, start=1):
            try:
                resp = await self._ilink.send_message(
                    base_url=env.base_url,
                    bot_token=env.bot_token,
                    to_user_id=env.ilink_user_id,
                    item_list=[{"type": 1, "text_item": {"text": chunk}}],
                    context_token=env.context_token,
                )
                if delivery_log is not None:
                    delivery_log.append(
                        {"kind": "text", "chunk": idx, "ok": True, "response": sanitize_for_log(resp)}
                    )
            except Exception as exc:
                logger.warning("send_message text failed for %s: %s", env.ilink_user_id, exc)
                if delivery_log is not None:
                    delivery_log.append(
                        {"kind": "text", "chunk": idx, "ok": False, "error": str(exc)[:500]}
                    )
                all_ok = False
        return all_ok

    async def _deliver_result(
        self,
        env: QueuedInboundEnvelope,
        result: HandlerResult,
        delivery_log: list[dict[str, Any]],
    ) -> tuple[bool, str]:
        """Deliver text chunks, formatted links, and encrypted media attachments.

        Returns (sent_any_or_empty, formatted_reply_text).
        """
        full_text = format_outgoing_text_with_links(result.reply_text, result.links)
        if not full_text and not result.media_list:
            return True, ""

        sent_any = False
        if full_text:
            text_ok = await self._send_text(env, full_text, delivery_log=delivery_log)
            if text_ok:
                sent_any = True

        for media in result.media_list:
            try:
                item = await self._media.build_outbound_media_item(
                    base_url=env.base_url,
                    bot_token=env.bot_token,
                    to_user_id=env.ilink_user_id,
                    media=media,
                )
                resp = await self._ilink.send_message(
                    base_url=env.base_url,
                    bot_token=env.bot_token,
                    to_user_id=env.ilink_user_id,
                    item_list=[item],
                    context_token=env.context_token,
                )
                delivery_log.append(
                    {
                        "kind": media.media_type,
                        "filename": media.filename,
                        "ok": True,
                        "response": sanitize_for_log(resp),
                    }
                )
                sent_any = True
            except Exception as exc:
                logger.warning("send_message media (%s) failed for %s: %s", media.filename, env.ilink_user_id, exc)
                delivery_log.append(
                    {
                        "kind": media.media_type,
                        "filename": media.filename,
                        "ok": False,
                        "error": str(exc)[:500],
                    }
                )

        return sent_any, full_text

    def _quick_extract_text(self, msg: dict) -> str:
        parts: list[str] = []
        for item in msg.get("item_list") or []:
            if item.get("type") == 1:
                txt = str((item.get("text_item") or {}).get("text") or "").strip()
                if txt:
                    parts.append(txt)
        return "\n".join(parts)

    def _quick_extract_command(self, msg: dict) -> tuple[str | None, str]:
        for item in msg.get("item_list") or []:
            if item.get("type") == 1:
                txt = str((item.get("text_item") or {}).get("text") or "").strip()
                if txt:
                    return parse_command(txt)
        return None, ""

    def _build_raw_inbound_meta(self, msg: dict) -> dict[str, Any]:
        item_types = [item.get("type") for item in (msg.get("item_list") or [])]
        return {"raw_item_types": item_types}

    def _build_parsed_inbound_meta(self, msg: dict, ctx: MessageContext) -> dict[str, Any]:
        meta = self._build_raw_inbound_meta(msg)
        if ctx.quoted_text:
            meta["quoted_text"] = sanitize_for_log(ctx.quoted_text, max_str_len=2000)
        if ctx.links:
            meta["links"] = [
                {"url": lk.url, "title": lk.title, "snippet": lk.snippet[:200]}
                for lk in ctx.links
            ]
        if ctx.media_items:
            meta["media_items"] = [
                {
                    "media_type": m.media_type,
                    "filename": m.filename,
                    "mime_type": m.mime_type,
                    "extracted_text_len": len(m.extracted_text or ""),
                }
                for m in ctx.media_items
            ]
        if ctx.unsupported_card_notice:
            meta["unsupported_card_notice"] = True
        return meta

    async def _write_message_log(
        self,
        *,
        env: QueuedInboundEnvelope,
        command: str | None,
        handler_name: str | None,
        status: str,
        inbound_text: str,
        inbound_meta: dict[str, Any] | None,
        api_trace: dict[str, Any] | None,
        delivery_log: list[dict[str, Any]],
        reply_text: str,
        error_message: str | None,
        charged_credits: int,
        started_at: float,
    ) -> None:
        if self._session_factory is None:
            return
        elapsed_ms = int((time.monotonic() - started_at) * 1000)
        trace = api_trace or {}
        try:
            async with self._session_factory() as session:
                session.add(
                    MessageLog(
                        message_id=env.message_id,
                        user_id=env.user_id,
                        ilink_user_id=env.ilink_user_id,
                        command=command[:64] if command else None,
                        handler_name=handler_name[:64] if handler_name else None,
                        status=status,
                        inbound_text=sanitize_for_log(inbound_text, max_str_len=16000) or "",
                        inbound_meta=sanitize_for_log(inbound_meta) if inbound_meta else None,
                        api_endpoint=str(trace["endpoint"])[:512] if trace.get("endpoint") else None,
                        api_status_code=int(trace["status_code"]) if trace.get("status_code") is not None else None,
                        api_request=sanitize_for_log(trace.get("request")) if "request" in trace else None,
                        api_response=sanitize_for_log(trace.get("response")) if "response" in trace else None,
                        delivery_response=sanitize_for_log(delivery_log) if delivery_log else None,
                        reply_text=sanitize_for_log(reply_text, max_str_len=16000) or "",
                        error_message=str(error_message)[:2000] if error_message else None,
                        charged_credits=int(charged_credits),
                        elapsed_ms=elapsed_ms,
                    )
                )
                await session.commit()
        except Exception as exc:
            logger.warning("Failed to persist message log for %s: %s", env.message_id, exc)

    async def process(self, env: QueuedInboundEnvelope) -> None:
        started_at = time.monotonic()
        delivery_log: list[dict[str, Any]] = []
        quick_text = self._quick_extract_text(env.raw_msg)
        quick_cmd, quick_args = self._quick_extract_command(env.raw_msg)
        raw_meta = self._build_raw_inbound_meta(env.raw_msg)

        user, _ = await self._billing.get_user_and_binding(env.user_id)
        if user is None:
            return

        # Stage 1: Sliding-window RPM rate limit
        if not self._limiter.allow(user.id, user.rate_limit_rpm):
            reply = "请求过于频繁，请稍后再试（本次不扣费）。"
            await self._send_text(env, reply, delivery_log=delivery_log)
            await self._write_message_log(
                env=env,
                command=quick_cmd,
                handler_name="rate_limiter",
                status="blocked",
                inbound_text=quick_text,
                inbound_meta=raw_meta,
                api_trace=None,
                delivery_log=delivery_log,
                reply_text=reply,
                error_message="rate_limited",
                charged_credits=0,
                started_at=started_at,
            )
            return

        # Stage 2: Built-in free system commands (ALWAYS allowed even in billing_limited state)
        session_id = f"wx:{env.ilink_user_id}"
        if quick_cmd and quick_cmd.lower() in SYSTEM_COMMANDS:
            matched, reply_text, should_wake = await handle_system_command(
                command=quick_cmd,
                args=quick_args,
                user_id=user.id,
                session_id=session_id,
                billing=self._billing,
                security=self._security,
                memory=self._memory,
                public_base_url=self._public_base_url,
            )
            if matched:
                if should_wake and self._on_wake_tenant:
                    await self._on_wake_tenant(user.id)
                await self._send_text(env, reply_text, delivery_log=delivery_log)
                await self._write_message_log(
                    env=env,
                    command=quick_cmd,
                    handler_name=f"system:{quick_cmd.lower()}",
                    status="system",
                    inbound_text=quick_text,
                    inbound_meta=raw_meta,
                    api_trace=None,
                    delivery_log=delivery_log,
                    reply_text=reply_text,
                    error_message=None,
                    charged_credits=0,
                    started_at=started_at,
                )
                return

        # Stage 3: Resolve target business handler
        handler = resolve_handler(quick_cmd)
        if handler is None:
            reply = "未找到匹配的业务指令，请回复 /help 查看可用功能。"
            await self._send_text(env, reply, delivery_log=delivery_log)
            await self._write_message_log(
                env=env,
                command=quick_cmd,
                handler_name=None,
                status="blocked",
                inbound_text=quick_text,
                inbound_meta=raw_meta,
                api_trace=None,
                delivery_log=delivery_log,
                reply_text=reply,
                error_message="no_matching_handler",
                charged_credits=0,
                started_at=started_at,
            )
            return

        # Pre-check account status and quick balance check BEFORE downloading large media
        if user.status != "active":
            reply = "当前账户已被禁用，请联系管理员。"
            await self._send_text(env, reply, delivery_log=delivery_log)
            await self._write_message_log(
                env=env,
                command=quick_cmd,
                handler_name=handler.name,
                status="blocked",
                inbound_text=quick_text,
                inbound_meta=raw_meta,
                api_trace=None,
                delivery_log=delivery_log,
                reply_text=reply,
                error_message="account_banned",
                charged_credits=0,
                started_at=started_at,
            )
            return

        # Stage 4: Pre-freeze (we first estimate using lightweight context, before heavy media download)
        pre_ctx = MessageContext(
            tenant_id=env.ilink_user_id,
            user_id=user.id,
            message_id=env.message_id,
            session_id=session_id,
            raw_text=quick_args if quick_cmd else "",
            command=quick_cmd,
            args=quick_args,
            http_client=self._outbound,
            history=self._memory.get(session_id),
        )
        freeze_amount = handler.estimate_freeze_credits(pre_ctx)

        hold = await self._billing.create_hold(
            user_id=user.id,
            message_id=env.message_id,
            freeze_amount=freeze_amount,
            handler_name=handler.name,
        )
        if not hold.ok:
            reply = ""
            if hold.reason == "insufficient_balance":
                reply = self._billing_cfg.insufficient_reply
            elif hold.reason == "account_banned":
                reply = "当前账户已被禁用，请联系管理员。"
            elif hold.reason != "duplicate_hold":
                reply = "当前无法发起计费请求，请稍后重试。"
            if reply:
                await self._send_text(env, reply, delivery_log=delivery_log)
            await self._write_message_log(
                env=env,
                command=quick_cmd,
                handler_name=handler.name,
                status="blocked",
                inbound_text=quick_text,
                inbound_meta=raw_meta,
                api_trace=None,
                delivery_log=delivery_log,
                reply_text=reply,
                error_message=hold.reason,
                charged_credits=0,
                started_at=started_at,
            )
            return

        # Stage 5: Start sendtyping keepalive in background
        typing_stop = asyncio.Event()
        typing_task = asyncio.create_task(
            run_typing_keepalive(
                self._ilink,
                env.base_url,
                env.bot_token,
                env.ilink_user_id,
                env.typing_ticket,
                typing_stop,
            )
        )

        api_trace: dict[str, Any] = {}
        inbound_text = quick_text
        inbound_meta = raw_meta
        ctx: MessageContext | None = None

        try:
            # Stage 6: Decrypt & preprocess all 7 modalities
            parsed = await self._media.parse_inbound_message(env.raw_msg)
            cmd, args = parse_command(parsed.raw_text)
            ctx = MessageContext(
                tenant_id=env.ilink_user_id,
                user_id=user.id,
                message_id=env.message_id,
                session_id=session_id,
                raw_text=parsed.raw_text,
                command=cmd,
                args=args,
                http_client=self._outbound,
                media_items=parsed.media_items,
                links=parsed.links,
                history=self._memory.get(session_id),
                quoted_text=parsed.quoted_text,
                unsupported_card_notice=parsed.unsupported_card_notice,
                user_meta={"plan_type": user.plan_type},
                api_trace=api_trace,
            )
            inbound_text = parsed.raw_text or quick_text
            inbound_meta = self._build_parsed_inbound_meta(env.raw_msg, ctx)

            # Stage 7: Execute handler with timeout protection
            result = await asyncio.wait_for(handler.handle(ctx), timeout=handler.timeout_seconds)
        except asyncio.TimeoutError:
            await self._billing.release_hold(hold.hold_id, reason="handler_timeout")
            typing_stop.set()
            await typing_task
            reply = "服务处理超时，已自动退回本次预冻结点数，请稍后重试。"
            await self._send_text(env, reply, delivery_log=delivery_log)
            await self._write_message_log(
                env=env,
                command=ctx.command if ctx else quick_cmd,
                handler_name=handler.name,
                status="timeout",
                inbound_text=inbound_text,
                inbound_meta=inbound_meta,
                api_trace=api_trace,
                delivery_log=delivery_log,
                reply_text=reply,
                error_message=f"handler timed out after {handler.timeout_seconds}s",
                charged_credits=0,
                started_at=started_at,
            )
            return
        except Exception as exc:
            logger.exception("Handler %s failed on message %s: %s", handler.name, env.message_id, exc)
            await self._billing.release_hold(hold.hold_id, reason="handler_error")
            typing_stop.set()
            await typing_task
            reply = "服务暂时不可用，本次不扣费，请稍后重试。"
            await self._send_text(env, reply, delivery_log=delivery_log)
            await self._write_message_log(
                env=env,
                command=ctx.command if ctx else quick_cmd,
                handler_name=handler.name,
                status="error",
                inbound_text=inbound_text,
                inbound_meta=inbound_meta,
                api_trace=api_trace,
                delivery_log=delivery_log,
                reply_text=reply,
                error_message=str(exc),
                charged_credits=0,
                started_at=started_at,
            )
            return
        finally:
            typing_stop.set()
            try:
                await typing_task
            except Exception:
                pass

        # Stage 8: Deliver reply first; ONLY settle after successful delivery
        delivered, formatted_reply = await self._deliver_result(env, result, delivery_log)
        if not delivered:
            await self._billing.release_hold(hold.hold_id, reason="wechat_delivery_failed")
            logger.warning("Delivery failed for msg %s; hold %s released", env.message_id, hold.hold_id)
            await self._write_message_log(
                env=env,
                command=ctx.command if ctx else quick_cmd,
                handler_name=handler.name,
                status="delivery_failed",
                inbound_text=inbound_text,
                inbound_meta=inbound_meta,
                api_trace=api_trace,
                delivery_log=delivery_log,
                reply_text=formatted_reply,
                error_message="wechat_delivery_failed",
                charged_credits=0,
                started_at=started_at,
            )
            return

        actual_cost = result.usage.cost_credits if result.billable else 0
        charged = await self._billing.settle_hold(
            hold_id=hold.hold_id,
            message_id=env.message_id,
            actual_cost=actual_cost,
            meta_json=result.usage.detail,
        )

        await self._write_message_log(
            env=env,
            command=ctx.command if ctx else quick_cmd,
            handler_name=handler.name,
            status="delivered",
            inbound_text=inbound_text,
            inbound_meta=inbound_meta,
            api_trace=api_trace,
            delivery_log=delivery_log,
            reply_text=formatted_reply,
            error_message=None,
            charged_credits=charged,
            started_at=started_at,
        )

        if result.save_to_history and (ctx.raw_text or result.reply_text):
            self._memory.append(session_id, ctx.raw_text, result.reply_text)
