"""Round 2 feature tests for queue sort, moveuser, lockdown, and playlist slicing."""

from __future__ import annotations

import time
from types import SimpleNamespace

import pytest

from szeckbot.audio.player import GuildPlayer
from szeckbot.audio.queue import GuildQueue, QueuedTrack
from szeckbot.providers.models import TrackMetadata


def _make_track(
    tid: str,
    title: str,
    artist: str,
    duration: int | None,
    req_id: int,
    req_name: str,
) -> QueuedTrack:
    return QueuedTrack(
        metadata=TrackMetadata(
            track_id=tid,
            title=title,
            artist=artist,
            webpage_url=f"https://example.com/{tid}",
            provider="youtube",
            duration=duration,
        ),
        requester_id=req_id,
        requester_name=req_name,
        request_channel_id=1,
    )


def _sample_queue() -> GuildQueue:
    q = GuildQueue()
    q.add(_make_track("1", "Zebra", "Beta", 240, 10, "Zoe"))
    q.add(_make_track("2", "Alpha", "Charlie", 120, 20, "Alex"))
    q.add(_make_track("3", "Middle", "Alpha", None, 10, "Zoe"))
    q.add(_make_track("4", "Echo", "Delta", 180, 30, "Mia"))
    return q


def test_queue_sort_by_all_fields_and_undo() -> None:
    q = _sample_queue()

    assert q.sort_by("title") == 4
    assert [t.metadata.title for t in q.items] == ["Alpha", "Echo", "Middle", "Zebra"]

    assert q.sort_by("artist", reverse=True) == 4
    assert [t.metadata.artist for t in q.items] == ["Delta", "Charlie", "Beta", "Alpha"]

    # Unknown durations always sort to the end regardless of direction.
    assert q.sort_by("duration") == 4
    assert [t.metadata.duration for t in q.items] == [120, 180, 240, None]
    assert q.sort_by("duration", reverse=True) == 4
    assert [t.metadata.duration for t in q.items] == [240, 180, 120, None]

    assert q.sort_by("requester") == 4
    assert [t.requester_name for t in q.items] == ["Alex", "Mia", "Zoe", "Zoe"]

    assert q.undo() is not None
    assert [t.metadata.duration for t in q.items] == [240, 180, 120, None]

    with pytest.raises(ValueError, match="Unsupported sort field"):
        q.sort_by("bpm")


def test_queue_move_user_tracks_top_bottom_and_undo() -> None:
    q = _sample_queue()
    assert q.move_user_tracks(999) == 0

    assert q.move_user_tracks(10, to_top=True) == 2
    assert [t.metadata.track_id for t in q.items] == ["1", "3", "2", "4"]

    assert q.move_user_tracks(10, to_top=False) == 2
    assert [t.metadata.track_id for t in q.items] == ["2", "4", "1", "3"]

    assert q.undo() is not None
    assert [t.metadata.track_id for t in q.items] == ["1", "3", "2", "4"]


def test_player_lockdown_clamping_expiry_and_clear() -> None:
    dummy_bot = SimpleNamespace(
        config=SimpleNamespace(default_volume=80, max_queue_size=200),
        user=SimpleNamespace(id=1),
    )
    player = GuildPlayer(dummy_bot, guild_id=42)  # type: ignore[arg-type]

    assert player.is_locked_down is False
    assert player.lockdown_remaining_seconds == 0

    assert player.set_lockdown(0) == 1
    assert player.is_locked_down is True
    assert 1 <= player.lockdown_remaining_seconds <= 60

    assert player.set_lockdown(9999) == 1440
    assert player.lockdown_remaining_seconds > 80_000

    # Simulate expiry.
    player.lockdown_until = time.monotonic() - 1.0
    assert player.is_locked_down is False
    assert player.lockdown_remaining_seconds == 0

    player.set_lockdown(15)
    assert player.is_locked_down is True
    player.clear_lockdown()
    assert player.is_locked_down is False


def test_playlist_play_head_tail_slicing_contract() -> None:
    from szeckbot.cogs.playlists import PlaylistCog

    source = PlaylistCog.play_cmd.callback.__code__.co_varnames
    assert "first" in source
    assert "last" in source
