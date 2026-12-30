"""Security tests: SSRF blocking, redirect validation, token redaction, and rate limiting."""

from __future__ import annotations

import logging
from typing import Any

import pytest

from szeckbot.security import (
    SSRFError,
    TokenRedactingFilter,
    UserCooldownLimiter,
    is_disallowed_ip,
    redact_secrets,
    safe_fetch_bytes,
    sanitize_header_value,
    sanitize_input_text,
    validate_http_url_async,
    validate_thumbnail_url,
)


@pytest.mark.parametrize(
    "ip_str",
    [
        "127.0.0.1",
        "10.0.0.1",
        "172.16.5.4",
        "192.168.1.50",
        "169.254.169.254",
        "100.64.0.1",
        "0.0.0.0",
        "::1",
        "fe80::1%eth0",
        "fc00::1",
        "::ffff:127.0.0.1",
        "2002:7f00:0001::",
        "64:ff9b::7f00:1",
    ],
)
def test_disallowed_ips_blocked(ip_str: str) -> None:
    assert is_disallowed_ip(ip_str) is True


def test_public_ips_allowed() -> None:
    assert is_disallowed_ip("93.184.216.34") is False
    assert is_disallowed_ip("2606:2800:220:1:248:1893:25c8:1946") is False


@pytest.mark.parametrize(
    "bad_url",
    [
        "",
        "file:///etc/passwd",
        "ftp://example.com/audio.mp3",
        "javascript:alert(1)",
        "https://user:pass@example.com/stream.mp3",
        "http://localhost/audio.mp3",
        "http://127.0.0.1:8080/stream.mp3",
        "http://2130706433/stream.mp3",
        "http://0x7f000001/stream.mp3",
        "http://0177.0.0.1/stream.mp3",
        "http://169.254.169.254/latest/meta-data",
        "http://metadata.google.internal/computeMetadata/v1/",
        "-i http://example.com/flag_injection.mp3",
    ],
)
async def test_validate_http_url_blocks_unsafe_targets(bad_url: str) -> None:
    async def fake_resolver(host: str, port: int) -> list[str]:
        return ["93.184.216.34"]

    with pytest.raises(SSRFError):
        await validate_http_url_async(bad_url, resolver=fake_resolver)


async def test_validate_http_url_blocks_dns_rebinding_to_private_ip() -> None:
    async def private_dns(host: str, port: int) -> list[str]:
        return ["10.20.30.40"]

    with pytest.raises(SSRFError, match="disallowed IP"):
        await validate_http_url_async("https://evil.example.com/audio.mp3", resolver=private_dns)


async def test_validate_http_url_allows_public_host() -> None:
    async def public_dns(host: str, port: int) -> list[str]:
        return ["93.184.216.34"]

    out = await validate_http_url_async(
        "https://cdn.example.com/track.mp3",
        allowed_hosts={"example.com"},
        resolver=public_dns,
    )
    assert out == "https://cdn.example.com/track.mp3"


class _FakeStreamContent:
    def __init__(self, data: bytes) -> None:
        self._data = data

    async def iter_chunked(self, size: int) -> Any:
        for i in range(0, len(self._data), size):
            yield self._data[i : i + size]


class _FakeResponse:
    def __init__(self, status: int, headers: dict[str, str], body: bytes = b"") -> None:
        self.status = status
        self.headers = headers
        self.content = _FakeStreamContent(body)

    async def __aenter__(self) -> _FakeResponse:
        return self

    async def __aexit__(self, *args: object) -> None:
        return None


class _FakeSession:
    def __init__(self, responses: list[_FakeResponse]) -> None:
        self._responses = list(responses)

    def get(self, url: str, **kwargs: Any) -> _FakeResponse:
        return self._responses.pop(0)


async def test_safe_fetch_blocks_redirect_to_loopback() -> None:
    async def resolver(host: str, port: int) -> list[str]:
        return ["93.184.216.34"]

    session = _FakeSession(
        [
            _FakeResponse(302, {"Location": "http://127.0.0.1/secret"}),
        ]
    )
    with pytest.raises(SSRFError):
        await safe_fetch_bytes(
            session,  # type: ignore[arg-type]
            "https://public.example.com/start",
            resolver=resolver,
        )


