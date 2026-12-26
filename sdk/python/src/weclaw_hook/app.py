from __future__ import annotations

import inspect
from typing import Any, Awaitable, Callable

from fastapi import FastAPI, Header, HTTPException, Request

from weclaw_hook.models import HookRequest, HookResponse
from weclaw_hook.security import verify_signature

HookHandlerFn = Callable[[HookRequest], Awaitable[HookResponse | str] | HookResponse | str]


class WeClawHookApp:
    """Ergonomic FastAPI wrapper for building signed WeClaw Gateway Webhook services."""

    def __init__(
        self,
        *,
        secret: str = "",
        title: str = "WeClaw Hook Service",
        version: str = "0.2.0",
        max_skew_seconds: int | None = 300,
        default_cost: int = 1,
        health_extra: dict[str, Any] | Callable[[], dict[str, Any]] | None = None,
    ):
        self.secret = secret
        self.max_skew_seconds = max_skew_seconds
        self.default_cost = max(int(default_cost), 0)
        self._health_extra = health_extra
        self.fastapi = FastAPI(title=title, version=version)

        @self.fastapi.get("/health")
        async def _health() -> dict[str, Any]:
            extra = self._health_extra() if callable(self._health_extra) else (self._health_extra or {})
            return {"status": "ok", **extra}

    def handle(
        self,
        path: str,
        *,
        cost_credits: int | None = None,
        billable: bool = True,
    ) -> Callable[[HookHandlerFn], HookHandlerFn]:
        """Register a POST webhook endpoint with automatic HMAC verification and Pydantic parsing."""
        resolved_cost = self.default_cost if cost_credits is None else max(int(cost_credits), 0)

        def decorator(fn: HookHandlerFn) -> HookHandlerFn:
            @self.fastapi.post(path)
            async def _endpoint(
                request: Request,
                x_gateway_timestamp: str | None = Header(default=None),
                x_gateway_signature: str | None = Header(default=None),
            ) -> dict[str, Any]:
                body = await request.body()
                if not verify_signature(
                    self.secret,
                    x_gateway_timestamp,
                    x_gateway_signature,
                    body,
                    max_skew_seconds=self.max_skew_seconds,
                ):
                    raise HTTPException(status_code=401, detail="Invalid WeClaw Gateway HMAC signature")

                hook_req = HookRequest.model_validate_json(body)
                out = fn(hook_req)
                if inspect.isawaitable(out):
                    out = await out

                if isinstance(out, str):
                    resp_obj = HookResponse(
                        reply_text=out,
                        billable=billable,
                        cost_credits=resolved_cost if billable else 0,
                    )
                elif isinstance(out, HookResponse):
                    resp_obj = out
                else:
                    raise TypeError(f"Hook handler must return HookResponse or str, got {type(out).__name__}")

                return resp_obj.model_dump(exclude_none=True)

            return fn

        return decorator

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        await self.fastapi(scope, receive, send)
