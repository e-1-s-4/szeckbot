"""Async playback engine, concurrency locking, stale URL refresh, and multi-guild isolation tests."""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable
from typing import Any

import pytest

from szeckbot.audio import (
    GuildPlayer,
    PlayerManager,
    PlayerState,
    PlayerStateError,
    QueuedTrack,
)
from szeckbot.audio.filters import FILTER_PRESETS
from szeckbot.config import BotConfig
from szeckbot.db import DatabaseManager, HistoryRepository, SettingsRepository
from szeckbot.diagnostics import OperationalMetrics
from szeckbot.providers.models import TrackMetadata, TrackUnavailableError


class FakeVoiceClient:
    def __init__(self, channel: FakeVoiceChannel) -> None:
        self.channel = channel
        self._connected = True
        self._playing = False
        self._paused = False
        self.stop_calls = 0
        self.last_after: Callable[[Exception | None], Any] | None = None
        self.disconnect_calls = 0
        self.fail_on_play = False

    def is_connected(self) -> bool:
        return self._connected

    def is_playing(self) -> bool:
        return self._playing

    def is_paused(self) -> bool:
        return self._paused

    def play(self, source: Any, after: Callable[[Exception | None], Any] | None = None) -> None:
        if self.fail_on_play:
            raise RuntimeError("Simulated vc.play failure")
        self._playing = True
        self._paused = False
        self.last_after = after

    def pause(self) -> None:
        self._playing = False
        self._paused = True

    def resume(self) -> None:
        self._playing = True
        self._paused = False

    def stop(self) -> None:
        self.stop_calls += 1
        was_active = self._playing or self._paused
        self._playing = False
        self._paused = False
        if was_active and self.last_after is not None:
            cb = self.last_after
            self.last_after = None
            cb(None)

    async def move_to(self, channel: FakeVoiceChannel) -> None:
        self.channel = channel

    async def disconnect(self, *, force: bool = False) -> None:
        self._connected = False
        self._playing = False
        self._paused = False
        self.disconnect_calls += 1


class FakeGuild:
    def __init__(self, guild_id: int) -> None:
        self.id = guild_id
        self.voice_client: FakeVoiceClient | None = None


class FakeVoiceChannel:
    def __init__(self, guild: FakeGuild, members: list[Any] | None = None) -> None:
        self.guild = guild
        self.id = 555
        self.members = members or []

    async def connect(self, **kwargs: Any) -> FakeVoiceClient:
        vc = FakeVoiceClient(self)
        self.guild.voice_client = vc
        return vc


class FakeResolver:
    def __init__(self, *, fail_urls: set[str] | None = None) -> None:
        self.calls: list[str] = []
        self.fail_urls = fail_urls or set()
        self.last_autoplay_mode: str | None = None

    async def ensure_stream_ready(self, track: TrackMetadata) -> TrackMetadata:
        self.calls.append(track.webpage_url)
        if track.webpage_url in self.fail_urls:
            raise TrackUnavailableError("Simulated expired/broken track")
        return TrackMetadata(
            track_id=track.track_id,
            title=track.title,
            artist=track.artist,
            webpage_url=track.webpage_url,
            provider=track.provider,
            duration=track.duration,
            stream_url=f"https://refreshed.example.com/audio/{track.track_id}.opus",
            needs_stream_refresh=False,
        )

    async def get_related_tracks(
        self,
        track: TrackMetadata,
        *,
        exclude_urls: set[str],
        limit: int = 5,
        mode: str = "balanced",
    ) -> list[TrackMetadata]:
        self.last_autoplay_mode = mode
        return [
            TrackMetadata(
                track_id="auto-1",
                title="Autoplay Next",
                artist="Radio",
                webpage_url="https://example.com/auto-1",
                provider="youtube",
                duration=210,
                stream_url="https://refreshed.example.com/audio/auto-1.opus",
                needs_stream_refresh=False,
            )
        ]


class FakeBot:
    def __init__(
        self,
        config: BotConfig,
        db: DatabaseManager,
        resolver: FakeResolver,
    ) -> None:
        self.config = config
        self.loop = asyncio.get_running_loop()
        self.settings_repo = SettingsRepository(db)
        self.history_repo = HistoryRepository(db)
        self.media_resolver = resolver
        self.metrics = OperationalMetrics()
        self.guilds: dict[int, FakeGuild] = {}
        self.players = PlayerManager(self)  # type: ignore[arg-type]
        self.tasks: list[asyncio.Task[Any]] = []
        self.panel_refreshes: list[int] = []
        self.user = type("U", (), {"id": 999999})()

    def get_guild(self, guild_id: int) -> FakeGuild | None:
        return self.guilds.get(guild_id)

    def get_channel(self, channel_id: int) -> None:
        return None

    def track_task(self, coro: Any, *, name: str | None = None) -> asyncio.Task[Any]:
        t = asyncio.create_task(coro, name=name)
        self.tasks.append(t)
        return t

    def schedule_track_end(self, guild_id: int, generation: int, had_error: bool) -> None:
        player = self.players.get(guild_id)
        self.track_task(player.handle_track_end(generation, had_error))

    async def refresh_now_playing_panel(self, guild_id: int) -> None:
        self.panel_refreshes.append(guild_id)

    async def drain_tasks(self) -> None:
        if self.tasks:
            await asyncio.gather(*list(self.tasks), return_exceptions=True)
            self.tasks.clear()


class FakeSource:
    def __init__(self, source: str, **kwargs: Any) -> None:
        self.source = source
        self.terminated = False
        self.returncode: int | None = 0
        self.stderr_summary: str = ""

    def terminate_process(self) -> None:
        self.terminated = True

    def cleanup(self) -> None:
        return None


def _make_queued(idx: int, duration: int = 180) -> QueuedTrack:
    return QueuedTrack(
        metadata=TrackMetadata(
            track_id=f"trk-{idx}",
            title=f"Track {idx}",
            artist="Tester",
            webpage_url=f"https://example.com/trk-{idx}",
            provider="youtube",
            duration=duration,
            needs_stream_refresh=True,
        ),
        requester_id=101,
        requester_name="Alice",
        request_channel_id=202,
    )


def _patch_audio_layer(monkeypatch: pytest.MonkeyPatch, created_sources: list[FakeSource]) -> None:
    def factory(source: str, **kwargs: Any) -> FakeSource:
        obj = FakeSource(source, **kwargs)
        created_sources.append(obj)
        return obj

    monkeypatch.setattr("szeckbot.audio.player.ManagedFFmpegAudio", factory)
    monkeypatch.setattr(
        "szeckbot.audio.player.discord.PCMVolumeTransformer",
        lambda src, volume=1.0: type("T", (), {"src": src, "volume": volume})(),
    )
    monkeypatch.setattr("szeckbot.audio.player.discord.VoiceClient", FakeVoiceClient)