async def test_safe_fetch_strips_credentials_on_cross_origin_redirect() -> None:
    async def resolver(host: str, port: int) -> list[str]:
        return ["93.184.216.34"]

    seen_headers: list[dict[str, str]] = []

    class _HeaderCapturingSession:
        def __init__(self, responses: list[_FakeResponse]) -> None:
            self._responses = list(responses)

        def get(self, url: str, **kwargs: Any) -> _FakeResponse:
            seen_headers.append(dict(kwargs.get("headers") or {}))
            return self._responses.pop(0)

    session = _HeaderCapturingSession(
        [
            _FakeResponse(302, {"Location": "https://cdn.other.example/file.png"}),
            _FakeResponse(200, {"Content-Type": "image/png"}, b"ok"),
        ]
    )
    status, _, body = await safe_fetch_bytes(
        session,  # type: ignore[arg-type]
        "https://api.example.com/artwork",
        headers={
            "Authorization": "Bearer secret",
            "Cookie": "sid=abc",
            "X-API-Key": "api-secret",
            "X-CSRF-Token": "csrf-secret",
            "X-Szeckbot-Proxy-Token": "proxy-secret",
            "Accept": "image/png",
        },
        resolver=resolver,
    )
    assert status == 200
    assert body == b"ok"
    assert len(seen_headers) == 2
    assert "Authorization" in seen_headers[0]
    assert "Authorization" not in seen_headers[1]
    assert "Cookie" not in seen_headers[1]
    assert "X-API-Key" not in seen_headers[1]
    assert "X-CSRF-Token" not in seen_headers[1]
    assert "X-Szeckbot-Proxy-Token" not in seen_headers[1]
    assert seen_headers[1].get("Accept") == "image/png"


def test_token_redaction_and_log_filter() -> None:
    fake_token = "MTIzNDU2Nzg5MDEyMzQ1Njc4OTA.AbCdEf.abcdefghijklmnopqrstuvwxyz12345"
    masked = redact_secrets(
        f"Failed auth Authorization: Bot {fake_token} with extra=supersecretvalue",
        extra_secrets=["supersecretvalue"],
    )
    assert fake_token not in masked
    assert "supersecretvalue" not in masked
    assert "[REDACTED]" in masked

    log_filter = TokenRedactingFilter(secrets=["my-secret-token-xyz"])
    record = logging.LogRecord(
        name="test",
        level=logging.ERROR,
        pathname=__file__,
        lineno=1,
        msg="Error using token %s",
        args=("my-secret-token-xyz",),
        exc_info=None,
    )
    assert log_filter.filter(record) is True
    assert "my-secret-token-xyz" not in str(record.args)


def test_redact_secrets_covers_proxy_headers_and_query_tokens() -> None:
    sample = (
        "proxy=http://alice:hunter2@proxy.example.com:8080\n"
        "Cookie: sid=abc123; csrf=xyz789\n"
        "Set-Cookie: __Host-sess=secretcookie; HttpOnly; Secure\n"
        "X-Szeckbot-Proxy-Token: internal-proxy-secret\n"
        "X-CSRF-Token: csrf-secret-val\n"
        "https://rr1.example.com/videoplayback?po_token=POT123&gvs_token=GVS456&sig=SIG789&mime=audio"
    )
    masked = redact_secrets(sample)
    for leaked in (
        "hunter2",
        "abc123",
        "xyz789",
        "secretcookie",
        "internal-proxy-secret",
        "csrf-secret-val",
        "POT123",
        "GVS456",
        "SIG789",
    ):
        assert leaked not in masked
    assert "mime=audio" in masked


def test_sanitize_helpers_and_thumbnail_validation() -> None:
    assert sanitize_input_text("hello\x00\nworld\x7f") == "helloworld"
    assert sanitize_header_value('Mozilla/5.0 "Evil"\r\n;foo\\bar') == "Mozilla/5.0 Evilfoobar"
    assert validate_thumbnail_url("https://i.ytimg.com/vi/abc/hqdefault.jpg") is not None
    assert validate_thumbnail_url("http://127.0.0.1/thumb.jpg") is None
    assert validate_thumbnail_url("javascript:alert(1)") is None


def test_cooldown_limiter_and_bucket_pruning() -> None:
    limiter = UserCooldownLimiter(max_calls=2, window_seconds=10.0, max_buckets=3)
    assert limiter.check(1, 42, "play").allowed is True
    assert limiter.check(1, 42, "play").allowed is True
    blocked = limiter.check(1, 42, "play")
    assert blocked.allowed is False
    assert blocked.retry_after > 0

    limiter.check(1, 43, "play")
    limiter.check(1, 44, "play")
    limiter.check(1, 45, "play")
    assert len(limiter._buckets) <= 4
