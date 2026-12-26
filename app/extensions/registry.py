from __future__ import annotations

from typing import Type

from app.extensions.contract import BaseHandler

# Startup-populated static registry (no unsafe runtime reload)
_PLUGIN_HANDLERS: dict[str, BaseHandler] = {}
_ROUTE_HANDLERS: dict[str, BaseHandler] = {}


def register_command(command: str, description: str = ""):
    """Decorator for Python plugins placed under plugins/*.py."""
    norm_cmd = command.strip()

    def decorator(cls: Type[BaseHandler]) -> Type[BaseHandler]:
        instance = cls()
        if description and not instance.description:
            instance.description = description
        _PLUGIN_HANDLERS[norm_cmd] = instance
        return cls

    return decorator


def register_plugin_handler(command: str, handler: BaseHandler) -> None:
    _PLUGIN_HANDLERS[command.strip()] = handler


def set_route_handlers(handlers: dict[str, BaseHandler]) -> None:
    _ROUTE_HANDLERS.clear()
    for cmd, handler in handlers.items():
        _ROUTE_HANDLERS[cmd.strip()] = handler


def resolve_handler(command: str | None) -> BaseHandler | None:
    """Resolve target handler with precedence: Python plugin > dynamic/YAML route > wildcard '*'."""
    if command:
        if command in _PLUGIN_HANDLERS:
            return _PLUGIN_HANDLERS[command]
        if command in _ROUTE_HANDLERS:
            return _ROUTE_HANDLERS[command]
    if "*" in _PLUGIN_HANDLERS:
        return _PLUGIN_HANDLERS["*"]
    return _ROUTE_HANDLERS.get("*")


def list_registered_commands() -> list[tuple[str, str, int]]:
    merged: dict[str, BaseHandler] = {**_ROUTE_HANDLERS, **_PLUGIN_HANDLERS}
    return [
        (cmd, handler.description or handler.name, handler.default_freeze_credits)
        for cmd, handler in sorted(merged.items(), key=lambda kv: kv[0])
    ]


def clear_all_handlers() -> None:
    _PLUGIN_HANDLERS.clear()
    _ROUTE_HANDLERS.clear()
