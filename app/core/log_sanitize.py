from __future__ import annotations

from typing import Any

_REDACTED_KEYS = frozenset({"api_key", "authorization", "bot_token", "secret", "x-admin-token"})
_BASE64_KEYS = frozenset({"content_base64", "thumb_base64"})


def sanitize_for_log(value: Any, *, max_str_len: int = 16000, max_depth: int = 8) -> Any:
    """Recursively truncate large strings/base64 payloads and redact secrets before DB persistence."""
    if max_depth <= 0:
        return "[truncated: max depth]"

    if value is None or isinstance(value, (bool, int, float)):
        return value

    if isinstance(value, str):
        if value.startswith("data:") and ";base64," in value[:128]:
            prefix, b64 = value.split(";base64,", 1)
            return f"{prefix};base64,[omitted {len(b64)} chars]"
        if len(value) > max_str_len:
            return f"{value[:max_str_len]}...[truncated {len(value) - max_str_len} chars]"
        return value

    if isinstance(value, dict):
        out: dict[str, Any] = {}
        for k, v in value.items():
            key_str = str(k)
            low = key_str.lower()
            if low in _REDACTED_KEYS and isinstance(v, str) and v:
                out[key_str] = "[redacted]"
            elif low in _BASE64_KEYS and isinstance(v, str):
                out[key_str] = f"[base64 omitted: {len(v)} chars]"
            else:
                out[key_str] = sanitize_for_log(v, max_str_len=max_str_len, max_depth=max_depth - 1)
        return out

    if isinstance(value, (list, tuple)):
        items = list(value)
        capped = items[:100]
        res = [sanitize_for_log(item, max_str_len=max_str_len, max_depth=max_depth - 1) for item in capped]
        if len(items) > 100:
            res.append(f"[truncated {len(items) - 100} items]")
        return res

    return sanitize_for_log(str(value), max_str_len=max_str_len, max_depth=max_depth - 1)
