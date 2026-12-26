"""Stateless HMAC-signed OAuth state tokens with expiry and user binding."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from typing import Any


def _b64u_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _b64u_decode(raw: str) -> bytes | None:
    try:
        padded = raw + "=" * (-len(raw) % 4)
        return base64.urlsafe_b64decode(padded.encode("ascii"))
    except Exception:
        return None


def _derive_state_key(secret: str) -> bytes:
    cleaned = (secret or "").strip()
    if not cleaned:
        raise ValueError("OAuth state signing secret must not be empty.")
    return hashlib.sha256(f"szeckbot-oauth-state-v1\x00{cleaned}".encode()).digest()


def build_oauth_state(secret: str, user_id: int, *, ttl_seconds: int = 900) -> str:
    """Create a signed state token binding the OAuth flow to one Discord user."""
    payload = {
        "uid": int(user_id),
        "exp": int(time.time()) + max(60, int(ttl_seconds)),
        "n": base64.urlsafe_b64encode(time.time_ns().to_bytes(8, "big")).decode("ascii"),
    }
    body = _b64u_encode(json.dumps(payload, separators=(",", ":")).encode())
    sig = hmac.new(_derive_state_key(secret), body.encode("ascii"), hashlib.sha256).digest()
    return f"{body}.{_b64u_encode(sig)}"


def verify_oauth_state(secret: str, token: str | None) -> tuple[int, str] | None:
    """Verify an OAuth state token and return ``(user_id, nonce)`` or ``None``."""
    if not token or "." not in token:
        return None
    body, sig_raw = token.rsplit(".", 1)
    actual = _b64u_decode(sig_raw)
    if actual is None:
        return None
    expected = hmac.new(_derive_state_key(secret), body.encode("ascii"), hashlib.sha256).digest()
    if not hmac.compare_digest(expected, actual):
        return None
    decoded = _b64u_decode(body)
    if decoded is None:
        return None
    try:
        payload: Any = json.loads(decoded.decode("utf-8"))
    except Exception:
        return None
    if not isinstance(payload, dict):
        return None
    raw_uid = payload.get("uid")
    raw_exp = payload.get("exp")
    nonce = payload.get("n")
    if (
        isinstance(raw_uid, bool)
        or not isinstance(raw_uid, int)
        or raw_uid <= 0
        or isinstance(raw_exp, bool)
        or not isinstance(raw_exp, int)
        or raw_exp < int(time.time())
        or not isinstance(nonce, str)
        or not nonce
    ):
        return None
    return raw_uid, nonce
