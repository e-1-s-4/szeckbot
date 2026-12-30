"""Regression tests for S-tier overhaul upgrades (proxy stickiness, voice diag, channel obfuscation, weighted LRU, OTEL)."""

from __future__ import annotations

from pathlib import Path

from szeckbot.audio.disk_cache import DiskAudioCache
from szeckbot.audio.persistence import (
    CHANNEL_OBFUSCATED_FLAG,
    has_voice_permissions,
    is_accessible_guild_channel,
    is_obfuscated_channel,
    safe_display_channel_name,
    safe_resolve_guild_channel,
)
from szeckbot.audio.player_voice import classify_voice_handshake_failure
from szeckbot.observability import sanitize_span_attributes
from szeckbot.providers.registry import ProviderRegistry


def test_classify_voice_handshake_failure_stages() -> None:
    stage, _ = classify_voice_handshake_failure("WebSocket closed with 4017 DAVE required")
    assert stage == "DaveE2EE"

    stage, _ = classify_voice_handshake_failure("HTTP 403 Forbidden: Missing Access")
    assert stage == "ChannelObfuscated"

    stage, _ = classify_voice_handshake_failure("UDP IP discovery timed out")
    assert stage == "UdpHandshaking"

    stage, _ = classify_voice_handshake_failure("Voice websocket handshake timed out")
    assert stage == "OpeningWs"


def test_channel_obfuscation_helpers() -> None:
    class _BrokenGuild:
        def get_channel(self, _cid: int) -> None:
            raise PermissionError("obfuscated")

    assert safe_resolve_guild_channel(_BrokenGuild(), 123) is None
    assert safe_resolve_guild_channel(None, 123) is None
    assert is_obfuscated_channel(None) is True

    class _PartialChan:
        name = ""

    assert is_obfuscated_channel(_PartialChan()) is True

    class _HiddenPerms:
        view_channel = False
        connect = True
        speak = True

    class _HiddenChan:
        name = "secret"

        def permissions_for(self, _member: object) -> _HiddenPerms:
            return _HiddenPerms()

    assert has_voice_permissions(_HiddenChan(), object()) is False

    class _FlagObj:
        value = CHANNEL_OBFUSCATED_FLAG

    class _ObfuscatedByFlag:
        name = "private-room"
        flags = _FlagObj()

    class _ObfuscatedByInt:
        name = "private-room-2"
        flags = CHANNEL_OBFUSCATED_FLAG

    class _ObfuscatedByName:
        name = "___hidden___"
        flags = 0

    class _NormalPerms:
        view_channel = True
        connect = True
        speak = True

    class _NormalChan:
        name = "Music"
        flags = 0

        def permissions_for(self, _member: object) -> _NormalPerms:
            return _NormalPerms()

    assert is_obfuscated_channel(_ObfuscatedByFlag()) is True
    assert is_obfuscated_channel(_ObfuscatedByInt()) is True
    # Literal name "___hidden___" without flag bit 17 must NOT be misclassified as obfuscated.
    assert is_obfuscated_channel(_ObfuscatedByName()) is False
    assert is_obfuscated_channel(_NormalChan()) is False
    assert (
        safe_display_channel_name(_ObfuscatedByFlag(), fallback="Voice Channel") == "Voice Channel"
    )
    assert (
        safe_display_channel_name(_ObfuscatedByName(), fallback="Voice Channel") == "___hidden___"
    )
    assert safe_display_channel_name(_NormalChan(), fallback="Voice Channel") == "Music"
    assert is_accessible_guild_channel(_ObfuscatedByFlag(), object()) is False
    assert is_accessible_guild_channel(_HiddenChan(), object()) is False
    assert is_accessible_guild_channel(_NormalChan(), object()) is True


def test_disk_cache_weighted_lru_and_pinning(tmp_path: Path) -> None:
    cache = DiskAudioCache(tmp_path / "cache", max_bytes=200)
    p_hot = cache.put_bytes("hot-track", b"a" * 90)
    p_cold = cache.put_bytes("cold-track", b"b" * 90)
    assert p_hot is not None and p_cold is not None

    # Record multiple hits on hot-track so weighted LRU preserves it over cold-track.
    for _ in range(5):
        assert cache.get("hot-track") is not None

    cache.put_bytes("new-track", b"c" * 90)
    assert p_hot.exists()
    assert not p_cold.exists()
    top = cache.top_entries(1)
    assert top and top[0][1] >= 5

    # Pinned track must survive eviction even with zero hits.
    p_pinned = cache.put_bytes("pinned-track", b"d" * 90)
    assert p_pinned is not None
    cache.pin("pinned-track")
    cache.put_bytes("newer-track", b"e" * 90)
    assert p_pinned.exists()
    cache.unpin("pinned-track")


def test_registry_registers_extended_open_providers() -> None:
    reg = ProviderRegistry()
    for key in ("audius", "internet_archive", "bilibili", "podcast", "test_tone"):
        assert reg.get(key) is not None
    assert reg.match_url("tone:440:2000") == "test_tone"
    assert reg.match_url("https://audius.co/artist/song") == "audius"
    assert reg.match_url("https://archive.org/details/demo") == "internet_archive"
    assert reg.match_url("https://www.bilibili.com/video/BV1xx") == "bilibili"


def test_otel_sanitize_span_attributes_strips_secrets() -> None:
    clean = sanitize_span_attributes(
        {
            "guild_id": "123",
            "discord_token": "SECRET",
            "search_query": "private user query",
            "cookie_jar": "abc",
            "provider": "audius",
            "duration_ms": 42.5,
        }
    )
    assert clean == {"guild_id": "123", "provider": "audius", "duration_ms": 42.5}
