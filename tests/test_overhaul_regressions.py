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


async def test_lavalink_position_respects_timescale_speed() -> None:
    from szeckbot.audio.lavalink import LavalinkManager

    mgr = LavalinkManager(["http://127.0.0.1:2333:pass@word"])
    assert mgr.specs[0].password == "pass@word"

    st = mgr._state(77)
    st.encoded_track = "ENC_NC"
    st.position_ms = 10_000
    st.updated_at = time.monotonic() - 4.0
    st.paused = False
    st.filters = {"timescale": {"speed": 1.25, "pitch": 1.25, "rate": 1.0}}

    pos = mgr.position_seconds(77)
    # 10s + 4s * 1.25 = 15s
    assert pos == pytest.approx(15.0, abs=0.2)


async def test_lavalink_stale_track_end_does_not_clear_new_track() -> None:
    from szeckbot.audio.lavalink import LavalinkManager

    mgr = LavalinkManager(["http://127.0.0.1:2333:secret"])
    st = mgr._state(55)
    st.encoded_track = "ENC_NEW"
    st.position_ms = 5000

    await mgr._dispatch_event(
        "TrackEndEvent",
        55,
        {"reason": "finished", "track": {"encoded": "ENC_OLD", "info": {"uri": "https://old"}}},
    )
    assert st.encoded_track == "ENC_NEW"
    assert st.position_ms == 5000

    await mgr._dispatch_event(
        "TrackEndEvent",
        55,
        {"reason": "finished", "track": {"encoded": "ENC_NEW", "info": {"uri": "https://new"}}},
    )
    assert st.encoded_track is None
    assert st.position_ms == 0


async def test_lavalink_failover_preserves_identifier_stream() -> None:
    from szeckbot.audio.lavalink import LavalinkManager

    mgr = LavalinkManager(["http://n1:2333:pw1", "http://n2:2333:pw2"])
    dead = MagicMock()
    dead.name = "lavalink-1"
    dead.is_ready = False
    backup = MagicMock()
    backup.name = "lavalink-2"
    backup.is_ready = True
    backup.stats.load_penalty.return_value = 0.0
    backup.stats.playing_players = 0
    backup.update_player = AsyncMock(return_value={})
    mgr.nodes = [dead, backup]
    mgr._guild_nodes[88] = dead

    st = mgr._state(88)
    st.voice_token = "tok"
    st.voice_endpoint = "ep.discord.media:443"
    st.voice_session_id = "sid"
    st.channel_id = 123456
    st.encoded_track = None
    st.identifier = "https://stream.example.com/live.opus"
    st.position_ms = 2000
    st.updated_at = time.monotonic()

    await mgr._handle_node_disconnect(dead)
    backup.update_player.assert_awaited_once()
    kwargs = backup.update_player.await_args.kwargs
    assert kwargs["identifier"] == "https://stream.example.com/live.opus"
    assert kwargs["encoded_track"] is None


