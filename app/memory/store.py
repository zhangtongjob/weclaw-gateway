from __future__ import annotations

import time
from collections import deque

from app.extensions.contract import ChatTurn


class InMemoryConversationStore:
    """Sliding-window multi-turn conversation memory keyed by session_id."""

    def __init__(self, max_turns: int = 10, ttl_seconds: int = 7200):
        self._max_turns = max(max_turns, 1)
        self._ttl_seconds = max(ttl_seconds, 60)
        self._sessions: dict[str, tuple[float, deque[ChatTurn]]] = {}

    def get(self, session_id: str) -> list[ChatTurn]:
        entry = self._sessions.get(session_id)
        if not entry:
            return []
        updated_at, turns = entry
        if time.monotonic() - updated_at > self._ttl_seconds:
            del self._sessions[session_id]
            return []
        return list(turns)

    def append(self, session_id: str, user_text: str, assistant_text: str) -> None:
        now = time.monotonic()
        entry = self._sessions.get(session_id)
        if entry is None or now - entry[0] > self._ttl_seconds:
            turns: deque[ChatTurn] = deque(maxlen=self._max_turns * 2)
        else:
            turns = entry[1]
        if user_text:
            turns.append(ChatTurn(role="user", content=user_text[:4000]))
        if assistant_text:
            turns.append(ChatTurn(role="assistant", content=assistant_text[:4000]))
        self._sessions[session_id] = (now, turns)

    def clear(self, session_id: str) -> None:
        self._sessions.pop(session_id, None)