async def test_state_machine_rejects_illegal_transitions(
    bot_config: BotConfig, db_manager: DatabaseManager
) -> None:
    bot = FakeBot(bot_config, db_manager, FakeResolver())
    player = GuildPlayer(bot, 1)  # type: ignore[arg-type]
    with pytest.raises(PlayerStateError):
        player.transition(PlayerState.PAUSED)


async def test_playback_lifecycle_generation_guard_and_cleanup(
    monkeypatch: pytest.MonkeyPatch,
    bot_config: BotConfig,
    db_manager: DatabaseManager,
) -> None:
    sources: list[FakeSource] = []
    _patch_audio_layer(monkeypatch, sources)

    resolver = FakeResolver()
    bot = FakeBot(bot_config, db_manager, resolver)
    guild = FakeGuild(1)
    bot.guilds[1] = guild
    vc_chan = FakeVoiceChannel(guild)

    player = bot.players.get(1)
    guild.voice_client = FakeVoiceClient(vc_chan)

    started, positions = await player.enqueue_and_play([_make_queued(1), _make_queued(2)], vc_chan)  # type: ignore[arg-type]
    assert started is True
    assert positions == [1]
    assert player.state == PlayerState.PLAYING
    assert player.current is not None and player.current.metadata.title == "Track 1"
    assert len(sources) == 1
    assert bot.metrics.tracks_played == 1
    assert player.session_tracks_played == 1

    # Pause & resume
    assert await player.pause() is True
    assert player.state == PlayerState.PAUSED
    assert await player.resume() is True
    assert player.state == PlayerState.PLAYING

    # Apply filter while paused preserves paused state and terminates old FFmpeg source
    await player.pause()
    await player.apply_filter(FILTER_PRESETS["nightcore"])
    assert player.state == PlayerState.PAUSED
    assert sources[0].terminated is True

    # Skip advances to Track 2 without double-advancing from stale after_playing callback
    skipped = await player.skip()
    await asyncio.sleep(0.05)
    assert skipped is not None and skipped.metadata.title == "Track 1"
    assert player.current is not None and player.current.metadata.title == "Track 2"

    # Previous brings Track 1 back
    prev = await player.previous()
    assert prev is not None and prev.metadata.title == "Track 1"
    assert player.current is not None and player.current.metadata.title == "Track 1"

    # Volume clamping
    assert await player.set_volume(250) == 200
    assert await player.set_volume(-5) == 0

    # Stop & disconnect cleans up all tasks and marks intentional disconnect
    await player.stop(disconnect=True)
    await bot.drain_tasks()
    assert player.state == PlayerState.IDLE
    assert player.current is None
    assert player.intentional_disconnect is True
    assert all(s.terminated for s in sources)


async def test_ffmpeg_failure_triggers_single_stream_recovery(
    monkeypatch: pytest.MonkeyPatch,
    bot_config: BotConfig,
    db_manager: DatabaseManager,
) -> None:
    sources: list[FakeSource] = []
    _patch_audio_layer(monkeypatch, sources)

    resolver = FakeResolver()
    bot = FakeBot(bot_config, db_manager, resolver)
    guild = FakeGuild(5)
    vc_chan = FakeVoiceChannel(guild)
    guild.voice_client = FakeVoiceClient(vc_chan)
    bot.guilds[5] = guild

    player = bot.players.get(5)
    await player.enqueue_and_play([_make_queued(1)], vc_chan)  # type: ignore[arg-type]
    assert len(resolver.calls) == 1

    # Simulate FFmpeg exiting non-zero on active source
    sources[0].returncode = 1
    sources[0].stderr_summary = "HTTP 403 Forbidden"
    await player.handle_track_end(player._generation, False)
    assert bot.metrics.stream_recoveries == 1
    assert len(resolver.calls) == 2
    assert player.current is not None and player.current.retry_count == 1
    assert player.state == PlayerState.PLAYING

    await bot.players.shutdown_all()
    await bot.drain_tasks()


async def test_vc_play_exception_resets_state_and_skips(
    monkeypatch: pytest.MonkeyPatch,
    bot_config: BotConfig,
    db_manager: DatabaseManager,
) -> None:
    sources: list[FakeSource] = []
    _patch_audio_layer(monkeypatch, sources)

    resolver = FakeResolver()
    bot = FakeBot(bot_config, db_manager, resolver)
    guild = FakeGuild(7)
    vc_chan = FakeVoiceChannel(guild)
    vc = FakeVoiceClient(vc_chan)
    vc.fail_on_play = True
    guild.voice_client = vc
    bot.guilds[7] = guild

    player = bot.players.get(7)
    await player.enqueue_and_play([_make_queued(1)], vc_chan)  # type: ignore[arg-type]
    assert player.state == PlayerState.IDLE
    assert bot.metrics.playback_failures >= 1
    assert bot.metrics.ffmpeg_failures >= 1


async def test_error_autoskip_autoplay_mode_and_multi_guild_isolation(
    monkeypatch: pytest.MonkeyPatch,
    bot_config: BotConfig,
    db_manager: DatabaseManager,
) -> None:
    sources: list[FakeSource] = []
    _patch_audio_layer(monkeypatch, sources)

    resolver = FakeResolver(fail_urls={"https://example.com/trk-1"})
    bot = FakeBot(bot_config, db_manager, resolver)

    g1, g2 = FakeGuild(10), FakeGuild(20)
    vc1, vc2 = FakeVoiceChannel(g1), FakeVoiceChannel(g2)
    g1.voice_client = FakeVoiceClient(vc1)
    g2.voice_client = FakeVoiceClient(vc2)
    bot.guilds[10] = g1
    bot.guilds[20] = g2

    await bot.settings_repo.update_settings(20, autoplay_default=True, autoplay_mode="discovery")
    p1 = bot.players.get(10)
    p2 = bot.players.get(20)

    # Guild 10 hits error on trk-1 and auto-skips to trk-2
    await p1.enqueue_and_play([_make_queued(1), _make_queued(2)], vc1)  # type: ignore[arg-type]
    # Guild 20 plays trk-3 independently with loop=OFF and autoplay=discovery
    await p2.enqueue_and_play([_make_queued(3)], vc2)  # type: ignore[arg-type]
    assert p1.current is not None and p1.current.metadata.title == "Track 2"
    assert p2.current is not None and p2.current.metadata.title == "Track 3"
    assert p2.autoplay is True

    # Simulate normal end on guild 20 after 180s playback to verify autoplay mode pass-through
    p2._track_wall_started = time.monotonic() - 180.0
    await p2.handle_track_end(p2._generation, False)
    assert resolver.last_autoplay_mode == "discovery"
    assert p2.current is not None and p2.current.metadata.title == "Autoplay Next"

    # Cleanup guild removes player cleanly
    await bot.players.cleanup_guild(10)
    assert bot.players.get_existing(10) is None

    await bot.players.shutdown_all()
    await bot.drain_tasks()


