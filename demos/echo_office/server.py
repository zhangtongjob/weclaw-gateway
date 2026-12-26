from __future__ import annotations

import io
import os
from datetime import datetime, timezone

import openpyxl
from weclaw_hook import HookRequest, HookResponse, OutgoingLink, WeClawHookApp, file_from_bytes

hook = WeClawHookApp(
    secret=os.getenv("WEBHOOK_SECRET", ""),
    title="WeClaw Echo & Office Demo",
    default_cost=1,
    health_extra={"demo": "echo_office"},
)


@hook.handle("/webhook/echo", cost_credits=1)
async def handle_echo(req: HookRequest) -> HookResponse:
    """Echo and summarize text, links, voice ASR, images, and extracted Word/Excel text."""
    lines = [
        f"已收到你的消息（user_id={req.user_id}）",
        f"正文内容：{req.query or '（无纯文本）'}",
    ]
    if req.quoted_text:
        lines.append(f"引用消息：{req.quoted_text[:200]}")
    if req.links:
        lines.append(f"识别超链接：{len(req.links)} 个")
    if req.media_items:
        summary = ", ".join(f"{m.media_type}({m.filename or 'inline'})" for m in req.media_items)
        lines.append(f"附件明细：{summary}")
        extracted_len = sum(len(m.extracted_text) for m in req.media_items)
        if extracted_len:
            lines.append(f"已提取正文长度：{extracted_len} 字符")
    if req.history:
        lines.append(f"多轮上下文条数：{len(req.history)}")

    return HookResponse(
        reply_text="\n".join(lines),
        billable=True,
        cost_credits=1,
        links=[OutgoingLink(url="https://github.com", title="WeClaw Gateway 示例链接")],
        detail={"provider": "echo-office-demo", "media_count": len(req.media_items)},
    )


@hook.handle("/webhook/report", cost_credits=1)
async def handle_report(req: HookRequest) -> HookResponse:
    """Generate a real formatted Excel (.xlsx) report in memory and send it back to WeChat."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "请求摘要"
    ws.append(["字段", "值"])
    ws.append(["message_id", req.message_id])
    ws.append(["user_id", req.user_id])
    ws.append(["生成时间 (UTC)", datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")])
    ws.append(["输入内容", req.query or "（空）"])
    ws.append(["超链接数量", len(req.links)])
    ws.append(["附件数量", len(req.media_items)])
    ws.column_dimensions["A"].width = 20
    ws.column_dimensions["B"].width = 52

    if req.media_items:
        ws2 = wb.create_sheet("附件清单")
        ws2.append(["类型", "文件名", "MIME", "提取字符数"])
        for m in req.media_items:
            ws2.append([m.media_type, m.filename, m.mime_type, len(m.extracted_text)])

    buf = io.BytesIO()
    wb.save(buf)
    wb.close()

    filename = f"weclaw_report_{req.user_id}.xlsx"
    return HookResponse(
        reply_text=f"已根据你的消息生成 Excel 报表：{filename}",
        billable=True,
        cost_credits=1,
        media_list=[file_from_bytes(buf.getvalue(), filename)],
        detail={"provider": "echo-office-demo", "filename": filename},
    )


app = hook.fastapi
