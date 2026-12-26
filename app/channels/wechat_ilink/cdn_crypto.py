from __future__ import annotations

import base64
import hashlib
import os
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any
from urllib.parse import quote

from cryptography.hazmat.primitives import padding
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

_HEX_CHARS = frozenset("0123456789abcdefABCDEF")
AES_BLOCK_SIZE = 16


def parse_aes_key(aes_key_b64: str) -> bytes:
    """Parse WeChat iLink aes_key supporting both raw-16B base64 and 32-char hex-ASCII base64."""
    if not aes_key_b64:
        raise ValueError("Empty aes_key")
    cleaned = aes_key_b64.strip()
    decoded = base64.b64decode(cleaned + "=" * (-len(cleaned) % 4))
    if len(decoded) == 16:
        return decoded
    if len(decoded) == 32:
        try:
            text = decoded.decode("ascii")
        except UnicodeDecodeError as exc:
            raise ValueError("32-byte decoded aes_key is not valid ASCII hex") from exc
        if all(ch in _HEX_CHARS for ch in text):
            return bytes.fromhex(text)
    raise ValueError(f"Unsupported aes_key decoded length: {len(decoded)}")


def generate_aes_key() -> tuple[bytes, str, str]:
    """Return (raw_16_bytes, base64_encoded, hex_encoded)."""
    raw = os.urandom(16)
    return raw, base64.b64encode(raw).decode("ascii"), raw.hex()


def encrypt_aes_ecb_pkcs7(plaintext: bytes, key: bytes) -> bytes:
    if len(key) != 16:
        raise ValueError("AES-128 key must be 16 bytes")
    padder = padding.PKCS7(128).padder()
    padded = padder.update(plaintext) + padder.finalize()
    cipher = Cipher(algorithms.AES(key), modes.ECB())
    enc = cipher.encryptor()
    return enc.update(padded) + enc.finalize()


def decrypt_aes_ecb_pkcs7(ciphertext: bytes, key: bytes) -> bytes:
    if len(key) != 16:
        raise ValueError("AES-128 key must be 16 bytes")
    cipher = Cipher(algorithms.AES(key), modes.ECB())
    dec = cipher.decryptor()
    padded = dec.update(ciphertext) + dec.finalize()
    unpadder = padding.PKCS7(128).unpadder()
    return unpadder.update(padded) + unpadder.finalize()


def aes_ecb_padded_size(raw_size: int) -> int:
    return ((raw_size // AES_BLOCK_SIZE) + 1) * AES_BLOCK_SIZE


def md5_hex(data: bytes) -> str:
    return hashlib.md5(data).hexdigest()


async def stream_decrypt_to_file(
    chunks: AsyncIterator[bytes],
    key: bytes,
    dest_path: Path,
    max_bytes: int,
) -> int:
    """Stream-decrypt AES-128-ECB + PKCS7 chunks directly to disk, enforcing max_bytes."""
    if len(key) != 16:
        raise ValueError("AES-128 key must be 16 bytes")

    cipher = Cipher(algorithms.AES(key), modes.ECB())
    dec = cipher.decryptor()
    unpadder = padding.PKCS7(128).unpadder()

    total_written = 0
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    with dest_path.open("wb") as fp:
        async for chunk in chunks:
            if not chunk:
                continue
            plain_chunk = unpadder.update(dec.update(chunk))
            if plain_chunk:
                total_written += len(plain_chunk)
                if total_written > max_bytes:
                    fp.close()
                    dest_path.unlink(missing_ok=True)
                    raise ValueError(f"Decrypted media exceeds limit ({max_bytes} bytes)")
                fp.write(plain_chunk)

        tail = unpadder.update(dec.finalize()) + unpadder.finalize()
        if tail:
            total_written += len(tail)
            if total_written > max_bytes:
                fp.close()
                dest_path.unlink(missing_ok=True)
                raise ValueError(f"Decrypted media exceeds limit ({max_bytes} bytes)")
            fp.write(tail)

    return total_written


def build_cdn_download_url(media_obj: dict[str, Any], cdn_base_url: str) -> str:
    full_url = str(media_obj.get("full_url") or "").strip()
    if full_url:
        return full_url
    param = str(media_obj.get("encrypt_query_param") or "").strip()
    if not param:
        raise ValueError("Media object missing both full_url and encrypt_query_param")
    return f"{cdn_base_url.rstrip('/')}/download?encrypted_query_param={quote(param, safe='')}"
