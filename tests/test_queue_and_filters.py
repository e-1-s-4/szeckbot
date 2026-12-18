"""Tests for GuildQueue mutations, fair-play interleaving, FFmpeg options, filters, and formatting."""

from __future__ import annotations

import pytest

from szeckbot.audio.ffmpeg import build_ffmpeg_options
from szeckbot.audio.filters import FILTER_PRESETS, FilterProfile, build_ffmpeg_filtergraph
from szeckbot.audio.queue import GuildQueue, LoopMode, QueuedTrack
from szeckbot.providers.models import TrackMetadata
from szeckbot.utils.formatting import (
    format_duration,
    format_progress_bar,
    parse_range_spec,
    parse_seek_timestamp,
)


def _track(idx: int, *, requester: int = 1, duration: int = 180) -> QueuedTrack:
    return QueuedTrack(
        metadata=TrackMetadata(
            track_id=f"id-{idx}",
            title=f"Song {idx}",
            artist="Artist",
            webpage_url=f"https://example.com/{idx}",
            provider="youtube",
            duration=duration,
        ),
        requester_id=requester,
        requester_name=f"User{requester}",
        request_channel_id=100,
    )


def test_queue_mutations_and_edge_cases() -> None:
    q = GuildQueue()
    for i in range(1, 6):
        q.add(_track(i, requester=1 if i % 2 else 2, duration=60 * i))

    assert len(q) == 5
    assert q.total_duration_seconds() == 60 * (1 + 2 + 3 + 4 + 5)

    moved = q.move(5, 2)
    assert moved.metadata.title == "Song 5"
    assert q.items[1].metadata.title == "Song 5"

    a, b = q.swap(1, 2)
    assert a.metadata.title == "Song 5" and b.metadata.title == "Song 1"

    removed_range = q.remove_range(2, 4)
    assert len(removed_range) == 3
    assert len(q) == 2

    with pytest.raises(IndexError):
        q.remove(99)
    with pytest.raises(ValueError):
        q.remove_range(2, 1)


def test_queue_fair_play_dedupe_leavecleanup_shuffle_and_loop() -> None:
    q = GuildQueue()
    q.add(_track(1, requester=10), fair_queue=True)
    q.add(_track(2, requester=10), fair_queue=True)
    q.add(_track(3, requester=10), fair_queue=True)
    q.add(_track(4, requester=20), fair_queue=True)
    q.add(_track(5, requester=20), fair_queue=True)

    # Round-robin interleaving should prevent User 10 from holding all front slots
    requesters = [t.requester_id for t in q.items]
    assert requesters[:4] == [10, 20, 10, 20]

    # Dedupe
    q.add(_track(1, requester=30))
    assert q.dedupe() == 1

    # Leave cleanup removes requester 10's tracks when only 20 is present
    removed_absent = q.leave_cleanup({20})
    assert removed_absent == 3
    assert all(t.requester_id == 20 for t in q.items)

    # Shuffle preserves elements
    q.add(_track(6, requester=20))
    q.add(_track(7, requester=20))
    titles_before = sorted(t.metadata.title for t in q.items)
    q.shuffle()
    assert sorted(t.metadata.title for t in q.items) == titles_before

    # Loop queue rotates current track back to end
    current = _track(99, requester=20)
    nxt = q.pop_next(current, LoopMode.QUEUE)
    assert nxt is not None
    assert q.items[-1].metadata.title == "Song 99"
    assert q.pop_previous() is not None


def test_ffmpeg_options_and_filtergraph() -> None:
    profile = FilterProfile(
        key="custom",
        speed=1.5,
        pitch=1.1,
        bass=6.0,
        treble=-2.0,
        loudnorm=True,
    )
    fg = build_ffmpeg_filtergraph(profile)
    assert fg is not None
    assert "asetrate=48000*1.1000" in fg
    assert "atempo=" in fg
    assert "loudnorm=" in fg

    opts_http = build_ffmpeg_options(
        "https://stream.example.com/audio.mp3",
        start_seconds=42.5,
        filter_profile=FILTER_PRESETS["nightcore"],
    )
    assert "-reconnect 1" in opts_http["before_options"]
    assert "-ss 42.500" in opts_http["before_options"]
    assert "-probesize" not in opts_http["before_options"]
    assert "-b:a" not in opts_http["options"]
    assert "-af " in opts_http["options"]

    opts_local = build_ffmpeg_options("/tmp/local.wav")
    assert "-reconnect" not in opts_local["before_options"]


def test_formatting_and_seek_parsers() -> None:
    assert format_duration(125) == "02:05"
    assert format_duration(3661) == "1:01:01"
    assert format_duration(None) == "LIVE"
    bar = format_progress_bar(60, 120, width=10)
    assert "🔘" in bar and "01:00 / 02:00" in bar

    assert parse_seek_timestamp("1:30", 10.0, 200) == 90.0
    assert parse_seek_timestamp("01:02:03", 0.0, 5000) == 3723.0
    assert parse_seek_timestamp("+15", 30.0, 200) == 45.0
    assert parse_seek_timestamp("-15", 10.0, 200) == 0.0
    assert parse_range_spec("2-4", 10) == (2, 4)
    assert parse_range_spec("3", 10) == (3, 3)
    with pytest.raises(ValueError):
        parse_seek_timestamp("1:99", 0.0, 200)