async def test_stale_disconnect_during_connect_retry_does_not_kill_playback(
    monkeypatch: pytest.MonkeyPatch,
    bot_config: BotConfig,
    db_manager: DatabaseManager,
) -> None:
    sources: list[FakeSource] = []
    _patch_audio_layer(monkeypatch, sources)
    monkeypatch.setattr("szeckbot.diagnostics.ensure_opus_loaded", lambda: (True, "ok"))

    resolver = FakeResolver()
    bot = FakeBot(bot_config, db_manager, resolver)
    guild = FakeGuild(42)
    bot.guilds[42] = guild
    player = bot.players.get(42)

    attempt_count = 0
    stale_disconnect_task: asyncio.Task[None] | None = None

    class RetryingVoiceChannel(FakeVoiceChannel):
        async def connect(self, **kwargs: Any) -> FakeVoiceClient:
            nonlocal attempt_count, stale_disconnect_task
            attempt_count += 1
            if attempt_count == 1:
                # Discord dispatches on_voice_state_update(after.channel=None)
                # when the first handshake times out while player.lock is held.
                stale_disconnect_task = asyncio.create_task(player.handle_bot_disconnected())
                await asyncio.sleep(0)
                raise TimeoutError("Timed out connecting to voice")
            vc = FakeVoiceClient(self)
            self.guild.voice_client = vc
            return vc

    vc_chan = RetryingVoiceChannel(guild)
    tracks = [_make_queued(i) for i in range(1, 5)]
    started, positions = await player.enqueue_and_play(tracks, vc_chan)  # type: ignore[arg-type]

    assert started is True
    assert positions == [1, 2, 3]
    assert stale_disconnect_task is not None
    await stale_disconnect_task

    assert player.state == PlayerState.PLAYING
    assert player.current is not None and player.current.metadata.title == "Track 1"
    assert len(player.queue) == 3
    assert len(sources) == 1
    assert sources[0].terminated is False

    await bot.players.shutdown_all()
    await bot.drain_tasks()


async def test_stale_disconnect_ignored_when_bot_still_in_voice_channel(
    monkeypatch: pytest.MonkeyPatch,
    bot_config: BotConfig,
    db_manager: DatabaseManager,
) -> None:
    sources: list[FakeSource] = []
    _patch_audio_layer(monkeypatch, sources)

    bot = FakeBot(bot_config, db_manager, FakeResolver())
    guild = FakeGuild(43)
    vc_chan = FakeVoiceChannel(guild)
    guild.voice_client = FakeVoiceClient(vc_chan)
    guild.me = type("Me", (), {"voice": type("V", (), {"channel": vc_chan})()})()  # type: ignore[attr-defined]
    bot.guilds[43] = guild

    player = bot.players.get(43)
    await player.enqueue_and_play([_make_queued(1), _make_queued(2)], vc_chan)  # type: ignore[arg-type]

    await player.handle_bot_disconnected()

    assert player.state == PlayerState.PLAYING
    assert player.current is not None and player.current.metadata.title == "Track 1"
    assert len(player.queue) == 1
    assert sources[0].terminated is False

    await bot.players.shutdown_all()
    await bot.drain_tasks()


async def test_real_disconnect_stops_playback_and_clears_queue(
    monkeypatch: pytest.MonkeyPatch,
    bot_config: BotConfig,
    db_manager: DatabaseManager,
) -> None:
    sources: list[FakeSource] = []
    _patch_audio_layer(monkeypatch, sources)

    bot = FakeBot(bot_config, db_manager, FakeResolver())
    guild = FakeGuild(44)
    vc_chan = FakeVoiceChannel(guild)
    guild.voice_client = FakeVoiceClient(vc_chan)
    guild.me = type("Me", (), {"voice": None})()  # type: ignore[attr-defined]
    bot.guilds[44] = guild

    player = bot.players.get(44)
    await player.enqueue_and_play([_make_queued(1), _make_queued(2)], vc_chan)  # type: ignore[arg-type]

    # Simulate moderator kick: bot has no voice state on guild.me
    await player.handle_bot_disconnected()

    assert player.state == PlayerState.IDLE
    assert player.current is None
    assert len(player.queue) == 0
    assert sources[0].terminated is True

    await bot.drain_tasks()


async def test_wait_for_dave_ready_before_play(
    monkeypatch: pytest.MonkeyPatch,
    bot_config: BotConfig,
    db_manager: DatabaseManager,
) -> None:
    sources: list[FakeSource] = []
    _patch_audio_layer(monkeypatch, sources)

    bot = FakeBot(bot_config, db_manager, FakeResolver())
    guild = FakeGuild(45)
    vc_chan = FakeVoiceChannel(guild)
    vc = FakeVoiceClient(vc_chan)

    class FakeConn:
        def __init__(self) -> None:
            self.dave_protocol_version = 1
            self.dave_session = type("DS", (), {"ready": False, "epoch": 1, "status": "pending"})()

        @property
        def can_encrypt(self) -> bool:
            return bool(self.dave_session.ready)

    conn = FakeConn()
    vc._connection = conn  # type: ignore[attr-defined]
    guild.voice_client = vc
    bot.guilds[45] = guild

    player = bot.players.get(45)

    async def flip_ready() -> None:
        await asyncio.sleep(0.08)
        conn.dave_session.ready = True
        conn.dave_session.status = "active"

    flipper = asyncio.create_task(flip_ready())
    started, _ = await player.enqueue_and_play([_make_queued(1)], vc_chan)  # type: ignore[arg-type]
    await flipper

    assert started is True
    assert conn.can_encrypt is True
    assert player.state == PlayerState.PLAYING

    await bot.players.shutdown_all()
    await bot.drain_tasks()


