"""Per-user command and UI interaction cooldown limiter."""

from __future__ import annotations

import time
from collections import deque
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class CooldownResult:
    allowed: bool
    retry_after: float = 0.0


class UserCooldownLimiter:
    """Sliding-window rate limiter keyed by (guild_id, user_id, action)."""

    def __init__(self, *, max_calls: int = 5, window_seconds: float = 10.0) -> None:
        self._max_calls = max_calls
        self._window_seconds = window_seconds
        self._buckets: dict[tuple[int, int, str], deque[float]] = {}

    def check(self, guild_id: int, user_id: int, action: str) -> CooldownResult:
        now = time.monotonic()
        key = (guild_id, user_id, action)
        bucket = self._buckets.setdefault(key, deque())
        cutoff = now - self._window_seconds
        while bucket and bucket[0] <= cutoff:
            bucket.popleft()

        if len(bucket) >= self._max_calls:
            retry_after = max(0.1, self._window_seconds - (now - bucket[0]))
            return CooldownResult(allowed=False, retry_after=retry_after)

        bucket.append(now)
        return CooldownResult(allowed=True, retry_after=0.0)
