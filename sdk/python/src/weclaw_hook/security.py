from __future__ import annotations

import hashlib
import hmac
import time


def sign_payload(secret: str, timestamp: str, body: bytes) -> str:
    """Compute HMAC-SHA256 hex digest matching WeClaw Gateway's X-Gateway-Signature."""
    message = timestamp.encode("ascii") + b"." + body
    return hmac.new(secret.encode("utf-8"), message, hashlib.sha256).hexdigest()


def verify_signature(
    secret: str,
    timestamp: str | None,
    signature: str | None,
    body: bytes,
    *,
    max_skew_seconds: int | None = 300,
) -> bool:
    """Verify gateway HMAC signature with optional timestamp skew replay protection.

    If `secret` is empty, verification is skipped and returns True.
    """
    if not secret:
        return True
    if not timestamp or not signature:
        return False

    if max_skew_seconds is not None and max_skew_seconds > 0:
        try:
            ts_int = int(timestamp)
        except ValueError:
            return False
        if abs(time.time() - ts_int) > max_skew_seconds:
            return False

    expected = sign_payload(secret, timestamp, body)
    return hmac.compare_digest(expected, signature.strip())
