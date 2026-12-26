from __future__ import annotations

import base64
import hashlib
import hmac
import os
import secrets
import time
from typing import Any

import jwt
from cryptography.hazmat.primitives.ciphers.aead import AESGCM


def _derive_32byte_key(raw_key: str) -> bytes:
    """Derive a consistent 32-byte AES-256 key from a base64 key or passphrase."""
    stripped = raw_key.strip()
    if not stripped:
        raise ValueError("MASTER_ENCRYPTION_KEY must not be empty")
    try:
        decoded = base64.urlsafe_b64decode(stripped + "=" * (-len(stripped) % 4))
        if len(decoded) == 32:
            return decoded
    except Exception:
        pass
    return hashlib.sha256(stripped.encode("utf-8")).digest()


class TokenCipher:
    """AES-256-GCM symmetric cipher for encrypting customer bot_token values at rest."""

    def __init__(self, master_key: str):
        self._key = _derive_32byte_key(master_key)
        self._aesgcm = AESGCM(self._key)

    def encrypt(self, plaintext: str) -> str:
        nonce = os.urandom(12)
        ct = self._aesgcm.encrypt(nonce, plaintext.encode("utf-8"), None)
        return base64.urlsafe_b64encode(nonce + ct).decode("ascii")

    def decrypt(self, token_enc: str) -> str:
        blob = base64.urlsafe_b64decode(token_enc.encode("ascii"))
        nonce, ct = blob[:12], blob[12:]
        return self._aesgcm.decrypt(nonce, ct, None).decode("utf-8")


class SecurityManager:
    """Manages token encryption, customer JWTs, single-use /web magic links, media signatures, and admin auth."""

    def __init__(self, master_key: str, admin_secret: str):
        self._signing_key = _derive_32byte_key(master_key)
        self._jwt_secret = hashlib.sha256(b"jwt:" + self._signing_key).hexdigest()
        self._magic_secret = hashlib.sha256(b"magic:" + self._signing_key).digest()
        self._media_secret = hashlib.sha256(b"media:" + self._signing_key).digest()
        self._admin_secret = admin_secret
        self.cipher = TokenCipher(master_key)
        # nonce -> expiry timestamp (single-use magic links)
        self._magic_nonces: dict[str, float] = {}

    def verify_admin_token(self, candidate: str | None) -> bool:
        if not candidate or not self._admin_secret:
            return False
        return hmac.compare_digest(candidate.encode("utf-8"), self._admin_secret.encode("utf-8"))

    # --- Admin JWT (persistent HttpOnly session) ---
    def create_admin_jwt(self, ttl_seconds: int = 7 * 86400) -> str:
        now = int(time.time())
        payload: dict[str, Any] = {
            "sub": "admin",
            "role": "admin",
            "iat": now,
            "exp": now + ttl_seconds,
        }
        return jwt.encode(payload, self._jwt_secret, algorithm="HS256")

    def verify_admin_jwt(self, token: str | None) -> bool:
        if not token:
            return False
        try:
            payload = jwt.decode(token, self._jwt_secret, algorithms=["HS256"])
        except jwt.PyJWTError:
            return False
        return payload.get("role") == "admin" and payload.get("sub") == "admin"

    # --- Customer JWT (24h HttpOnly session) ---
    def create_customer_jwt(self, user_id: int, ttl_seconds: int = 86400) -> str:
        now = int(time.time())
        payload: dict[str, Any] = {
            "sub": str(user_id),
            "role": "customer",
            "iat": now,
            "exp": now + ttl_seconds,
        }
        return jwt.encode(payload, self._jwt_secret, algorithm="HS256")

    def verify_customer_jwt(self, token: str | None) -> int | None:
        if not token:
            return None
        try:
            payload = jwt.decode(token, self._jwt_secret, algorithms=["HS256"])
        except jwt.PyJWTError:
            return None
        if payload.get("role") != "customer":
            return None
        sub = payload.get("sub")
        try:
            return int(sub)
        except (TypeError, ValueError):
            return None

    # --- Single-use /web magic links (5 min TTL) ---
    def create_magic_token(self, user_id: int, ttl_seconds: int = 300) -> str:
        self._prune_magic_nonces()
        exp = int(time.time()) + ttl_seconds
        nonce = secrets.token_urlsafe(12)
        self._magic_nonces[nonce] = float(exp)
        body = f"{user_id}.{exp}.{nonce}"
        sig = hmac.new(self._magic_secret, body.encode("ascii"), hashlib.sha256).hexdigest()
        raw = f"{body}.{sig}"
        return base64.urlsafe_b64encode(raw.encode("ascii")).decode("ascii").rstrip("=")

    def consume_magic_token(self, token: str | None) -> int | None:
        if not token:
            return None
        self._prune_magic_nonces()
        try:
            padded = token + "=" * (-len(token) % 4)
            raw = base64.urlsafe_b64decode(padded.encode("ascii")).decode("ascii")
            user_str, exp_str, nonce, sig = raw.split(".", 3)
            body = f"{user_str}.{exp_str}.{nonce}"
            expected_sig = hmac.new(self._magic_secret, body.encode("ascii"), hashlib.sha256).hexdigest()
            if not hmac.compare_digest(sig, expected_sig):
                return None
            exp = int(exp_str)
            if time.time() > exp:
                self._magic_nonces.pop(nonce, None)
                return None
            # Single-use check & consume
            if nonce not in self._magic_nonces:
                return None
            del self._magic_nonces[nonce]
            return int(user_str)
        except Exception:
            return None

    def _prune_magic_nonces(self) -> None:
        now = time.time()
        expired = [k for k, v in self._magic_nonces.items() if v < now]
        for k in expired:
            del self._magic_nonces[k]

    # --- Signed temporary media URLs ---
    def sign_media_token(self, filename: str, ttl_seconds: int = 3600) -> str:
        exp = int(time.time()) + ttl_seconds
        body = f"{filename}|{exp}"
        sig = hmac.new(self._media_secret, body.encode("utf-8"), hashlib.sha256).hexdigest()
        raw = f"{body}|{sig}"
        return base64.urlsafe_b64encode(raw.encode("utf-8")).decode("ascii").rstrip("=")

    def verify_media_token(self, token: str) -> str | None:
        try:
            padded = token + "=" * (-len(token) % 4)
            raw = base64.urlsafe_b64decode(padded.encode("ascii")).decode("utf-8")
            filename, exp_str, sig = raw.rsplit("|", 2)
            body = f"{filename}|{exp_str}"
            expected = hmac.new(self._media_secret, body.encode("utf-8"), hashlib.sha256).hexdigest()
            if not hmac.compare_digest(sig, expected):
                return None
            if time.time() > int(exp_str):
                return None
            # Prevent path traversal
            if "/" in filename or "\\" in filename or ".." in filename or not filename:
                return None
            return filename
        except Exception:
            return None


def sign_webhook_payload(secret: str, timestamp: str, body: bytes) -> str:
    msg = timestamp.encode("ascii") + b"." + body
    return hmac.new(secret.encode("utf-8"), msg, hashlib.sha256).hexdigest()
