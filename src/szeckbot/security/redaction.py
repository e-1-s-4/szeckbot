"""Secret redaction utilities for logs and error embeds."""

from __future__ import annotations

import logging
import re
from collections.abc import Iterable

# Matches standard Discord bot tokens (base64.6chars.hmac)
_DISCORD_TOKEN_PATTERN = re.compile(r"\b[A-Za-z0-9_-]{20,}\.[A-Za-z0-9_-]{6}\.[A-Za-z0-9_-]{25,}\b")
_COOKIE_HEADER_PATTERN = re.compile(
    r"(?i)\b((?:Set-)?Cookie\s*[:=]\s*)([^\r\n]+)"
)
_AUTH_HEADER_PATTERN = re.compile(
    r"(?i)\b((?:Authorization|Proxy-Authorization|X-API-Key|X-CSRF-Token|X-Szeckbot-Proxy-Token)\s*[:=]\s*(?:(?:Bot|Bearer|Basic)\s+)?)([^\s\r\n;,\"']+)"
)
_URL_CREDENTIALS_PATTERN = re.compile(
    r"(?i)\b((?:https?|socks[45]a?)://)([^\s/@:]+(?::[^\s/@]*)?)@"
)
_QUERY_SECRET_PATTERN = re.compile(
    r"(?i)([?&](?:api_key|apikey|token|access_token|refresh_token|client_secret|password|secret|key|po_token|gvs_token|pot|sig|signature|lsig)=)([^&\s,;\"']+)"
)
_REDACTED = "[REDACTED]"


def redact_secrets(text: str, extra_secrets: Iterable[str] = ()) -> str:
    """Redact bot tokens, proxy credentials, auth/cookie headers, query secrets, and explicit secrets."""
    if not text:
        return text
    masked = text
    for secret in extra_secrets:
        if secret and len(secret) >= 6:
            masked = masked.replace(secret, _REDACTED)
    masked = _URL_CREDENTIALS_PATTERN.sub(rf"\1{_REDACTED}@", masked)
    masked = _COOKIE_HEADER_PATTERN.sub(rf"\1{_REDACTED}", masked)
    masked = _AUTH_HEADER_PATTERN.sub(rf"\1{_REDACTED}", masked)
    masked = _QUERY_SECRET_PATTERN.sub(rf"\1{_REDACTED}", masked)
    masked = _DISCORD_TOKEN_PATTERN.sub(_REDACTED, masked)
    return masked


class TokenRedactingFilter(logging.Filter):
    """Logging filter that strips tokens and sensitive headers from log records and tracebacks."""

    def __init__(self, secrets: Iterable[str] = ()) -> None:
        super().__init__()
        self._secrets = tuple(s for s in secrets if s)

    def add_secret(self, secret: str) -> None:
        if secret and secret not in self._secrets:
            self._secrets = (*self._secrets, secret)

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = redact_secrets(record.msg, self._secrets)
        if record.args:
            if isinstance(record.args, tuple):
                record.args = tuple(
                    redact_secrets(arg, self._secrets) if isinstance(arg, str) else arg
                    for arg in record.args
                )
            elif isinstance(record.args, dict):
                record.args = {
                    k: redact_secrets(v, self._secrets) if isinstance(v, str) else v
                    for k, v in record.args.items()
                }
        if record.exc_info and not record.exc_text:
            formatter = logging.Formatter()
            record.exc_text = formatter.formatException(record.exc_info)
            record.exc_info = None
        if isinstance(record.exc_text, str):
            record.exc_text = redact_secrets(record.exc_text, self._secrets)
        return True
