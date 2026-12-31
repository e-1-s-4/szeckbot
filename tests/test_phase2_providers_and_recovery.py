"""Phase 2 behavior tests for direct_provider.py and radio_provider.py."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from szeckbot.providers.direct_provider import (
    DirectStreamProvider,
    is_supported_audio_attachment,
    looks_like_direct_audio_url,
)
from szeckbot.providers.models import TrackUnavailableError
from szeckbot.providers.radio_provider import RadioProvider, parse_icy_stream_title
from szeckbot.security.ssrf import SSRFError


class _FakeResp:
    def __init__(
        self,
        status: int = 200,
        headers: dict[str, str] | None = None,
        body: bytes = b"",
    ) -> None:
        self.status = status
        self.headers = headers or {}
        self._buf = bytearray(body)
        self.connection = None
        self.content = self

    async def readexactly(self, n: int) -> bytes:
        if len(self._buf) < n:
            raise EOFError("short read")
        out = bytes(self._buf[:n])
        del self._buf[:n]
        return out

    async def __aenter__(self) -> _FakeResp:
        return self

    async def __aexit__(self, *_args: object) -> None:
        return None


def test_direct_audio_extension_and_attachment_helpers() -> None:
    assert is_supported_audio_attachment("song.opus")
    assert is_supported_audio_attachment("mystery.bin", "audio/mpeg")
    assert not is_supported_audio_attachment("malware.exe", "application/octet-stream")
    assert looks_like_direct_audio_url("https://cdn.example.com/track.flac?sig=1")
    assert looks_like_direct_audio_url("https://stream.example.com/live.m3u8")
    assert not looks_like_direct_audio_url("https://example.com/page.html")


async def test_direct_provider_attachment_and_ssrf_checks() -> None:
    provider = DirectStreamProvider(user_agent="SzeckbotTest/1.0")
    with pytest.raises(TrackUnavailableError, match="Unsupported audio attachment"):
        await provider.from_attachment(
            attachment_id=1, filename="notes.txt", url="https://cdn.example.com/notes.txt"
        )
    with patch(
        "szeckbot.providers.direct_provider.validate_http_url_async",
        new=AsyncMock(return_value="https://cdn.example.com/track.mp3"),
    ):
        meta = await provider.from_attachment(
            attachment_id=42, filename="track.mp3", url="https://cdn.example.com/track.mp3"
        )
        assert meta.provider == "attachment"
        assert meta.track_id == "attachment:42"


async def test_direct_provider_head_405_falls_back_to_get_and_blocks_ssrf_redirect() -> None:
    provider = DirectStreamProvider(user_agent="SzeckbotTest/1.0")
    session = MagicMock()
    session.head = MagicMock(return_value=_FakeResp(status=405))
    session.get = MagicMock(
        return_value=_FakeResp(
            status=200,
            headers={"Content-Type": "audio/mpeg", "icy-name": "Cool Stream"},
        )
    )
    with (
        patch(
            "szeckbot.providers.direct_provider.validate_http_url_async",
            new=AsyncMock(return_value="https://radio.example.com/stream"),
        ),
        patch("szeckbot.providers.direct_provider._verify_response_peer_ip"),
    ):
        meta = await provider.resolve_direct_url(session, "https://radio.example.com/stream")
        assert meta.provider == "direct"
        assert meta.is_live is True

    # Redirect to private IP must raise TrackUnavailableError.
    session_redir = MagicMock()
    session_redir.head = MagicMock(
        return_value=_FakeResp(status=302, headers={"Location": "http://127.0.0.1/secret.mp3"})
    )

    async def _validate_side_effect(url: str) -> str:
        if "127.0.0.1" in url:
            raise SSRFError("Private IP blocked")
        return url

    with (
        patch(
            "szeckbot.providers.direct_provider.validate_http_url_async",
            new=AsyncMock(side_effect=_validate_side_effect),
        ),
        patch("szeckbot.providers.direct_provider._verify_response_peer_ip"),
        pytest.raises(TrackUnavailableError, match="Private IP blocked"),
    ):
        await provider.resolve_direct_url(session_redir, "https://evil.example.com/stream")


async def test_radio_provider_icy_probe_and_search_handles_bad_bitrate() -> None:
    assert parse_icy_stream_title(b"StreamTitle='Artist - Song';\x00") == "Artist - Song"
    assert parse_icy_stream_title(b"NoTitleHere='x';") is None

    provider = RadioProvider(user_agent="SzeckbotTest/1.0")
    raw_meta = b"StreamTitle='DJ - Night Drive';"
    padded_len = ((len(raw_meta) + 15) // 16) * 16
    block = bytes([padded_len // 16]) + raw_meta.ljust(padded_len, b"\x00")
    session = MagicMock()
    session.get = MagicMock(
        return_value=_FakeResp(
            status=200,
            headers={"icy-name": "Demo FM", "icy-metaint": "4"},
            body=b"1234" + block,
        )
    )
    with (
        patch(
            "szeckbot.providers.radio_provider.validate_http_url_async",
            new=AsyncMock(return_value="https://stream.example.com/radio"),
        ),
        patch("szeckbot.providers.radio_provider._verify_response_peer_ip"),
    ):
        icy_name, title = await provider.probe_icy_metadata(
            session, "https://stream.example.com/radio"
        )
        assert icy_name == "Demo FM"
        assert title == "DJ - Night Drive"

    # Radio Browser search must handle non-finite bitrate without raising OverflowError
    # and skip SSRF-unsafe station URLs.
    rows = [
        {
            "stationuuid": "safe-1",
            "name": "Safe Inf Bitrate FM",
            "tags": "synthwave",
            "url_resolved": "https://stream.example.com/safe.mp3",
            "bitrate": "inf",
        },
        {
            "stationuuid": "bad-1",
            "name": "Internal SSRF FM",
            "tags": "bad",
            "url_resolved": "http://169.254.169.254/latest/meta-data",
            "bitrate": 128,
        },
    ]

    async def _validate_station(url: str) -> str:
        if "169.254.169.254" in url:
            raise SSRFError("blocked")
        return url

    with (
        patch(
            "szeckbot.providers.radio_provider.safe_fetch_json",
            new=AsyncMock(return_value=(200, rows)),
        ),
        patch(
            "szeckbot.providers.radio_provider.validate_http_url_async",
            new=AsyncMock(side_effect=_validate_station),
        ),
    ):
        results = await provider.search_stations(session, "zzznocuratedmatchxyz", limit=5)
        assert len(results) == 1
        assert results[0].key == "safe-1"
        assert results[0].bitrate == 128