async def test_lavalink_stream_exception_falls_back_to_ffmpeg_and_dedupes_track_end(
    monkeypatch: pytest.MonkeyPatch,
    bot_config: BotConfig,
    db_manager: DatabaseManager,
) -> None:
    sources: list[FakeSource] = []
    _patch_audio_layer(monkeypatch, sources)

    class FakeLavalink:
        available = True

        def __init__(self) -> None:
            self.play_calls = 0

        async def play_track(self, guild_id: int, **kwargs: Any) -> dict[str, Any]:
            del guild_id, kwargs
            self.play_calls += 1
            return {}

        async def stop_player(self, guild_id: int) -> None:
            del guild_id

        def position_seconds(self, guild_id: int) -> float:
            del guild_id
            return 1.5

    import dataclasses

    ll_config = dataclasses.replace(bot_config, audio_backend="lavalink")
    bot = FakeBot(ll_config, db_manager, FakeResolver())
    bot.lavalink = FakeLavalink()  # type: ignore[attr-defined]
    guild = FakeGuild(46)
    vc_chan = FakeVoiceChannel(guild)
    guild.voice_client = FakeVoiceClient(vc_chan)
    bot.guilds[46] = guild

    player = bot.players.get(46)
    q_track = _make_queued(9)
    q_track.metadata.encoded_track = "ENCODED_YT_1"
    started, _ = await player.enqueue_and_play([q_track], vc_chan)  # type: ignore[arg-type]

    assert started is True
    assert player.active_backend == "lavalink"
    assert player._lavalink_active_encoded == "ENCODED_YT_1"
    assert bot.lavalink.play_calls == 1  # type: ignore[attr-defined]

    # Simulate Lavalink TrackExceptionEvent triggering recovery retry
    failed_gen = player._generation
    await player.handle_track_end(failed_gen, had_error=True)

    assert player.state == PlayerState.PLAYING
    assert player.active_backend == "ffmpeg"
    assert player._lavalink_active_encoded is None
    assert len(sources) == 1
    assert bot.lavalink.play_calls == 1  # type: ignore[attr-defined]
    assert q_track.metadata.encoded_track is None

    # Verify Szeckbot._handle_lavalink_event deduplicates paired TrackEndEvent after TrackExceptionEvent
    from szeckbot.bot import Szeckbot

    class FakeLavalinkHost:
        def __init__(self) -> None:
            self.players = bot.players
            self.config = bot.config
            self.scheduled: list[tuple[int, int, bool]] = []

        def schedule_track_end(self, guild_id: int, gen: int, had_error: bool) -> None:
            self.scheduled.append((guild_id, gen, had_error))

        def track_task(self, coro: Any, *, name: str | None = None) -> None:
            del coro, name

    host = FakeLavalinkHost()
    player._active_backend = "lavalink"
    player._lavalink_active_encoded = "ENCODED_YT_2"
    exc_payload = {
        "track": {"encoded": "ENCODED_YT_2"},
        "exception": {"message": "All clients failed"},
    }
    end_payload = {"track": {"encoded": "ENCODED_YT_2"}, "reason": "loadFailed"}

    await Szeckbot._handle_lavalink_event(host, "TrackExceptionEvent", 46, exc_payload)  # type: ignore[arg-type]
    await Szeckbot._handle_lavalink_event(host, "TrackEndEvent", 46, end_payload)  # type: ignore[arg-type]
    assert len(host.scheduled) == 1

    await bot.players.shutdown_all()
    await bot.drain_tasks()


async def test_lavalink_premature_eof_falls_back_to_ffmpeg(
    monkeypatch: pytest.MonkeyPatch,
    bot_config: BotConfig,
    db_manager: DatabaseManager,
) -> None:
    sources: list[FakeSource] = []
    _patch_audio_layer(monkeypatch, sources)

    class FakeLavalink:
        available = True

        def __init__(self) -> None:
            self.play_calls = 0
            self.recorded_failures: list[tuple[str, str]] = []

        async def play_track(self, guild_id: int, **kwargs: Any) -> dict[str, Any]:
            del guild_id, kwargs
            self.play_calls += 1
            return {}

        async def stop_player(self, guild_id: int) -> None:
            del guild_id

        def position_seconds(self, guild_id: int) -> float:
            del guild_id
            return 0.0

        def is_provider_cooled_down(self, provider: str) -> bool:
            del provider
            return False

        def record_provider_failure(self, provider: str, error_message: str = "") -> bool:
            self.recorded_failures.append((provider, error_message))
            return True

        def record_provider_success(self, provider: str) -> None:
            del provider

    import dataclasses

    ll_config = dataclasses.replace(bot_config, audio_backend="lavalink")
    bot = FakeBot(ll_config, db_manager, FakeResolver())
    ll = FakeLavalink()
    bot.lavalink = ll  # type: ignore[attr-defined]
    guild = FakeGuild(47)
    vc_chan = FakeVoiceChannel(guild)
    guild.voice_client = FakeVoiceClient(vc_chan)
    bot.guilds[47] = guild

    player = bot.players.get(47)
    q_track = _make_queued(10, duration=180)
    q_track.metadata.encoded_track = "ENCODED_YT_PREMATURE"
    await player.enqueue_and_play([q_track], vc_chan)  # type: ignore[arg-type]
    assert player.active_backend == "lavalink"

    # Simulate TrackEndEvent arriving 2.9s into a 180s track with had_error=False
    player._track_wall_started = time.monotonic() - 2.9
    await player.handle_track_end(player._generation, had_error=False)

    assert player.state == PlayerState.PLAYING
    assert player.active_backend == "ffmpeg"
    assert len(sources) == 1
    assert q_track.metadata.encoded_track is None
    assert len(ll.recorded_failures) == 1
    assert ll.recorded_failures[0][0] == "youtube"

    await bot.players.shutdown_all()
    await bot.drain_tasks()


async def test_lavalink_cooled_down_provider_routes_straight_to_ffmpeg(
    monkeypatch: pytest.MonkeyPatch,
    bot_config: BotConfig,
    db_manager: DatabaseManager,
) -> None:
    sources: list[FakeSource] = []
    _patch_audio_layer(monkeypatch, sources)

    class FakeLavalink:
        available = True

        def __init__(self) -> None:
            self.play_calls = 0

        async def play_track(self, guild_id: int, **kwargs: Any) -> dict[str, Any]:
            del guild_id, kwargs
            self.play_calls += 1
            return {}

        async def stop_player(self, guild_id: int) -> None:
            del guild_id

        def position_seconds(self, guild_id: int) -> float:
            del guild_id
            return 0.0

        def is_provider_cooled_down(self, provider: str) -> bool:
            return provider == "youtube"

    import dataclasses

    ll_config = dataclasses.replace(bot_config, audio_backend="lavalink")
    bot = FakeBot(ll_config, db_manager, FakeResolver())
    ll = FakeLavalink()
    bot.lavalink = ll  # type: ignore[attr-defined]
    guild = FakeGuild(48)
    vc_chan = FakeVoiceChannel(guild)
    guild.voice_client = FakeVoiceClient(vc_chan)
    bot.guilds[48] = guild

    player = bot.players.get(48)
    q_track = _make_queued(11)
    q_track.metadata.encoded_track = "ENCODED_YT_SKIP"
    started, _ = await player.enqueue_and_play([q_track], vc_chan)  # type: ignore[arg-type]

    assert started is True
    assert player.active_backend == "ffmpeg"
    assert ll.play_calls == 0
    assert len(sources) == 1

    await bot.players.shutdown_all()
    await bot.drain_tasks()


