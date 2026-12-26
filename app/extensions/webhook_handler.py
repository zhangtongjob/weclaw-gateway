from __future__ import annotations

import base64
import json
import time
from typing import Any

from app.core.log_sanitize import sanitize_for_log
from app.core.security import sign_webhook_payload
from app.core.ssrf_guard import safe_http_request
from app.extensions.contract import (
    BaseHandler,
    BillingUsage,
    HandlerResult,
    MessageContext,
    OutgoingLink,
    OutgoingMedia,
)


class WebhookHandler(BaseHandler):
    """Cross-language HTTP Webhook adapter with HMAC signing and strict SSRF guard."""

    def __init__(
        self,
        *,
        name: str,
        endpoint: str,
        secret: str = "",
        timeout_seconds: float = 25.0,
        max_freeze_credits: int = 2,
        fixed_cost: int = 2,
        description: str = "",
        allowed_internal_hosts: set[str] | None = None,
    ):
        self.name = name
        self.endpoint = endpoint
        self.secret = secret
        self.timeout_seconds = timeout_seconds
        self.default_freeze_credits = max(int(max_freeze_credits), 0)
        self.fixed_cost = max(int(fixed_cost), 0)
        self.description = description or f"Webhook -> {endpoint}"
        self._allowed_internal = allowed_internal_hosts or set()

    async def handle(self, ctx: MessageContext) -> HandlerResult:
        payload: dict[str, Any] = {
            "message_id": ctx.message_id,
            "user_id": ctx.user_id,
            "tenant_id": ctx.tenant_id,
            "session_id": ctx.session_id,
            "command": ctx.command,
            "args": ctx.args,
            "raw_text": ctx.raw_text,
            "quoted_text": ctx.quoted_text,
            "links": [
                {"url": lk.url, "title": lk.title, "snippet": lk.snippet}
                for lk in ctx.links
            ],
            "media_items": [
                {
                    "media_type": m.media_type,
                    "signed_url": m.signed_url,
                    "mime_type": m.mime_type,
                    "filename": m.filename,
                    "extracted_text": m.extracted_text,
                    "meta": m.meta,
                }
                for m in ctx.media_items
            ],
            "history": [{"role": t.role, "content": t.content} for t in ctx.history],
        }
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        ts = str(int(time.time()))
        headers = {
            "Content-Type": "application/json",
            "X-Gateway-Timestamp": ts,
        }
        if self.secret:
            headers["X-Gateway-Signature"] = sign_webhook_payload(self.secret, ts, body)

        ctx.api_trace["endpoint"] = self.endpoint
        ctx.api_trace["request"] = sanitize_for_log(payload)

        resp = await safe_http_request(
            ctx.http_client,
            "POST",
            self.endpoint,
            allowed_internal_hosts=self._allowed_internal,
            content=body,
            headers=headers,
            timeout=self.timeout_seconds,
        )
        ctx.api_trace["status_code"] = resp.status_code
        try:
            raw_json = resp.json()
            ctx.api_trace["response"] = sanitize_for_log(raw_json)
        except ValueError:
            raw_json = None
            ctx.api_trace["response"] = sanitize_for_log(resp.text)

        resp.raise_for_status()
        data = raw_json if isinstance(raw_json, dict) else resp.json()

        reply_text = str(data.get("reply_text") or "")
        billable = bool(data.get("billable", True))
        raw_cost = data.get("cost_credits", self.fixed_cost)
        cost = int(raw_cost) if billable else 0

        out_links = [
            OutgoingLink(url=str(lk["url"]), title=str(lk.get("title") or ""))
            for lk in (data.get("links") or [])
            if isinstance(lk, dict) and lk.get("url")
        ]
        out_media: list[OutgoingMedia] = []
        for item in data.get("media_list") or []:
            if not isinstance(item, dict) or not item.get("content_base64"):
                continue
            mtype = item.get("media_type", "file")
            if mtype not in {"image", "file", "video", "voice"}:
                mtype = "file"
            raw_bytes = base64.b64decode(item["content_base64"])
            thumb_bytes = (
                base64.b64decode(item["thumb_base64"]) if item.get("thumb_base64") else None
            )
            out_media.append(
                OutgoingMedia(
                    media_type=mtype,
                    content_bytes=raw_bytes,
                    filename=str(item.get("filename") or "output.bin"),
                    thumb_bytes=thumb_bytes,
                )
            )

        return HandlerResult(
            reply_text=reply_text,
            links=out_links,
            media_list=out_media,
            billable=billable,
            usage=BillingUsage(cost_credits=max(cost, 0), detail=data.get("detail") or {}),
        )
