"""Regression tests for the Szeckbot correctness, latency, and sync overhaul."""

from __future__ import annotations

import asyncio
import queue
import struct
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import discord
import pytest

from szeckbot.audio.ffmpeg import (
    _SILENCE_FRAME,
    ManagedFFmpegAudio,
    _pcm_frame_levels,
    build_ffmpeg_options,
)
from szeckbot.audio.filters import FILTER_PRESETS, FilterProfile, build_ffmpeg_filtergraph
from szeckbot.audio.player import FastPCMVolumeTransformer
from szeckbot.bot import Szeckbot
from szeckbot.cogs.playback import PlaybackCog
from szeckbot.orchestra import WorkerClient
from szeckbot.providers.models import TrackMetadata
from szeckbot.providers.resolver import MediaResolver
from szeckbot.providers.ytdlp_provider import YtDlpProvider
from szeckbot.web.auth import SessionManager, WebSession
from szeckbot.web.ws import WebSocketHub, _Subscriber


def _make_dummy_pcm_source() -> ManagedFFmpegAudio:
    src = object.__new__(ManagedFFmpegAudio)
    src._stderr_buffer = MagicMock()
    src._stderr_tail = []
    src._slot_held = False
    src._pcm_frames_read = 10
    src._pcm_peak_seen = 12000
    src._pcm_check_done = True
    src._pcm_prefilled = True
    src._consecutive_underruns = 0
    src._underrun_count = 0
    src._last_rms = 0.0
    src._last_peak = 0.0
    src._pcm_eof = False
    src._pcm_stop = MagicMock()
    src._pcm_stop.is_set.return_value = False
    src._pcm_reader_thread = MagicMock()
    src._pcm_reader_thread.is_alive.return_value = True
    src._pcm_queue = queue.Queue(maxsize=16)
    src._cleanup_started = False
    src._process = MagicMock()
    src._stdout = MagicMock()
    return src


def test_midstream_underrun_returns_silence_nonblocking() -> None:
    src = _make_dummy_pcm_source()
    t0 = time.perf_counter()
    frame = src._read_buffered_frame()
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    assert frame == _SILENCE_FRAME
    assert elapsed_ms < 5.0, f"Underrun blocked for {elapsed_ms:.2f}ms (expected non-blocking)"
    assert src._underrun_count == 1
    assert src._consecutive_underruns == 1


def test_pcm_frame_levels_silence_and_tone() -> None:
    assert _pcm_frame_levels(b"") == (0.0, 0.0)
    assert _pcm_frame_levels(_SILENCE_FRAME) == (0.0, 0.0)

    sample = 16384  # ~0.5 peak
    loud = struct.pack("<h", sample) * 1920
    rms, peak = _pcm_frame_levels(loud)
    assert peak == pytest.approx(16384 / 32767.0, abs=0.01)
    assert rms == pytest.approx(peak, abs=0.01)


def test_build_ffmpeg_options_always_includes_aresample_drift_guard() -> None:
    plain = build_ffmpeg_options("https://example.com/audio.mp3")
    assert "aresample=48000:async=1:first_pts=0" in plain["options"]

    filtered = build_ffmpeg_options(
        "https://example.com/audio.mp3",
        filter_profile=FILTER_PRESETS["nightcore"],
    )
    assert "aresample=48000:async=1:first_pts=0" in filtered["options"]


@pytest.mark.parametrize("preset_key", ["bassboost", "bassboost_high", "party", "treble"])
def test_high_gain_presets_include_alimiter(preset_key: str) -> None:
    graph = build_ffmpeg_filtergraph(FILTER_PRESETS[preset_key])
    assert graph is not None
    assert "alimiter=" in graph


def test_high_eq_boost_includes_alimiter_unless_already_limited() -> None:
    boosted = FilterProfile(key="custom", eq_bands=(6.0, 0, 0, 0, 0, 0, 0, 0, 0, 0))
    graph = build_ffmpeg_filtergraph(boosted)
    assert graph is not None and "alimiter=" in graph

    compressed = FilterProfile(
        key="custom", eq_bands=(6.0, 0, 0, 0, 0, 0, 0, 0, 0, 0), compressor=True
    )
    graph_comp = build_ffmpeg_filtergraph(compressed)
    assert graph_comp is not None and "alimiter=" not in graph_comp


