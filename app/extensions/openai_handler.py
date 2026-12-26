from __future__ import annotations

import base64
import math
from typing import Any

from app.core.log_sanitize import sanitize_for_log
from app.extensions.contract import BaseHandler, BillingUsage, HandlerResult, MessageContext


class OpenAIHandler(BaseHandler):
    """OpenAI-compatible multimodal adapter with sliding-window memory and hard pre-freeze cap."""

    def __init__(
        self,
        *,
        name: str,
        base_url: str,
        api_key: str,
        model: str = "gpt-4o-mini",
        max_tokens: int = 2000,
        credits_per_1k_tokens: int = 10,
        max_freeze_credits: int = 30,
        timeout_seconds: float = 45.0,
        system_prompt: str = "你是一个专业、简洁的微信 AI 助手。",
        description: str = "",
    ):
        self.name = name
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.model = model
        self.max_tokens = max(int(max_tokens), 64)
        self.credits_per_1k_tokens = max(int(credits_per_1k_tokens), 1)
        self.default_freeze_credits = max(int(max_freeze_credits), 1)
        self.timeout_seconds = timeout_seconds
        self.system_prompt = system_prompt
        self.description = description or f"AI 对话 ({model})"

    def estimate_freeze_credits(self, ctx: MessageContext) -> int:
        # Rough token estimation: ~1 char ≈ 0.7 token for mixed CJK/English
        text_len = len(self.system_prompt) + len(ctx.raw_text) + len(ctx.quoted_text)
        text_len += sum(len(t.content) for t in ctx.history)
        text_len += sum(len(m.extracted_text) for m in ctx.media_items)
        text_len += sum(len(lk.url) + len(lk.title) + len(lk.snippet) for lk in ctx.links)
        est_input_tokens = int(text_len * 0.7) + (256 * sum(1 for m in ctx.media_items if m.media_type in {"image", "video"}))
        est_total = est_input_tokens + self.max_tokens
        est_cost = max(1, math.ceil((est_total / 1000.0) * self.credits_per_1k_tokens))
        return min(est_cost, self.default_freeze_credits)

    def _build_messages(self, ctx: MessageContext) -> list[dict[str, Any]]:
        messages: list[dict[str, Any]] = []
        if self.system_prompt:
            messages.append({"role": "system", "content": self.system_prompt})

        for turn in ctx.history:
            messages.append({"role": turn.role, "content": turn.content})

        user_text_parts: list[str] = []
        if ctx.quoted_text:
            user_text_parts.append(f"[引用消息]\n{ctx.quoted_text}")
        if ctx.raw_text:
            user_text_parts.append(ctx.raw_text)

        for lk in ctx.links:
            if lk.title or lk.snippet:
                user_text_parts.append(f"[链接] {lk.url}\n标题: {lk.title}\n摘要: {lk.snippet}")
            else:
                user_text_parts.append(f"[链接] {lk.url}")

        image_parts: list[dict[str, Any]] = []
        for media in ctx.media_items:
            if media.media_type == "voice":
                if media.extracted_text:
                    user_text_parts.append(f"[语音转文字]\n{media.extracted_text}")
                else:
                    user_text_parts.append("[收到一段语音消息，但暂无转写文字]")
            elif media.media_type == "file":
                if media.extracted_text:
                    user_text_parts.append(f"[文件: {media.filename}]\n{media.extracted_text}")
                else:
                    user_text_parts.append(f"[收到文件: {media.filename}]")
            elif media.media_type == "image" and media.local_path and media.local_path.is_file():
                b64 = base64.b64encode(media.local_path.read_bytes()).decode("ascii")
                image_parts.append(
                    {
                        "type": "image_url",
                        "image_url": {"url": f"data:{media.mime_type};base64,{b64}"},
                    }
                )
            elif media.media_type == "image" and media.extracted_text:
                user_text_parts.append(media.extracted_text)
            elif media.media_type == "video":
                note = f"[视频附件: {media.filename}, 时长: {media.meta.get('play_length', '未知')}s]"
                if media.extracted_text:
                    note += f" {media.extracted_text}"
                user_text_parts.append(note)
                if media.thumb_path and media.thumb_path.is_file():
                    b64 = base64.b64encode(media.thumb_path.read_bytes()).decode("ascii")
                    image_parts.append(
                        {
                            "type": "image_url",
                            "image_url": {"url": f"data:image/jpeg;base64,{b64}"},
                        }
                    )

        if ctx.unsupported_card_notice and not user_text_parts and not image_parts:
            user_text_parts.append("[收到微信卡片消息，当前协议未提供卡片正文，请提示用户直接复制链接发送。]")

        combined_text = "\n\n".join(user_text_parts).strip() or "请查看附件并回复。"

        if image_parts:
            content: Any = [{"type": "text", "text": combined_text}, *image_parts]
        else:
            content = combined_text

        messages.append({"role": "user", "content": content})
        return messages

    async def handle(self, ctx: MessageContext) -> HandlerResult:
        if not self.api_key:
            raise RuntimeError("UPSTREAM_API_KEY is not configured for OpenAI route")

        url = f"{self.base_url}/chat/completions"
        payload = {
            "model": self.model,
            "messages": self._build_messages(ctx),
            "max_tokens": self.max_tokens,
        }
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        ctx.api_trace["endpoint"] = url
        ctx.api_trace["request"] = sanitize_for_log(payload)

        resp = await ctx.http_client.post(url, json=payload, headers=headers, timeout=self.timeout_seconds)
        ctx.api_trace["status_code"] = resp.status_code
        try:
            raw_json = resp.json()
            ctx.api_trace["response"] = sanitize_for_log(raw_json)
        except ValueError:
            raw_json = None
            ctx.api_trace["response"] = sanitize_for_log(resp.text)

        resp.raise_for_status()
        data = raw_json if isinstance(raw_json, dict) else resp.json()

        choices = data.get("choices") or []
        reply = ""
        if choices:
            reply = str((choices[0].get("message") or {}).get("content") or "").strip()

        usage = data.get("usage") or {}
        total_tokens = int(usage.get("total_tokens") or 0)
        if total_tokens > 0:
            cost = max(1, math.ceil((total_tokens / 1000.0) * self.credits_per_1k_tokens))
        else:
            cost = 1

        return HandlerResult(
            reply_text=reply or "（上游模型未返回内容）",
            billable=True,
            save_to_history=True,
            usage=BillingUsage(
                cost_credits=cost,
                detail={
                    "model": self.model,
                    "prompt_tokens": usage.get("prompt_tokens", 0),
                    "completion_tokens": usage.get("completion_tokens", 0),
                    "total_tokens": total_tokens,
                },
            ),
        )
