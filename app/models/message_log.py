from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import JSON, BigInteger, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, utcnow


class MessageLog(Base):
    __tablename__ = "message_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    message_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    user_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    ilink_user_id: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    command: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    handler_name: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # delivered | system | blocked | timeout | error | delivery_failed
    status: Mapped[str] = mapped_column(String(24), nullable=False, index=True)
    inbound_text: Mapped[str] = mapped_column(Text, nullable=False, default="")
    inbound_meta: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    api_endpoint: Mapped[str | None] = mapped_column(String(512), nullable=True)
    api_status_code: Mapped[int | None] = mapped_column(Integer, nullable=True)
    api_request: Mapped[Any | None] = mapped_column(JSON, nullable=True)
    api_response: Mapped[Any | None] = mapped_column(JSON, nullable=True)
    delivery_response: Mapped[list[dict[str, Any]] | None] = mapped_column(JSON, nullable=True)
    reply_text: Mapped[str] = mapped_column(Text, nullable=False, default="")
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    charged_credits: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    elapsed_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, index=True
    )
