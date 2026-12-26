from __future__ import annotations

from pathlib import Path

import httpx
import pytest

from app.billing.service import BillingService
from app.channels.wechat_ilink.media_processor import WeChatMediaProcessor
from app.channels.wechat_ilink.poller import (
    ERR14_MAX_STREAK,
    QueuedInboundEnvelope,
    handle_err14_session_stale,
)
from app.core.config import BillingConfig, MediaConfig
from app.core.database import create_engine_and_session
from app.core.limiter import InMemoryRateLimiter
from app.core.security import SecurityManager
from app.extensions.contract import BaseHandler, BillingUsage, HandlerResult, MessageContext
from app.extensions.registry import clear_all_handlers, register_plugin_handler
from app.memory.store import InMemoryConversationStore
from app.models.base import Base
from app.models.message_log import MessageLog
from app.pipeline.engine import PipelineEngine
from sqlalchemy import select


class FakeILinkClient:
    def __init__(self, fail_send: bool = False):
        self.fail_send = fail_send
        self.sent_texts: list[str] = []

    async def send_typing(self, **kwargs):
        return {}

    async def send_message(self, **kwargs):
        if self.fail_send:
            raise RuntimeError("mocked wechat delivery failure")
        for item in kwargs["item_list"]:
            if item.get("type") == 1:
                self.sent_texts.append(item["text_item"]["text"])
        return {"ret": 0}


class EchoBillableHandler(BaseHandler):
    name = "echo_billable"
    default_freeze_credits = 5

    async def handle(self, ctx: MessageContext) -> HandlerResult:
        ctx.api_trace["endpoint"] = "https://mock-api.local/echo"
        ctx.api_trace["request"] = {"query": ctx.raw_text, "api_key": "secret-should-redact"}
        ctx.api_trace["status_code"] = 200
        ctx.api_trace["response"] = {"answer": f"OK:{ctx.raw_text}", "content_base64": "QUJDRA=="}
        return HandlerResult(
            reply_text=f"OK:{ctx.raw_text}",
            billable=True,
            usage=BillingUsage(cost_credits=2),
        )


