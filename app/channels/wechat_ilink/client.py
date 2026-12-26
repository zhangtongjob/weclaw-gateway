from __future__ import annotations

import base64
import os
import struct
import uuid
from typing import Any

import httpx


class ILinkApiError(RuntimeError):
    def __init__(self, message: str, ret: int | None = None, errcode: int | None = None):
        super().__init__(message)
        self.ret = ret
        self.errcode = errcode


class SessionStaleError(ILinkApiError):
    """Raised when iLink returns errcode/ret == -14 (requires 60-minute cooldown)."""


class TokenRevokedError(ILinkApiError):
    """Raised when a bot_token is explicitly revoked/unauthorized."""


class RateLimitedError(ILinkApiError):
    """Raised when iLink returns ret == -2 or rate-limit response."""


def generate_wechat_uin() -> str:
    """Generate X-WECHAT-UIN: base64(str(random_uint32))."""
    rand_u32 = struct.unpack("<I", os.urandom(4))[0]
    return base64.b64encode(str(rand_u32).encode("ascii")).decode("ascii")


def _auth_headers(bot_token: str) -> dict[str, str]:
    return {
        "Content-Type": "application/json",
        "AuthorizationType": "ilink_bot_token",
        "Authorization": f"Bearer {bot_token}",
        "X-WECHAT-UIN": generate_wechat_uin(),
    }


def _check_ilink_error(data: dict[str, Any], endpoint: str) -> None:
    ret = data.get("ret")
    errcode = data.get("errcode")
    errmsg = str(data.get("errmsg") or "")
    code_candidates = [c for c in (errcode, ret) if c is not None]

    if -14 in code_candidates:
        raise SessionStaleError(f"{endpoint} returned stale session (-14): {errmsg}", ret=ret, errcode=errcode)
    if -2 in code_candidates or "rate" in errmsg.lower():
        raise RateLimitedError(f"{endpoint} rate limited: {errmsg}", ret=ret, errcode=errcode)
    if errcode in {-100, -101, 401, 403} or "invalid token" in errmsg.lower() or "unauthorized" in errmsg.lower():
        raise TokenRevokedError(f"{endpoint} token revoked: {errmsg}", ret=ret, errcode=errcode)
    if ret not in (None, 0) or errcode not in (None, 0):
        raise ILinkApiError(
            f"{endpoint} failed ret={ret} errcode={errcode}: {errmsg}",
            ret=ret,
            errcode=errcode,
        )


class WeChatILinkClient:
    """Async client for Tencent's official WeChat iLink Bot API."""

    def __init__(self, http_client: httpx.AsyncClient, default_base_url: str = "https://ilinkai.weixin.qq.com"):
        self._http = http_client
        self.default_base_url = default_base_url.rstrip("/")

    async def get_bot_qrcode(self, bot_type: int = 3) -> dict[str, Any]:
        url = f"{self.default_base_url}/ilink/bot/get_bot_qrcode"
        resp = await self._http.get(url, params={"bot_type": bot_type}, timeout=15.0)
        resp.raise_for_status()
        return resp.json()

    async def get_qrcode_status(self, qrcode: str) -> dict[str, Any]:
        url = f"{self.default_base_url}/ilink/bot/get_qrcode_status"
        resp = await self._http.get(url, params={"qrcode": qrcode}, timeout=15.0)
        resp.raise_for_status()
        return resp.json()

    async def get_config(
        self,
        base_url: str,
        bot_token: str,
        ilink_user_id: str,
        context_token: str = "",
    ) -> dict[str, Any]:
        url = f"{base_url.rstrip('/')}/ilink/bot/getconfig"
        payload: dict[str, Any] = {"ilink_user_id": ilink_user_id}
        if context_token:
            payload["context_token"] = context_token
        resp = await self._http.post(url, json=payload, headers=_auth_headers(bot_token), timeout=15.0)
        if resp.status_code in (401, 403):
            raise TokenRevokedError(f"getconfig HTTP {resp.status_code}")
        resp.raise_for_status()
        data = resp.json()
        _check_ilink_error(data, "getconfig")
        return data

    async def get_updates(
        self,
        base_url: str,
        bot_token: str,
        get_updates_buf: str = "",
        timeout: float = 35.0,
    ) -> dict[str, Any]:
        url = f"{base_url.rstrip('/')}/ilink/bot/getupdates"
        payload = {"get_updates_buf": get_updates_buf or ""}
        resp = await self._http.post(
            url,
            json=payload,
            headers=_auth_headers(bot_token),
            timeout=httpx.Timeout(connect=10.0, read=timeout + 5.0, write=15.0, pool=15.0),
        )
        if resp.status_code in (401, 403):
            raise TokenRevokedError(f"getupdates HTTP {resp.status_code}")
        resp.raise_for_status()
        data = resp.json()
        _check_ilink_error(data, "getupdates")
        return data

    async def send_typing(
        self,
        base_url: str,
        bot_token: str,
        to_user_id: str,
        typing_ticket: str,
        status: int = 1,
    ) -> dict[str, Any]:
        url = f"{base_url.rstrip('/')}/ilink/bot/sendtyping"
        payload = {
            "ilink_user_id": to_user_id,
            "typing_ticket": typing_ticket,
            "status": status,
        }
        resp = await self._http.post(url, json=payload, headers=_auth_headers(bot_token), timeout=10.0)
        resp.raise_for_status()
        data = resp.json()
        _check_ilink_error(data, "sendtyping")
        return data

    async def get_upload_url(
        self,
        base_url: str,
        bot_token: str,
        *,
        filekey: str,
        media_type: int,
        to_user_id: str,
        rawsize: int,
        rawfilemd5: str,
        filesize: int,
        aeskey_hex: str,
    ) -> dict[str, Any]:
        """Request pre-signed WeChat CDN upload params (media_type: 1=image, 2=video, 3=file)."""
        url = f"{base_url.rstrip('/')}/ilink/bot/getuploadurl"
        payload = {
            "filekey": filekey,
            "media_type": media_type,
            "to_user_id": to_user_id,
            "rawsize": rawsize,
            "rawfilemd5": rawfilemd5,
            "filesize": filesize,
            "no_need_thumb": True,
            "aeskey": aeskey_hex,
        }
        resp = await self._http.post(url, json=payload, headers=_auth_headers(bot_token), timeout=20.0)
        if resp.status_code in (401, 403):
            raise TokenRevokedError(f"getuploadurl HTTP {resp.status_code}")
        resp.raise_for_status()
        data = resp.json()
        _check_ilink_error(data, "getuploadurl")
        return data

    async def send_message(
        self,
        base_url: str,
        bot_token: str,
        to_user_id: str,
        item_list: list[dict[str, Any]],
        context_token: str,
        client_id: str | None = None,
    ) -> dict[str, Any]:
        url = f"{base_url.rstrip('/')}/ilink/bot/sendmessage"
        msg = {
            "from_user_id": "",
            "to_user_id": to_user_id,
            "client_id": client_id or f"gw-{uuid.uuid4().hex}",
            "message_type": 2,
            "message_state": 2,
            "context_token": context_token,
            "item_list": item_list,
        }
        resp = await self._http.post(url, json={"msg": msg}, headers=_auth_headers(bot_token), timeout=20.0)
        if resp.status_code in (401, 403):
            raise TokenRevokedError(f"sendmessage HTTP {resp.status_code}")
        resp.raise_for_status()
        data = resp.json()
        _check_ilink_error(data, "sendmessage")
        return data
