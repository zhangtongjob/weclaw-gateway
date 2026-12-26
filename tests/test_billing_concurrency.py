from __future__ import annotations

import asyncio
from datetime import timedelta
from pathlib import Path

import pytest
import pytest_asyncio
from sqlalchemy import select, update

from app.billing.service import BillingService
from app.core.config import BillingConfig
from app.core.database import create_engine_and_session
from app.core.security import SecurityManager
from app.models.base import Base, utcnow
from app.models.billing import BillingHold, BillingLedger


@pytest_asyncio.fixture
async def billing_env(tmp_path: Path):
    db_url = f"sqlite+aiosqlite:///{tmp_path / 'test.db'}"
    engine, session_factory = create_engine_and_session(db_url)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    security = SecurityManager("test-master-key-32-bytes-minimum!", "test-admin")
    billing = BillingService(session_factory, security, BillingConfig(hold_ttl_seconds=60))
    yield billing, session_factory, security
    await engine.dispose()


@pytest.mark.asyncio
async def test_concurrent_prefreeze_blocks_overdraw(billing_env):
    billing, session_factory, _ = billing_env
    user, _, _ = await billing.upsert_binding_and_user(
        ilink_user_id="wx_conc@im.wechat",
        ilink_bot_id="bot_1",
        bot_token="tok_1",
        base_url="https://ilinkai.weixin.qq.com",
    )
    await billing.adjust_user_balance(user.id, 5, "seed")

    # 10 concurrent requests each trying to freeze 5 credits against a 5-credit balance
    results = await asyncio.gather(
        *(
            billing.create_hold(
                user_id=user.id,
                message_id=f"m_{i}",
                freeze_amount=5,
                handler_name="expensive_llm",
            )
            for i in range(10)
        )
    )
    succeeded = [r for r in results if r.ok]
    rejected = [r for r in results if not r.ok]
    assert len(succeeded) == 1
    assert len(rejected) == 9

    summary = await billing.get_account_summary(user.id)
    assert summary["balance"] == 0
    assert summary["frozen_balance"] == 5


@pytest.mark.asyncio
async def test_settle_refund_diff_and_release_unfreeze(billing_env):
    billing, session_factory, _ = billing_env
    user, _, _ = await billing.upsert_binding_and_user(
        ilink_user_id="wx_settle@im.wechat",
        ilink_bot_id="bot_1",
        bot_token="tok_1",
        base_url="https://ilinkai.weixin.qq.com",
    )
    await billing.adjust_user_balance(user.id, 50, "seed")

    # Hold 30, settle actual 7 -> refund 23
    hold = await billing.create_hold(
        user_id=user.id, message_id="msg_s1", freeze_amount=30, handler_name="openai:*"
    )
    assert hold.ok
    charged = await billing.settle_hold(
        hold_id=hold.hold_id, message_id="msg_s1", actual_cost=7, meta_json={"tokens": 700}
    )
    assert charged == 7
    summary = await billing.get_account_summary(user.id)
    assert summary["balance"] == 43
    assert summary["frozen_balance"] == 0

    # Hold 10, then simulate delivery failure -> full release
    hold2 = await billing.create_hold(
        user_id=user.id, message_id="msg_s2", freeze_amount=10, handler_name="openai:*"
    )
    assert hold2.ok
    assert await billing.release_hold(hold2.hold_id, reason="delivery_failed")
    summary2 = await billing.get_account_summary(user.id)
    assert summary2["balance"] == 43
    assert summary2["frozen_balance"] == 0

    async with session_factory() as session:
        usage_rows = (
            await session.execute(
                select(BillingLedger).where(BillingLedger.change_type == "api_usage")
            )
        ).scalars().all()
    assert len(usage_rows) == 1
    assert usage_rows[0].amount == -7


@pytest.mark.asyncio
async def test_expired_hold_reaper_restores_balance(billing_env):
    billing, session_factory, _ = billing_env
    user, _, _ = await billing.upsert_binding_and_user(
        ilink_user_id="wx_reap@im.wechat",
        ilink_bot_id="bot_1",
        bot_token="tok_1",
        base_url="https://ilinkai.weixin.qq.com",
    )
    await billing.adjust_user_balance(user.id, 20, "seed")
    hold = await billing.create_hold(
        user_id=user.id, message_id="msg_reap", freeze_amount=12, handler_name="plugin"
    )
    assert hold.ok

    # Force hold expiration in DB
    async with session_factory() as session:
        await session.execute(
            update(BillingHold)
            .where(BillingHold.hold_id == hold.hold_id)
            .values(expires_at=utcnow() - timedelta(minutes=1))
        )
        await session.commit()

    released = await billing.reap_expired_holds()
    assert released == 1
    summary = await billing.get_account_summary(user.id)
    assert summary["balance"] == 20
    assert summary["frozen_balance"] == 0


@pytest.mark.asyncio
async def test_atomic_cdk_prevents_double_spend(billing_env):
    billing, _, _ = billing_env
    user1, _, _ = await billing.upsert_binding_and_user(
        ilink_user_id="u1@im.wechat", bot_token="t1", ilink_bot_id="b1", base_url="https://ilinkai.weixin.qq.com"
    )
    user2, _, _ = await billing.upsert_binding_and_user(
        ilink_user_id="u2@im.wechat", bot_token="t2", ilink_bot_id="b2", base_url="https://ilinkai.weixin.qq.com"
    )
    codes = await billing.generate_cdk_batch(count=1, reward_type="credits", reward_value=100)
    code = codes[0]

    res1, res2 = await asyncio.gather(billing.redeem_cdk(user1.id, code), billing.redeem_cdk(user2.id, code))
    assert sum(1 for r in (res1, res2) if r.ok) == 1
