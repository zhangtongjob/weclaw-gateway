from __future__ import annotations

from app.billing.service import BillingService
from app.core.security import SecurityManager
from app.extensions.registry import list_registered_commands
from app.memory.store import InMemoryConversationStore


async def handle_system_command(
    *,
    command: str,
    args: str,
    user_id: int,
    session_id: str,
    billing: BillingService,
    security: SecurityManager,
    memory: InMemoryConversationStore,
    public_base_url: str,
) -> tuple[bool, str, bool]:
    """Handle free built-in commands.

    Returns (matched, reply_text, should_wake_tenant).
    """
    cmd = command.lower()

    if cmd == "/redeem":
        res = await billing.redeem_cdk(user_id, args)
        return True, res.message, res.ok

    if cmd == "/balance":
        summary = await billing.get_account_summary(user_id, limit=1)
        if summary is None:
            return True, "未找到您的账户信息，请重新扫码绑定。", False
        plan = "包期订阅" if summary["plan_type"] == "subscription" else "按量计费"
        exp = summary["expire_at"] or "无"
        frozen = summary["frozen_balance"]
        return (
            True,
            f"账户状态：{summary['status']}\n"
            f"计费模式：{plan}\n"
            f"可用点数：{summary['balance']}\n"
            f"冻结点数：{frozen}\n"
            f"订阅到期：{exp}\n"
            f"输入 /web 可获取 5 分钟单次网页查账链接。",
            False,
        )

    if cmd == "/web":
        token = security.create_magic_token(user_id, ttl_seconds=300)
        url = f"{public_base_url.rstrip('/')}/api/account/magic?token={token}"
        return (
            True,
            f"点击下方链接查看账单与自助充值（5 分钟内有效，仅限打开一次）：\n{url}",
            False,
        )

    if cmd == "/clear":
        memory.clear(session_id)
        return True, "已清空当前多轮对话记忆。", False

    if cmd == "/help":
        lines = [
            "【微信 AI 网关指令列表】",
            "内置免费指令：",
            "- /redeem <卡密>：卡密充值点数或续费订阅",
            "- /balance：查询余额、冻结点数与到期时间",
            "- /web：生成 5 分钟单次网页查账与充值链接",
            "- /clear：清空当前多轮对话记忆",
            "- /help：查看本帮助信息",
            "",
            "支持输入：文本、超链接、图片、Word(.docx/.doc)、Excel(.xlsx/.xls/.csv)、语音、视频。",
        ]
        cmds = list_registered_commands()
        if cmds:
            lines.append("")
            lines.append("已注册扩展指令：")
            for c, desc, max_freeze in cmds:
                lines.append(f"- {c}：{desc}（预冻结上限 {max_freeze} 点）")
        return True, "\n".join(lines), False

    return False, "", False
