from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, utcnow


class WechatBinding(Base):
    __tablename__ = "wechat_bindings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), unique=True, nullable=False
    )
    ilink_user_id: Mapped[str] = mapped_column(String(128), unique=True, nullable=False, index=True)
    ilink_bot_id: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    bot_token_enc: Mapped[str] = mapped_column(Text, nullable=False)
    base_url: Mapped[str] = mapped_column(String(255), nullable=False, default="https://ilinkai.weixin.qq.com")
    typing_ticket: Mapped[str | None] = mapped_column(Text, nullable=True)
    updates_buf: Mapped[str] = mapped_column(Text, nullable=False, default="")
    # running | billing_limited | hibernated | cooldown_err14 | token_revoked
    poll_status: Mapped[str] = mapped_column(String(24), nullable=False, default="running", index=True)
    cooldown_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    err14_streak: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_inbound_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow
    )
