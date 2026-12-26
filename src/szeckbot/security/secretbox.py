"""Authenticated encryption helpers for small secrets stored at rest."""

from __future__ import annotations

import base64
import hashlib

from nacl.secret import SecretBox
from nacl.utils import random as nacl_random

_ENC_VERSION = "v1:"


def derive_encryption_key(secret: str, *, context: str = "szeckbot-secrets-v1") -> bytes:
    """Derive a deterministic 32-byte key from a configured application secret."""
    cleaned = (secret or "").strip()
    if not cleaned:
        raise ValueError("Encryption secret must not be empty.")
    material = f"{context}\x00{cleaned}".encode()
    return hashlib.sha256(material).digest()


def encrypt_secret(key: bytes, plaintext: str) -> str:
    """Encrypt a UTF-8 secret with XSalsa20-Poly1305 and return a versioned token."""
    if len(key) != 32:
        raise ValueError("Encryption key must be exactly 32 bytes.")
    box = SecretBox(key)
    nonce = nacl_random(24)
    encrypted = box.encrypt(plaintext.encode("utf-8"), nonce)
    encoded = base64.urlsafe_b64encode(bytes(encrypted)).decode("ascii")
    return f"{_ENC_VERSION}{encoded}"


def decrypt_secret(key: bytes, token: str) -> str | None:
    """Decrypt a token produced by :func:`encrypt_secret`; return None on any failure."""
    if len(key) != 32 or not isinstance(token, str) or not token.startswith(_ENC_VERSION):
        return None
    try:
        raw = base64.urlsafe_b64decode(token[len(_ENC_VERSION) :].encode("ascii"))
        box = SecretBox(key)
        plain = box.decrypt(raw)
        return plain.decode("utf-8")
    except Exception:
        return None
