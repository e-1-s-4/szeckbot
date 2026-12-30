"""Tests for GuildQueue mutations, fair-play interleaving, FFmpeg options, filters, and formatting."""

from __future__ import annotations

import pytest

from szeckbot.audio.ffmpeg import build_ffmpeg_options
from szeckbot.audio.filters import (
    FILTER_PRESETS,
    FilterProfile,
    build_ffmpeg_filtergraph,
    normalize_eq_bands,
    validate_filtergraph_string,
)
from szeckbot.audio.queue import GuildQueue, LoopMode, QueuedTrack
from szeckbot.providers.models import TrackMetadata
from szeckbot.utils.formatting import (
    format_duration,
    format_progress_bar,
    parse_range_spec,
    parse_seek_timestamp,
)


def _track(
    idx: int,
    *,
    requester: int = 1,
    duration: int = 180,
    artist: str | None = None,
) -> QueuedTrack:
    return QueuedTrack(
        metadata=TrackMetadata(
            track_id=f"id-{idx}",
            title=f"Song {idx}",
            artist=artist or f"Artist{requester}",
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
    assert q.count_for_requester(1) == 3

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


def test_queue_search_smart_shuffle_remove_user_and_export() -> None:
    q = GuildQueue()
    q.add(_track(1, requester=10, artist="Alpha"))
    q.add(_track(2, requester=10, artist="Alpha"))
    q.add(_track(3, requester=20, artist="Beta"))
    q.add(_track(4, requester=30, artist="Gamma"))

    hits = q.search("alpha")
    assert [idx for idx, _ in hits] == [1, 2]

    q.smart_shuffle()
    assert len(q) == 4
    # Smart shuffle avoids grouping Alpha back-to-back at the front
    assert q.items[0].metadata.artist != q.items[1].metadata.artist

    exported = q.export_tracks()
    assert len(exported) == 4
    assert "url" in exported[0]

    removed = q.remove_by_requester(10)
    assert removed == 2
    assert q.count_for_requester(10) == 0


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


def test_queue_pop_next_resets_stale_state_on_loop() -> None:
    q = GuildQueue()
    track = _track(1, requester=10)
    track.pending_resume_position = 42.5
    track.play_next = True
    track.upvotes.add(99)
    track.retry_count = 3
    track.recovery_attempts = 2

    repeated = q.pop_next(track, LoopMode.TRACK)
    assert repeated is track
    assert repeated.pending_resume_position == 0.0

    track.pending_resume_position = 18.0
    nxt = q.pop_next(track, LoopMode.QUEUE)
    assert nxt is track
    assert track.play_next is False
    assert track.upvotes == set()
    assert track.retry_count == 0
    assert track.recovery_attempts == 0
    assert track.pending_resume_position == 0.0


def test_ffmpeg_options_and_extended_filtergraph() -> None:
    eq = normalize_eq_bands([20.0, -20.0, 3.5])
    assert len(eq) == 10
    assert eq[0] == 12.0 and eq[1] == -12.0 and eq[2] == 3.5

    profile = FilterProfile(
        key="custom",
        speed=1.5,
        pitch=1.1,
        bass=6.0,
        treble=-2.0,
        loudnorm=True,
        compressor=True,
        stereo_width=1.6,
        vocal_boost=True,
        reverb=0.4,
        eq_bands=eq,
    )
    fg = build_ffmpeg_filtergraph(profile, fade_in_seconds=2.0)
    assert fg is not None
    assert "asetrate=48000*1.1000" in fg
    assert "atempo=" in fg
    assert "acompressor=" in fg
    assert "extrastereo=m=1.60" in fg
    assert "afade=t=in:st=0:d=2.00" in fg
    assert "loudnorm=" in fg

    with pytest.raises(ValueError):
        validate_filtergraph_string("anull;rm -rf /")

    opts_http = build_ffmpeg_options(
        "https://stream.example.com/audio.mp3",
        start_seconds=42.5,
        filter_profile=FILTER_PRESETS["nightcore"],
        http_headers={"User-Agent": 'Safe"Header\nLine', "Referer": "https://example.com/"},
        fade_in_seconds=1.5,
    )
    assert "-reconnect 1" in opts_http["before_options"]
    assert "-ss 42.500" in opts_http["before_options"]
    assert "-probesize 65536" in opts_http["before_options"]
    assert "-b:a" not in opts_http["options"]
    assert "-af " in opts_http["options"]
    import shlex

    parsed_before = shlex.split(opts_http["before_options"])
    hdr_idx = parsed_before.index("-headers")
    hdr_val = parsed_before[hdr_idx + 1]
    assert "\\r\\n" not in hdr_val
    assert "\r\n" in hdr_val
    assert hdr_val.endswith("\r\n")
    assert "Referer: https://example.com/\r\n" in hdr_val

    opts_local = build_ffmpeg_options("/tmp/local.wav")
    assert "-reconnect" not in opts_local["before_options"]


def test_formatting_and_seek_parsers() -> None:
    from szeckbot.utils.formatting import (
        format_compact_duration,
        format_modern_progress_bar,
        parse_progress_emojis,
    )

    assert format_duration(125) == "02:05"
    assert format_duration(3661) == "1:01:01"
    assert format_duration(None) == "LIVE"
    assert format_compact_duration(23) == "0:23"
    assert format_compact_duration(157) == "2:37"
    assert format_compact_duration(3661) == "1:01:01"
    assert format_compact_duration(None) == "LIVE"

    bar = format_progress_bar(60, 120, width=10)
    assert "🔘" in bar and "01:00 / 02:00" in bar

    modern_bar = format_modern_progress_bar(23, 157, width=12)
    assert modern_bar.startswith("0:23  ")
    assert modern_bar.endswith("  2:37")
    assert "`" not in modern_bar
    assert "▰" in modern_bar and "▱" in modern_bar

    live_bar = format_modern_progress_bar(45, None, width=12)
    assert live_bar.startswith("0:45  ")
    assert "LIVE" in live_bar

    custom = parse_progress_emojis("<:l:1>,<:c:2>,<:e:3>,<:r:4>")
    assert custom is not None
    custom_bar = format_modern_progress_bar(23, 157, width=12, custom_emojis=custom)
    assert "<:l:1>" in custom_bar
    assert "<:c:2>" in custom_bar
    assert "<:e:3>" in custom_bar
    assert custom_bar.endswith("<:r:4>  2:37")

    assert parse_seek_timestamp("1:30", 10.0, 200) == 90.0
    assert parse_seek_timestamp("01:02:03", 0.0, 5000) == 3723.0
    assert parse_seek_timestamp("+15", 30.0, 200) == 45.0
    assert parse_seek_timestamp("-15", 10.0, 200) == 0.0
    assert parse_range_spec("2-4", 10) == (2, 4)
    assert parse_range_spec("3", 10) == (3, 3)
    with pytest.raises(ValueError):
        parse_seek_timestamp("1:99", 0.0, 200)


def test_stderr_ring_buffer_and_pcm_peak() -> None:
    import struct

    from szeckbot.audio.ffmpeg import _pcm_frame_peak, _StderrRingBuffer

    buf = _StderrRingBuffer(maxlen=4)
    assert buf.write(b"") == 0
    buf.write(b"line one\npartial ")
    buf.write(b"line two\r\nline three\n")
    buf.write(b"line four\nline five\n")
    assert list(buf.lines) == ["partial line two", "line three", "line four", "line five"]
    assert buf.summary() == "line three | line four | line five"

    silent_frame = b"\x00\x00" * 100
    assert _pcm_frame_peak(silent_frame) == 0
    tone_frame = struct.pack("<4h", 0, -12345, 5000, -100)
    assert _pcm_frame_peak(tone_frame) == 12345
    assert _pcm_frame_peak(b"") == 0


def test_managed_ffmpeg_pipe_reader_exits_on_eof() -> None:
    import io

    import discord

    from szeckbot.audio.ffmpeg import ManagedFFmpegAudio, _StderrRingBuffer

    audio = ManagedFFmpegAudio.__new__(ManagedFFmpegAudio)
    audio._stopped = False
    audio._process = object()
    audio._stderr = io.BytesIO(b"warning line\n")
    buf = _StderrRingBuffer(maxlen=4)

    # Would loop forever on discord.py's stock _pipe_reader because read() returns b"" on EOF.
    audio._pipe_reader(buf)
    audio._process = discord.utils.MISSING
    assert list(buf.lines) == ["warning line"]


def test_managed_ffmpeg_read_ahead_buffers_and_cleans_up() -> None:
    import shutil
    import time

    from szeckbot.audio.ffmpeg import ManagedFFmpegAudio, active_ffmpeg_count

    if shutil.which("ffmpeg") is None:
        pytest.skip("ffmpeg not installed")

    before = active_ffmpeg_count()
    src = ManagedFFmpegAudio(
        "sine=frequency=440:duration=0.4",
        before_options="-f lavfi",
        buffer_frames=30,
    )
    try:
        # Give the background PCM reader a moment to fill the read-ahead buffer.
        deadline = time.monotonic() + 2.0
        while src._pcm_queue.qsize() < 10 and time.monotonic() < deadline:
            time.sleep(0.02)
        assert src._pcm_queue.qsize() >= 10

        frames = 0
        while True:
            frame = src.read()
            if not frame:
                break
            assert len(frame) == 3840
            frames += 1

        assert frames >= 15
        read_count, peak = src.pcm_stats
        assert read_count >= 1
        assert peak > 1000
    finally:
        src.terminate_process()
        # Second call must be safe after self._process becomes discord.utils.MISSING.
        src.terminate_process()

    assert active_ffmpeg_count() == before
    assert src._pcm_reader_thread is not None and not src._pcm_reader_thread.is_alive()
    assert src._pipe_reader_thread is None or not src._pipe_reader_thread.is_alive()
