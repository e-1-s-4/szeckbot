"""Regression tests for audit bug fixes, resilience upgrades, and persistent history replay."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from szeckbot.audio.player import GuildPlayer
from szeckbot.audio.queue import QueuedTrack
from szeckbot.audio.state import PlayerState
from szeckbot.cogs.playback import _parse_history_id_query
from szeckbot.db.database import DatabaseManager
from szeckbot.db.models import GuildSettings
from szeckbot.db.repositories import HistoryRepository
from szeckbot.providers.models import TrackMetadata, TrackUnavailableError
from szeckbot.providers.resolver import MediaResolver


def test_parse_history_id_query_strict_matching() -> None:
    assert _parse_history_id_query("#45") == [45]
    assert _parse_history_id_query("#45 #16") == [45, 16]
    assert _parse_history_id_query("45 16 15") == [45, 16, 15]
    assert _parse_history_id_query("45, 16, 15") == [45, 16, 15]
    # Single bare integer must NOT hijack song titles like "1999" or "22"
    assert _parse_history_id_query("1999") == []
    assert _parse_history_id_query("22") == []
    assert _parse_history_id_query("0") == []
    assert _parse_history_id_query("-5 10") == []
    assert _parse_history_id_query("never gonna give you up") == []


async def test_ensure_stream_ready_honors_source_policy_for_metadata_tracks() -> None:
    fake_ytdlp = MagicMock()
    fake_ytdlp.search_best_match = AsyncMock()
    fake_ytdlp.resolve_stream = AsyncMock()
    resolver = MediaResolver(
        ytdlp=fake_ytdlp,
        direct=MagicMock(),
        radio=MagicMock(),
        metadata=MagicMock(),
        http_session=MagicMock(),
    )
    resolver._lavalink_ready = MagicMock(return_value=False)  # type: ignore[method-assign]

    spotify_meta = TrackMetadata(
        track_id="sp:1",
        title="Midnight City",
        artist="M83",
        webpage_url="https://open.spotify.com/track/123",
        provider="spotify",
        search_query="M83 - Midnight City",
        needs_stream_refresh=True,
    )
    with pytest.raises(TrackUnavailableError):
        await resolver.ensure_stream_ready(
            spotify_meta,
            disabled_sources_csv="youtube,soundcloud",
        )
    fake_ytdlp.search_best_match.assert_not_awaited()

    best_track = TrackMetadata(
        track_id="sc:1",
        title="Midnight City",
        artist="M83",
        webpage_url="https://soundcloud.com/m83/midnight-city",
        provider="soundcloud",
        stream_url="https://cdn.example.com/sc.mp3",
    )
    fake_ytdlp.search_best_match.return_value = best_track
    fake_ytdlp.resolve_stream.return_value = best_track
    out = await resolver.ensure_stream_ready(
        spotify_meta,
        disabled_sources_csv="youtube",
    )
    assert out.provider == "soundcloud"
    kwargs = fake_ytdlp.search_best_match.await_args.kwargs
    assert kwargs["allowed_sources"] == ("soundcloud",)
    assert kwargs["fallback_to_soundcloud"] is True


async def test_history_repository_id_pagination_and_skip_status(tmp_path: Path) -> None:
    db = DatabaseManager(tmp_path / "test.db")
    await db.connect()
    try:
        repo = HistoryRepository(db)
        id1 = await repo.record_play(
            guild_id=10,
            user_id=1,
            track_key="k1",
            title="Track One",
            url="https://example.com/1",
            artist="Artist A",
            duration=180,
            provider="youtube",
        )
        id2 = await repo.record_play(
            guild_id=10,
            user_id=1,
            track_key="k2",
            title="Track Two",
            url="https://example.com/2",
            artist="Artist B",
            duration=200,
            provider="soundcloud",
        )
        assert id1 > 0 and id2 > id1

        await repo.mark_status(id2, "skipped")
        page1, total = await repo.get_guild_history_page(10, page=1, page_size=1)
        assert total == 2
        assert len(page1) == 1
        assert page1[0].id == id2
        assert page1[0].status == "skipped"

        replayed = await repo.get_by_ids(10, [id1, id2])
        assert [r.id for r in replayed] == [id1, id2]
    finally:
        await db.close()


async def test_session_recap_snapshot_and_recovery_budget(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import time as _time

    fixed_monotonic = 1_000.0
    fake_time = SimpleNamespace(
        monotonic=lambda: fixed_monotonic,
        time=_time.time,
        perf_counter=_time.perf_counter,
        sleep=_time.sleep,
    )
    monkeypatch.setattr("szeckbot.audio.player.time", fake_time)
    fake_bot = SimpleNamespace(
        settings_repo=SimpleNamespace(
            get_settings=AsyncMock(return_value=GuildSettings(guild_id=1))
        ),
        history_repo=SimpleNamespace(
            record_play=AsyncMock(return_value=42),
            mark_status=AsyncMock(),
        ),
        skip_signal_repo=None,
        get_guild=lambda _gid: None,
        track_task=lambda coro, name="": coro.close() if hasattr(coro, "close") else None,
        refresh_now_playing_panel=AsyncMock(),
        config=SimpleNamespace(audio_backend="ffmpeg", sponsorblock_enabled=False),
        metrics=None,
        lavalink=None,
        orchestrator=None,
    )
    player = GuildPlayer(fake_bot, 1)  # type: ignore[arg-type]
    player.session_tracks_played = 2
    player.session_listeners = {101, 102}
    player.session_started_at = fixed_monotonic - 60.0
    player.session_log = [
        {
            "title": "Alpha",
            "artist": "A",
            "url": "https://a",
            "requester": "U1",
            "duration": 180,
            "status": "played",
        },
        {
            "title": "Beta",
            "artist": "B",
            "url": "https://b",
            "requester": "U2",
            "duration": 210,
            "status": "skipped",
        },
    ]
    await player.stop(disconnect=True)
    assert player.session_tracks_played == 0
    assert player.last_session_recap is not None
    assert player.last_session_recap["tracks_played"] == 2
    assert player.last_session_recap["skipped_count"] == 1
    assert len(player.last_session_recap["entries"]) == 2
    assert player.last_session_recap["entries"][1]["status"] == "skipped"
    assert player.last_session_recap["duration_seconds"] == 60

    # Verify progress-aware recovery budget reset
    meta = TrackMetadata(
        track_id="t1",
        title="Long Song",
        artist="Artist",
        webpage_url="https://www.youtube.com/watch?v=abc123def45",
        provider="youtube",
        duration=400,
        stream_url="https://cdn.example.com/long.webm",
    )
    qt = QueuedTrack(
        metadata=meta,
        requester_id=1,
        requester_name="User",
        request_channel_id=1,
        retry_count=1,
        recovery_attempts=1,
    )
    player.current = qt
    player.state = PlayerState.PLAYING
    player._generation = 7
    # Fixed clock: 60s elapsed is always longer than the 30s recovery-reset window.
    player._track_wall_started = fixed_monotonic - 60.0
    player._start_track_locked = AsyncMock(return_value=True)  # type: ignore[method-assign]
    await player.handle_track_end(7, had_error=True)
    assert qt.recovery_attempts == 2
    player._start_track_locked.assert_awaited_once()
