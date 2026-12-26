from __future__ import annotations

import csv
import io
from typing import Any, Literal

from fastapi import APIRouter, Cookie, Depends, Header, HTTPException, Request, Response
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select, update

from app.core.ssrf_guard import SSRFBlockedError, validate_outbound_url
from app.extensions.registry import list_registered_commands
from app.models.billing import BillingLedger, CdkCode
from app.models.binding import WechatBinding
from app.models.message_log import MessageLog
from app.models.route import DynamicRoute
from app.models.user import User

router = APIRouter(prefix="/api/admin", tags=["admin"])

ADMIN_COOKIE = "gw_admin_session"


async def require_admin(
    request: Request,
    x_admin_token: str | None = Header(default=None),
    gw_admin_session: str | None = Cookie(default=None),
) -> None:
    security = request.app.state.security
    if security.verify_admin_token(x_admin_token):
        return
    if security.verify_admin_jwt(gw_admin_session):
        return
    raise HTTPException(status_code=401, detail="管理员会话已过期或令牌无效")


class AdminLoginRequest(BaseModel):
    token: str
    remember: bool = True


class UpdateTenantRequest(BaseModel):
    status: Literal["active", "banned"] | None = None
    rate_limit_rpm: int | None = Field(default=None, ge=1, le=600)


class AdjustBalanceRequest(BaseModel):
    delta: int
    note: str = "admin_manual"


class GenerateCdkRequest(BaseModel):
    count: int = Field(default=10, ge=1, le=500)
    reward_type: Literal["credits", "days"] = "credits"
    reward_value: int = Field(default=100, gt=0)
    batch_id: str = ""
    expires_days: int | None = Field(default=None, gt=0)


class RouteUpsertRequest(BaseModel):
    command: str
    route_type: Literal["webhook", "openai"]
    config_json: dict[str, Any] = Field(default_factory=dict)
    enabled: bool = True


# --- Persistent Admin Auth ---
@router.post("/auth/login")
async def admin_login(body: AdminLoginRequest, request: Request, response: Response) -> dict:
    security = request.app.state.security
    if not security.verify_admin_token(body.token.strip()):
        raise HTTPException(status_code=401, detail="管理员令牌不正确")

    ttl = 7 * 86400 if body.remember else 86400
    jwt_token = security.create_admin_jwt(ttl_seconds=ttl)
    response.set_cookie(
        key=ADMIN_COOKIE,
        value=jwt_token,
        max_age=ttl if body.remember else None,
        httponly=True,
        samesite="lax",
        path="/",
    )
    return {"ok": True, "remember": body.remember}


@router.get("/auth/me", dependencies=[Depends(require_admin)])
async def admin_me() -> dict:
    return {"authenticated": True}


@router.post("/auth/logout")
async def admin_logout(response: Response) -> dict:
    response.delete_cookie(key=ADMIN_COOKIE, path="/")
    return {"ok": True}


# --- Overview & Operational Telemetry ---
@router.get("/overview", dependencies=[Depends(require_admin)])
async def admin_overview(request: Request) -> dict[str, Any]:
    manager = request.app.state.poller_manager
    cfg = request.app.state.config

    async with request.app.state.session_factory() as session:
        total_tenants = (await session.execute(select(func.count(User.id)))).scalar() or 0
        total_balance = (await session.execute(select(func.coalesce(func.sum(User.balance), 0)))).scalar() or 0
        total_frozen = (await session.execute(select(func.coalesce(func.sum(User.frozen_balance), 0)))).scalar() or 0

        binding_status_rows = (
            await session.execute(
                select(WechatBinding.poll_status, func.count(WechatBinding.id)).group_by(WechatBinding.poll_status)
            )
        ).all()
        cdk_status_rows = (
            await session.execute(select(CdkCode.status, func.count(CdkCode.code)).group_by(CdkCode.status))
        ).all()
        dynamic_route_count = (await session.execute(select(func.count(DynamicRoute.id)))).scalar() or 0
        message_count = (await session.execute(select(func.count(MessageLog.id)))).scalar() or 0

    status_counts = {
        "running": 0,
        "billing_limited": 0,
        "cooldown_err14": 0,
        "hibernated": 0,
        "token_revoked": 0,
    }
    for st, cnt in binding_status_rows:
        status_counts[str(st)] = int(cnt)

    cdk_counts = {str(st): int(cnt) for st, cnt in cdk_status_rows}
    commands = [
        {"command": cmd, "description": desc, "max_freeze": max_freeze}
        for cmd, desc, max_freeze in list_registered_commands()
    ]

    return {
        "total_tenants": int(total_tenants),
        "active_pollers": manager.active_count(),
        "status_counts": status_counts,
        "total_balance": int(total_balance),
        "total_frozen": int(total_frozen),
        "unused_cdks": cdk_counts.get("unused", 0),
        "used_cdks": cdk_counts.get("used", 0),
        "dynamic_route_count": int(dynamic_route_count),
        "message_count": int(message_count),
        "registered_commands": commands,
        "allowed_internal_hosts": sorted(cfg.allowed_internal_hosts()),
    }


