from __future__ import annotations

from app.extensions.contract import BaseHandler, BillingUsage, HandlerResult, MessageContext
from app.extensions.registry import register_command


@register_command("/analyze", description="示例插件：统计文本/文档字符数与附件信息（每次 1 点）")
class ExampleAnalyzeHandler(BaseHandler):
    name = "example_analyze"
    default_freeze_credits = 1
    timeout_seconds = 15.0

    async def handle(self, ctx: MessageContext) -> HandlerResult:
        lines = [f"已收到分析请求（来自 user_id={ctx.user_id}）"]
        if ctx.args:
            lines.append(f"- 文本长度：{len(ctx.args)} 字符")
        if ctx.links:
            lines.append(f"- 识别超链接：{len(ctx.links)} 个")
        if ctx.media_items:
            summary = ", ".join(f"{m.media_type}({m.filename or 'inline'})" for m in ctx.media_items)
            lines.append(f"- 附件明细：{summary}")
            extracted_len = sum(len(m.extracted_text) for m in ctx.media_items)
            if extracted_len:
                lines.append(f"- 已提取正文：{extracted_len} 字符")
        # Example: ctx.http_client is the shared pooled AsyncClient injected by the gateway.
        return HandlerResult(
            reply_text="\n".join(lines),
            billable=True,
            usage=BillingUsage(cost_credits=1, detail={"chars": len(ctx.args)}),
        )