def test_fast_pcm_volume_transformer_shortcuts() -> None:
    loud_frame = struct.pack("<h", 10000) * (discord.opus.Encoder.FRAME_SIZE // 2)

    class _FakeSource(discord.AudioSource):
        def read(self) -> bytes:
            return loud_frame

        def cleanup(self) -> None:
            return None

    t_unit = FastPCMVolumeTransformer(_FakeSource(), volume=1.0)
    assert t_unit.read() is loud_frame

    t_mute = FastPCMVolumeTransformer(_FakeSource(), volume=0.0)
    muted = t_mute.read()
    assert muted == b"\x00" * discord.opus.Encoder.FRAME_SIZE


async def test_ytdlp_resolve_stream_refreshes_expired_url() -> None:
    provider = YtDlpProvider()
    expired_track = TrackMetadata(
        track_id="yt:dQw4w9WgXcQ",
        title="Old Song",
        artist="Artist",
        webpage_url="https://www.youtube.com/watch?v=dQw4w9WgXcQ",
        provider="youtube",
        stream_url="https://cdn.example.com/expired.webm",
        needs_stream_refresh=False,
        stream_expires_at=time.monotonic() - 10.0,
    )
    fresh_info = {
        "id": "dQw4w9WgXcQ",
        "title": "Old Song",
        "uploader": "Artist",
        "webpage_url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
        "url": "https://cdn.example.com/fresh.webm",
        "ext": "webm",
        "duration": 212,
    }
    with (
        patch(
            "szeckbot.providers.ytdlp_provider.validate_http_url_async",
            new=AsyncMock(return_value=expired_track.webpage_url),
        ),
        patch.object(
            provider, "_run_extract", new=AsyncMock(return_value=fresh_info)
        ) as mock_extract,
    ):
        resolved = await provider.resolve_stream(expired_track)
    assert mock_extract.await_count == 1
    assert resolved.stream_url == "https://cdn.example.com/fresh.webm"


async def test_resolver_ensure_stream_ready_force_ffmpeg_bypasses_lavalink_shortcut() -> None:
    fake_ytdlp = MagicMock()
    fresh_track = TrackMetadata(
        track_id="yt:dQw4w9WgXcQ",
        title="Track",
        artist="Artist",
        webpage_url="https://www.youtube.com/watch?v=dQw4w9WgXcQ",
        provider="youtube",
        stream_url="https://cdn.example.com/ffmpeg-stream.webm",
        encoded_track="encoded-abc",
    )
    fake_ytdlp.resolve_stream = AsyncMock(return_value=fresh_track)
    resolver = MediaResolver(
        ytdlp=fake_ytdlp,
        direct=MagicMock(),
        radio=MagicMock(),
        metadata=MagicMock(),
        http_session=MagicMock(),
    )
    resolver._lavalink_ready = MagicMock(return_value=True)  # type: ignore[method-assign]

    track = TrackMetadata(
        track_id="yt:dQw4w9WgXcQ",
        title="Track",
        artist="Artist",
        webpage_url="https://www.youtube.com/watch?v=dQw4w9WgXcQ",
        provider="youtube",
        stream_url=None,
        encoded_track="encoded-abc",
        needs_stream_refresh=True,
    )
    out = await resolver.ensure_stream_ready(track, force_ffmpeg=True)
    fake_ytdlp.resolve_stream.assert_awaited_once()
    assert out.stream_url == "https://cdn.example.com/ffmpeg-stream.webm"


async def test_playback_cog_and_worker_channel_delete_cleanup() -> None:
    player = MagicMock()
    player.get_voice_client.return_value = SimpleNamespace(channel=SimpleNamespace(id=555))
    player.handle_bot_disconnected = AsyncMock()

    players = MagicMock()
    players.get_existing.return_value = player

    fake_bot = SimpleNamespace(players=players)
    cog = PlaybackCog(fake_bot)  # type: ignore[arg-type]

    # Non-matching channel should not disconnect
    wrong_chan = object.__new__(discord.VoiceChannel)
    wrong_chan.id = 999  # type: ignore[misc]
    wrong_chan.guild = SimpleNamespace(id=123)  # type: ignore[misc]
    await cog.on_guild_channel_delete(wrong_chan)
    player.handle_bot_disconnected.assert_not_awaited()

    # Matching channel disconnects primary player
    active_chan = object.__new__(discord.VoiceChannel)
    active_chan.id = 555  # type: ignore[misc]
    active_chan.guild = SimpleNamespace(id=123)  # type: ignore[misc]
    await cog.on_guild_channel_delete(active_chan)
    player.handle_bot_disconnected.assert_awaited_once()

    # Worker bot cleans up its own bot_index only
    player.handle_bot_disconnected.reset_mock()
    worker = object.__new__(WorkerClient)
    worker.bot_index = 2
    worker._orchestrator = SimpleNamespace(primary=fake_bot)
    await worker.on_guild_channel_delete(active_chan)
    players.get_existing.assert_called_with(123, bot_index=2)
    player.handle_bot_disconnected.assert_awaited_once()


async def test_handle_lavalink_event_uses_get_existing_no_ghost_player() -> None:
    bot = object.__new__(Szeckbot)
    players = MagicMock()
    players.get_existing.return_value = None
    bot.players = players

    await bot._handle_lavalink_event("TrackEndEvent", 999999, {"reason": "finished"})
    players.get_existing.assert_called_once_with(999999)
    players.get.assert_not_called()


async def test_refresh_now_playing_panel_coalesces_concurrent_edits() -> None:
    bot = object.__new__(Szeckbot)
    bot._panel_edit_locks = {}
    bot._panel_edit_dirty = set()
    edit_calls = 0
    first_started = asyncio.Event()
    allow_finish = asyncio.Event()

    async def _fake_edit(_guild_id: int) -> None:
        nonlocal edit_calls
        edit_calls += 1
        if edit_calls == 1:
            first_started.set()
            await allow_finish.wait()

    bot._edit_now_playing_embed_once = _fake_edit  # type: ignore[method-assign]

    t1 = asyncio.create_task(bot.refresh_now_playing_panel(42))
    await first_started.wait()
    # Queue 3 concurrent refreshes while the first edit is in flight.
    t2 = asyncio.create_task(bot.refresh_now_playing_panel(42))
    t3 = asyncio.create_task(bot.refresh_now_playing_panel(42))
    t4 = asyncio.create_task(bot.refresh_now_playing_panel(42))
    await asyncio.sleep(0.01)
    allow_finish.set()
    await asyncio.gather(t1, t2, t3, t4)

    # First edit + one coalesced trailing edit (not 4).
    assert edit_calls == 2


async def test_ws_hub_bucket_indexing_and_monotonic_seq() -> None:
    bot = MagicMock()
    sessions = SessionManager("test-session-secret-0123456789")
    hub = WebSocketHub(bot=bot, sessions=sessions)

    fake_ws = MagicMock()
    fake_ws.closed = False
    fake_ws.send_json = AsyncMock()
    sess = WebSession(
        sid="s1",
        user_id=10,
        username="tester",
        avatar_url=None,
        guilds={},
        csrf_token="csrf",
        auth_type="activity",
        expires_at=time.monotonic() + 60.0,
    )
    sub = _Subscriber(ws=fake_ws, session=sess, guild_id=100, bot_index=0)
    hub._subscribers.append(sub)
    hub._move_sub_bucket(sub, None, (100, 0))
    assert hub._guild_buckets[(100, 0)] == [sub]

    assert hub._next_seq(100, 0) == 1
    assert hub._next_seq(100, 0) == 2
    assert hub._next_seq(200, 0) == 1

    # Switch buckets cleans up the old empty bucket.
    hub._move_sub_bucket(sub, (100, 0), (200, 0))
    assert (100, 0) not in hub._guild_buckets
    assert hub._guild_buckets[(200, 0)] == [sub]

    # Remove from bucket cleans up cleanly.
    hub._move_sub_bucket(sub, (200, 0), None)
    assert hub._guild_buckets == {}