async def test_lavalink_http_bridge_keeps_playback_on_lavalink_when_youtube_plugin_cooled_down(
    monkeypatch: pytest.MonkeyPatch,
    bot_config: BotConfig,
    db_manager: DatabaseManager,
) -> None:
    sources: list[FakeSource] = []
    _patch_audio_layer(monkeypatch, sources)

    class FakeYtDlp:
        def __init__(self) -> None:
            self.calls = 0

        async def resolve_stream(self, track: TrackMetadata) -> TrackMetadata:
            self.calls += 1
            return TrackMetadata(
                track_id=track.track_id,
                title=track.title,
                artist=track.artist,
                webpage_url=track.webpage_url,
                provider=track.provider,
                duration=track.duration,
                stream_url="https://rr1.googlevideo.com/videoplayback?itag=251",
                needs_stream_refresh=False,
            )

    class FakeLoadResult:
        def __init__(self, encoded: str) -> None:
            self.tracks = [type("T", (), {"encoded_track": encoded})()]
            self.error_message = None

    class FakeLavalink:
        available = True

        def __init__(self) -> None:
            self.play_calls = 0
            self.loaded_queries: list[str] = []
            self.success_calls = 0

        async def load_tracks(self, query: str, **kwargs: Any) -> FakeLoadResult:
            del kwargs
            self.loaded_queries.append(query)
            return FakeLoadResult("ENCODED_HTTP_BRIDGE")

        async def play_track(self, guild_id: int, **kwargs: Any) -> dict[str, Any]:
            del guild_id, kwargs
            self.play_calls += 1
            return {}

        async def stop_player(self, guild_id: int) -> None:
            del guild_id

        def position_seconds(self, guild_id: int) -> float:
            del guild_id
            return 15.0

        def is_provider_cooled_down(self, provider: str) -> bool:
            return provider == "youtube"

        def record_provider_success(self, provider: str) -> None:
            del provider
            self.success_calls += 1

    import dataclasses

    ll_config = dataclasses.replace(bot_config, audio_backend="lavalink")
    bot = FakeBot(ll_config, db_manager, FakeResolver())
    ytdlp = FakeYtDlp()
    ll = FakeLavalink()
    bot.ytdlp_provider = ytdlp  # type: ignore[attr-defined]
    bot.lavalink = ll  # type: ignore[attr-defined]
    guild = FakeGuild(49)
    vc_chan = FakeVoiceChannel(guild)
    guild.voice_client = FakeVoiceClient(vc_chan)
    bot.guilds[49] = guild

    player = bot.players.get(49)
    q_track = _make_queued(12, duration=180)
    q_track.metadata.encoded_track = "ENCODED_YT_BROKEN"
    started, _ = await player.enqueue_and_play([q_track], vc_chan)  # type: ignore[arg-type]

    assert started is True
    assert player.active_backend == "lavalink"
    assert player._lavalink_used_http_bridge is True
    assert player._lavalink_active_encoded == "ENCODED_HTTP_BRIDGE"
    assert ytdlp.calls == 1
    assert ll.loaded_queries == ["https://rr1.googlevideo.com/videoplayback?itag=251"]
    assert ll.play_calls == 1
    assert len(sources) == 0

    # Normal completion of a bridged track must NOT clear native YouTube cooldown
    player._track_wall_started = time.monotonic() - 180.0
    await player.handle_track_end(player._generation, had_error=False)
    assert ll.success_calls == 0

    await bot.players.shutdown_all()
    await bot.drain_tasks()


async def test_lavalink_event_uri_fallback_and_late_exception_and_dedup() -> None:
    from types import SimpleNamespace

    from szeckbot.bot import Szeckbot

    scheduled: list[tuple[int, int, bool]] = []
    recorded_failures: list[tuple[str, str]] = []

    class _StubPlayers:
        def __init__(self, player: Any) -> None:
            self._player = player

        def get(self, guild_id: int) -> Any:
            del guild_id
            return self._player

    class _StubLavalink:
        def record_provider_failure(self, provider: str, msg: str = "") -> bool:
            recorded_failures.append((provider, msg))
            return True

    def _make_stub_bot(player: Any) -> Any:
        bot = SimpleNamespace(
            players=_StubPlayers(player),
            lavalink=_StubLavalink(),
            config=SimpleNamespace(alert_webhook_url=""),
            _lavalink_event_matches_player=Szeckbot._lavalink_event_matches_player,
        )
        bot._record_lavalink_exception = lambda gid, p, g, pay: Szeckbot._record_lavalink_exception(
            bot, gid, p, g, pay
        )
        bot.schedule_track_end = lambda gid, g, err: scheduled.append((gid, g, err))
        return bot

    # 1. Mismatched encoded string with matching URI still advances (and duplicate end is ignored)
    track = _make_queued(20, duration=180)
    track.metadata.stream_url = "https://rr1.googlevideo.com/videoplayback?id=abc"
    player = SimpleNamespace(
        active_backend="lavalink",
        _generation=7,
        _lavalink_active_encoded="ORIG_ENC",
        _lavalink_ended_encoded=None,
        _lavalink_ended_gen=None,
        _lavalink_exception_gen=None,
        _lavalink_used_http_bridge=False,
        intentional_disconnect=False,
        state=PlayerState.PLAYING,
        current=track,
    )
    bot = _make_stub_bot(player)
    payload_end = {
        "reason": "finished",
        "track": {
            "encoded": "REENCODED_BY_LAVALINK",
            "info": {"uri": track.metadata.stream_url, "identifier": "other"},
        },
    }
    await Szeckbot._handle_lavalink_event(bot, "TrackEndEvent", 99, payload_end)
    assert scheduled == [(99, 7, False)]

    # Duplicate TrackEndEvent for same gen must not double-advance
    await Szeckbot._handle_lavalink_event(bot, "TrackEndEvent", 99, payload_end)
    assert len(scheduled) == 1

    # 2. Late TrackExceptionEvent arriving after TrackEndEvent cleared active_encoded still records cooldown
    scheduled.clear()
    recorded_failures.clear()
    player2 = SimpleNamespace(
        active_backend="lavalink",
        _generation=8,
        _lavalink_active_encoded="YT_ENC",
        _lavalink_ended_encoded=None,
        _lavalink_ended_gen=None,
        _lavalink_exception_gen=None,
        _lavalink_used_http_bridge=False,
        intentional_disconnect=False,
        state=PlayerState.PLAYING,
        current=_make_queued(21, duration=180),
    )
    bot2 = _make_stub_bot(player2)
    await Szeckbot._handle_lavalink_event(
        bot2,
        "TrackEndEvent",
        99,
        {"reason": "loadFailed", "track": {"encoded": "YT_ENC", "info": {}}},
    )
    await Szeckbot._handle_lavalink_event(
        bot2,
        "TrackExceptionEvent",
        99,
        {
            "track": {"encoded": "YT_ENC", "info": {}},
            "exception": {"message": "All clients failed to load the item"},
        },
    )
    assert scheduled == [(99, 8, True)]
    assert len(recorded_failures) == 1
    assert "All clients failed" in recorded_failures[0][1]

    # 3. Fatal WebSocketClosedEvent triggers recovery once
    scheduled.clear()
    player3 = SimpleNamespace(
        active_backend="lavalink",
        _generation=9,
        _lavalink_active_encoded="WS_ENC",
        _lavalink_ended_encoded=None,
        _lavalink_ended_gen=None,
        _lavalink_exception_gen=None,
        _lavalink_used_http_bridge=True,
        intentional_disconnect=False,
        state=PlayerState.PLAYING,
        current=_make_queued(22, duration=180),
    )
    bot3 = _make_stub_bot(player3)
    await Szeckbot._handle_lavalink_event(
        bot3,
        "WebSocketClosedEvent",
        99,
        {"code": 4006, "byRemote": True, "reason": "Session is no longer valid."},
    )
    assert scheduled == [(99, 9, True)]


