"""Provider circuit breakers and extraction request context."""

from __future__ import annotations

import time
from contextvars import ContextVar
from dataclasses import dataclass

from szeckbot.providers.models import ProviderTemporaryError

extraction_guild_id: ContextVar[int | None] = ContextVar(
    "szeckbot_extraction_guild_id", default=None
)


class CircuitOpenError(ProviderTemporaryError):
    """Raised when a provider circuit breaker is open after repeated failures."""


@dataclass(frozen=True, slots=True)
class BreakerSnapshot:
    key: str
    failures: int
    opened_until: float
    is_open: bool
    last_error: str | None = None


class CircuitBreaker:
    """Lightweight sliding/consecutive-failure circuit breaker."""

    def __init__(
        self,
        key: str,
        *,
        failure_threshold: int = 5,
        cooldown_seconds: float = 45.0,
    ) -> None:
        self.key = key
        self.failure_threshold = max(1, failure_threshold)
        self.cooldown_seconds = max(1.0, cooldown_seconds)
        self._failures = 0
        self._opened_until = 0.0
        self._last_error: str | None = None

    @property
    def is_open(self) -> bool:
        now = time.monotonic()
        if self._opened_until > now:
            return True
        if self._opened_until > 0.0:
            self._opened_until = 0.0
            self._failures = max(0, self.failure_threshold - 1)
        return False

    def ensure_closed(self) -> None:
        if self.is_open:
            remaining = max(1, int(self._opened_until - time.monotonic()))
            raise CircuitOpenError(
                f"Provider '{self.key}' is temporarily cooling down after repeated errors ({remaining}s)."
            )

    def record_success(self) -> None:
        self._failures = 0
        self._opened_until = 0.0
        self._last_error = None

    def record_failure(self, exc: Exception | str | None = None) -> None:
        self._failures += 1
        if exc is not None:
            self._last_error = str(exc)[:160]
        if self._failures >= self.failure_threshold:
            self._opened_until = time.monotonic() + self.cooldown_seconds

    def snapshot(self) -> BreakerSnapshot:
        return BreakerSnapshot(
            key=self.key,
            failures=self._failures,
            opened_until=self._opened_until,
            is_open=self.is_open,
            last_error=self._last_error,
        )


class BreakerRegistry:
    """Registry of per-provider circuit breakers."""

    def __init__(self, *, failure_threshold: int = 5, cooldown_seconds: float = 45.0) -> None:
        self._failure_threshold = failure_threshold
        self._cooldown_seconds = cooldown_seconds
        self._breakers: dict[str, CircuitBreaker] = {}

    def get(self, key: str) -> CircuitBreaker:
        norm = key.strip().lower() or "ytdlp"
        breaker = self._breakers.get(norm)
        if breaker is None:
            breaker = CircuitBreaker(
                norm,
                failure_threshold=self._failure_threshold,
                cooldown_seconds=self._cooldown_seconds,
            )
            self._breakers[norm] = breaker
        return breaker

    def snapshots(self) -> list[BreakerSnapshot]:
        return [b.snapshot() for b in self._breakers.values()]
