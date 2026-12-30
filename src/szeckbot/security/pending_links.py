"""Short-lived one-time confirmation codes for user-bound OAuth account linking."""

from __future__ import annotations

import hmac
import secrets
import time
from dataclasses import dataclass, field
from typing import Generic, TypeVar

T = TypeVar("T")

_CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
_CODE_LEN = 8
_DEFAULT_TTL_SECONDS = 600.0
_MAX_PENDING = 500


def _normalize_code(raw: str) -> str:
    return "".join(ch for ch in (raw or "").upper() if ch.isalnum())


def _format_code(raw: str) -> str:
    clean = _normalize_code(raw)
    if len(clean) == 8:
        return f"{clean[:4]}-{clean[4:]}"
    return clean


@dataclass(slots=True)
class _PendingEntry(Generic[T]):
    user_id: int
    provider: str
    expires_at: float
    payload: T = field(repr=False)


class PendingLinkStore(Generic[T]):
    """In-memory store holding OAuth results until confirmed in Discord with a one-time code.

    Callback endpoints must never persist account links directly because a shared
    authorization URL can otherwise bind victim B's third-party account to attacker A's
    Discord user ID. Holding the exchanged credentials behind a short-lived code and
    requiring the initiating Discord user to redeem that code ensures both sides agree.
    """

    def __init__(self, *, max_entries: int = _MAX_PENDING) -> None:
        self._max_entries = max(16, int(max_entries))
        self._entries: dict[str, _PendingEntry[T]] = {}

    def _prune(self, now: float) -> None:
        expired = [key for key, entry in self._entries.items() if entry.expires_at <= now]
        for key in expired:
            self._entries.pop(key, None)
        while len(self._entries) > self._max_entries:
            oldest_key = min(self._entries, key=lambda k: self._entries[k].expires_at)
            self._entries.pop(oldest_key, None)

    def put(
        self,
        *,
        user_id: int,
        provider: str,
        payload: T,
        ttl_seconds: float = _DEFAULT_TTL_SECONDS,
    ) -> str:
        """Store ``payload`` bound to ``(user_id, provider)`` and return a formatted code."""
        now = time.monotonic()
        self._prune(now)
        norm_provider = (provider or "").strip().lower()
        for _ in range(16):
            raw = "".join(secrets.choice(_CODE_ALPHABET) for _ in range(_CODE_LEN))
            if raw not in self._entries:
                self._entries[raw] = _PendingEntry(
                    user_id=int(user_id),
                    provider=norm_provider,
                    expires_at=now + max(30.0, float(ttl_seconds)),
                    payload=payload,
                )
                return _format_code(raw)
        raise RuntimeError("Failed to generate a unique pending-link confirmation code.")

    def consume(self, *, user_id: int, provider: str, code: str) -> T | None:
        """Atomically redeem a matching pending-link code for ``(user_id, provider)``."""
        now = time.monotonic()
        self._prune(now)
        norm_code = _normalize_code(code)
        norm_provider = (provider or "").strip().lower()
        if not norm_code or not norm_provider:
            return None
        matched_key: str | None = None
        for stored_key in list(self._entries):
            if hmac.compare_digest(stored_key, norm_code):
                matched_key = stored_key
        if matched_key is None:
            return None
        entry = self._entries.get(matched_key)
        if entry is None:
            return None
        if entry.expires_at <= now:
            self._entries.pop(matched_key, None)
            return None
        if entry.user_id != int(user_id) or entry.provider != norm_provider:
            return None
        self._entries.pop(matched_key, None)
        return entry.payload