async def test_spotify_metadata_track_routes_via_bridge_or_search_without_lavasrc(
    monkeypatch: pytest.MonkeyPatch,
    bot_config: BotConfig,
    db_manager: DatabaseManager,
) -> None:
    import dataclasses

    sources: list[FakeSource] = []
    _patch_audio_layer(monkeypatch, sources)

    class FakeLoadResult:
        def __init__(self, encoded: str) -> None:
            self.tracks = [
                type("T", (), {"encoded_track": encoded, "isrc": None, "thumbnail_url": None})()
            ]
            self.error_message = None

    class FakeLavalink:
        available = True

        def __init__(self, *, yt_cooled_down: bool) -> None:
            self.yt_cooled_down = yt_cooled_down
            self.loaded_queries: list[str] = []
            self.play_calls = 0

        def supports_source(self, source_name: str) -> bool | None:
            return source_name in {"youtube", "soundcloud", "http"}

        def is_provider_cooled_down(self, provider: str) -> bool:
            return self.yt_cooled_down and provider == "youtube"

        async def load_tracks(self, query: str, **kwargs: Any) -> FakeLoadResult:
            del kwargs
            self.loaded_queries.append(query)
            return FakeLoadResult("ENCODED_SPOTIFY_RESOLVED")

        async def play_track(self, guild_id: int, **kwargs: Any) -> dict[str, Any]:
            del guild_id, kwargs
            self.play_calls += 1
            return {}

        async def stop_player(self, guild_id: int) -> None:
            del guild_id

        def position_seconds(self, guild_id: int) -> float:
            del guild_id
            return 0.0

    class MetaResolver:
        def __init__(self) -> None:
            self.calls = 0

        async def ensure_stream_ready(self, track: TrackMetadata, **kwargs: Any) -> TrackMetadata:
            del kwargs
            self.calls += 1
            return TrackMetadata(
                track_id="youtube:yt123",
                title=track.title,
                artist=track.artist,
                webpage_url="https://www.youtube.com/watch?v=yt123",
                provider="youtube",
                duration=track.duration,
                stream_url="https://rr1.googlevideo.com/videoplayback?id=yt123",
                needs_stream_refresh=False,
            )

    class FailIfRawYtDlp:
        async def resolve_stream(self, track: TrackMetadata) -> TrackMetadata:
            raise AssertionError(
                f"Should use media_resolver for metadata-only track, got {track.webpage_url}"
            )

    def _spotify_track() -> QueuedTrack:
        return QueuedTrack(
            metadata=TrackMetadata(
                track_id="spotify:500lbs",
                title="500lbs",
                artist="Lil Tecca",
                webpage_url="https://open.spotify.com/track/500lbs",
                provider="spotify",
                duration=143,
                search_query="Lil Tecca - 500lbs",
            ),
            requester_id=1,
            requester_name="Tester",
            request_channel_id=10,
        )

    ll_config = dataclasses.replace(bot_config, audio_backend="lavalink")

    # Case 1: YouTube cooled down -> routes directly through media_resolver -> HTTP bridge (never raw Spotify URL, never FFmpeg)
    resolver1 = MetaResolver()
    bot1 = FakeBot(ll_config, db_manager, resolver1)
    bot1.ytdlp_provider = FailIfRawYtDlp()  # type: ignore[attr-defined]
    ll1 = FakeLavalink(yt_cooled_down=True)
    bot1.lavalink = ll1  # type: ignore[attr-defined]
    guild1 = FakeGuild(51)
    chan1 = FakeVoiceChannel(guild1)
    guild1.voice_client = FakeVoiceClient(chan1)
    bot1.guilds[51] = guild1
    player1 = bot1.players.get(51)
    started1, _ = await player1.enqueue_and_play([_spotify_track()], chan1)  # type: ignore[arg-type]
    assert started1 is True
    assert player1.active_backend == "lavalink"
    assert player1._lavalink_used_http_bridge is True
    assert resolver1.calls == 1
    assert ll1.loaded_queries == ["https://rr1.googlevideo.com/videoplayback?id=yt123"]
    assert len(sources) == 0
    await bot1.players.shutdown_all()
    await bot1.drain_tasks()

    # Case 2: YouTube healthy -> searches Lavalink with artist/title instead of raw open.spotify.com URL
    resolver2 = MetaResolver()
    bot2 = FakeBot(ll_config, db_manager, resolver2)
    bot2.ytdlp_provider = FailIfRawYtDlp()  # type: ignore[attr-defined]
    ll2 = FakeLavalink(yt_cooled_down=False)
    bot2.lavalink = ll2  # type: ignore[attr-defined]
    guild2 = FakeGuild(52)
    chan2 = FakeVoiceChannel(guild2)
    guild2.voice_client = FakeVoiceClient(chan2)
    bot2.guilds[52] = guild2
    player2 = bot2.players.get(52)
    started2, _ = await player2.enqueue_and_play([_spotify_track()], chan2)  # type: ignore[arg-type]
    assert started2 is True
    assert player2.active_backend == "lavalink"
    assert player2._lavalink_used_http_bridge is False
    assert ll2.loaded_queries == ["Lil Tecca - 500lbs"]
    assert len(sources) == 0
    await bot2.players.shutdown_all()
    await bot2.drain_tasks()


