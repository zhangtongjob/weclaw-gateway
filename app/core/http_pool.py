from __future__ import annotations

import httpx


class HttpClientPool:
    """Lifecycle-managed shared httpx.AsyncClient pools (direct single-IP connection)."""

    def __init__(self) -> None:
        self._ilink_client: httpx.AsyncClient | None = None
        self._outbound_client: httpx.AsyncClient | None = None

    @property
    def ilink(self) -> httpx.AsyncClient:
        if self._ilink_client is None:
            self._ilink_client = httpx.AsyncClient(
                limits=httpx.Limits(max_connections=500, max_keepalive_connections=100),
                timeout=httpx.Timeout(connect=10.0, read=45.0, write=30.0, pool=15.0),
            )
        return self._ilink_client

    @property
    def outbound(self) -> httpx.AsyncClient:
        if self._outbound_client is None:
            self._outbound_client = httpx.AsyncClient(
                limits=httpx.Limits(max_connections=200, max_keepalive_connections=50),
                timeout=httpx.Timeout(connect=10.0, read=60.0, write=30.0, pool=15.0),
            )
        return self._outbound_client

    async def aclose(self) -> None:
        if self._ilink_client is not None:
            await self._ilink_client.aclose()
            self._ilink_client = None
        if self._outbound_client is not None:
            await self._outbound_client.aclose()
            self._outbound_client = None