# --- Tenants ---
@router.get("/tenants", dependencies=[Depends(require_admin)])
async def list_tenants(request: Request) -> list[dict[str, Any]]:
    manager = request.app.state.poller_manager
    async with request.app.state.session_factory() as session:
        rows = (
            await session.execute(
                select(User, WechatBinding)
                .outerjoin(WechatBinding, WechatBinding.user_id == User.id)
                .order_by(User.id.desc())
            )
        ).all()

    out = []
    for user, binding in rows:
        out.append(
            {
                "user_id": user.id,
                "status": user.status,
                "plan_type": user.plan_type,
                "balance": user.balance,
                "frozen_balance": user.frozen_balance,
                "expire_at": user.expire_at.isoformat() if user.expire_at else None,
                "rate_limit_rpm": user.rate_limit_rpm,
                "ilink_user_id": binding.ilink_user_id if binding else None,
                "poll_status": binding.poll_status if binding else "unbound",
                "poller_active": manager.is_running(binding.ilink_user_id) if binding else False,
                "err14_streak": binding.err14_streak if binding else 0,
                "last_inbound_at": (
                    binding.last_inbound_at.isoformat()
                    if binding and binding.last_inbound_at
                    else None
                ),
            }
        )
    return out


@router.patch("/tenants/{user_id}", dependencies=[Depends(require_admin)])
async def update_tenant(user_id: int, body: UpdateTenantRequest, request: Request) -> dict:
    values: dict[str, Any] = {}
    if body.status is not None:
        values["status"] = body.status
    if body.rate_limit_rpm is not None:
        values["rate_limit_rpm"] = body.rate_limit_rpm

    if not values:
        return {"ok": True}

    async with request.app.state.session_factory() as session:
        user = (await session.execute(select(User).where(User.id == user_id))).scalar_one_or_none()
        if user is None:
            raise HTTPException(status_code=404, detail="租户不存在")
        await session.execute(update(User).where(User.id == user_id).values(**values))
        binding = (
            await session.execute(select(WechatBinding).where(WechatBinding.user_id == user_id))
        ).scalar_one_or_none()
        await session.commit()

    manager = request.app.state.poller_manager
    if binding is not None:
        if body.status == "banned":
            await manager.stop_tenant(binding.ilink_user_id)
        elif body.status == "active":
            await manager.wake_tenant_by_user_id(user_id)

    return {"ok": True, "user_id": user_id, **values}


@router.get("/tenants/{user_id}/ledger", dependencies=[Depends(require_admin)])
async def tenant_ledger(user_id: int, request: Request) -> dict[str, Any]:
    summary = await request.app.state.billing_service.get_account_summary(user_id, limit=50)
    if summary is None:
        raise HTTPException(status_code=404, detail="租户不存在")
    return summary


@router.post("/tenants/{user_id}/balance", dependencies=[Depends(require_admin)])
async def adjust_balance(user_id: int, body: AdjustBalanceRequest, request: Request) -> dict:
    billing = request.app.state.billing_service
    try:
        new_balance = await billing.adjust_user_balance(user_id, body.delta, body.note)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    await request.app.state.poller_manager.wake_tenant_by_user_id(user_id)
    return {"ok": True, "user_id": user_id, "new_balance": new_balance}


@router.post("/tenants/{user_id}/wake", dependencies=[Depends(require_admin)])
async def wake_tenant(user_id: int, request: Request) -> dict:
    await request.app.state.poller_manager.wake_tenant_by_user_id(user_id)
    return {"ok": True}


@router.post("/tenants/{user_id}/stop", dependencies=[Depends(require_admin)])
async def stop_tenant(user_id: int, request: Request) -> dict:
    _, binding = await request.app.state.billing_service.get_user_and_binding(user_id)
    if binding:
        await request.app.state.poller_manager.stop_tenant(binding.ilink_user_id)
    return {"ok": True}