def test_crossfade_audio_source_blends_cleans_up_and_passes_through() -> None:
    from szeckbot.audio.crossfade import CrossfadeAudioSource

    frame_out = struct.pack("<h", 20000) * (discord.opus.Encoder.FRAME_SIZE // 2)
    frame_in = struct.pack("<h", 10000) * (discord.opus.Encoder.FRAME_SIZE // 2)
    out_cleaned = False

    class _Deck(discord.AudioSource):
        def __init__(self, payload: bytes, mark_cleanup: bool = False) -> None:
            self._payload = payload
            self._mark_cleanup = mark_cleanup

        def read(self) -> bytes:
            return self._payload

        def cleanup(self) -> None:
            nonlocal out_cleaned
            if self._mark_cleanup:
                out_cleaned = True

    mixed = CrossfadeAudioSource(
        _Deck(frame_out, mark_cleanup=True),
        _Deck(frame_in),
        crossfade_seconds=0.1,  # 5 frames
    )
    assert mixed.is_crossfading is True
    first = mixed.read()
    assert len(first) == discord.opus.Encoder.FRAME_SIZE
    first_sample = struct.unpack("<h", first[:2])[0]
    assert first_sample > 10000

    for _ in range(4):
        mixed.read()
    # Outgoing deck released right as crossfade finishes.
    assert out_cleaned is True
    assert mixed.is_crossfading is False
    # Post-fade reads pass straight through from incoming deck.
    assert mixed.read() is frame_in


def test_lavalink_draining_and_plugin_features() -> None:
    from pathlib import Path

    from szeckbot.audio.lavalink import LavalinkManager

    mgr = LavalinkManager(["http://n1:2333:pw1", "http://n2:2333:pw2"])
    n1 = MagicMock()
    n1.name = "lavalink-1"
    n1.is_ready = True
    n1.draining = False
    n1.stats.load_penalty.return_value = 0.0
    n1.stats.playing_players = 0
    n2 = MagicMock()
    n2.name = "lavalink-2"
    n2.is_ready = True
    n2.draining = False
    n2.stats.load_penalty.return_value = 10.0
    n2.stats.playing_players = 5
    mgr.nodes = [n1, n2]

    assert mgr.best_node() is n1
    assert mgr.set_draining("lavalink-1", True) is True
    assert mgr.best_node() is n2
    # Falls back to draining node if it's the only ready one left.
    n2.is_ready = False
    assert mgr.best_node() is n1

    from szeckbot.audio.backend import LavalinkNodeSpec
    from szeckbot.audio.lavalink import LavalinkNode

    node = LavalinkNode(LavalinkNodeSpec(uri="http://127.0.0.1:2333", password="pw"), user_id=1)
    node.plugins = ("youtube-plugin", "sponsorblock-plugin", "lavasrc-plugin")
    feats = node.plugin_features()
    assert feats == {"sponsorblock": True, "lavasrc": True}
    assert node.snapshot()["draining"] is False

    docker_yml = (
        Path(__file__).resolve().parents[1] / "lavalink" / "application.docker.yml"
    ).read_text(encoding="utf-8")
    assert "http://yt-cipher:8001" in docker_yml
    assert "nonAllocatingFrameBuffer: false" in docker_yml
    assert "bufferDurationMs: 800" in docker_yml
    assert "dev.lavalink.youtube:youtube-plugin:1.18.2" in docker_yml


async def test_preresolve_skips_lavalink_and_backs_off_failures() -> None:
    from szeckbot.audio.player import GuildPlayer, QueuedTrack

    player = object.__new__(GuildPlayer)
    player.guild_id = 123
    player._active_backend = "lavalink"
    player._pre_resolve_task = None
    player._preresolve_retry_after = {}

    queued = QueuedTrack(
        metadata=TrackMetadata(
            track_id="yt:abc123def45",
            title="Song",
            artist="Artist",
            webpage_url="https://www.youtube.com/watch?v=abc123def45",
            provider="youtube",
            stream_url=None,
            needs_stream_refresh=True,
        ),
        requester_id=1,
        requester_name="Tester",
        request_channel_id=2,
    )
    player.queue = SimpleNamespace(items=[queued])  # type: ignore[assignment]

    fake_ll = MagicMock()
    fake_ll.is_provider_cooled_down.return_value = False
    created_tasks: list[asyncio.Task[None]] = []

    def _track_task(coro, name: str = "") -> asyncio.Task[None]:
        task: asyncio.Task[None] = asyncio.create_task(coro, name=name)
        created_tasks.append(task)
        return task

    fake_ytdlp = MagicMock()
    fake_ytdlp.resolve_stream = AsyncMock(side_effect=RuntimeError("boom"))
    player.bot = SimpleNamespace(  # type: ignore[assignment]
        lavalink_manager=fake_ll,
        ytdlp_provider=fake_ytdlp,
        media_resolver=MagicMock(),
        track_task=_track_task,
    )
    player._lavalink_manager = lambda: fake_ll  # type: ignore[method-assign]

    # When Lavalink is active and provider is healthy, skip yt-dlp pre-resolve completely.
    player._schedule_preresolve_locked()
    assert created_tasks == []

    # Under FFmpeg, a failed pre-resolve backs off for 60s instead of re-spawning every tick.
    player._active_backend = "ffmpeg"
    player._schedule_preresolve_locked()
    assert len(created_tasks) == 1
    await created_tasks[0]
    assert fake_ytdlp.resolve_stream.await_count == 1
    assert player._preresolve_retry_after["yt:abc123def45"] > time.monotonic() + 30.0

    # Immediate re-schedule should be suppressed by the backoff window.
    player._schedule_preresolve_locked()
    assert len(created_tasks) == 1


async def test_on_guild_remove_cleans_panel_and_alert_state() -> None:
    bot = object.__new__(Szeckbot)
    bot._panel_is_cv2 = {123: True}
    bot._panel_edit_locks = {123: asyncio.Lock()}
    bot._panel_edit_dirty = {123}
    bot._alert_last_sent = {"ll_exc:123": 1.0, "ll_stuck:123": 2.0, "ll_exc:999": 3.0}
    bot.players = SimpleNamespace(cleanup_guild=AsyncMock())  # type: ignore[assignment]

    guild = SimpleNamespace(id=123, name="Test Guild")
    await bot.on_guild_remove(guild)  # type: ignore[arg-type]

    assert 123 not in bot._panel_is_cv2
    assert 123 not in bot._panel_edit_locks
    assert 123 not in bot._panel_edit_dirty
    assert "ll_exc:123" not in bot._alert_last_sent
    assert "ll_stuck:123" not in bot._alert_last_sent
    assert "ll_exc:999" in bot._alert_last_sent
    bot.players.cleanup_guild.assert_awaited_once_with(123)


async def test_queue_jump_modal_calls_player_jump_and_handles_out_of_range() -> None:
    from szeckbot.ui.views import _QueueJumpModal

    jumped_track = SimpleNamespace(metadata=SimpleNamespace(title="Track Two"))
    fake_player = SimpleNamespace(
        lock=asyncio.Lock(),
        queue=["t1", "t2"],
        jump=AsyncMock(return_value=jumped_track),
    )
    fake_bot = SimpleNamespace(
        players=SimpleNamespace(get=lambda gid, bot_index=0: fake_player),
        settings_repo=SimpleNamespace(get_settings=AsyncMock(return_value=SimpleNamespace())),
        refresh_now_playing_panel=AsyncMock(),
    )
    qview = SimpleNamespace(bot=fake_bot, guild_id=42, bot_index=0)
    modal = _QueueJumpModal(qview)  # type: ignore[arg-type]
    modal.position_input._value = "2"
    modal.target_input._value = ""

    member = MagicMock(spec=discord.Member)
    member.id = 7
    interaction = SimpleNamespace(
        guild=SimpleNamespace(id=42),
        user=member,
        response=SimpleNamespace(defer=AsyncMock(), send_message=AsyncMock()),
        followup=SimpleNamespace(send=AsyncMock()),
    )

    with (
        patch("szeckbot.ui.views.ensure_same_voice", new=AsyncMock(return_value=object())),
        patch("szeckbot.ui.views.can_control_track", return_value=True),
    ):
        await modal.on_submit(interaction)  # type: ignore[arg-type]
        fake_player.jump.assert_awaited_once_with(2)
        interaction.followup.send.assert_awaited_once()

        # Out-of-range position does not call player.jump
        fake_player.jump.reset_mock()
        modal.position_input._value = "99"
        await modal.on_submit(interaction)  # type: ignore[arg-type]
        fake_player.jump.assert_not_awaited()


async def test_now_playing_all_effects_btn_opens_picker_without_type_error() -> None:
    from szeckbot.ui.views import NowPlayingView

    fake_player = SimpleNamespace(
        bot_index=0,
        filter_profile=FILTER_PRESETS["off"],
    )
    fake_bot = SimpleNamespace(
        players=SimpleNamespace(
            for_interaction=lambda _i: fake_player,
            get=lambda _g, bot_index=0: fake_player,
        )
    )
    view = NowPlayingView(fake_bot)  # type: ignore[arg-type]
    interaction = SimpleNamespace(
        guild=SimpleNamespace(id=42),
        response=SimpleNamespace(send_message=AsyncMock()),
    )
    with patch("szeckbot.ui.player_card.supports_components_v2", return_value=True):
        await view.all_effects_btn.callback(interaction)  # type: ignore[arg-type]
    interaction.response.send_message.assert_awaited_once()
    kwargs = interaction.response.send_message.call_args.kwargs
    assert kwargs["ephemeral"] is True
    assert kwargs["view"] is not None


async def test_now_playing_pause_resume_preserves_favorite_indicator() -> None:
    from szeckbot.audio.state import PlayerState
    from szeckbot.ui.views import NowPlayingView

    fake_player = SimpleNamespace(
        bot_index=0,
        state=PlayerState.PLAYING,
        current=SimpleNamespace(metadata=SimpleNamespace(webpage_url="https://example.com/t1")),
        pause=AsyncMock(return_value=True),
        resume=AsyncMock(return_value=True),
    )
    fake_settings = SimpleNamespace()
    fake_bot = SimpleNamespace(
        players=SimpleNamespace(for_interaction=lambda _i: fake_player, get=lambda _g: fake_player),
        settings_repo=SimpleNamespace(get_settings=AsyncMock(return_value=fake_settings)),
        favorites_repo=SimpleNamespace(is_favorite=AsyncMock(return_value=True)),
    )
    view = NowPlayingView(fake_bot)  # type: ignore[arg-type]
    view._edit_panel_with_favorite = AsyncMock()  # type: ignore[method-assign]
    member = MagicMock(spec=discord.Member)
    member.id = 99
    interaction = SimpleNamespace(
        guild=SimpleNamespace(id=42),
        user=member,
        response=SimpleNamespace(send_message=AsyncMock(), edit_message=AsyncMock()),
    )
    with (
        patch("szeckbot.ui.views.ensure_same_voice", new=AsyncMock(return_value=object())),
        patch("szeckbot.ui.views.can_control_track", return_value=True),
    ):
        await view.pause_resume_btn.callback(interaction)  # type: ignore[arg-type]
    view._edit_panel_with_favorite.assert_awaited_once_with(
        interaction, fake_player, fake_settings, 99
    )


async def test_lavalink_voice_dispatch_error_logs_without_name_error() -> None:
    from szeckbot.audio.lavalink import LavalinkVoiceClient

    fake_manager = SimpleNamespace(update_voice=AsyncMock(side_effect=RuntimeError("node down")))
    vc = object.__new__(LavalinkVoiceClient)
    vc._dispatch_lock = asyncio.Lock()
    vc._lavalink = lambda: fake_manager  # type: ignore[method-assign]
    vc._token = "tok"
    vc._endpoint = "ep"
    vc._session_id = "sid"
    vc.channel = SimpleNamespace(id=555)
    vc.guild = SimpleNamespace(id=123)
    vc._connected = True
    vc._dispatch_ready = asyncio.Event()

    await vc._try_dispatch_voice()
    assert vc._connected is False
    fake_manager.update_voice.assert_awaited_once()
