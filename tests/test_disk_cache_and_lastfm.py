"""Tests for size-capped DiskAudioCache and LastFmClient signing/scrobble rules."""

from __future__ import annotations

import hashlib
import os
import time
from pathlib import Path

from szeckbot.audio.disk_cache import DiskAudioCache
from szeckbot.providers.lastfm import (
    LastFmClient,
    build_api_sig,
    is_scrobble_eligible,
)


def test_disk_cache_roundtrip_lru_eviction_and_oversize_guard(tmp_path: Path) -> None:
    cache = DiskAudioCache(tmp_path / "audio_cache", max_bytes=25, ttl_seconds=60.0)

    # Oversize entry (> max_bytes) is rejected without polluting cache.
    assert cache.put_bytes("too_big", b"x" * 30) is None
    assert cache.stats().entry_count == 0

    p1 = cache.put_bytes("track:1", b"a" * 10)
    p2 = cache.put_bytes("track:2", b"b" * 10)
    assert p1 is not None and p2 is not None

    # Make track:1 older, then touch it via get() so track:2 becomes LRU victim.
    old = time.time() - 30.0
    os.utime(p1, (old, old))
    os.utime(p2, (old + 5.0, old + 5.0))
    assert cache.get("track:1") is not None

    p3 = cache.put_bytes("track:3", b"c" * 10)
    assert p3 is not None
    assert cache.get("track:1") is not None
    assert cache.get("track:2") is None  # evicted
    assert cache.stats().total_bytes <= 25
    assert cache.clear() == 2
    assert cache.stats().entry_count == 0


def test_disk_cache_ttl_expiry_and_put_file(tmp_path: Path) -> None:
    cache = DiskAudioCache(tmp_path / "ttl_cache", max_bytes=1024, ttl_seconds=10.0)
    src = tmp_path / "clip.opus"
    src.write_bytes(b"opus-bytes")

    stored = cache.put_file("clip:1", src, suffix=".opus")
    assert stored is not None and stored.read_bytes() == b"opus-bytes"

    expired = time.time() - 20.0
    os.utime(stored, (expired, expired))
    assert cache.get("clip:1", suffix=".opus") is None
    assert cache.stats().entry_count == 0


def test_disk_cache_path_traversal_suffix_is_sanitized(tmp_path: Path) -> None:
    cache = DiskAudioCache(tmp_path / "safe_cache", max_bytes=1024)
    stored = cache.put_bytes("../../etc/passwd", b"abc", suffix="/../bad")
    assert stored is not None
    assert stored.parent == cache.root
    assert stored.suffix == ".audio"


def test_lastfm_api_sig_and_scrobble_eligibility() -> None:
    params = {
        "method": "track.scrobble",
        "api_key": "k123",
        "artist[0]": "Boards of Canada",
        "track[0]": "Roygbiv",
        "timestamp[0]": "1700000000",
        "format": "json",  # excluded by Last.fm spec
    }
    expected_raw = (
        "api_keyk123"
        "artist[0]Boards of Canada"
        "methodtrack.scrobble"
        "timestamp[0]1700000000"
        "track[0]Roygbiv"
        "secret999"
    )
    expected_sig = hashlib.md5(expected_raw.encode("utf-8"), usedforsecurity=False).hexdigest()
    assert build_api_sig(params, "secret999") == expected_sig

    assert is_scrobble_eligible(duration_seconds=29, played_seconds=29) is False
    assert is_scrobble_eligible(duration_seconds=180, played_seconds=89) is False
    assert is_scrobble_eligible(duration_seconds=180, played_seconds=90) is True
    assert is_scrobble_eligible(duration_seconds=900, played_seconds=240) is True
    assert is_scrobble_eligible(duration_seconds=None, played_seconds=300) is False

    client = LastFmClient()
    assert client.configured is False