# --- Global Ledger ---
@router.get("/ledger", dependencies=[Depends(require_admin)])
async def list_global_ledger(
    request: Request,
    change_type: str | None = None,
    user_id: int | None = None,
    limit: int = 100,
) -> list[dict[str, Any]]:
    capped = min(max(limit, 1), 200)
    async with request.app.state.session_factory() as session:
        stmt = (
            select(BillingLedger, WechatBinding.ilink_user_id)
            .outerjoin(WechatBinding, WechatBinding.user_id == BillingLedger.user_id)
            .order_by(BillingLedger.id.desc())
            .limit(capped)
        )
        if change_type:
            stmt = stmt.where(BillingLedger.change_type == change_type)
        if user_id is not None:
            stmt = stmt.where(BillingLedger.user_id == user_id)
        rows = (await session.execute(stmt)).all()

    return [
        {
            "id": item.id,
            "user_id": item.user_id,
            "ilink_user_id": ilink_uid,
            "change_type": item.change_type,
            "amount": item.amount,
            "balance_after": item.balance_after,
            "handler_name": item.handler_name,
            "meta": item.meta_json,
            "created_at": item.created_at.isoformat(),
        }
        for item, ilink_uid in rows
    ]


# --- Message Logs ---
@router.get("/messages", dependencies=[Depends(require_admin)])
async def list_messages(
    request: Request,
    user_id: int | None = None,
    status: str | None = None,
    handler_name: str | None = None,
    q: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> dict[str, Any]:
    capped_limit = min(max(limit, 1), 200)
    safe_offset = max(offset, 0)

    filters = []
    if user_id is not None:
        filters.append(MessageLog.user_id == user_id)
    if status:
        filters.append(MessageLog.status == status)
    if handler_name:
        filters.append(MessageLog.handler_name == handler_name)
    if q and q.strip():
        pattern = f"%{q.strip()}%"
        filters.append(
            or_(
                MessageLog.inbound_text.ilike(pattern),
                MessageLog.reply_text.ilike(pattern),
                MessageLog.command.ilike(pattern),
                MessageLog.message_id.ilike(pattern),
                MessageLog.ilink_user_id.ilike(pattern),
            )
        )

    async with request.app.state.session_factory() as session:
        count_stmt = select(func.count(MessageLog.id))
        list_stmt = (
            select(MessageLog)
            .order_by(MessageLog.id.desc())
            .offset(safe_offset)
            .limit(capped_limit)
        )
        for cond in filters:
            count_stmt = count_stmt.where(cond)
            list_stmt = list_stmt.where(cond)

        total = (await session.execute(count_stmt)).scalar() or 0
        rows = (await session.execute(list_stmt)).scalars().all()

    return {
        "total": int(total),
        "items": [
            {
                "id": m.id,
                "message_id": m.message_id,
                "user_id": m.user_id,
                "ilink_user_id": m.ilink_user_id,
                "command": m.command,
                "handler_name": m.handler_name,
                "status": m.status,
                "inbound_preview": (m.inbound_text or "")[:160],
                "reply_preview": (m.reply_text or "")[:160],
                "api_endpoint": m.api_endpoint,
                "api_status_code": m.api_status_code,
                "has_api_payload": m.api_request is not None or m.api_response is not None,
                "charged_credits": m.charged_credits,
                "elapsed_ms": m.elapsed_ms,
                "error_message": m.error_message,
                "created_at": m.created_at.isoformat(),
            }
            for m in rows
        ],
    }


@router.get("/messages/{log_id}", dependencies=[Depends(require_admin)])
async def get_message_detail(log_id: int, request: Request) -> dict[str, Any]:
    async with request.app.state.session_factory() as session:
        m = (
            await session.execute(select(MessageLog).where(MessageLog.id == log_id))
        ).scalar_one_or_none()
    if m is None:
        raise HTTPException(status_code=404, detail="消息记录不存在")

    return {
        "id": m.id,
        "message_id": m.message_id,
        "user_id": m.user_id,
        "ilink_user_id": m.ilink_user_id,
        "command": m.command,
        "handler_name": m.handler_name,
        "status": m.status,
        "inbound_text": m.inbound_text,
        "inbound_meta": m.inbound_meta,
        "api_endpoint": m.api_endpoint,
        "api_status_code": m.api_status_code,
        "api_request": m.api_request,
        "api_response": m.api_response,
        "delivery_response": m.delivery_response,
        "reply_text": m.reply_text,
        "error_message": m.error_message,
        "charged_credits": m.charged_credits,
        "elapsed_ms": m.elapsed_ms,
        "created_at": m.created_at.isoformat(),
    }


# --- CDK Management ---
@router.post("/cdk/generate", dependencies=[Depends(require_admin)])
async def generate_cdks(body: GenerateCdkRequest, request: Request) -> dict:
    codes = await request.app.state.billing_service.generate_cdk_batch(
        count=body.count,
        reward_type=body.reward_type,
        reward_value=body.reward_value,
        batch_id=body.batch_id,
        expires_days=body.expires_days,
    )
    return {"ok": True, "count": len(codes), "codes": codes}


@router.get("/cdk", dependencies=[Depends(require_admin)])
async def list_cdks(
    request: Request,
    batch_id: str | None = None,
    status: str | None = None,
) -> list[dict[str, Any]]:
    async with request.app.state.session_factory() as session:
        stmt = select(CdkCode).order_by(CdkCode.created_at.desc()).limit(200)
        if batch_id:
            stmt = stmt.where(CdkCode.batch_id == batch_id)
        if status:
            stmt = stmt.where(CdkCode.status == status)
        rows = (await session.execute(stmt)).scalars().all()

    return [
        {
            "code": c.code,
            "reward_type": c.reward_type,
            "reward_value": c.reward_value,
            "status": c.status,
            "batch_id": c.batch_id,
            "used_by": c.used_by,
            "used_at": c.used_at.isoformat() if c.used_at else None,
            "expires_at": c.expires_at.isoformat() if c.expires_at else None,
        }
        for c in rows
    ]


@router.get("/cdk/export", dependencies=[Depends(require_admin)])
async def export_cdks_csv(request: Request, batch_id: str | None = None) -> PlainTextResponse:
    items = await list_cdks(request, batch_id=batch_id)
    buf = io.StringIO()
    writer = csv.DictWriter(
        buf,
        fieldnames=["code", "reward_type", "reward_value", "status", "batch_id", "used_by", "used_at", "expires_at"],
    )
    writer.writeheader()
    writer.writerows(items)
    return PlainTextResponse(
        content=buf.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="cdks.csv"'},
    )


@router.post("/cdk/{code}/revoke", dependencies=[Depends(require_admin)])
async def revoke_cdk(code: str, request: Request) -> dict:
    ok = await request.app.state.billing_service.revoke_cdk(code)
    if not ok:
        raise HTTPException(status_code=400, detail="卡密不存在或非 unused 状态")
    return {"ok": True}


# --- Dynamic Routes ---
@router.get("/routes", dependencies=[Depends(require_admin)])
async def list_routes(request: Request) -> list[dict[str, Any]]:
    async with request.app.state.session_factory() as session:
        rows = (await session.execute(select(DynamicRoute).order_by(DynamicRoute.command))).scalars().all()
    return [
        {
            "id": r.id,
            "command": r.command,
            "route_type": r.route_type,
            "config_json": r.config_json,
            "enabled": r.enabled,
        }
        for r in rows
    ]


@router.post("/routes", dependencies=[Depends(require_admin)])
async def upsert_route(body: RouteUpsertRequest, request: Request) -> dict:
    cmd = body.command.strip()
    if not cmd:
        raise HTTPException(status_code=400, detail="command 不能为空")

    if body.route_type == "webhook":
        endpoint = str(body.config_json.get("endpoint") or "").strip()
        if not endpoint:
            raise HTTPException(status_code=400, detail="webhook 路由必须填写 endpoint")
        allowed = request.app.state.config.allowed_internal_hosts()
        try:
            await validate_outbound_url(endpoint, allowed_internal_hosts=allowed)
        except SSRFBlockedError as exc:
            raise HTTPException(status_code=400, detail=f"Webhook 地址被安全策略拦截: {exc}") from exc

    async with request.app.state.session_factory() as session:
        existing = (
            await session.execute(select(DynamicRoute).where(DynamicRoute.command == cmd))
        ).scalar_one_or_none()
        if existing is not None:
            existing.route_type = body.route_type
            existing.config_json = body.config_json
            existing.enabled = body.enabled
        else:
            session.add(
                DynamicRoute(
                    command=cmd,
                    route_type=body.route_type,
                    config_json=body.config_json,
                    enabled=body.enabled,
                )
            )
        await session.commit()

    await request.app.state.reload_routes()
    return {"ok": True, "command": cmd}


@router.delete("/routes/{command:path}", dependencies=[Depends(require_admin)])
async def delete_route(command: str, request: Request) -> dict:
    cmd = command if command.startswith("/") or command == "*" else f"/{command}"
    async with request.app.state.session_factory() as session:
        existing = (
            await session.execute(select(DynamicRoute).where(DynamicRoute.command == cmd))
        ).scalar_one_or_none()
        if existing is None:
            raise HTTPException(status_code=404, detail="路由不存在")
        await session.delete(existing)
        await session.commit()

    await request.app.state.reload_routes()
    return {"ok": True}
