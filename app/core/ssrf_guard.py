from __future__ import annotations

import asyncio
import ipaddress
import socket
from urllib.parse import urlparse

import httpx


class SSRFBlockedError(ValueError):
    """Raised when an outbound request targets a disallowed internal/private address."""


def _is_disallowed_ip(ip_str: str) -> bool:
    ip = ipaddress.ip_address(ip_str)
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    return (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
    )


async def validate_outbound_url(url: str, allowed_internal_hosts: set[str] | None = None) -> None:
    """Validate URL scheme and ensure resolved IPs are public unless explicitly whitelisted."""
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"}:
        raise SSRFBlockedError(f"Unsupported URL scheme: {parsed.scheme!r}")

    hostname = (parsed.hostname or "").strip().lower()
    if not hostname:
        raise SSRFBlockedError("Missing URL hostname")

    whitelist = {h.strip().lower() for h in (allowed_internal_hosts or set()) if h.strip()}
    if hostname in whitelist:
        return

    # Fast path for IP literals
    try:
        ipaddress.ip_address(hostname)
    except ValueError:
        pass
    else:
        if _is_disallowed_ip(hostname):
            raise SSRFBlockedError(f"Blocked private/internal IP literal: {hostname}")
        return

    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    loop = asyncio.get_running_loop()
    try:
        infos = await loop.getaddrinfo(hostname, port, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise SSRFBlockedError(f"DNS resolution failed for {hostname}: {exc}") from exc

    if not infos:
        raise SSRFBlockedError(f"No IP addresses resolved for {hostname}")

    for info in infos:
        ip_str = info[4][0]
        if _is_disallowed_ip(ip_str):
            raise SSRFBlockedError(f"Blocked target {hostname} resolving to disallowed IP {ip_str}")


async def safe_http_request(
    client: httpx.AsyncClient,
    method: str,
    url: str,
    allowed_internal_hosts: set[str] | None = None,
    **kwargs,
) -> httpx.Response:
    """Perform an SSRF-guarded HTTP request with redirects strictly disabled."""
    await validate_outbound_url(url, allowed_internal_hosts)
    kwargs["follow_redirects"] = False
    return await client.request(method, url, **kwargs)
