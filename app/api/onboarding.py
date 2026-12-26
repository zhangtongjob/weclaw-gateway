from __future__ import annotations

import io
from urllib.parse import quote

import segno
from fastapi import APIRouter, Cookie, HTTPException, Request, Response
from fastapi.responses import RedirectResponse
from pydantic import BaseModel

router = APIRouter(tags=["onboarding"])

CUSTOMER_COOKIE = "gw_customer_session"


class RedeemRequest(BaseModel):
    code: str
    ilink_user_id: str | None = None


def _render_qr_svg(content: str) -> str:
    qr = segno.make(content, error="m")
    buf = io.BytesIO()
    qr.save(
        buf,
        kind="svg",
        scale=6,
        border=4,
        dark="#000000",
        light="#ffffff",
        omitsize=True,
        xmldecl=False,
    )
    return buf.getvalue().decode("utf-8")


def _render_qr_png_data_uri(content: str) -> str:
    qr = segno.make(content, error="m")
    return qr.png_data_uri(scale=8, border=4, dark="#000000", light="#ffffff")


@router.post("/api/onboarding/qrcode")
async def create_login_qrcode(request: Request) -> dict:
    ilink = request.app.state.ilink_client
    try:
        data = await ilink.get_bot_qrcode(bot_type=3)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"获取微信登录码失败: {exc}") from exc

    qrcode_id = str(data.get("qrcode") or "")
    qrcode_url = str(data.get("qrcode_img_content") or data.get("qrcode_url") or "")
    if not qrcode_id or not qrcode_url:
        raise HTTPException(status_code=502, detail="微信接口返回二维码参数不完整")

    return {
        "qrcode": qrcode_id,
        "qrcode_url": qrcode_url,
        "qr_svg": _render_qr_svg(qrcode_url),
        "qr_data_uri": _render_qr_png_data_uri(qrcode_url),
    }


@router.get("/api/onboarding/qrcode/{qrcode}/status")
async def check_qrcode_status(qrcode: str, request: Request, response: Response) -> dict:
    ilink = request.app.state.ilink_client
    billing = request.app.state.billing_service
    security = request.app.state.security
    manager = request.app.state.poller_manager
    cfg = request.app.state.config

    try:
        data = await ilink.get_qrcode_status(qrcode)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"查询扫码状态失败: {exc}") from exc

    status = str(data.get("status") or "wait")
    if status != "confirmed":
        return {"status": status}

    bot_token = str(data.get("bot_token") or "")
    ilink_user_id = str(data.get("ilink_user_id") or "")
    ilink_bot_id = str(data.get("ilink_bot_id") or "")
    base_url = str(data.get("baseurl") or cfg.env.ILINK_BASE_URL)
    if not bot_token or not ilink_user_id:
        raise HTTPException(status_code=502, detail="微信确认登录响应缺少凭证字段")

    user, binding, is_new = await billing.upsert_binding_and_user(
        ilink_user_id=ilink_user_id,
        ilink_bot_id=ilink_bot_id,
        bot_token=bot_token,
        base_url=base_url,
    )
    await manager.start_tenant(binding)

    token = security.create_customer_jwt(user.id, ttl_seconds=86400)
    response.set_cookie(
        key=CUSTOMER_COOKIE,
        value=token,
        max_age=86400,
        httponly=True,
        samesite="lax",
    )
    return {
        "status": "confirmed",
        "is_new_user": is_new,
        "user_id": user.id,
        "ilink_user_id": binding.ilink_user_id,
        "balance": user.balance,
        "poll_status": binding.poll_status,
    }


@router.get("/api/account/magic")
async def consume_magic_link(token: str, request: Request) -> RedirectResponse:
    security = request.app.state.security
    user_id = security.consume_magic_token(token)
    if user_id is None:
        return RedirectResponse(url="/account.html?error=invalid_magic_link", status_code=302)

    jwt_token = security.create_customer_jwt(user_id, ttl_seconds=86400)
    resp = RedirectResponse(url="/account.html", status_code=302)
    resp.set_cookie(
        key=CUSTOMER_COOKIE,
        value=jwt_token,
        max_age=86400,
        httponly=True,
        samesite="lax",
    )
    return resp


@router.get("/api/account/summary")
async def account_summary(
    request: Request,
    gw_customer_session: str | None = Cookie(default=None),
) -> dict:
    security = request.app.state.security
    user_id = security.verify_customer_jwt(gw_customer_session)
    if user_id is None:
        raise HTTPException(status_code=401, detail="请先扫码登录或通过微信发送 /web 获取查账链接")

    summary = await request.app.state.billing_service.get_account_summary(user_id, limit=50)
    if summary is None:
        raise HTTPException(status_code=404, detail="账户不存在")
    return summary


@router.post("/api/account/redeem")
async def account_redeem(
    body: RedeemRequest,
    request: Request,
    gw_customer_session: str | None = Cookie(default=None),
) -> dict:
    security = request.app.state.security
    billing = request.app.state.billing_service
    manager = request.app.state.poller_manager

    user_id = security.verify_customer_jwt(gw_customer_session)
    if user_id is not None:
        res = await billing.redeem_cdk(user_id, body.code)
        target_uid = user_id
    elif body.ilink_user_id:
        # Allow hibernated users to wake up by providing exact ilink_user_id + valid CDK
        target_uid, res = await billing.redeem_cdk_by_ilink_user_id(body.ilink_user_id, body.code)
    else:
        raise HTTPException(status_code=401, detail="请先登录或提供微信绑定标识")

    if not res.ok:
        raise HTTPException(status_code=400, detail=res.message)

    if target_uid is not None:
        await manager.wake_tenant_by_user_id(target_uid)

    return {
        "ok": True,
        "message": res.message,
        "reward_type": res.reward_type,
        "reward_value": res.reward_value,
        "new_balance": res.new_balance,
        "new_expire_at": res.new_expire_at.isoformat() if res.new_expire_at else None,
    }


@router.post("/api/account/logout")
async def account_logout(response: Response) -> dict:
    response.delete_cookie(key=CUSTOMER_COOKIE)
    return {"ok": True}
