from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import JSON, BigInteger, DateTime, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, utcnow


class CdkCode(Base):
    __tablename__ = "cdk_codes"

    code: Mapped[str] = mapped_column(String(64), primary_key=True)
    # credits | days
    reward_type: Mapped[str] = mapped_column(String(16), nullable=False, default="credits")
    reward_value: Mapped[int] = mapped_column(BigInteger, nullable=False)
    # unused | used | revoked
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="unused", index=True)
    batch_id: Mapped[str] = mapped_column(String(64), nullable=False, default="", index=True)
    used_by: Mapped[int | None] = mapped_column(Integer, ForeignKey("users.id"), nullable=True)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class BillingHold(Base):
    __tablename__ = "billing_holds"

    hold_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    user_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    frozen_amount: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    actual_amount: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    # held | settled | released
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="held", index=True)
    handler_name: Mapped[str] = mapped_column(String(64), nullable=False, default="unnamed")
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow
    )


class BillingLedger(Base):
    __tablename__ = "billing_ledger"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    idempotency_key: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)
    # cdk_redeem | api_usage | admin_adjust | refund | signup_gift
    change_type: Mapped[str] = mapped_column(String(24), nullable=False)
    amount: Mapped[int] = mapped_column(BigInteger, nullable=False)
    balance_after: Mapped[int] = mapped_column(BigInteger, nullable=False)
    handler_name: Mapped[str | None] = mapped_column(String(64), nullable=True)
    meta_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, index=True
    )
