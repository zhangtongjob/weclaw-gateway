from __future__ import annotations

from typing import Any

from app.core.config import RouteConfig
from app.extensions.contract import BaseHandler
from app.extensions.openai_handler import OpenAIHandler
from app.extensions.webhook_handler import WebhookHandler


def build_handler_from_route_config(
    route: RouteConfig,
    allowed_internal_hosts: set[str],
) -> BaseHandler | None:
    if not route.enabled:
        return None
    if route.type == "webhook":
        if not route.endpoint:
            return None
        return WebhookHandler(
            name=f"webhook:{route.command}",
            endpoint=route.endpoint,
            secret=route.secret,
            timeout_seconds=route.timeout_seconds,
            max_freeze_credits=route.max_freeze_credits,
            fixed_cost=route.fixed_cost,
            description=route.description,
            allowed_internal_hosts=allowed_internal_hosts,
        )
    if route.type == "openai":
        return OpenAIHandler(
            name=f"openai:{route.command}",
            base_url=route.base_url,
            api_key=route.api_key,
            model=route.model,
            max_tokens=route.max_tokens,
            credits_per_1k_tokens=route.credits_per_1k_tokens,
            max_freeze_credits=route.max_freeze_credits,
            timeout_seconds=route.timeout_seconds,
            system_prompt=route.system_prompt,
            description=route.description,
        )
    return None


def build_handler_from_db_dict(
    command: str,
    route_type: str,
    cfg: dict[str, Any],
    allowed_internal_hosts: set[str],
) -> BaseHandler | None:
    merged = {"command": command, "type": route_type, **cfg}
    route_cfg = RouteConfig.model_validate(merged)
    return build_handler_from_route_config(route_cfg, allowed_internal_hosts)
