from __future__ import annotations

import time
from collections import deque


class InMemoryRateLimiter:
    """Per-user sliding-window RPM limiter."""

    def __init__(self) -> None:
        self._buckets: dict[int, deque[float]] = {}

    def allow(self, user_id: int, limit_rpm: int, window_seconds: float = 60.0) -> bool:
        if limit_rpm <= 0:
            return True
        now = time.monotonic()
        cutoff = now - window_seconds
        dq = self._buckets.setdefault(user_id, deque())
        while dq and dq[0] <= cutoff:
            dq.popleft()
        if len(dq) >= limit_rpm:
            return False
        dq.append(now)
        return True