@pytest.mark.asyncio
async def test_billing_limited_redeem_self_revive_and_delivery_refund(tmp_path: Path):
    clear_all_handlers()
    register_plugin_handler("*", EchoBillableHandler())

    db_url = f"sqlite+aiosqlite:///{tmp_path / 'pipe.db'}"
    engine, session_factory = create_engine_and_session(db_url)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    security = SecurityManager("test-master-key-32-bytes-minimum!", "admin-tok")
    billing = BillingService(session_factory, security, BillingConfig())
    ilink = FakeILinkClient()
    http_client = httpx.AsyncClient()
    media_proc = WeChatMediaProcessor(
        http_client=http_client,
        outbound_client=http_client,
        ilink_client=ilink,  # type: ignore[arg-type]
        security=security,
        media_cfg=MediaConfig(),
        media_tmp_dir=tmp_path / "media",
        public_base_url="http://localhost:8000",
        cdn_base_url="https://novac2c.cdn.weixin.qq.com/c2c",
    )
    woken_ids: list[int] = []

    async def on_wake(uid: int):
        woken_ids.append(uid)

    pipeline = PipelineEngine(
        billing=billing,
        security=security,
        limiter=InMemoryRateLimiter(),
        memory=InMemoryConversationStore(),
        ilink_client=ilink,  # type: ignore[arg-type]
        media_processor=media_proc,
        outbound_client=http_client,
        billing_cfg=BillingConfig(),
        public_base_url="http://localhost:8000",
        session_factory=session_factory,
        on_wake_tenant=on_wake,
    )

    user, binding, is_new = await billing.upsert_binding_and_user(
        ilink_user_id="revive@im.wechat",
        ilink_bot_id="b1",
        bot_token="tok1",
        base_url="https://ilinkai.weixin.qq.com",
    )
    assert is_new and binding.poll_status == "billing_limited"

    def make_env(mid: str, text: str) -> QueuedInboundEnvelope:
        return QueuedInboundEnvelope(
            binding_id=binding.id,
            user_id=user.id,
            ilink_user_id="revive@im.wechat",
            base_url="https://ilinkai.weixin.qq.com",
            bot_token="tok1",
            typing_ticket="",
            message_id=mid,
            context_token="ctx",
            raw_msg={"item_list": [{"type": 1, "text_item": {"text": text}}]},
        )

    # 1. Business call blocked when depleted
    await pipeline.process(make_env("m1", "你好"))
    assert "点数不足" in ilink.sent_texts[-1]

    # 2. Free /redeem inside WeChat revives tenant immediately
    codes = await billing.generate_cdk_batch(count=1, reward_type="credits", reward_value=20)
    await pipeline.process(make_env("m2", f"/redeem {codes[0]}"))
    assert "充值成功" in ilink.sent_texts[-1]
    assert user.id in woken_ids
    _, updated_binding = await billing.get_user_and_binding(user.id)
    assert updated_binding.poll_status == "running"

    # 3. Business call succeeds & settles actual=2 (refunding 3 from freeze=5)
    await pipeline.process(make_env("m3", "你好"))
    assert ilink.sent_texts[-1] == "OK:你好"
    summary = await billing.get_account_summary(user.id)
    assert summary["balance"] == 18
    assert summary["frozen_balance"] == 0

    # 4. Delivery failure triggers full hold release (zero charge)
    ilink.fail_send = True
    await pipeline.process(make_env("m4", "再次发送"))
    summary_after = await billing.get_account_summary(user.id)
    assert summary_after["balance"] == 18
    assert summary_after["frozen_balance"] == 0

    # 5. /web magic link is strictly single-use
    ilink.fail_send = False
    await pipeline.process(make_env("m5", "/web"))
    magic_url = ilink.sent_texts[-1].split("token=")[-1].strip()
    assert security.consume_magic_token(magic_url) == user.id
    assert security.consume_magic_token(magic_url) is None

    # 6. Re-bind merges into original user_id and preserves balance
    user_rebind, _, is_new_rebind = await billing.upsert_binding_and_user(
        ilink_user_id="revive@im.wechat",
        ilink_bot_id="b2",
        bot_token="tok2",
        base_url="https://ilinkai.weixin.qq.com",
    )
    assert not is_new_rebind
    assert user_rebind.id == user.id
    assert user_rebind.balance == 18

    # 7. Verify message logs captured inbound, reply, api_trace, redaction, and delivery outcomes
    async with session_factory() as session:
        logs = (await session.execute(select(MessageLog).order_by(MessageLog.id))).scalars().all()
    by_mid = {m.message_id: m for m in logs}
    assert by_mid["m1"].status == "blocked"
    assert by_mid["m1"].error_message == "insufficient_balance"
    assert by_mid["m2"].status == "system"
    assert by_mid["m2"].command == "/redeem"
    assert by_mid["m3"].status == "delivered"
    assert by_mid["m3"].charged_credits == 2
    assert by_mid["m3"].api_endpoint == "https://mock-api.local/echo"
    assert by_mid["m3"].api_status_code == 200
    assert by_mid["m3"].api_request["api_key"] == "[redacted]"
    assert "[base64 omitted:" in by_mid["m3"].api_response["content_base64"]
    assert by_mid["m3"].delivery_response[0]["ok"] is True
    assert by_mid["m4"].status == "delivery_failed"
    assert by_mid["m4"].charged_credits == 0
    assert by_mid["m4"].delivery_response[0]["ok"] is False

    await http_client.aclose()
    await engine.dispose()
    clear_all_handlers()


@pytest.mark.asyncio
async def test_err14_cooldown_and_revocation_state_machine(tmp_path: Path):
    db_url = f"sqlite+aiosqlite:///{tmp_path / 'err14.db'}"
    engine, session_factory = create_engine_and_session(db_url)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    security = SecurityManager("test-master-key-32-bytes-minimum!", "admin-tok")
    billing = BillingService(session_factory, security, BillingConfig())
    await billing.upsert_binding_and_user(
        ilink_user_id="stale@im.wechat",
        ilink_bot_id="b1",
        bot_token="tok",
        base_url="https://ilinkai.weixin.qq.com",
    )

    s1, k1 = await handle_err14_session_stale(session_factory, "stale@im.wechat")
    assert s1 == "cooldown_err14" and k1 == 1

    s2, k2 = await handle_err14_session_stale(session_factory, "stale@im.wechat")
    assert s2 == "cooldown_err14" and k2 == 2

    s3, k3 = await handle_err14_session_stale(session_factory, "stale@im.wechat")
    assert s3 == "token_revoked" and k3 == ERR14_MAX_STREAK

    await engine.dispose()