async def test_lavalink_http_bridge_403_cooldown_and_sticky_ffmpeg_prevents_reconnect_flap(
    monkeypatch: pytest.MonkeyPatch,
    bot_config: BotConfig,
    db_manager: DatabaseManager,
) -> None:
    import dataclasses
    from types import SimpleNamespace

    from szeckbot.audio.lavalink import LavalinkManager
    from szeckbot.bot import Szeckbot

    sources: list[FakeSource] = []
    _patch_audio_layer(monkeypatch, sources)

    # 1. HTTP 403 immediately trips http_bridge cooldown without clearing/touching native keys.
    mgr = LavalinkManager(raw_nodes=("http://127.0.0.1:2333:pw",))
    assert mgr.is_http_bridge_cooled_down() is False
    tripped = mgr.record_http_bridge_failure("Something went wrong (Status code 403)")
    assert tripped is True
    assert mgr.is_http_bridge_cooled_down() is True
    assert "http_bridge" in mgr.provider_cooldowns()
    assert mgr.clear_provider_cooldown("http_bridge") == ["http_bridge"]
    assert mgr.is_http_bridge_cooled_down() is False

    # 2. Bot exception handler routes bridge TrackExceptionEvent to record_http_bridge_failure.
    bridge_fails: list[str] = []
    native_fails: list[tuple[str, str]] = []
    stub_player = SimpleNamespace(
        _lavalink_used_http_bridge=True,
        _lavalink_exception_gen=None,
        current=_make_queued(30, duration=180),
    )
    stub_bot = SimpleNamespace(
        lavalink=SimpleNamespace(
            record_http_bridge_failure=lambda msg: bridge_fails.append(msg) or True,
            record_provider_failure=lambda p, m="": native_fails.append((p, m)) or True,
        ),
        config=SimpleNamespace(alert_webhook_url=""),
    )
    Szeckbot._record_lavalink_exception(
        stub_bot,
        77,
        stub_player,
        1,
        {"exception": {"message": "Status code 403"}},
    )
    assert bridge_fails == ["Status code 403"]
    assert native_fails == []

    # 3. After Lavalink HTTP-bridge fallback pins FFmpeg, next track & skip stay on FFmpeg (no flap).
    class FailingBridgeLavalink:
        available = True

        def __init__(self) -> None:
            self.load_calls = 0
            self.play_calls = 0
            self.bridge_cooled = False

        def is_provider_cooled_down(self, provider: str) -> bool:
            return provider == "youtube"

        def is_http_bridge_cooled_down(self) -> bool:
            return self.bridge_cooled

        def record_http_bridge_failure(self, msg: str = "") -> bool:
            if "403" in msg:
                self.bridge_cooled = True
                return True
            return False

        async def load_tracks(self, query: str, **kwargs: Any) -> Any:
            del query, kwargs
            self.load_calls += 1
            return SimpleNamespace(tracks=[], error_message="Status code 403")

        async def play_track(self, guild_id: int, **kwargs: Any) -> dict[str, Any]:
            del guild_id, kwargs
            self.play_calls += 1
            return {}

        async def stop_player(self, guild_id: int) -> None:
            del guild_id

        def position_seconds(self, guild_id: int) -> float:
            del guild_id
            return 0.0

    class HeaderYtDlp:
        async def resolve_stream(self, track: TrackMetadata) -> TrackMetadata:
            return TrackMetadata(
                track_id=track.track_id,
                title=track.title,
                artist=track.artist,
                webpage_url=track.webpage_url,
                provider=track.provider,
                duration=track.duration,
                stream_url="https://rr1.googlevideo.com/videoplayback?itag=251",
                stream_expires_at=time.monotonic() + 3600.0,
                needs_stream_refresh=False,
                http_headers={"User-Agent": "SzeckbotTest/1.0"},
            )

    ll_config = dataclasses.replace(bot_config, audio_backend="lavalink")
    bot = FakeBot(ll_config, db_manager, FakeResolver())
    ll = FailingBridgeLavalink()
    bot.lavalink = ll  # type: ignore[attr-defined]
    bot.ytdlp_provider = HeaderYtDlp()  # type: ignore[attr-defined]

    guild = FakeGuild(77)
    vc_chan = FakeVoiceChannel(guild)
    guild.voice_client = FakeVoiceClient(vc_chan)
    bot.guilds[77] = guild

    player = bot.players.get(77)
    t1 = _make_queued(31, duration=180)
    t2 = _make_queued(32, duration=180)
    started, _ = await player.enqueue_and_play([t1, t2], vc_chan)  # type: ignore[arg-type]
    assert started is True
    assert player.active_backend == "ffmpeg"
    assert player._is_ffmpeg_sticky() is True
    assert ll.bridge_cooled is True
    assert ll.load_calls == 1

    # Advancing to t2 stays sticky on FFmpeg and NEVER calls Lavalink load_tracks again.
    await player.skip()
    assert player.active_backend == "ffmpeg"
    assert ll.load_calls == 1
    assert ll.play_calls == 0

    # Disconnect clears sticky pin cleanly so the next session can use Lavalink again.
    await player.stop(disconnect=True)
    assert player._is_ffmpeg_sticky() is False

    await bot.players.shutdown_all()
    await bot.drain_tasks()


