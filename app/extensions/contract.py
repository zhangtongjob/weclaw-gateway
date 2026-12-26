from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

import httpx


@dataclass(frozen=True)
class ExtractedLink:
    url: str
    title: str = ""
    snippet: str = ""


@dataclass(frozen=True)
class OutgoingLink:
    url: str
    title: str = ""


@dataclass(frozen=True)
class MediaItem:
    media_type: Literal["image", "voice", "file", "video"]
    local_path: Path | None = None
    thumb_path: Path | None = None
    signed_url: str = ""
    mime_type: str = "application/octet-stream"
    filename: str = ""
    extracted_text: str = ""
    meta: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class OutgoingMedia:
    media_type: Literal["image", "file", "video", "voice"]
    content_bytes: bytes
    filename: str
    thumb_bytes: bytes | None = None


@dataclass(frozen=True)
class ChatTurn:
    role: Literal["user", "assistant"]
    content: str


@dataclass(frozen=True)
class MessageContext:
    tenant_id: str
    user_id: int
    message_id: str
    session_id: str
    raw_text: str
    command: str | None
    args: str
    http_client: httpx.AsyncClient
    media_items: list[MediaItem] = field(default_factory=list)
    links: list[ExtractedLink] = field(default_factory=list)
    history: list[ChatTurn] = field(default_factory=list)
    quoted_text: str = ""
    unsupported_card_notice: bool = False
    user_meta: dict[str, Any] = field(default_factory=dict)
    api_trace: dict[str, Any] = field(default_factory=dict)


@dataclass
class BillingUsage:
    cost_credits: int = 0
    detail: dict[str, Any] = field(default_factory=dict)


@dataclass
class HandlerResult:
    reply_text: str = ""
    links: list[OutgoingLink] = field(default_factory=list)
    media_list: list[OutgoingMedia] = field(default_factory=list)
    billable: bool = True
    save_to_history: bool = True
    usage: BillingUsage = field(default_factory=BillingUsage)


class BaseHandler(ABC):
    name: str = "unnamed"
    description: str = ""
    default_freeze_credits: int = 1
    timeout_seconds: float = 30.0

    def estimate_freeze_credits(self, ctx: MessageContext) -> int:
        return max(int(self.default_freeze_credits), 0)

    @abstractmethod
    async def handle(self, ctx: MessageContext) -> HandlerResult:
        raise NotImplementedError
