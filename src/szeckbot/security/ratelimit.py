"""Per-user command and UI interaction cooldown limiter."""

from __future__ import annotations

import time
from collections import OrderedDict, deque
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class CooldownResult:
    allowed: bool
    retry_after: float = 0.0


class UserCooldownLimiter:
    """Bounded sliding-window rate limiter keyed by (guild_id, user_id, action)."""

    def __init__(
        self,
        *,
        max_calls: int = 5,
        window_seconds: float = 10.0,
        max_buckets: int = 4096,
    ) -> None:
        self._max_calls = max_calls
        self._window_seconds = window_seconds
        self._max_buckets = max(1, max_buckets)
        self._buckets: OrderedDict[tuple[int, int, str], deque[float]] = OrderedDict()

    def _prune_stale(self, cutoff: float) -> None:
        stale_keys = [
            key for key, bucket in self._buckets.items() if not bucket or bucket[-1] <= cutoff
        ]
        for key in stale_keys:
            self._buckets.pop(key, None)

    def check(self, guild_id: int, user_id: int, action: str) -> CooldownResult:
        now = time.monotonic()
        cutoff = now - self._window_seconds
        key = (guild_id, user_id, action)

        bucket = self._buckets.get(key)
        if bucket is None:
            if len(self._buckets) >= self._max_buckets:
                self._prune_stale(cutoff)
            while len(self._buckets) >= self._max_buckets:
                self._buckets.popitem(last=False)
            bucket = deque()
            self._buckets[key] = bucket
        else:
            self._buckets.move_to_end(key)

        while bucket and bucket[0] <= cutoff:
            bucket.popleft()

        if len(bucket) >= self._max_calls:
            retry_after = max(0.1, self._window_seconds - (now - bucket[0]))
            return CooldownResult(allowed=False, retry_after=retry_after)

        bucket.append(now)
        return CooldownResult(allowed=True, retry_after=0.0)
