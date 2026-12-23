"""Regression tests for Szeckbot transformation hardening and algorithm upgrades."""

from __future__ import annotations

import asyncio
import itertools
from collections import Counter
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from szeckbot.audio.queue import GuildQueue, QueuedTrack
from szeckbot.db.database import DatabaseManager
from szeckbot.providers.lyrics import LrclibClient
from szeckbot.providers.models import TrackMetadata
from szeckbot.security.ratelimit import UserCooldownLimiter
from szeckbot.web.routes import _client_ip


def _make_queued(track_id: str, artist: str) -> QueuedTrack:
    return QueuedTrack(
        metadata=TrackMetadata(
            track_id=track_id,
            title=f"Song {track_id}",
            artist=artist,
            webpage_url=f"https://example.com/{track_id}",
            stream_url=f"https://example.com/{track_id}.mp3",
            duration=180,
            provider="direct",
        ),
        requester_id=1,
        requester_name="Tester",
        request_channel_id=1,
    )


def test_user_cooldown_limiter_bounds_active_buckets() -> None:
    limiter = UserCooldownLimiter(max_calls=2, window_seconds=60.0, max_buckets=3)
    for uid in range(1, 8):
        res = limiter.check(100, uid, "play")
        assert res.allowed is True
    assert len(limiter._buckets) == 3
    # Oldest users should have been evicted while most recent remain tracked.
    assert (100, 7, "play") in limiter._buckets
    assert (100, 1, "play") not in limiter._buckets


def test_smart_shuffle_spreads_dominant_artist_evenly() -> None:
    queue = GuildQueue()
    for i in range(4):
        queue.add(_make_queued(f"a{i}", "Alpha"))
    for i in range(2):
        queue.add(_make_queued(f"b{i}", "Beta"))
    queue.add(_make_queued("c0", "Gamma"))
    queue.add(_make_queued("d0", "Delta"))

    queue.smart_shuffle()
    artists = [t.metadata.artist for t in queue.items]
    assert Counter(artists) == {"Alpha": 4, "Beta": 2, "Gamma": 1, "Delta": 1}
    # With 4 Alpha tracks and 4 non-Alpha tracks, Alpha should never appear back-to-back.
    for prev, curr in itertools.pairwise(artists):
        assert not (prev == "Alpha" and curr == "Alpha")


def test_client_ip_ignores_spoofed_xff_from_untrusted_peer() -> None:
    untrusted_req = SimpleNamespace(
        remote="203.0.113.50",
        headers={"X-Forwarded-For": "198.51.100.1, 10.0.0.1"},
    )
    assert _client_ip(untrusted_req) == "203.0.113.50"  # type: ignore[arg-type]

    proxied_req = SimpleNamespace(
        remote="127.0.0.1",
        headers={"X-Forwarded-For": "198.51.100.9, 10.0.0.2"},
    )
    assert _client_ip(proxied_req) == "198.51.100.9"  # type: ignore[arg-type]


@pytest.mark.asyncio
async def test_database_health_stats_returns_wal_and_schema(tmp_path) -> None:
    db = DatabaseManager(tmp_path / "health.db")
    await db.connect()
    try:
        stats = await db.health_stats()
        assert str(stats["journal_mode"]).lower() == "wal"
        assert stats["schema_ready"] is True
        assert int(stats["table_count"]) >= 13
        assert int(stats["page_size"]) > 0
        assert int(stats["size_bytes"]) >= 0
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_lyrics_client_respects_retry_after_and_strips_placeholder_artist(
    monkeypatch,
) -> None:
    calls: list[str] = []
    sleeps: list[float] = []

    async def fake_fetch(session, url, **kwargs):
        calls.append(url)
        if len(calls) == 1:
            return 429, {"Retry-After": "1.5"}, b""
        return (
            200,
            {},
            b'[{"trackName":"Echoes","artistName":"Artist","plainLyrics":"Hello world","duration":180}]',
        )

    async def fake_sleep(delay: float) -> None:
        sleeps.append(delay)

    monkeypatch.setattr("szeckbot.providers.lyrics.safe_fetch_bytes", fake_fetch)
    monkeypatch.setattr(asyncio, "sleep", fake_sleep)

    client = LrclibClient(user_agent="SzeckbotTest/1.0")
    results = await client.search_candidates(
        MagicMock(),
        query="Echoes",
        artist="Unknown",
        duration=180,
    )
    assert len(results) == 1
    assert sleeps == [1.5]
    assert "unknown" not in calls[0].lower()
