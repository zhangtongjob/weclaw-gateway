from __future__ import annotations

from typing import Any

import httpx


class GatewayAdminClient:
    """Client for registering and managing dynamic routes on WeClaw Gateway."""

    def __init__(
        self,
        gateway_url: str,
        admin_token: str,
        *,
        timeout: float = 15.0,
        transport: httpx.BaseTransport | None = None,
    ):
        self.gateway_url = gateway_url.rstrip("/")
        self._headers = {"X-Admin-Token": admin_token}
        self._client = httpx.Client(timeout=timeout, transport=transport)

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> "GatewayAdminClient":
        return self

    def __exit__(self, *args: object) -> None:
        self.close()

    def register_webhook(
        self,
        command: str,
        endpoint: str,
        *,
        secret: str = "",
        timeout_seconds: float = 60.0,
        max_freeze_credits: int = 1,
        fixed_cost: int = 1,
        description: str = "",
        enabled: bool = True,
    ) -> dict[str, Any]:
        payload = {
            "command": command.strip(),
            "route_type": "webhook",
            "enabled": enabled,
            "config_json": {
                "endpoint": endpoint.strip(),
                "secret": secret,
                "timeout_seconds": timeout_seconds,
                "max_freeze_credits": max_freeze_credits,
                "fixed_cost": fixed_cost,
                "description": description,
            },
        }
        resp = self._client.post(f"{self.gateway_url}/api/admin/routes", json=payload, headers=self._headers)
        resp.raise_for_status()
        return resp.json()

    def register_openai(
        self,
        command: str,
        *,
        base_url: str,
        api_key: str,
        model: str,
        max_tokens: int = 2000,
        credits_per_1k_tokens: int = 10,
        max_freeze_credits: int = 30,
        system_prompt: str = "你是一个专业、简洁的微信 AI 助手。",
        description: str = "",
        enabled: bool = True,
    ) -> dict[str, Any]:
        payload = {
            "command": command.strip(),
            "route_type": "openai",
            "enabled": enabled,
            "config_json": {
                "base_url": base_url.strip(),
                "api_key": api_key,
                "model": model,
                "max_tokens": max_tokens,
                "credits_per_1k_tokens": credits_per_1k_tokens,
                "max_freeze_credits": max_freeze_credits,
                "system_prompt": system_prompt,
                "description": description,
            },
        }
        resp = self._client.post(f"{self.gateway_url}/api/admin/routes", json=payload, headers=self._headers)
        resp.raise_for_status()
        return resp.json()

    def list_routes(self) -> list[dict[str, Any]]:
        resp = self._client.get(f"{self.gateway_url}/api/admin/routes", headers=self._headers)
        resp.raise_for_status()
        return resp.json()

    def delete_route(self, command: str) -> dict[str, Any]:
        encoded = command.lstrip("/") if command != "*" else "*"
        resp = self._client.delete(f"{self.gateway_url}/api/admin/routes/{encoded}", headers=self._headers)
        resp.raise_for_status()
        return resp.json()
