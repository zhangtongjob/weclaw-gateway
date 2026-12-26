from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field


class IncomingLink(BaseModel):
    url: str
    title: str = ""
    snippet: str = ""


class IncomingMedia(BaseModel):
    media_type: Literal["image", "voice", "file", "video"]
    signed_url: str = ""
    mime_type: str = "application/octet-stream"
    filename: str = ""
    extracted_text: str = ""
    meta: dict[str, Any] = Field(default_factory=dict)


class ChatTurn(BaseModel):
    role: Literal["user", "assistant"]
    content: str


class HookRequest(BaseModel):
    message_id: str
    user_id: int
    tenant_id: str = ""
    session_id: str = ""
    command: str | None = None
    args: str = ""
    raw_text: str = ""
    quoted_text: str = ""
    links: list[IncomingLink] = Field(default_factory=list)
    media_items: list[IncomingMedia] = Field(default_factory=list)
    history: list[ChatTurn] = Field(default_factory=list)

    @property
    def query(self) -> str:
        """Return args when invoked with a command prefix, otherwise raw_text."""
        if self.command and self.args.strip():
            return self.args.strip()
        return self.raw_text.strip()

    def images(self) -> list[IncomingMedia]:
        return [m for m in self.media_items if m.media_type == "image"]

    def files(self) -> list[IncomingMedia]:
        return [m for m in self.media_items if m.media_type == "file"]

    def voices(self) -> list[IncomingMedia]:
        return [m for m in self.media_items if m.media_type == "voice"]

    def videos(self) -> list[IncomingMedia]:
        return [m for m in self.media_items if m.media_type == "video"]


class OutgoingLink(BaseModel):
    url: str
    title: str = ""


class OutgoingMedia(BaseModel):
    media_type: Literal["image", "file", "video", "voice"]
    filename: str
    content_base64: str
    thumb_base64: str | None = None


class HookResponse(BaseModel):
    reply_text: str = ""
    billable: bool = True
    cost_credits: int = 1
    links: list[OutgoingLink] = Field(default_factory=list)
    media_list: list[OutgoingMedia] = Field(default_factory=list)
    detail: dict[str, Any] = Field(default_factory=dict)

    @classmethod
    def free(
        cls,
        reply_text: str = "",
        *,
        links: list[OutgoingLink] | None = None,
        media_list: list[OutgoingMedia] | None = None,
        detail: dict[str, Any] | None = None,
    ) -> "HookResponse":
        return cls(
            reply_text=reply_text,
            billable=False,
            cost_credits=0,
            links=links or [],
            media_list=media_list or [],
            detail=detail or {},
        )