async def test_preresolve_warms_spotify_and_caches_http_bridge_encoded_track(
    monkeypatch: pytest.MonkeyPatch,
    bot_config: BotConfig,
    db_manager: DatabaseManager,
) -> None:
    import dataclasses
    from types import SimpleNamespace

    sources: list[FakeSource] = []
    _patch_audio_layer(monkeypatch, sources)

    class MetaResolver:
        def __init__(self) -> None:
            self.calls = 0

        async def ensure_stream_ready(self, track: TrackMetadata, **kwargs: Any) -> TrackMetadata:
            del kwargs
            self.calls += 1
            return TrackMetadata(
                track_id="youtube:fwu123",
                title=track.title,
                artist=track.artist,
                webpage_url="https://www.youtube.com/watch?v=fwu123",
                provider="youtube",
                duration=track.duration,
                stream_url="https://rr2.googlevideo.com/videoplayback?id=fwu123",
                stream_expires_at=time.monotonic() + 3600.0,
                needs_stream_refresh=False,
                http_headers={"User-Agent": "SzeckbotTest/1.0"},
            )

    class FailIfYtDlpCalled:
        async def resolve_stream(self, track: TrackMetadata) -> TrackMetadata:
            raise AssertionError(f"Unexpected yt-dlp re-extraction for {track.track_id}")

    class BridgeLavalink:
        available = True

        def __init__(self) -> None:
            self.loaded_queries: list[str] = []
            self.play_calls: list[str] = []

        def supports_source(self, source_name: str) -> bool | None:
            return source_name in {"youtube", "soundcloud", "http"}

        def is_provider_cooled_down(self, provider: str) -> bool:
            return provider == "youtube"

        def is_http_bridge_cooled_down(self) -> bool:
            return False

        async def load_tracks(self, query: str, **kwargs: Any) -> Any:
            del kwargs
            self.loaded_queries.append(query)
            return SimpleNamespace(
                tracks=[SimpleNamespace(encoded_track="PRELOADED_BRIDGE_ENC")],
                error_message=None,
            )

        async def play_track(self, guild_id: int, **kwargs: Any) -> dict[str, Any]:
            del guild_id
            self.play_calls.append(str(kwargs.get("encoded_track") or ""))
            return {}

        async def stop_player(self, guild_id: int) -> None:
            del guild_id

        def position_seconds(self, guild_id: int) -> float:
            del guild_id
            return 0.0

    ll_config = dataclasses.replace(bot_config, audio_backend="lavalink")
    resolver = MetaResolver()
    bot = FakeBot(ll_config, db_manager, resolver)
    ll = BridgeLavalink()
    bot.lavalink = ll  # type: ignore[attr-defined]
    bot.ytdlp_provider = FailIfYtDlpCalled()  # type: ignore[attr-defined]

    guild = FakeGuild(88)
    vc_chan = FakeVoiceChannel(guild)
    guild.voice_client = FakeVoiceClient(vc_chan)
    bot.guilds[88] = guild

    player = bot.players.get(88)
    player._active_backend = "lavalink"

    spotify_next = QueuedTrack(
        metadata=TrackMetadata(
            track_id="spotify:fwu",
            title="FWU",
            artist="Don Toliver",
            webpage_url="https://open.spotify.com/track/fwu",
            provider="spotify",
            duration=180,
            search_query="Don Toliver - FWU",
        ),
        requester_id=1,
        requester_name="Tester",
        request_channel_id=10,
    )
    player.queue.add(spotify_next)
    player.schedule_preresolve()
    assert player._pre_resolve_task is not None
    await player._pre_resolve_task

    assert resolver.calls == 1
    assert ll.loaded_queries == ["https://rr2.googlevideo.com/videoplayback?id=fwu123"]
    assert spotify_next.metadata.track_id == "youtube:fwu123"
    assert player._preresolved_bridge_encoded["youtube:fwu123"] == (
        "https://rr2.googlevideo.com/videoplayback?id=fwu123",
        "PRELOADED_BRIDGE_ENC",
    )

    # Playing the pre-resolved Spotify track hits BOTH the fresh URL and cached bridge encoded track.
    encoded, resolved = await player._load_lavalink_http_bridge(ll, spotify_next)
    assert encoded == "PRELOADED_BRIDGE_ENC"
    assert resolved.track_id == "youtube:fwu123"
    assert resolver.calls == 1
    assert len(ll.loaded_queries) == 1

    await bot.players.shutdown_all()
    await bot.drain_tasks()


async def test_http_bridge_error_fallback_reuses_fresh_url_with_headers(
    monkeypatch: pytest.MonkeyPatch,
    bot_config: BotConfig,
    db_manager: DatabaseManager,
) -> None:
    import dataclasses

    sources: list[FakeSource] = []
    _patch_audio_layer(monkeypatch, sources)

    seen_inputs: list[tuple[str | None, bool, dict[str, str]]] = []

    class PreservingResolver:
        async def ensure_stream_ready(self, track: TrackMetadata, **kwargs: Any) -> TrackMetadata:
            del kwargs
            seen_inputs.append(
                (track.stream_url, track.needs_stream_refresh, dict(track.http_headers))
            )
            return track

    ll_config = dataclasses.replace(bot_config, audio_backend="lavalink")
    bot = FakeBot(ll_config, db_manager, PreservingResolver())
    guild = FakeGuild(91)
    vc_chan = FakeVoiceChannel(guild)
    guild.voice_client = FakeVoiceClient(vc_chan)
    bot.guilds[91] = guild

    player = bot.players.get(91)
    q_track = _make_queued(91, duration=180)
    q_track.metadata.stream_url = "https://rr3.googlevideo.com/videoplayback?id=keepme"
    q_track.metadata.stream_expires_at = time.monotonic() + 3600.0
    q_track.metadata.needs_stream_refresh = False
    q_track.metadata.http_headers = {"User-Agent": "SzeckbotTest/1.0"}

    player.current = q_track
    player._active_backend = "lavalink"
    player._lavalink_used_http_bridge = True
    player._preresolved_bridge_encoded[q_track.metadata.track_id] = (
        q_track.metadata.stream_url,
        "BAD_BRIDGE_ENC",
    )
    player._track_wall_started = time.monotonic()
    player.transition(PlayerState.LOADING)
    player.transition(PlayerState.PLAYING)

    await player.handle_track_end(player._generation, had_error=True)

    assert player.active_backend == "ffmpeg"
    assert player._is_ffmpeg_sticky() is True
    assert q_track.metadata.track_id not in player._preresolved_bridge_encoded
    assert seen_inputs == [
        (
            "https://rr3.googlevideo.com/videoplayback?id=keepme",
            False,
            {"User-Agent": "SzeckbotTest/1.0"},
        )
    ]
    assert q_track.metadata.stream_url == "https://rr3.googlevideo.com/videoplayback?id=keepme"
    assert q_track.metadata.needs_stream_refresh is False
    assert len(sources) == 1

    await bot.players.shutdown_all()
    await bot.drain_tasks()
