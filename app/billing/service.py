from __future__ import annotations

import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import and_, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import BillingConfig
from app.core.security import SecurityManager
from app.models.base import utcnow
from app.models.billing import BillingHold, BillingLedger, CdkCode
from app.models.binding import WechatBinding
from app.models.user import User


def _ensure_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


@dataclass(frozen=True)
class HoldResult:
    ok: bool
    hold_id: str = ""
    frozen_amount: int = 0
    is_subscription: bool = False
    reason: str = ""


@dataclass(frozen=True)
class RedeemResult:
    ok: bool
    message: str
    reward_type: str = ""
    reward_value: int = 0
    new_balance: int | None = None
    new_expire_at: datetime | None = None


def _generate_cdk_code(prefix: str = "WX") -> str:
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    parts = ["".join(secrets.choice(alphabet) for _ in range(4)) for _ in range(3)]
    return f"{prefix}-{'-'.join(parts)}"


class BillingService:
    """Atomic pre-freeze, settle/refund, unfreeze, CDK redemption, and identity merge service."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        security: SecurityManager,
        billing_cfg: BillingConfig,
    ):
        self._session_factory = session_factory
        self._security = security
        self._cfg = billing_cfg

    async def upsert_binding_and_user(
        self,
        *,
        ilink_user_id: str,
        ilink_bot_id: str,
        bot_token: str,
        base_url: str,
    ) -> tuple[User, WechatBinding, bool]:
        """Idempotently bind or re-bind a WeChat user, merging into original account by ilink_user_id.

        Returns (user, binding, is_new_user).
        """
        token_enc = self._security.cipher.encrypt(bot_token)
        now = utcnow()
        async with self._session_factory() as session:
            existing_binding = (
                await session.execute(
                    select(WechatBinding).where(WechatBinding.ilink_user_id == ilink_user_id)
                )
            ).scalar_one_or_none()

            if existing_binding is not None:
                user = (
                    await session.execute(select(User).where(User.id == existing_binding.user_id))
                ).scalar_one()
                existing_binding.ilink_bot_id = ilink_bot_id or existing_binding.ilink_bot_id
                existing_binding.bot_token_enc = token_enc
                existing_binding.base_url = base_url or existing_binding.base_url
                existing_binding.err14_streak = 0
                existing_binding.cooldown_until = None
                existing_binding.updated_at = now

                sub_active = (
                    user.plan_type == "subscription"
                    and _ensure_utc(user.expire_at) is not None
                    and _ensure_utc(user.expire_at) > now
                )
                existing_binding.poll_status = "running" if (sub_active or user.balance > 0) else "billing_limited"
                await session.commit()
                await session.refresh(user)
                await session.refresh(existing_binding)
                return user, existing_binding, False

            # Brand new user
            gift = self._cfg.signup_gift_credits if (self._cfg.enable_signup_gift and self._cfg.signup_gift_credits > 0) else 0
            user = User(
                status="active",
                plan_type="payg",
                balance=gift,
                frozen_balance=0,
                rate_limit_rpm=20,
            )
            session.add(user)
            await session.flush()

            binding = WechatBinding(
                user_id=user.id,
                ilink_user_id=ilink_user_id,
                ilink_bot_id=ilink_bot_id,
                bot_token_enc=token_enc,
                base_url=base_url or "https://ilinkai.weixin.qq.com",
                updates_buf="",
                poll_status="running" if gift > 0 else "billing_limited",
                err14_streak=0,
            )
            session.add(binding)

            if gift > 0:
                session.add(
                    BillingLedger(
                        user_id=user.id,
                        idempotency_key=f"gift:{ilink_user_id}",
                        change_type="signup_gift",
                        amount=gift,
                        balance_after=gift,
                        handler_name="system",
                        meta_json={"reason": "signup_gift"},
                    )
                )

            await session.commit()
            await session.refresh(user)
            await session.refresh(binding)
            return user, binding, True

    async def get_user_and_binding(self, user_id: int) -> tuple[User | None, WechatBinding | None]:
        async with self._session_factory() as session:
            user = (await session.execute(select(User).where(User.id == user_id))).scalar_one_or_none()
            binding = (
                await session.execute(select(WechatBinding).where(WechatBinding.user_id == user_id))
            ).scalar_one_or_none()
            return user, binding

    async def redeem_cdk(self, user_id: int, raw_code: str) -> RedeemResult:
        code = (raw_code or "").strip().upper()
        if not code:
            return RedeemResult(ok=False, message="卡密不能为空，格式：/redeem WX-XXXX-XXXX-XXXX")

        now = utcnow()
        async with self._session_factory() as session:
            user = (await session.execute(select(User).where(User.id == user_id))).scalar_one_or_none()
            if user is None:
                return RedeemResult(ok=False, message="未找到对应账户。")
            if user.status != "active":
                return RedeemResult(ok=False, message="当前账户已被禁用，请联系管理员。")

            # Atomic single-use claim
            claim_stmt = (
                update(CdkCode)
                .where(
                    CdkCode.code == code,
                    CdkCode.status == "unused",
                    or_(CdkCode.expires_at.is_(None), CdkCode.expires_at > now),
                )
                .values(status="used", used_by=user_id, used_at=now)
            )
            res = await session.execute(claim_stmt)
            if res.rowcount != 1:
                await session.rollback()
                return RedeemResult(ok=False, message="卡密无效、已被使用或已过期。")

            cdk = (await session.execute(select(CdkCode).where(CdkCode.code == code))).scalar_one()

            if cdk.reward_type == "credits":
                await session.execute(
                    update(User)
                    .where(User.id == user_id)
                    .values(balance=User.balance + cdk.reward_value, updated_at=now)
                )
                updated_user = (await session.execute(select(User).where(User.id == user_id))).scalar_one()
                session.add(
                    BillingLedger(
                        user_id=user_id,
                        idempotency_key=f"cdk:{code}",
                        change_type="cdk_redeem",
                        amount=cdk.reward_value,
                        balance_after=updated_user.balance,
                        handler_name="system_redeem",
                        meta_json={"code": code, "reward_type": "credits"},
                    )
                )
                msg = f"充值成功！已到账 {cdk.reward_value} 点，当前可用余额：{updated_user.balance} 点。"
                reward_msg = RedeemResult(
                    ok=True,
                    message=msg,
                    reward_type="credits",
                    reward_value=cdk.reward_value,
                    new_balance=updated_user.balance,
                    new_expire_at=updated_user.expire_at,
                )
            else:
                cur_exp = _ensure_utc(user.expire_at)
                base_time = cur_exp if (cur_exp and cur_exp > now) else now
                new_exp = base_time + timedelta(days=int(cdk.reward_value))
                await session.execute(
                    update(User)
                    .where(User.id == user_id)
                    .values(plan_type="subscription", expire_at=new_exp, updated_at=now)
                )
                updated_user = (await session.execute(select(User).where(User.id == user_id))).scalar_one()
                session.add(
                    BillingLedger(
                        user_id=user_id,
                        idempotency_key=f"cdk:{code}",
                        change_type="cdk_redeem",
                        amount=0,
                        balance_after=updated_user.balance,
                        handler_name="system_redeem",
                        meta_json={
                            "code": code,
                            "reward_type": "days",
                            "days": cdk.reward_value,
                            "expire_at": new_exp.isoformat(),
                        },
                    )
                )
                msg = f"订阅续费成功！已增加 {cdk.reward_value} 天，到期时间：{new_exp.strftime('%Y-%m-%d %H:%M UTC')}。"
                reward_msg = RedeemResult(
                    ok=True,
                    message=msg,
                    reward_type="days",
                    reward_value=cdk.reward_value,
                    new_balance=updated_user.balance,
                    new_expire_at=new_exp,
                )

            # Immediately wake billing_limited or hibernated binding back to running
            await session.execute(
                update(WechatBinding)
                .where(
                    WechatBinding.user_id == user_id,
                    WechatBinding.poll_status.in_(["billing_limited", "hibernated"]),
                )
                .values(poll_status="running", updated_at=now)
            )
            await session.commit()
            return reward_msg

    async def redeem_cdk_by_ilink_user_id(self, ilink_user_id: str, raw_code: str) -> tuple[int | None, RedeemResult]:
        async with self._session_factory() as session:
            binding = (
                await session.execute(
                    select(WechatBinding).where(WechatBinding.ilink_user_id == ilink_user_id.strip())
                )
            ).scalar_one_or_none()
        if binding is None:
            return None, RedeemResult(ok=False, message="未找到该微信标识对应的账户，请先扫码绑定。")
        result = await self.redeem_cdk(binding.user_id, raw_code)
        return binding.user_id, result

    async def create_hold(
        self,
        *,
        user_id: int,
        message_id: str,
        freeze_amount: int,
        handler_name: str,
    ) -> HoldResult:
        """Atomically pre-freeze credits BEFORE invoking downstream handler."""
        hold_id = f"hold:{message_id}"
        amt = max(int(freeze_amount), 0)
        now = utcnow()
        expires_at = now + timedelta(seconds=self._cfg.hold_ttl_seconds)

        async with self._session_factory() as session:
            user = (await session.execute(select(User).where(User.id == user_id))).scalar_one_or_none()
            if user is None:
                return HoldResult(ok=False, reason="account_not_found")
            if user.status != "active":
                return HoldResult(ok=False, reason="account_banned")

            # Active subscription bypasses credit freezing
            exp = _ensure_utc(user.expire_at)
            if user.plan_type == "subscription" and exp is not None and exp > now:
                try:
                    session.add(
                        BillingHold(
                            hold_id=hold_id,
                            user_id=user_id,
                            frozen_amount=0,
                            status="held",
                            handler_name=handler_name,
                            expires_at=expires_at,
                        )
                    )
                    await session.commit()
                    return HoldResult(ok=True, hold_id=hold_id, frozen_amount=0, is_subscription=True)
                except IntegrityError:
                    await session.rollback()
                    return HoldResult(ok=False, reason="duplicate_hold")

            if amt == 0:
                try:
                    session.add(
                        BillingHold(
                            hold_id=hold_id,
                            user_id=user_id,
                            frozen_amount=0,
                            status="held",
                            handler_name=handler_name,
                            expires_at=expires_at,
                        )
                    )
                    await session.commit()
                    return HoldResult(ok=True, hold_id=hold_id, frozen_amount=0)
                except IntegrityError:
                    await session.rollback()
                    return HoldResult(ok=False, reason="duplicate_hold")

            # Atomic balance -> frozen_balance transfer
            res = await session.execute(
                update(User)
                .where(
                    User.id == user_id,
                    User.status == "active",
                    User.balance >= amt,
                )
                .values(
                    balance=User.balance - amt,
                    frozen_balance=User.frozen_balance + amt,
                    updated_at=now,
                )
            )
            if res.rowcount != 1:
                # Degrade binding to billing_limited ONLY if truly depleted or subscription expired
                if user.balance <= 0 or (user.plan_type == "subscription" and (exp is None or exp <= now)):
                    await session.execute(
                        update(WechatBinding)
                        .where(
                            WechatBinding.user_id == user_id,
                            WechatBinding.poll_status == "running",
                        )
                        .values(poll_status="billing_limited", updated_at=now)
                    )
                    await session.commit()
                else:
                    await session.rollback()
                return HoldResult(ok=False, reason="insufficient_balance")

            session.add(
                BillingHold(
                    hold_id=hold_id,
                    user_id=user_id,
                    frozen_amount=amt,
                    status="held",
                    handler_name=handler_name,
                    expires_at=expires_at,
                )
            )
            try:
                await session.commit()
            except IntegrityError:
                await session.rollback()
                return HoldResult(ok=False, reason="duplicate_hold")

            return HoldResult(ok=True, hold_id=hold_id, frozen_amount=amt)

    async def settle_hold(
        self,
        *,
        hold_id: str,
        message_id: str,
        actual_cost: int,
        meta_json: dict[str, Any] | None = None,
    ) -> int:
        """Atomically settle a held reservation, capping charge at frozen_amount and refunding the diff."""
        now = utcnow()
        async with self._session_factory() as session:
            hold = (
                await session.execute(select(BillingHold).where(BillingHold.hold_id == hold_id))
            ).scalar_one_or_none()
            if hold is None or hold.status != "held":
                return 0

            charged = min(max(int(actual_cost), 0), hold.frozen_amount)
            refund_diff = hold.frozen_amount - charged

            claim = await session.execute(
                update(BillingHold)
                .where(BillingHold.hold_id == hold_id, BillingHold.status == "held")
                .values(status="settled", actual_amount=charged, updated_at=now)
            )
            if claim.rowcount != 1:
                await session.rollback()
                return 0

            if hold.frozen_amount > 0:
                await session.execute(
                    update(User)
                    .where(
                        User.id == hold.user_id,
                        User.frozen_balance >= hold.frozen_amount,
                    )
                    .values(
                        frozen_balance=User.frozen_balance - hold.frozen_amount,
                        balance=User.balance + refund_diff,
                        updated_at=now,
                    )
                )

            user = (await session.execute(select(User).where(User.id == hold.user_id))).scalar_one()
            if charged > 0:
                session.add(
                    BillingLedger(
                        user_id=hold.user_id,
                        idempotency_key=f"msg:{message_id}",
                        change_type="api_usage",
                        amount=-charged,
                        balance_after=user.balance,
                        handler_name=hold.handler_name,
                        meta_json=meta_json or {},
                    )
                )

            # Transition to billing_limited if payg balance reached zero after settling
            if user.plan_type == "payg" and user.balance <= 0 and user.frozen_balance == 0:
                await session.execute(
                    update(WechatBinding)
                    .where(WechatBinding.user_id == hold.user_id, WechatBinding.poll_status == "running")
                    .values(poll_status="billing_limited", updated_at=now)
                )

            await session.commit()
            return charged

    async def release_hold(self, hold_id: str, reason: str = "handler_failed") -> bool:
        """Atomically unfreeze 100% of a held reservation back to available balance."""
        now = utcnow()
        async with self._session_factory() as session:
            hold = (
                await session.execute(select(BillingHold).where(BillingHold.hold_id == hold_id))
            ).scalar_one_or_none()
            if hold is None or hold.status != "held":
                return False

            claim = await session.execute(
                update(BillingHold)
                .where(BillingHold.hold_id == hold_id, BillingHold.status == "held")
                .values(status="released", actual_amount=0, updated_at=now)
            )
            if claim.rowcount != 1:
                await session.rollback()
                return False

            if hold.frozen_amount > 0:
                await session.execute(
                    update(User)
                    .where(
                        User.id == hold.user_id,
                        User.frozen_balance >= hold.frozen_amount,
                    )
                    .values(
                        frozen_balance=User.frozen_balance - hold.frozen_amount,
                        balance=User.balance + hold.frozen_amount,
                        updated_at=now,
                    )
                )
            await session.commit()
            return True

    async def reap_expired_holds(self) -> int:
        now = utcnow()
        async with self._session_factory() as session:
            expired_ids = (
                await session.execute(
                    select(BillingHold.hold_id).where(
                        and_(BillingHold.status == "held", BillingHold.expires_at < now)
                    )
                )
            ).scalars().all()

        released = 0
        for hid in expired_ids:
            if await self.release_hold(hid, reason="expired_hold_reaper"):
                released += 1
        return released

    async def get_account_summary(self, user_id: int, limit: int = 50) -> dict[str, Any] | None:
        async with self._session_factory() as session:
            user = (await session.execute(select(User).where(User.id == user_id))).scalar_one_or_none()
            if user is None:
                return None
            binding = (
                await session.execute(select(WechatBinding).where(WechatBinding.user_id == user_id))
            ).scalar_one_or_none()
            ledgers = (
                await session.execute(
                    select(BillingLedger)
                    .where(BillingLedger.user_id == user_id)
                    .order_by(BillingLedger.id.desc())
                    .limit(limit)
                )
            ).scalars().all()

        return {
            "user_id": user.id,
            "status": user.status,
            "plan_type": user.plan_type,
            "balance": user.balance,
            "frozen_balance": user.frozen_balance,
            "expire_at": user.expire_at.isoformat() if user.expire_at else None,
            "rate_limit_rpm": user.rate_limit_rpm,
            "binding": {
                "ilink_user_id": binding.ilink_user_id,
                "poll_status": binding.poll_status,
                "last_inbound_at": binding.last_inbound_at.isoformat() if binding.last_inbound_at else None,
            }
            if binding
            else None,
            "ledger": [
                {
                    "id": item.id,
                    "change_type": item.change_type,
                    "amount": item.amount,
                    "balance_after": item.balance_after,
                    "handler_name": item.handler_name,
                    "meta": item.meta_json,
                    "created_at": item.created_at.isoformat(),
                }
                for item in ledgers
            ],
        }

    # --- Admin helpers ---
    async def generate_cdk_batch(
        self,
        *,
        count: int,
        reward_type: str,
        reward_value: int,
        batch_id: str = "",
        expires_days: int | None = None,
    ) -> list[str]:
        if reward_type not in {"credits", "days"}:
            raise ValueError("reward_type must be 'credits' or 'days'")
        if count < 1 or count > 500:
            raise ValueError("count must be between 1 and 500")
        if reward_value <= 0:
            raise ValueError("reward_value must be positive")

        actual_batch = batch_id.strip() or f"B{utcnow().strftime('%Y%m%d%H%M%S')}"
        expires_at = utcnow() + timedelta(days=expires_days) if expires_days else None
        codes: list[str] = []
        async with self._session_factory() as session:
            while len(codes) < count:
                code = _generate_cdk_code()
                if code in codes:
                    continue
                session.add(
                    CdkCode(
                        code=code,
                        reward_type=reward_type,
                        reward_value=reward_value,
                        status="unused",
                        batch_id=actual_batch,
                        expires_at=expires_at,
                    )
                )
                codes.append(code)
            await session.commit()
        return codes

    async def revoke_cdk(self, code: str) -> bool:
        async with self._session_factory() as session:
            res = await session.execute(
                update(CdkCode)
                .where(CdkCode.code == code.strip().upper(), CdkCode.status == "unused")
                .values(status="revoked")
            )
            await session.commit()
            return res.rowcount == 1

    async def adjust_user_balance(self, user_id: int, delta: int, note: str = "admin_adjust") -> int:
        now = utcnow()
        async with self._session_factory() as session:
            user = (await session.execute(select(User).where(User.id == user_id))).scalar_one_or_none()
            if user is None:
                raise ValueError("User not found")
            if delta < 0 and user.balance + delta < 0:
                raise ValueError("Insufficient balance for negative adjustment")
            await session.execute(
                update(User)
                .where(User.id == user_id)
                .values(balance=User.balance + delta, updated_at=now)
            )
            updated = (await session.execute(select(User).where(User.id == user_id))).scalar_one()
            idem = f"admin:{user_id}:{secrets.token_hex(8)}"
            session.add(
                BillingLedger(
                    user_id=user_id,
                    idempotency_key=idem,
                    change_type="admin_adjust",
                    amount=delta,
                    balance_after=updated.balance,
                    handler_name="admin",
                    meta_json={"note": note},
                )
            )
            if updated.balance > 0:
                await session.execute(
                    update(WechatBinding)
                    .where(
                        WechatBinding.user_id == user_id,
                        WechatBinding.poll_status.in_(["billing_limited", "hibernated"]),
                    )
                    .values(poll_status="running", updated_at=now)
                )
            await session.commit()
            return updated.balance
