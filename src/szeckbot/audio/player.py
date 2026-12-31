"""Per-guild async audio player with explicit locking, DAVE voice lifecycle, recovery, and timers."""

from __future__ import annotations

import asyncio
import contextlib
import inspect
import logging
import math
import time
from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING, Any, cast

import discord

from szeckbot.audio.backend import select_backend_for_profile
from szeckbot.audio.crossfade import CrossfadeAudioSource
from szeckbot.audio.ducking import VoiceDuckingController
from szeckbot.audio.ffmpeg import (
    ManagedFFmpegAudio,
    build_ffmpeg_options,
    can_passthrough_opus,
    ensure_windows_high_res_timer,
)
from szeckbot.audio.filters import FILTER_PRESETS, FilterProfile
from szeckbot.audio.lavalink import LavalinkVoiceClient
from szeckbot.audio.player_lastfm import LastFmMixin
from szeckbot.audio.player_listenbrainz import ListenBrainzMixin
from szeckbot.audio.player_voice import VoiceDiagnosticsMixin
from szeckbot.audio.queue import GuildQueue, LoopMode, QueuedTrack
from szeckbot.audio.state import ALLOWED_TRANSITIONS, PlayerState, PlayerStateError
from szeckbot.db.models import GuildSettings
from szeckbot.providers.models import TrackMetadata
from szeckbot.providers.sponsorblock import extract_youtube_video_id
from szeckbot.utils.permissions import compute_vote_skip_threshold, prune_vote_skips

if TYPE_CHECKING:
    from szeckbot.bot import Szeckbot
    from szeckbot.diagnostics import OperationalMetrics

logger = logging.getLogger(__name__)

PanelCallback = Callable[[int], Awaitable[None]]

_ORIGINAL_PCM_VOLUME_TRANSFORMER = discord.PCMVolumeTransformer

_ZERO_PCM_FRAME = b"\x00" * discord.opus.Encoder.FRAME_SIZE


class FastPCMVolumeTransformer(discord.PCMVolumeTransformer):
    """Zero-copy passthrough at 100% volume and zero-CPU silence at 0% volume."""

    def read(self) -> bytes:
        if self._volume == 1.0:
            return cast(bytes, self.original.read())
        if self._volume == 0.0:
            raw = self.original.read()
            if not raw:
                return b""
            return _ZERO_PCM_FRAME if len(raw) == len(_ZERO_PCM_FRAME) else bytes(len(raw))
        return super().read()


class _NoopAudioSource(discord.AudioSource):
    """Placeholder substituted during crossfade deck handoff so vc.stop() leaves outgoing alive."""

    def read(self) -> bytes:
        return b""

    def cleanup(self) -> None:
        return None


def _create_volume_transformer(
    source: discord.AudioSource,
    volume: float,
) -> discord.PCMVolumeTransformer:
    if discord.PCMVolumeTransformer is _ORIGINAL_PCM_VOLUME_TRANSFORMER:
        return FastPCMVolumeTransformer(source, volume=volume)
    return discord.PCMVolumeTransformer(source, volume=volume)


async def _call_ensure_stream_ready(
    resolver: Any,
    track: TrackMetadata,
    *,
    guild_id: int | None = None,
    force_ffmpeg: bool = False,
    enabled_sources_csv: str = "",
    disabled_sources_csv: str = "",
) -> TrackMetadata:
    fn = resolver.ensure_stream_ready
    params = inspect.signature(fn).parameters
    accepts_var_kw = any(p.kind is inspect.Parameter.VAR_KEYWORD for p in params.values())
    kwargs: dict[str, Any] = {}
    if accepts_var_kw or "guild_id" in params:
        kwargs["guild_id"] = guild_id
    if accepts_var_kw or "force_ffmpeg" in params:
        kwargs["force_ffmpeg"] = force_ffmpeg
    if accepts_var_kw or "enabled_sources_csv" in params:
        kwargs["enabled_sources_csv"] = enabled_sources_csv
    if accepts_var_kw or "disabled_sources_csv" in params:
        kwargs["disabled_sources_csv"] = disabled_sources_csv
    return cast("TrackMetadata", await fn(track, **kwargs))


_MAX_SESSION_LOG = 50
_MAX_TRACK_RECOVERIES = 3
_RECOVERY_RESET_SECONDS = 30.0

_AUDIO_PACING_PATCH_ATTR = "_szeckbot_pacing_patched"


def install_audio_player_pacing_patch() -> bool:
    """Idempotently patch discord.player.AudioPlayer._do_run to eliminate 40ms start offset and UDP burst stalls."""
    try:
        import discord.player as dplayer
        from discord.enums import SpeakingState
    except Exception:
        return False

    audio_player_cls = getattr(dplayer, "AudioPlayer", None)
    if audio_player_cls is None:
        return False
    if getattr(audio_player_cls, _AUDIO_PACING_PATCH_ATTR, False):
        return True

    def _patched_do_run(self: Any) -> None:
        self.loops = 0
        self._start = time.perf_counter()
        client = self.client
        play_audio = client.send_audio_packet
        self._speak(SpeakingState.voice)

        while not self._end.is_set():
            if not self._resumed.is_set():
                self.send_silence()
                self._resumed.wait()
                self.loops = 0
                self._start = time.perf_counter()
                continue

            data = self.source.read()
            if not data:
                if self._current_error is None:
                    source_error = getattr(self.source, "_current_error", None)
                    if source_error:
                        self._current_error = source_error
                self.stop()
                break

            if not client.is_connected():
                connected = client.wait_until_connected(client.timeout)
                if self._end.is_set() or not connected:
                    return
                self._speak(SpeakingState.voice)
                self.loops = 0
                self._start = time.perf_counter()

            play_audio(data, encode=not self.source.is_opus())
            self.loops += 1
            next_time = self._start + self.DELAY * self.loops
            now = time.perf_counter()
            remaining = next_time - now
            if remaining < -0.04:
                # Re-anchor cadence after a stall rather than bursting queued frames in <1ms.
                self._start = now - self.DELAY * self.loops
                remaining = 0.0
            if remaining > 0.0:
                time.sleep(remaining)

        if client.is_connected():
            self.send_silence()

    audio_player_cls._do_run = _patched_do_run
    setattr(audio_player_cls, _AUDIO_PACING_PATCH_ATTR, True)
    logger.debug("Installed jitter-free AudioPlayer pacing patch")
    return True


class GuildPlayer(LastFmMixin, ListenBrainzMixin, VoiceDiagnosticsMixin):
    """Isolated per-guild playback controller guarded by an async lock."""

    def __init__(self, bot: Szeckbot, guild_id: int, *, bot_index: int = 0) -> None:
        self.bot: Szeckbot = bot
        self.guild_id = guild_id
        self.assigned_bot_index = bot_index
        self.last_activity_at: float = time.monotonic()
        self.lock = asyncio.Lock()
        self.state: PlayerState = PlayerState.IDLE
        self.queue = GuildQueue()
        self.current: QueuedTrack | None = None
        self.loop_mode: LoopMode = LoopMode.OFF
        self.volume: int = 80
        self.filter_profile: FilterProfile = FILTER_PRESETS["off"]
        self.autoplay: bool = False
        self.vote_skips: set[int] = set()
        self.last_text_channel_id: int | None = None
        self.intentional_disconnect: bool = False
        self.sleep_deadline: float | None = None
        self.sleep_after_current: bool = False
        self.session_tracks_played: int = 0
        self.session_started_at: float | None = None
        self.session_listeners: set[int] = set()
        self.session_log: list[dict[str, Any]] = []
        self.last_session_recap: dict[str, Any] | None = None
        self.inline_lyrics_enabled: bool = False
        self.inline_lyrics_result: Any = None
        self.inline_lyrics_track_id: str | None = None
        self.lockdown_until: float | None = None

        self._volume_loaded: bool = False
        self._active_source: ManagedFFmpegAudio | CrossfadeAudioSource | None = None
        self._transformer: discord.PCMVolumeTransformer | None = None
        self._generation: int = 0
        self._consecutive_failures: int = 0
        self._base_position: float = 0.0
        self._started_monotonic: float | None = None
        self._track_wall_started: float | None = None
        self._lastfm_play_key: str | None = None
        self._lastfm_started_unix: int | None = None
        self._lastfm_scrobbled: bool = True
        self._pending_filter_reapply: bool = False
        self._active_backend: str = "ffmpeg"
        self._active_opus_passthrough: bool = False
        self._current_history_id: int | None = None
        self._voice_generation: int = 0
        self._sleep_generation: int = 0
        self._lavalink_active_encoded: str | None = None
        self._lavalink_active_provider: str | None = None
        self._lavalink_ended_encoded: str | None = None
        self._lavalink_ended_gen: int | None = None
        self._lavalink_exception_gen: int | None = None
        self._lavalink_used_http_bridge: bool = False

        self._pre_resolve_task: asyncio.Task[None] | None = None
        self._inactivity_task: asyncio.Task[None] | None = None
        self._sleep_task: asyncio.Task[None] | None = None
        self._panel_task: asyncio.Task[None] | None = None
        self._sponsor_task: asyncio.Task[None] | None = None
        self._lavalink_watchdog_task: asyncio.Task[None] | None = None
        self._last_panel_update: float = 0.0
        self._preresolve_retry_after: dict[str, float] = {}
        self._preresolved_bridge_encoded: dict[str, tuple[str, str]] = {}
        self._sticky_ffmpeg_until: float = 0.0
        self._panel_tick_count: int = 0
        self._auto_paused_empty_vc: bool = False
        self.ducking = VoiceDuckingController(enabled=False, duck_pct=20)
        self._pinned_cache_entry: tuple[str, str] | None = None
        self._cache_inflight_keys: set[str] = set()

    @property
    def voice_ducking_active(self) -> bool:
        return bool(self.ducking.enabled and self.ducking.is_ducked)

    def notify_speakers(self, speaker_count: int) -> int:
        """Feed active voice-receive speaker count into the hysteresis ducking controller."""
        mult = self.ducking.update_speakers(speaker_count)
        effective = max(0, min(200, round(self.volume * mult)))
        if self._transformer is not None:
            self._transformer.volume = effective / 100.0
        return effective

    @property
    def is_locked_down(self) -> bool:
        if self.lockdown_until is None:
            return False
        if time.monotonic() >= self.lockdown_until:
            self.lockdown_until = None
            return False
        return True

    @property
    def lockdown_remaining_seconds(self) -> int:
        if not self.is_locked_down or self.lockdown_until is None:
            return 0
        return max(0, int(self.lockdown_until - time.monotonic()))

    def set_lockdown(self, minutes: int) -> int:
        clamped = max(1, min(1440, int(minutes)))
        self.lockdown_until = time.monotonic() + (clamped * 60.0)
        return clamped

    def clear_lockdown(self) -> None:
        self.lockdown_until = None

    @property
    def bot_index(self) -> int:
        return self.assigned_bot_index

    @property
    def active_backend(self) -> str:
        return self._active_backend

    @property
    def opus_passthrough_active(self) -> bool:
        return self._active_opus_passthrough

    def snapshot_session_recap(self, *, reason: str = "Session ended") -> dict[str, Any]:
        """Return an immutable snapshot of the current/last session for recap cards."""
        entries = [dict(e) for e in self.session_log]
        last_title = (
            entries[-1]["title"]
            if entries
            else (self.current.metadata.title if self.current else None)
        )
        duration_s = (
            max(0.0, time.monotonic() - self.session_started_at)
            if self.session_started_at is not None
            else 0.0
        )
        return {
            "tracks_played": self.session_tracks_played,
            "skipped_count": sum(1 for e in entries if e.get("status") == "skipped"),
            "listener_count": len(self.session_listeners),
            "duration_seconds": int(duration_s),
            "last_title": last_title,
            "entries": entries,
            "reason": reason,
        }

    def _lavalink_manager(self) -> Any:
        if self.assigned_bot_index != 0:
            return None
        manager = getattr(self.bot, "lavalink", None)
        if manager is not None and getattr(manager, "available", False):
            return manager
        return None

    def _preferred_backend(self) -> str:
        cfg = getattr(self.bot, "config", None)
        raw = str(getattr(cfg, "audio_backend", "ffmpeg") or "ffmpeg").lower()
        return raw if raw in {"ffmpeg", "lavalink", "auto"} else "ffmpeg"

    def _resolve_backend_decision(
        self,
        profile: FilterProfile | None = None,
        *,
        fade_in_seconds: float = 0.0,
    ) -> Any:
        pref = self._preferred_backend()
        ll_ready = self._lavalink_manager() is not None
        return select_backend_for_profile(
            pref,  # type: ignore[arg-type]
            profile or self.filter_profile,
            lavalink_available=ll_ready,
            fade_in_seconds=fade_in_seconds,
        )

    def _is_ffmpeg_sticky(self) -> bool:
        until = float(getattr(self, "_sticky_ffmpeg_until", 0.0) or 0.0)
        return until > time.monotonic()

    def _pin_ffmpeg_session(self, reason: str, *, duration_seconds: float = 600.0) -> None:
        now = time.monotonic()
        existing = float(getattr(self, "_sticky_ffmpeg_until", 0.0) or 0.0)
        new_until = now + max(60.0, duration_seconds)
        if new_until > existing:
            self._sticky_ffmpeg_until = new_until
        if existing <= now:
            logger.info(
                "Keeping guild on FFmpeg voice backend for %.0fs (%s) to avoid voice reconnects.",
                max(60.0, duration_seconds),
                reason,
                extra={"guild_id": self.guild_id},
            )

    def _clear_ffmpeg_sticky(self) -> None:
        self._sticky_ffmpeg_until = 0.0

    @staticmethod
    def _is_stream_url_fresh(meta: TrackMetadata) -> bool:
        if not meta.stream_url or meta.needs_stream_refresh:
            return False
        exp = getattr(meta, "stream_expires_at", None)
        if exp is None:
            return True
        return float(exp) > time.monotonic() + 90.0

    def _touch_activity(self) -> None:
        self.last_activity_at = time.monotonic()

    def _metrics(self) -> OperationalMetrics | None:
        return getattr(self.bot, "metrics", None)

    def transition(self, next_state: PlayerState) -> None:
        allowed = ALLOWED_TRANSITIONS[self.state]
        if next_state not in allowed:
            raise PlayerStateError(f"Illegal transition {self.state.value} -> {next_state.value}")
        self.state = next_state

    def playback_position(self) -> float:
        """Return accurate elapsed playback position in seconds."""
        if self.current is None:
            return 0.0
        if self._active_backend == "lavalink":
            ll = self._lavalink_manager()
            if ll is not None:
                elapsed = float(ll.position_seconds(self.guild_id))
            else:
                elapsed = self._base_position
        else:
            elapsed = self._base_position
            if self.state == PlayerState.PLAYING and self._started_monotonic is not None:
                wall_delta = max(0.0, time.monotonic() - self._started_monotonic)
                elapsed += wall_delta * self.filter_profile.effective_speed
        if self.current.metadata.duration:
            return min(float(self.current.metadata.duration), elapsed)
        return elapsed

    async def sync_defaults(self) -> GuildSettings:
        settings = await self.bot.settings_repo.get_settings(self.guild_id)
        self.queue.set_fair_queue(bool(settings.fair_queue))
        if not self._volume_loaded:
            self.volume = max(0, min(200, settings.default_volume))
            self.autoplay = settings.autoplay_default
            if settings.loudnorm and not self.filter_profile.loudnorm:
                self.filter_profile = self.filter_profile.with_loudnorm(True)
            self._volume_loaded = True
        self.ducking.configure(enabled=bool(getattr(settings, "voice_ducking", False)))
        return settings

    async def ensure_voice_connected(
        self,
        voice_channel: discord.VoiceChannel | discord.StageChannel,
        *,
        use_lavalink: bool | None = None,
    ) -> Any:
        """Connect or move voice client safely with DAVE support, Lavalink protocol, and backoff."""
        self._touch_activity()
        self.intentional_disconnect = False
        orchestrator = getattr(self.bot, "orchestrator", None)
        target_channel: Any = voice_channel
        if orchestrator is not None and self.assigned_bot_index != 0:
            worker_guild = orchestrator.get_guild(self.guild_id, self.assigned_bot_index)
            if worker_guild is None:
                raise RuntimeError(
                    f"Orchestra worker #{self.assigned_bot_index} is not available in this server."
                )
            chan_match = worker_guild.get_channel(voice_channel.id)
            if chan_match is None:
                raise RuntimeError(
                    f"Orchestra worker #{self.assigned_bot_index} cannot see voice channel {voice_channel.id}."
                )
            target_channel = chan_match

        if use_lavalink is None:
            decision = self._resolve_backend_decision()
            want_lavalink = (
                decision.target_backend == "lavalink"
                and self._lavalink_manager() is not None
                and not self._is_ffmpeg_sticky()
            )
        else:
            want_lavalink = bool(use_lavalink and self._lavalink_manager() is not None)

        guild = target_channel.guild
        voice_client = (
            self.get_voice_client()
            if orchestrator is not None
            else (self.get_voice_client() or getattr(guild, "voice_client", None))
        )
        is_ll_vc = isinstance(voice_client, LavalinkVoiceClient)

        if voice_client is not None and voice_client.is_connected() and (is_ll_vc == want_lavalink):
            if voice_client.channel == target_channel:
                return voice_client
            if not is_ll_vc and (voice_client.is_playing() or voice_client.is_paused()):
                resume_track = self.current
                resume_pos = self.playback_position()
                was_paused = self.state == PlayerState.PAUSED
                self._generation += 1
                voice_client.stop()
                self._cleanup_active_source()
                await voice_client.move_to(target_channel)
                await asyncio.sleep(0.3)
                if resume_track is not None:
                    if was_paused:
                        self._base_position = max(0.0, resume_pos)
                        self._started_monotonic = None
                        self._pending_filter_reapply = True
                        self.transition(PlayerState.PAUSED)
                    else:
                        settings = await self.sync_defaults()
                        await self._start_track_locked(
                            resume_track,
                            start_seconds=max(0.0, resume_pos),
                            settings=settings,
                            record_history=False,
                        )
                else:
                    self.transition(PlayerState.IDLE)
                return voice_client
            await voice_client.move_to(target_channel)
            await asyncio.sleep(0.3)
            return voice_client

        last_exc: Exception | None = None
        opus_ok = True
        opus_detail = ""
        if not want_lavalink:
            from szeckbot.audio.dave_compat import install_davey_compat_patch
            from szeckbot.diagnostics import ensure_opus_loaded

            install_davey_compat_patch()
            install_audio_player_pacing_patch()
            opus_ok, opus_detail = ensure_opus_loaded()
            if not opus_ok:
                logger.warning("libopus unavailable before voice connect: %s", opus_detail)

        for attempt in range(3):
            try:
                self._voice_generation += 1
                existing_vc = (
                    self.get_voice_client()
                    if orchestrator is not None
                    else (self.get_voice_client() or getattr(guild, "voice_client", None))
                )
                if existing_vc is not None:
                    switching_protocol = (
                        isinstance(existing_vc, LavalinkVoiceClient) != want_lavalink
                    )
                    with contextlib.suppress(Exception):
                        await existing_vc.disconnect(force=True)
                    await asyncio.sleep(0.85 if switching_protocol else 0.4)

                connect_kwargs: dict[str, Any] = {
                    "timeout": 20.0,
                    "reconnect": True,
                    "self_deaf": True,
                }
                if want_lavalink:
                    connect_kwargs["cls"] = LavalinkVoiceClient

                vc: discord.VoiceProtocol = await asyncio.wait_for(
                    target_channel.connect(**connect_kwargs),
                    timeout=25.0,
                )
                is_connected_fn = getattr(vc, "is_connected", None)
                connected_result = False
                if callable(is_connected_fn) and not inspect.iscoroutinefunction(is_connected_fn):
                    raw_connected = is_connected_fn()
                    if inspect.iscoroutine(raw_connected):
                        raw_connected.close()
                    else:
                        connected_result = bool(raw_connected)
                if connected_result:
                    self._voice_generation += 1
                    if not want_lavalink and not opus_ok and isinstance(vc, discord.VoiceClient):
                        with contextlib.suppress(Exception):
                            await vc.disconnect(force=True)
                        last_exc = RuntimeError(
                            f"Cannot play voice audio without libopus: {opus_detail}"
                        )
                        break
                    await self._try_unsuppress_stage(vc)
                    return vc
            except Exception as exc:
                last_exc = exc
                metrics = self._metrics()
                if metrics is not None:
                    metrics.voice_connection_failures += 1
                await asyncio.sleep(min(2.0**attempt, 6.0))

        raise RuntimeError(f"Could not connect to voice channel: {last_exc}")

    async def enqueue_and_play(
        self,
        tracks: list[QueuedTrack],
        voice_channel: discord.VoiceChannel | discord.StageChannel,
        *,
        play_next: bool = False,
    ) -> tuple[bool, list[int]]:
        """Add tracks under lock and start playback if idle. Returns (started_now, positions)."""
        async with self.lock:
            settings = await self.sync_defaults()
            await self.ensure_voice_connected(voice_channel)
            podcast_repo = getattr(self.bot, "podcast_repo", None)
            if podcast_repo is not None:
                for track in tracks:
                    meta = track.metadata
                    if (
                        meta.provider == "podcast"
                        and track.requester_id > 0
                        and track.pending_resume_position <= 0.0
                    ):
                        key = meta.podcast_episode_guid or meta.track_id
                        try:
                            record = await podcast_repo.get_progress(track.requester_id, key)
                        except Exception as exc:
                            logger.debug("Podcast progress lookup failed: %s", exc)
                            record = None
                        if (
                            record is not None
                            and record.position_seconds > 0.0
                            and (
                                not meta.duration
                                or record.position_seconds < float(meta.duration) - 5.0
                            )
                        ):
                            track.pending_resume_position = float(record.position_seconds)
            if tracks:
                self.last_text_channel_id = tracks[0].request_channel_id
                for t in tracks:
                    self.session_listeners.add(t.requester_id)
                if self.session_started_at is None:
                    self.session_started_at = time.monotonic()

            should_start = self.state == PlayerState.IDLE and self.current is None
            positions: list[int] = []

            if should_start and tracks:
                first = tracks[0]
                rest = tracks[1:]
                if rest:
                    positions = self.queue.add_many(rest, fair_queue=settings.fair_queue)
                started = await self._start_track_locked(first, settings=settings)
                return started, positions

            if play_next and len(tracks) == 1:
                pos = self.queue.add(tracks[0], play_next=True, fair_queue=False)
                positions = [pos]
            elif play_next and len(tracks) > 1:
                positions = []
                for offset, t in enumerate(reversed(tracks)):
                    self.queue.add(t, play_next=True, fair_queue=False)
                    positions.append(len(tracks) - offset)
                positions.reverse()
            else:
                positions = self.queue.add_many(tracks, fair_queue=settings.fair_queue)

            self._schedule_preresolve_locked()
            self._schedule_inactivity_check_locked(settings)
            return False, positions

    async def pause(self) -> bool:
        async with self.lock:
            vc = self._get_voice_client()
            if self.state != PlayerState.PLAYING or vc is None:
                return False
            if self._active_backend == "lavalink":
                ll = self._lavalink_manager()
                if ll is None:
                    return False
                self._base_position = self.playback_position()
                self._started_monotonic = None
                await ll.set_paused(self.guild_id, True)
            else:
                if not vc.is_playing():
                    return False
                self._base_position = self.playback_position()
                self._started_monotonic = None
                vc.pause()
            self.transition(PlayerState.PAUSED)
            self._auto_paused_empty_vc = False
            settings = await self.sync_defaults()
            self._schedule_inactivity_check_locked(settings)
            await self._refresh_panel_soon(force=True)
            return True

    async def resume(self) -> bool:
        async with self.lock:
            vc = self._get_voice_client()
            if self.state != PlayerState.PAUSED or vc is None:
                return False

            if self._pending_filter_reapply and self.current is not None:
                self._pending_filter_reapply = False
                settings = await self.sync_defaults()
                self._cancel_inactivity_task()
                started = await self._start_track_locked(
                    self.current,
                    start_seconds=self._base_position,
                    settings=settings,
                    record_history=False,
                )
                if not started:
                    self._pending_filter_reapply = True
                return started

            if self._active_backend == "lavalink":
                ll = self._lavalink_manager()
                if ll is None:
                    return False
                await ll.set_paused(self.guild_id, False)
            else:
                if not vc.is_paused():
                    return False
                vc.resume()
                vc_player = getattr(vc, "_player", None)
                if vc_player is not None and hasattr(vc_player, "_start"):
                    vc_player.loops = 0
                    vc_player._start = time.perf_counter()
            self._started_monotonic = time.monotonic()
            self.transition(PlayerState.PLAYING)
            self._auto_paused_empty_vc = False
            self._cancel_inactivity_task()
            await self._refresh_panel_soon(force=True)
            return True

    def _record_skip_side_effects_locked(self, skipped: QueuedTrack | None) -> None:
        if skipped is None:
            return
        pos = self.playback_position()
        if self.session_log and self.session_log[-1].get("url") == (
            skipped.metadata.webpage_url or skipped.metadata.track_id
        ):
            self.session_log[-1]["status"] = "skipped"
        hist_id = self._current_history_id
        self._current_history_id = None
        history_repo = getattr(self.bot, "history_repo", None)
        mark_status_fn = getattr(history_repo, "mark_status", None) if history_repo else None
        if hist_id and callable(mark_status_fn):
            self.bot.track_task(
                mark_status_fn(hist_id, "skipped"),
                name=f"history_skip:{self.guild_id}",
            )
        skip_repo = getattr(self.bot, "skip_signal_repo", None)
        record_skip_fn = getattr(skip_repo, "record_early_skip", None) if skip_repo else None
        if pos < 35.0 and callable(record_skip_fn):
            self.bot.track_task(
                record_skip_fn(
                    guild_id=self.guild_id,
                    track_key=skipped.metadata.webpage_url or skipped.metadata.track_id,
                    artist=skipped.metadata.artist,
                    skipped_at_seconds=pos,
                ),
                name=f"skip_signal:{self.guild_id}",
            )

    async def skip(self) -> QueuedTrack | None:
        async with self.lock:
            self._touch_activity()
            skipped = self.current
            if skipped is None and self.state == PlayerState.IDLE:
                return None
            self._record_skip_side_effects_locked(skipped)
            await self._advance_locked(reason="skip")
            return skipped

    async def vote_skip(
        self,
        user_id: int,
        vc_channel: Any,
        ratio: float,
        *,
        expected_track_gen: int | None = None,
    ) -> tuple[bool, int, int, QueuedTrack | None]:
        """Atomically record a vote-skip under player.lock and advance at most once."""
        async with self.lock:
            self._touch_activity()
            if self.current is None and self.state == PlayerState.IDLE:
                return False, 0, 1, None
            if expected_track_gen is not None and self._generation != expected_track_gen:
                threshold = compute_vote_skip_threshold(vc_channel, ratio)
                return False, len(self.vote_skips), threshold, self.current
            threshold = compute_vote_skip_threshold(vc_channel, ratio)
            prune_vote_skips(self, vc_channel)
            self.vote_skips.add(user_id)
            votes = len(self.vote_skips)
            if votes >= threshold:
                skipped = self.current
                self.vote_skips.clear()
                self._record_skip_side_effects_locked(skipped)
                await self._advance_locked(reason="skip")
                return True, votes, threshold, skipped
            return False, votes, threshold, self.current

    async def previous(self) -> QueuedTrack | None:
        async with self.lock:
            prev_track = self.queue.pop_previous()
            if prev_track is None:
                return None
            if self.current is not None:
                self.queue.add(self.current, play_next=True)
            settings = await self.sync_defaults()
            await self._start_track_locked(prev_track, settings=settings, announce_track=True)
            return prev_track

    async def jump(self, index: int) -> QueuedTrack:
        async with self.lock:
            target = self.queue.jump(index)
            if self.current is not None:
                self.queue.push_history(self.current)
            settings = await self.sync_defaults()
            await self._start_track_locked(target, settings=settings, announce_track=True)
            return target

    async def seek(self, position_seconds: float) -> float:
        async with self.lock:
            if self.current is None:
                raise RuntimeError("No track is currently playing.")
            if self.current.metadata.is_live:
                raise ValueError("Cannot seek within a live stream.")
            if not math.isfinite(position_seconds):
                raise ValueError("Seek position must be a finite number of seconds.")
            duration = self.current.metadata.duration
            clamped = max(0.0, float(position_seconds))
            if duration and clamped >= duration:
                clamped = max(0.0, float(duration - 1))
            was_paused = self.state == PlayerState.PAUSED
            self._base_position = clamped
            if self._active_backend == "lavalink":
                ll = self._lavalink_manager()
                if ll is not None:
                    await ll.seek(self.guild_id, clamped)
                    self._started_monotonic = None if was_paused else time.monotonic()
                    await self._refresh_panel_soon(force=True)
                    return clamped

            if was_paused:
                self._generation += 1
                vc = self._get_voice_client()
                if vc is not None and (vc.is_playing() or vc.is_paused()):
                    vc.stop()
                self._cleanup_active_source()
                self._pending_filter_reapply = True
                await self._refresh_panel_soon(force=True)
                return clamped

            settings = await self.sync_defaults()
            await self._start_track_locked(
                self.current, start_seconds=clamped, settings=settings, record_history=False
            )
            return clamped

    async def restart(self) -> bool:
        async with self.lock:
            if self.current is None:
                return False
            self._pending_filter_reapply = False
            settings = await self.sync_defaults()
            await self._start_track_locked(
                self.current, start_seconds=0.0, settings=settings, record_history=False
            )
            return True

    async def set_volume(self, volume: int) -> int:
        clamped = max(0, min(200, volume))
        async with self.lock:
            self.volume = clamped
            effective = self.ducking.effective_volume(clamped)
            if self._active_backend == "lavalink":
                ll = self._lavalink_manager()
                if ll is not None:
                    await ll.set_volume(self.guild_id, effective)
            elif self._transformer is not None:
                self._transformer.volume = effective / 100.0
            await self._refresh_panel_soon(force=True)
            return clamped

    async def set_loop_mode(self, mode: LoopMode) -> LoopMode:
        async with self.lock:
            self.loop_mode = mode
            await self._refresh_panel_soon(force=True)
            return mode

    async def set_autoplay(self, enabled: bool) -> bool:
        async with self.lock:
            self.autoplay = bool(enabled)
            await self._refresh_panel_soon(force=True)
            return self.autoplay

    async def apply_filter(self, profile: FilterProfile) -> FilterProfile:
        async with self.lock:
            self.filter_profile = profile
            settings = await self.sync_defaults()
            crossfade = float(getattr(settings, "crossfade_seconds", 0.0) or 0.0)
            decision = self._resolve_backend_decision(profile, fade_in_seconds=crossfade)

            if (
                self.current is not None
                and self._active_backend == "lavalink"
                and decision.target_backend == "lavalink"
                and self.state in {PlayerState.PLAYING, PlayerState.PAUSED}
            ):
                ll = self._lavalink_manager()
                if ll is not None:
                    await ll.set_filters(self.guild_id, decision.lavalink_filters or {})
                    await self._refresh_panel_soon(force=True)
                    return profile

            if self.current is not None and self.state == PlayerState.PAUSED:
                # Defer FFmpeg restart/switch until resume() so paused audio never blips
                pos = self.playback_position()
                self._base_position = pos
                self._started_monotonic = None
                self._generation += 1
                vc = self._get_voice_client()
                if (
                    self._active_backend == "ffmpeg"
                    and vc is not None
                    and (vc.is_playing() or vc.is_paused())
                ):
                    vc.stop()
                self._cleanup_active_source()
                self._pending_filter_reapply = True
                await self._refresh_panel_soon(force=True)
            elif self.current is not None and self.state == PlayerState.PLAYING:
                pos = self.playback_position()
                await self._start_track_locked(
                    self.current, start_seconds=pos, settings=settings, record_history=False
                )
            else:
                await self._refresh_panel_soon(force=True)
            return profile

    async def _disconnect_locked(
        self,
        *,
        preserve_session: bool = False,
        reason: str = "Playback ended",
    ) -> None:
        """Stop playback and disconnect voice, resetting all per-session state.

        Caller must hold ``self.lock``. Safe to call from any background task,
        including the sleep/inactivity timer workers themselves.
        """
        self._finalize_lastfm_track_locked()
        self._stop_playback_locked()
        self.queue.clear(record_undo=False)
        self.loop_mode = LoopMode.OFF
        self.current = None
        self.vote_skips.clear()
        self.sleep_deadline = None
        self.sleep_after_current = False
        self._pending_filter_reapply = False
        self._cancel_sleep_task()
        self.intentional_disconnect = True
        if self.session_tracks_played > 0 or self.session_log:
            self.last_session_recap = self.snapshot_session_recap(reason=reason)
        self._clear_ffmpeg_sticky()
        self._preresolved_bridge_encoded.clear()
        self.session_started_at = None
        self.session_tracks_played = 0
        self.session_listeners.clear()
        self.session_log.clear()
        self._current_history_id = None
        self._active_opus_passthrough = False
        self._auto_paused_empty_vc = False
        self._cancel_inactivity_task()
        vc = self._get_voice_client()
        if vc is not None:
            await self._clear_voice_status_before_disconnect(vc)
            with contextlib.suppress(Exception):
                await vc.disconnect(force=True)
        session_repo = getattr(self.bot, "session_repo", None)
        if session_repo is not None and not preserve_session:
            with contextlib.suppress(Exception):
                await session_repo.delete_session(self.guild_id, bot_index=self.assigned_bot_index)

    async def stop(self, *, disconnect: bool = False, preserve_session: bool = False) -> None:
        async with self.lock:
            if disconnect:
                await self._disconnect_locked(
                    preserve_session=preserve_session,
                    reason="Playback ended",
                )
            else:
                self._finalize_lastfm_track_locked()
                self._stop_playback_locked()
                self.queue.clear(record_undo=False)
                self.loop_mode = LoopMode.OFF
                self.current = None
                self.vote_skips.clear()
                self.sleep_deadline = None
                self.sleep_after_current = False
                self._pending_filter_reapply = False
                self._cancel_sleep_task()
                self._sleep_generation += 1
                self._preresolved_bridge_encoded.clear()
                self._current_history_id = None
                self._auto_paused_empty_vc = False
                settings = await self.sync_defaults()
                self._schedule_inactivity_check_locked(settings)
            await self._refresh_panel_soon(force=True)

    async def set_sleep_timer(
        self, *, minutes: int | None = None, end_of_track: bool = False
    ) -> None:
        async with self.lock:
            self._cancel_sleep_task()
            self._sleep_generation += 1
            if end_of_track:
                self.sleep_after_current = True
                self.sleep_deadline = None
                return
            if minutes is None or minutes <= 0:
                self.sleep_after_current = False
                self.sleep_deadline = None
                return
            self.sleep_after_current = False
            delay = minutes * 60.0
            gen = self._sleep_generation
            self.sleep_deadline = time.monotonic() + delay
            self._sleep_task = self.bot.track_task(
                self._sleep_timer_worker(delay, gen),
                name=f"sleep:{self.guild_id}",
            )

    async def _sleep_timer_worker(self, delay: float, generation: int | None = None) -> None:
        try:
            await asyncio.sleep(delay)
            async with self.lock:
                # Clear our own handle before stop() cancels timers, otherwise stop()
                # would cancel the very task that is awaiting vc.disconnect().
                if self._sleep_task is asyncio.current_task():
                    self._sleep_task = None
                if (
                    generation is not None and generation != self._sleep_generation
                ) or self.sleep_deadline is None:
                    return
                self.sleep_deadline = None
                self._sleep_generation += 1
            await self.stop(disconnect=True)
            await self._send_notice(
                "Sleep Timer",
                "Playback stopped and Szeckbot disconnected as scheduled.",
            )
        except asyncio.CancelledError:
            return

    def _stop_playback_locked(self) -> None:
        if self.state != PlayerState.IDLE:
            self.transition(PlayerState.STOPPING)
        self._generation += 1
        if self._active_backend == "lavalink":
            ll = self._lavalink_manager()
            if ll is not None:
                self.bot.track_task(
                    ll.stop_player(self.guild_id), name=f"lavalink_stop:{self.guild_id}"
                )
        else:
            vc = self._get_voice_client()
            if vc is not None and (vc.is_playing() or vc.is_paused()):
                vc.stop()
        self._cleanup_active_source()
        self._cancel_sponsor_task()
        self._cancel_lavalink_watchdog_task()
        self._cancel_panel_task()
        self._base_position = 0.0
        self._started_monotonic = None
        self._track_wall_started = None
        self._lastfm_play_key = None
        self._lastfm_started_unix = None
        self._lastfm_scrobbled = True
        self._pending_filter_reapply = False
        self._lavalink_active_encoded = None
        self._lavalink_active_provider = None
        self._lavalink_ended_encoded = None
        self._lavalink_ended_gen = None
        self._lavalink_exception_gen = None
        self.transition(PlayerState.IDLE)

    def _record_podcast_progress_locked(self) -> None:
        """Persist resume position for a playing podcast episode (best-effort, async)."""
        track = self.current
        if track is None:
            return
        meta = track.metadata
        if meta.provider != "podcast" or not meta.podcast_feed_url or track.requester_id <= 0:
            return
        repo = getattr(self.bot, "podcast_repo", None)
        if repo is None:
            return
        key = meta.podcast_episode_guid or meta.track_id
        if not key:
            return
        position = max(0.0, self.playback_position())
        if position < 1.0:
            return
        try:
            self.bot.track_task(
                repo.save_progress(
                    user_id=track.requester_id,
                    feed_url=meta.podcast_feed_url,
                    episode_key=key,
                    title=meta.title,
                    position_seconds=position,
                    duration=meta.duration,
                ),
                name=f"podcast_progress:{self.guild_id}",
            )
        except Exception as exc:
            logger.debug("Could not schedule podcast progress save: %s", exc)

    def _unpin_cached_track(self) -> None:
        entry = getattr(self, "_pinned_cache_entry", None)
        if entry is None:
            return
        self._pinned_cache_entry = None
        disk_cache = getattr(self.bot, "disk_cache", None)
        if disk_cache is not None:
            key, suffix = entry
            with contextlib.suppress(Exception):
                disk_cache.unpin(key, suffix=suffix)

    @staticmethod
    def _track_cache_identity(meta: TrackMetadata) -> tuple[str, str]:
        from pathlib import PurePosixPath
        from urllib.parse import urlparse

        provider = (meta.provider or "unknown").strip().lower()
        ident = (meta.track_id or meta.webpage_url or "").strip()
        key = f"track:{provider}:{ident}"
        ext = PurePosixPath(urlparse(meta.stream_url or "").path.lower()).suffix
        if ext not in {".mp3", ".m4a", ".opus", ".ogg", ".webm", ".weba", ".flac", ".wav", ".aac"}:
            ext = ".audio"
        return key, ext

    def _schedule_track_cache_fill(self, meta: TrackMetadata) -> None:
        disk_cache = getattr(self.bot, "disk_cache", None)
        if disk_cache is None or meta.is_live or not meta.stream_url:
            return
        if not meta.stream_url.startswith(("http://", "https://")):
            return
        if meta.provider in {"radio"}:
            return
        key, suffix = self._track_cache_identity(meta)
        if key in self._cache_inflight_keys:
            return
        max_entry_bytes = min(25 * 1024 * 1024, max(1, disk_cache.max_bytes // 4))
        self._cache_inflight_keys.add(key)
        stream_url = meta.stream_url
        headers = dict(meta.http_headers) if meta.http_headers else None

        async def _fill() -> None:
            try:
                from szeckbot.security.ssrf import safe_fetch_bytes

                session = getattr(self.bot, "http_session", None)
                if session is None or getattr(session, "closed", True):
                    return
                status, _, body = await safe_fetch_bytes(
                    session,
                    stream_url,
                    headers=headers,
                    timeout_seconds=30.0,
                    max_bytes=max_entry_bytes,
                )
                if status == 200 and body:
                    await asyncio.to_thread(disk_cache.put_bytes, key, body, suffix=suffix)
            except Exception as exc:
                logger.debug("Track disk cache fill skipped for %s: %s", key, exc)
            finally:
                self._cache_inflight_keys.discard(key)

        with contextlib.suppress(RuntimeError):
            task = asyncio.create_task(_fill())
            bg = getattr(self.bot, "_background_tasks", None)
            if isinstance(bg, set):
                bg.add(task)
                task.add_done_callback(bg.discard)

    def _cleanup_active_source(self) -> None:
        if self._active_source is not None:
            self._active_source.terminate_process()
            self._active_source = None
        self._transformer = None
        self._unpin_cached_track()

    async def _load_lavalink_http_bridge(
        self, ll: Any, track: QueuedTrack
    ) -> tuple[str | None, TrackMetadata]:
        """Resolve a direct HTTPS audio URL via yt-dlp/media_resolver and load it on Lavalink's HTTP source."""
        from szeckbot.providers.metadata_resolver import is_metadata_only_url

        ytdlp = getattr(self.bot, "ytdlp_provider", None)
        if ytdlp is None or track.metadata.provider in {"direct", "attachment", "radio"}:
            return None, track.metadata
        key = track.metadata.track_id or track.metadata.webpage_url
        reused_cached_url = self._is_stream_url_fresh(track.metadata)
        bridge_cache = getattr(self, "_preresolved_bridge_encoded", None)
        load_fn = getattr(ll, "load_tracks", None)
        if not callable(load_fn):
            return None, track.metadata

        async def _extract_fresh(meta: TrackMetadata, *, evict: bool) -> TrackMetadata:
            if evict:
                invalidate_fn = getattr(ytdlp, "invalidate_cached_stream", None)
                if callable(invalidate_fn):
                    invalidate_fn(meta.webpage_url)
                meta.stream_url = None
                meta.stream_expires_at = None
                meta.needs_stream_refresh = True
                if isinstance(bridge_cache, dict):
                    bridge_cache.pop(key, None)
            is_meta_only = bool(getattr(meta, "search_query", None)) or bool(
                is_metadata_only_url(meta.webpage_url)
            )
            media_resolver = getattr(self.bot, "media_resolver", None)
            if (
                is_meta_only
                and media_resolver is not None
                and hasattr(media_resolver, "ensure_stream_ready")
            ):
                cur_settings = await self.sync_defaults()
                return await _call_ensure_stream_ready(
                    media_resolver,
                    meta,
                    guild_id=self.guild_id,
                    force_ffmpeg=True,
                    enabled_sources_csv=str(getattr(cur_settings, "enabled_sources", "") or ""),
                    disabled_sources_csv=str(getattr(cur_settings, "disabled_sources", "") or ""),
                )
            return cast("TrackMetadata", await ytdlp.resolve_stream(meta))

        if reused_cached_url:
            resolved = track.metadata
        else:
            resolved = await _extract_fresh(track.metadata, evict=False)
            track.metadata = resolved
        if not resolved.stream_url:
            return None, resolved

        if isinstance(bridge_cache, dict):
            cached = bridge_cache.get(key)
            if cached is not None and cached[0] == resolved.stream_url and cached[1]:
                return cached[1], resolved

        bridge_res = await load_fn(resolved.stream_url)
        if bridge_res.tracks:
            encoded = bridge_res.tracks[0].encoded_track
            if encoded:
                if isinstance(bridge_cache, dict):
                    bridge_cache[key] = (resolved.stream_url, encoded)
                return encoded, resolved

        # If we reused a pre-resolved/cached URL and Lavalink rejected it, evict the
        # stale URL and retry once with a freshly extracted stream before tripping
        # cooldown or handing the same bad URL to FFmpeg.
        if reused_cached_url:
            first_err = getattr(bridge_res, "error_message", None) or "empty result"
            logger.info(
                "Cached HTTP bridge URL rejected for '%s' (%s); refreshing via yt-dlp once.",
                resolved.title,
                first_err,
                extra={"guild_id": self.guild_id},
            )
            refreshed = await _extract_fresh(resolved, evict=True)
            track.metadata = refreshed
            resolved = refreshed
            if resolved.stream_url:
                bridge_res = await load_fn(resolved.stream_url)
                if bridge_res.tracks:
                    encoded = bridge_res.tracks[0].encoded_track
                    if encoded:
                        if isinstance(bridge_cache, dict):
                            bridge_cache[key] = (resolved.stream_url, encoded)
                        return encoded, resolved

        err_msg = getattr(bridge_res, "error_message", None)
        # Clear rejected stream URL so any immediate FFmpeg fallback extracts cleanly
        # instead of hitting the same HTTP 403 URL.
        invalidate_fn = getattr(ytdlp, "invalidate_cached_stream", None)
        if callable(invalidate_fn):
            invalidate_fn(resolved.webpage_url)
        if isinstance(bridge_cache, dict):
            bridge_cache.pop(key, None)
        resolved.stream_url = None
        resolved.stream_expires_at = None
        resolved.needs_stream_refresh = True
        track.metadata = resolved

        if err_msg:
            record_bridge_fail = getattr(ll, "record_http_bridge_failure", None)
            if callable(record_bridge_fail):
                record_bridge_fail(str(err_msg))
            logger.warning(
                "Lavalink HTTP bridge failed to load '%s': %s",
                resolved.title,
                err_msg,
                extra={"guild_id": self.guild_id},
            )
        return None, resolved

    async def _start_track_locked(
        self,
        track: QueuedTrack,
        *,
        start_seconds: float = 0.0,
        settings: GuildSettings,
        record_history: bool = True,
        force_ffmpeg: bool = False,
        force_lavalink_bridge: bool = False,
        announce_track: bool = False,
    ) -> bool:
        if record_history and self.current is not None and self.current is not track:
            self._finalize_lastfm_track_locked()
        self._generation += 1
        active_gen = self._generation
        if start_seconds <= 0.0:
            pending_resume = float(getattr(track, "pending_resume_position", 0.0) or 0.0)
            if pending_resume > 0.0:
                if (
                    track.metadata.duration
                    and pending_resume >= float(track.metadata.duration) - 10.0
                ):
                    pending_resume = 0.0
                start_seconds = pending_resume
        self._pending_filter_reapply = False
        self._cancel_inactivity_task()
        self._lavalink_active_encoded = None
        self._lavalink_ended_encoded = None
        self._lavalink_ended_gen = None
        self._lavalink_exception_gen = None
        self._lavalink_used_http_bridge = False

        vc = self._get_voice_client()
        if vc is not None and not vc.is_connected() and getattr(vc, "channel", None) is not None:
            with contextlib.suppress(Exception):
                vc = await self.ensure_voice_connected(vc.channel)
        if vc is None or not vc.is_connected():
            logger.warning(
                "Cannot start '%s': voice client is disconnected.",
                track.metadata.title,
                extra={"guild_id": self.guild_id},
            )
            self._stop_playback_locked()
            return False

        crossfade = float(getattr(settings, "crossfade_seconds", 0.0) or 0.0)
        decision = self._resolve_backend_decision(self.filter_profile, fade_in_seconds=crossfade)

        outgoing_source: discord.AudioSource | None = None
        buf_stats = (
            getattr(self._active_source, "pcm_buffer_stats", None)
            if self._active_source is not None
            else None
        )
        outgoing_buf_frames = int(buf_stats[0]) if isinstance(buf_stats, tuple) and buf_stats else 0
        can_dual_deck_crossfade = (
            crossfade > 0.05
            and start_seconds <= 0.1
            and decision.target_backend == "ffmpeg"
            and self._active_backend == "ffmpeg"
            and self._active_source is not None
            and not isinstance(self._active_source, CrossfadeAudioSource)
            and not getattr(self._active_source, "_pcm_eof", True)
            and outgoing_buf_frames > 0
            and vc.is_playing()
        )
        if can_dual_deck_crossfade and self._active_source is not None:
            outgoing_source = self._active_source
            if isinstance(self._transformer, discord.PCMVolumeTransformer):
                self._transformer.original = _NoopAudioSource()
            self._active_source = None
            vc.stop()
        else:
            if self._active_backend == "ffmpeg" and (vc.is_playing() or vc.is_paused()):
                vc.stop()
            self._cleanup_active_source()
        self._cancel_sponsor_task()
        self._cancel_lavalink_watchdog_task()
        self.transition(PlayerState.LOADING)
        self.vote_skips.clear()
        ll = self._lavalink_manager()
        ready_meta = track.metadata
        from szeckbot.providers.metadata_resolver import is_metadata_only_url

        is_meta_only = bool(getattr(ready_meta, "search_query", None)) or bool(
            is_metadata_only_url(ready_meta.webpage_url)
        )
        supports_source_fn = getattr(ll, "supports_source", None) if ll is not None else None
        ll_supports_provider = (
            supports_source_fn(ready_meta.provider) if callable(supports_source_fn) else None
        )
        meta_unsupported_on_ll = is_meta_only and ll_supports_provider is False
        default_search_src = str(
            getattr(getattr(self.bot, "config", None), "default_search_source", "youtube")
            or "youtube"
        ).lower()
        effective_ll_provider = (
            default_search_src if meta_unsupported_on_ll else ready_meta.provider
        )
        cooled_down_fn = getattr(ll, "is_provider_cooled_down", None) if ll is not None else None
        ll_provider_cooled_down = (
            bool(
                cooled_down_fn(effective_ll_provider)
                if meta_unsupported_on_ll
                else (cooled_down_fn(ready_meta.provider) or cooled_down_fn(effective_ll_provider))
            )
            if callable(cooled_down_fn)
            else False
        )
        bridge_cooled_fn = (
            getattr(ll, "is_http_bridge_cooled_down", None) if ll is not None else None
        )
        ll_bridge_cooled_down = bool(bridge_cooled_fn()) if callable(bridge_cooled_fn) else False
        ffmpeg_sticky = self._is_ffmpeg_sticky()
        can_bridge_http = (
            getattr(self.bot, "ytdlp_provider", None) is not None
            and ready_meta.provider not in {"direct", "attachment", "radio"}
            and not ll_bridge_cooled_down
        )
        use_http_bridge = (force_lavalink_bridge or ll_provider_cooled_down) and can_bridge_http
        if (
            ll_provider_cooled_down
            and not use_http_bridge
            and not ffmpeg_sticky
            and not force_ffmpeg
        ):
            logger.info(
                "Skipping Lavalink for '%s' (provider=%s in cooldown, HTTP bridge unavailable); using FFmpeg directly.",
                ready_meta.title,
                effective_ll_provider,
                extra={"guild_id": self.guild_id},
            )
            if ll_bridge_cooled_down:
                self._pin_ffmpeg_session("lavalink native source and HTTP bridge cooled down")
        elif use_http_bridge and ll is not None and not force_ffmpeg and not ffmpeg_sticky:
            logger.info(
                "Routing '%s' (provider=%s) through yt-dlp -> Lavalink HTTP source bridge.",
                ready_meta.title,
                ready_meta.provider,
                extra={"guild_id": self.guild_id},
            )
        want_lavalink = (
            (not force_ffmpeg)
            and (not ffmpeg_sticky)
            and (not ll_provider_cooled_down or use_http_bridge)
            and decision.target_backend == "lavalink"
            and ll is not None
        )
        started_via_lavalink = False

        if want_lavalink and ll is not None:
            try:
                encoded = ready_meta.encoded_track
                ll_err: str | None = None
                if use_http_bridge:
                    encoded, ready_meta = await self._load_lavalink_http_bridge(ll, track)
                    if encoded:
                        self._lavalink_used_http_bridge = True
                    else:
                        ll_err = "yt-dlp HTTP stream bridge returned no Lavalink track"
                elif not encoded:
                    if meta_unsupported_on_ll:
                        lookup = (
                            getattr(ready_meta, "search_query", None)
                            or f"{ready_meta.artist} - {ready_meta.title}"
                        ).strip(" -")
                    else:
                        lookup = ready_meta.webpage_url
                        if not lookup or lookup.startswith("lavalink://"):
                            lookup = f"{ready_meta.artist} - {ready_meta.title}".strip(" -")
                    ll_res = await ll.load_tracks(
                        lookup,
                        default_source=self.bot.config.default_search_source,
                    )
                    if ll_res.tracks:
                        loaded = ll_res.tracks[0]
                        encoded = loaded.encoded_track
                        if encoded:
                            ready_meta.encoded_track = encoded
                            if not ready_meta.isrc and loaded.isrc:
                                ready_meta.isrc = loaded.isrc
                            if not ready_meta.thumbnail_url and loaded.thumbnail_url:
                                ready_meta.thumbnail_url = loaded.thumbnail_url
                    elif ll_res.error_message:
                        ll_err = f"{ll_res.load_type}: {ll_res.error_message}"
                if not encoded and not use_http_bridge and can_bridge_http:
                    logger.info(
                        "Native Lavalink load failed for '%s' (%s); trying yt-dlp -> Lavalink HTTP source bridge before FFmpeg.",
                        ready_meta.title,
                        ll_err or "empty result",
                        extra={"guild_id": self.guild_id},
                    )
                    encoded, ready_meta = await self._load_lavalink_http_bridge(ll, track)
                    if encoded:
                        self._lavalink_used_http_bridge = True
                        ll_err = None
                if not encoded:
                    detail = (
                        f"No Lavalink encoded track available ({ll_err})."
                        if ll_err
                        else "No Lavalink encoded track available."
                    )
                    raise RuntimeError(detail)

                if not isinstance(vc, LavalinkVoiceClient) and vc.channel is not None:
                    vc = await self.ensure_voice_connected(vc.channel, use_lavalink=True)

                if not getattr(vc, "is_connected", lambda: False)():
                    raise RuntimeError("Lavalink voice client is not connected after handshake.")

                if active_gen != self._generation:
                    return False

                # Set active backend & encoded track BEFORE awaiting play_track so a fast
                # TrackExceptionEvent / TrackEndEvent cannot race ahead and get dropped.
                self._active_backend = "lavalink"
                self._lavalink_active_encoded = encoded
                self._lavalink_active_provider = effective_ll_provider
                await ll.play_track(
                    self.guild_id,
                    encoded_track=encoded,
                    start_seconds=start_seconds,
                    volume=min(200, self.volume),
                    filters=decision.lavalink_filters or {},
                    paused=False,
                )
                track.metadata = ready_meta
                started_via_lavalink = True
                logger.info(
                    "Started playback: '%s' (provider=%s, backend=%s, source=%s, volume=%d%%, filter=%s, start=%.1fs)",
                    ready_meta.title,
                    ready_meta.provider,
                    self._active_backend,
                    "http-bridge" if self._lavalink_used_http_bridge else "native",
                    self.volume,
                    self.filter_profile.key,
                    start_seconds,
                    extra={"guild_id": self.guild_id},
                )
            except Exception as ll_exc:
                self._active_backend = "ffmpeg"
                self._lavalink_active_encoded = None
                self._lavalink_active_provider = None
                self._lavalink_used_http_bridge = False
                self._pin_ffmpeg_session(f"lavalink fallback: {ll_exc}")
                logger.warning(
                    "Lavalink playback failed for %s (%s); falling back to FFmpeg.",
                    track.metadata.title,
                    ll_exc,
                    extra={"guild_id": self.guild_id},
                )
                if self._preferred_backend() == "lavalink":
                    metrics = self._metrics()
                    if metrics is not None:
                        metrics.playback_failures += 1
                want_lavalink = False

        if not started_via_lavalink:
            self._active_backend = "ffmpeg"
            self._lavalink_active_encoded = None
            self._lavalink_active_provider = None
            try:
                if isinstance(vc, LavalinkVoiceClient) and isinstance(
                    vc.channel, (discord.VoiceChannel, discord.StageChannel)
                ):
                    self._pin_ffmpeg_session("lavalink fallback to ffmpeg")
                    vc = await self.ensure_voice_connected(vc.channel, use_lavalink=False)
                try:
                    ready_meta = await _call_ensure_stream_ready(
                        self.bot.media_resolver,
                        track.metadata,
                        guild_id=self.guild_id,
                        force_ffmpeg=True,
                        enabled_sources_csv=str(getattr(settings, "enabled_sources", "") or ""),
                        disabled_sources_csv=str(getattr(settings, "disabled_sources", "") or ""),
                    )
                except Exception as exc:
                    from szeckbot.providers.models import BotCheckError

                    fallback_fn = getattr(self.bot.media_resolver, "fallback_to_soundcloud", None)
                    if (
                        isinstance(exc, BotCheckError)
                        and track.metadata.provider == "youtube"
                        and fallback_fn is not None
                    ):
                        logger.info(
                            "YouTube bot check hit for %s; trying SoundCloud fallback.",
                            track.metadata.title,
                            extra={"guild_id": self.guild_id, "track_id": track.metadata.track_id},
                        )
                        ready_meta = await fallback_fn(
                            track.metadata,
                            guild_id=self.guild_id,
                            enabled_sources_csv=str(getattr(settings, "enabled_sources", "") or ""),
                            disabled_sources_csv=str(
                                getattr(settings, "disabled_sources", "") or ""
                            ),
                        )
                    else:
                        raise
                track.metadata = ready_meta
                if not ready_meta.stream_url:
                    raise RuntimeError("Resolved track has no playable stream URL.")
            except Exception as exc:
                metrics = self._metrics()
                if metrics is not None:
                    metrics.extraction_failures += 1
                logger.warning(
                    "Failed to resolve stream for %s: %s",
                    track.metadata.title,
                    exc,
                    extra={"guild_id": self.guild_id, "track_id": track.metadata.track_id},
                )
                self._consecutive_failures += 1
                if outgoing_source is not None:
                    with contextlib.suppress(Exception):
                        outgoing_source.cleanup()
                    outgoing_source = None
                self.transition(PlayerState.IDLE)
                await self._send_notice(
                    "Track Unavailable",
                    f"Skipped **{track.metadata.title}**: {exc}",
                )
                if self._consecutive_failures < 3:
                    await self._advance_locked(reason="error", record_previous=False)
                else:
                    self._consecutive_failures = 0
                    self.current = None
                    await self._refresh_panel_soon(force=True)
                return False

            if active_gen != self._generation:
                if outgoing_source is not None:
                    with contextlib.suppress(Exception):
                        outgoing_source.cleanup()
                return False

            effective_fade_in = 0.0 if outgoing_source is not None else crossfade
            # Resolve optional local track disk cache hit (never caches live streams).
            playback_input = ready_meta.stream_url
            used_disk_cache = False
            disk_cache = getattr(self.bot, "disk_cache", None)
            self._unpin_cached_track()
            if disk_cache is not None and not ready_meta.is_live and ready_meta.provider != "radio":
                c_key, c_suffix = self._track_cache_identity(ready_meta)
                try:
                    cached_path = await asyncio.to_thread(disk_cache.get, c_key, suffix=c_suffix)
                except Exception as cache_exc:
                    logger.debug("Disk cache lookup failed for %s: %s", c_key, cache_exc)
                    cached_path = None
                metrics = self._metrics()
                if cached_path is not None and cached_path.is_file():
                    playback_input = str(cached_path)
                    used_disk_cache = True
                    disk_cache.pin(c_key, suffix=c_suffix)
                    self._pinned_cache_entry = (c_key, c_suffix)
                    if metrics is not None:
                        metrics.cache_hits += 1
                else:
                    if metrics is not None:
                        metrics.cache_misses += 1
                    self._schedule_track_cache_fill(ready_meta)

            if (
                not used_disk_cache
                and ready_meta.provider in {"direct", "attachment", "radio", "podcast"}
                and playback_input.startswith(("http://", "https://"))
            ):
                from szeckbot.security.ssrf import SSRFError, validate_http_url_async

                try:
                    playback_input = await validate_http_url_async(playback_input)
                except SSRFError as ssrf_exc:
                    logger.warning(
                        "Blocked unsafe stream URL for %s: %s",
                        track.metadata.title,
                        ssrf_exc,
                        extra={"guild_id": self.guild_id},
                    )
                    if outgoing_source is not None:
                        with contextlib.suppress(Exception):
                            outgoing_source.cleanup()
                        outgoing_source = None
                    self.transition(PlayerState.IDLE)
                    await self._send_notice(
                        "Blocked Stream URL",
                        f"Skipped **{track.metadata.title}**: {ssrf_exc}",
                    )
                    await self._advance_locked(reason="error", record_previous=False)
                    return False

            opus_passthrough = can_passthrough_opus(
                codec=getattr(ready_meta, "audio_codec", None),
                volume=self.volume,
                filter_profile=self.filter_profile,
                fade_in_seconds=effective_fade_in,
                ducking_active=bool(
                    self.voice_ducking_active or getattr(self.bot, "voice_ducking_active", False)
                ),
                start_seconds=start_seconds,
            )
            self._active_opus_passthrough = opus_passthrough
            ffmpeg_opts = build_ffmpeg_options(
                playback_input,
                start_seconds=start_seconds,
                filter_profile=self.filter_profile,
                http_headers=None if used_disk_cache else ready_meta.http_headers,
                fade_in_seconds=effective_fade_in,
            )

            try:
                raw_source = ManagedFFmpegAudio(
                    playback_input,
                    before_options=ffmpeg_opts.get("before_options", ""),
                    options=ffmpeg_opts.get("options", "-vn"),
                )
                playable_source: discord.AudioSource
                if outgoing_source is not None:
                    playable_source = CrossfadeAudioSource(
                        outgoing_source,
                        raw_source,
                        crossfade_seconds=crossfade,
                    )
                    outgoing_source = None
                else:
                    playable_source = raw_source
                transformer = _create_volume_transformer(playable_source, self.volume / 100.0)
                self._active_source = playable_source
                self._transformer = transformer

                def after_playing(err: Exception | None) -> None:
                    if err:
                        logger.error(
                            "Voice playback callback error: %s",
                            err,
                            extra={"guild_id": self.guild_id, "bot_index": self.assigned_bot_index},
                        )
                    loop = getattr(self.bot, "loop", None)
                    if loop is None or loop.is_closed():
                        return
                    if self.assigned_bot_index != 0:
                        loop.call_soon_threadsafe(
                            lambda: self.bot.schedule_track_end(
                                self.guild_id,
                                active_gen,
                                err is not None,
                                bot_index=self.assigned_bot_index,
                            )
                        )
                    else:
                        loop.call_soon_threadsafe(
                            self.bot.schedule_track_end,
                            self.guild_id,
                            active_gen,
                            err is not None,
                        )

                ensure_windows_high_res_timer()
                prefill_fn = getattr(playable_source, "ensure_prefilled", None)
                if callable(prefill_fn):
                    await asyncio.gather(
                        self._wait_for_dave_ready(vc, timeout=8.0),
                        asyncio.to_thread(prefill_fn),
                    )
                else:
                    await self._wait_for_dave_ready(vc, timeout=8.0)
                if active_gen != self._generation or not vc.is_connected():
                    self._cleanup_active_source()
                    return False

                install_audio_player_pacing_patch()
                self._tune_voice_encoder(vc)
                vc.play(transformer, **self._build_vc_play_kwargs(vc, after=after_playing))
                self._tune_voice_encoder(vc)
                logger.info(
                    "Started playback: '%s' (provider=%s, backend=%s, volume=%d%%, filter=%s, start=%.1fs)",
                    ready_meta.title,
                    ready_meta.provider,
                    self._active_backend,
                    self.volume,
                    self.filter_profile.key,
                    start_seconds,
                    extra={"guild_id": self.guild_id},
                )
                self._log_voice_playback_diagnostics(vc, label="Voice state")
                self._schedule_voice_diag_followup(vc, active_gen, delay=4.0)
            except Exception as exc:
                metrics = self._metrics()
                if metrics is not None:
                    metrics.playback_failures += 1
                    metrics.ffmpeg_failures += 1
                logger.error(
                    "Failed to spawn playback for %s: %s",
                    track.metadata.title,
                    exc,
                    extra={"guild_id": self.guild_id},
                )
                if outgoing_source is not None:
                    with contextlib.suppress(Exception):
                        outgoing_source.cleanup()
                    outgoing_source = None
                self._cleanup_active_source()
                self._consecutive_failures += 1
                self.transition(PlayerState.IDLE)
                if self._consecutive_failures < 3:
                    await self._advance_locked(reason="error", record_previous=False)
                else:
                    self._consecutive_failures = 0
                    self.current = None
                    await self._refresh_panel_soon(force=True)
                return False

        self.current = track
        track.pending_resume_position = 0.0
        self._consecutive_failures = 0
        self._base_position = start_seconds
        now = time.monotonic()
        self._started_monotonic = now
        self._track_wall_started = now
        self.transition(PlayerState.PLAYING)
        self._cancel_inactivity_task()
        if started_via_lavalink:
            self._schedule_lavalink_watchdog_locked(track, active_gen)
        self._schedule_preresolve_locked()
        self._schedule_panel_refresh_locked()

        metrics = self._metrics()
        if record_history:
            self.session_tracks_played += 1
            if self.session_started_at is None:
                self.session_started_at = now
            self.session_listeners.add(track.requester_id)
            self._current_history_id = None
            self.session_log.append(
                {
                    "title": ready_meta.title,
                    "artist": ready_meta.artist,
                    "url": ready_meta.webpage_url or ready_meta.track_id,
                    "requester": track.requester_name,
                    "duration": ready_meta.duration,
                    "status": "played",
                }
            )
            if len(self.session_log) > _MAX_SESSION_LOG:
                del self.session_log[:-_MAX_SESSION_LOG]
            if metrics is not None:
                metrics.tracks_played += 1

            expected_gen = active_gen

            async def _record_history_if_opted_in() -> None:
                prefs_repo = getattr(self.bot, "user_prefs_repo", None)
                if prefs_repo is not None and track.requester_id:
                    prefs = await prefs_repo.get_preferences(track.requester_id)
                    if prefs.analytics_opt_out:
                        return
                with contextlib.suppress(Exception):
                    inserted_id = await self.bot.history_repo.record_play(
                        guild_id=self.guild_id,
                        user_id=track.requester_id,
                        track_key=ready_meta.webpage_url or ready_meta.track_id,
                        title=ready_meta.title,
                        url=ready_meta.webpage_url,
                        artist=ready_meta.artist,
                        duration=ready_meta.duration,
                        provider=ready_meta.provider,
                    )
                    if (
                        isinstance(inserted_id, int)
                        and inserted_id > 0
                        and self._generation == expected_gen
                    ):
                        self._current_history_id = inserted_id

            self.bot.track_task(
                _record_history_if_opted_in(),
                name=f"history:{self.guild_id}",
            )

            self._lastfm_play_key = ready_meta.track_id or ready_meta.webpage_url
            self._lastfm_started_unix = int(time.time())
            self._lastfm_scrobbled = False
            self.bot.track_task(
                self._send_lastfm_now_playing(track),
                name=f"lastfm_now_playing:{self.guild_id}",
            )
            self.bot.track_task(
                self._send_listenbrainz_now_playing(track),
                name=f"listenbrainz_now_playing:{self.guild_id}",
            )

        if settings.sponsorblock and self.bot.config.sponsorblock_enabled:
            self._schedule_sponsorblock_locked(track, start_seconds)

        if self.inline_lyrics_enabled and ready_meta.track_id != self.inline_lyrics_track_id:
            self.inline_lyrics_result = None
            self.inline_lyrics_track_id = ready_meta.track_id

            async def _fetch_inline_lyrics() -> None:
                lyrics_client = getattr(self.bot, "lyrics_client", None)
                if lyrics_client is None:
                    return
                with contextlib.suppress(Exception):
                    found = await lyrics_client.get_lyrics(
                        self.bot.http_session,
                        query=ready_meta.title,
                        artist=ready_meta.artist,
                        duration=ready_meta.duration,
                    )
                    if (
                        self.current is not None
                        and self.current.metadata.track_id == ready_meta.track_id
                    ):
                        self.inline_lyrics_result = found
                        await self._refresh_panel_soon(force=True)

            self.bot.track_task(
                _fetch_inline_lyrics(),
                name=f"inline_lyrics:{self.guild_id}",
            )

        announce_fn = getattr(self.bot, "announce_now_playing_panel", None)
        if announce_track and self.assigned_bot_index == 0 and callable(announce_fn):
            await announce_fn(
                self.guild_id,
                channel_id=self.last_text_channel_id,
                bot_index=self.assigned_bot_index,
            )
        else:
            await self._refresh_panel_soon(force=True)
        return True

    async def handle_track_end(self, generation: int, had_error: bool) -> None:
        async with self.lock:
            if generation != self._generation:
                return

            rc: int | None = None
            stderr_summary = ""
            if self._active_source is not None:
                rc = getattr(self._active_source, "returncode", None)
                stderr_summary = getattr(self._active_source, "stderr_summary", "")

            wall_played = (
                max(0.0, time.monotonic() - self._track_wall_started)
                if self._track_wall_started is not None
                else 0.0
            )
            resume_pos = self.playback_position()
            self._cleanup_active_source()
            self._cancel_sponsor_task()
            self._cancel_lavalink_watchdog_task()

            premature_window = 5.0 if self._active_backend == "lavalink" else 3.0
            premature_eof = (
                self._active_backend in {"ffmpeg", "lavalink"}
                and self.current is not None
                and not self.current.metadata.is_live
                and self.current.metadata.duration is not None
                and self.current.metadata.duration > 15
                and wall_played < premature_window
                and self._base_position < self.current.metadata.duration - 10
            )
            ffmpeg_failed = had_error or (rc is not None and rc != 0) or premature_eof

            if ffmpeg_failed:
                metrics = self._metrics()
                if metrics is not None:
                    metrics.playback_failures += 1
                    if rc is not None and rc != 0:
                        metrics.ffmpeg_failures += 1
                logger.warning(
                    "Track ended abnormally (backend=%s rc=%s wall=%.2fs premature=%s stderr=%s)",
                    self._active_backend,
                    rc,
                    wall_played,
                    premature_eof,
                    stderr_summary or "none",
                    extra={"guild_id": self.guild_id},
                )
                if (
                    self._active_backend == "lavalink"
                    and self.current is not None
                    and getattr(self, "_lavalink_exception_gen", None) != generation
                ):
                    ll = self._lavalink_manager()
                    if self._lavalink_used_http_bridge:
                        record_bridge_fail = (
                            getattr(ll, "record_http_bridge_failure", None) if ll else None
                        )
                        if callable(record_bridge_fail):
                            record_bridge_fail("premature track end on lavalink HTTP bridge")
                    else:
                        record_fail = getattr(ll, "record_provider_failure", None) if ll else None
                        if callable(record_fail):
                            fail_provider = (
                                getattr(self, "_lavalink_active_provider", None)
                                or self.current.metadata.provider
                            )
                            record_fail(
                                fail_provider,
                                "premature track end on lavalink",
                            )
                if self.current is not None and wall_played >= _RECOVERY_RESET_SECONDS:
                    # Reset retry window after sustained healthy playback while respecting total cap.
                    self.current.retry_count = 0
                cur_recoveries = (
                    int(getattr(self.current, "recovery_attempts", 0)) if self.current else 0
                )
                can_retry_bridge_fallback = (
                    self._active_backend == "lavalink"
                    and self._lavalink_used_http_bridge
                    and self.current is not None
                    and self.current.retry_count == 1
                )
                if (
                    self.current is not None
                    and cur_recoveries < _MAX_TRACK_RECOVERIES
                    and (self.current.retry_count == 0 or can_retry_bridge_fallback)
                    and self.current.metadata.provider not in {"direct", "attachment"}
                ):
                    failed_backend = self._active_backend
                    was_bridge = self._lavalink_used_http_bridge
                    self.current.retry_count += 1
                    with contextlib.suppress(AttributeError):
                        self.current.recovery_attempts = cur_recoveries + 1
                    track_key = self.current.metadata.track_id or self.current.metadata.webpage_url
                    if was_bridge:
                        self._preresolved_bridge_encoded.pop(track_key, None)
                    reuse_bridge_url = (
                        failed_backend == "lavalink"
                        and was_bridge
                        and self._is_stream_url_fresh(self.current.metadata)
                        and bool(self.current.metadata.http_headers)
                    )
                    if not reuse_bridge_url:
                        ytdlp_mod = getattr(self.bot, "ytdlp_provider", None)
                        invalidate_fn = getattr(ytdlp_mod, "invalidate_cached_stream", None)
                        if callable(invalidate_fn):
                            invalidate_fn(self.current.metadata.webpage_url)
                        self.current.metadata.needs_stream_refresh = True
                        self.current.metadata.stream_url = None
                        self.current.metadata.stream_expires_at = None
                    self.current.metadata.encoded_track = None
                    duration = self.current.metadata.duration
                    if duration and duration > 2:
                        resume_pos = min(resume_pos, float(duration - 2))
                    if (
                        self.current.metadata.is_live
                        or (failed_backend == "lavalink" and wall_played < 5.0)
                        or (failed_backend == "ffmpeg" and wall_played < 3.0)
                    ):
                        resume_pos = 0.0
                    ll = self._lavalink_manager()
                    bridge_cooled_fn = (
                        getattr(ll, "is_http_bridge_cooled_down", None) if ll is not None else None
                    )
                    ll_bridge_cooled = (
                        bool(bridge_cooled_fn()) if callable(bridge_cooled_fn) else False
                    )
                    can_retry_bridge = (
                        failed_backend == "lavalink"
                        and not was_bridge
                        and not ll_bridge_cooled
                        and ll is not None
                        and getattr(self.bot, "ytdlp_provider", None) is not None
                        and self.current.metadata.provider not in {"direct", "attachment", "radio"}
                    )
                    if can_retry_bridge:
                        logger.info(
                            "Retrying '%s' via Lavalink HTTP stream bridge (yt-dlp -> Lavalink) after native source error.",
                            self.current.metadata.title,
                            extra={"guild_id": self.guild_id},
                        )
                    elif failed_backend == "lavalink":
                        self._pin_ffmpeg_session(
                            "lavalink HTTP bridge error" if was_bridge else "lavalink stream error"
                        )
                        logger.info(
                            "Retrying '%s' via FFmpeg fallback after Lavalink %s error%s.",
                            self.current.metadata.title,
                            "HTTP bridge" if was_bridge else "stream",
                            " (reusing extracted URL)" if reuse_bridge_url else "",
                            extra={"guild_id": self.guild_id},
                        )
                    if metrics is not None:
                        metrics.stream_recoveries += 1
                    settings = await self.sync_defaults()
                    await self._start_track_locked(
                        self.current,
                        start_seconds=max(0.0, resume_pos),
                        settings=settings,
                        record_history=False,
                        force_ffmpeg=failed_backend == "lavalink" and not can_retry_bridge,
                        force_lavalink_bridge=can_retry_bridge,
                    )
                    return
                self._consecutive_failures += 1

            if (
                not ffmpeg_failed
                and self._active_backend == "lavalink"
                and self.current is not None
                and wall_played >= 10.0
            ):
                ll = self._lavalink_manager()
                if self._lavalink_used_http_bridge:
                    record_bridge_ok = (
                        getattr(ll, "record_http_bridge_success", None) if ll else None
                    )
                    if callable(record_bridge_ok):
                        record_bridge_ok()
                else:
                    record_ok = getattr(ll, "record_provider_success", None) if ll else None
                    if callable(record_ok):
                        ok_provider = (
                            getattr(self, "_lavalink_active_provider", None)
                            or self.current.metadata.provider
                        )
                        record_ok(ok_provider)

            if self.sleep_after_current:
                self.sleep_after_current = False
                if self.session_tracks_played > 0 or self.session_log:
                    self.last_session_recap = self.snapshot_session_recap(reason="Sleep timer")
                await self._disconnect_locked(reason="Sleep timer")
                await self._send_notice(
                    "Sleep Timer",
                    "Track finished. Szeckbot disconnected as scheduled.",
                )
                await self._refresh_panel_soon(force=True)
                return

            if not ffmpeg_failed:
                if self.current is not None:
                    self.current.retry_count = 0
                    with contextlib.suppress(AttributeError):
                        self.current.recovery_attempts = 0
                logger.info(
                    "Track ended normally (rc=%s wall=%.2fs stderr=%s)",
                    rc,
                    wall_played,
                    stderr_summary or "none",
                    extra={"guild_id": self.guild_id},
                )

            await self._advance_locked(reason="error" if ffmpeg_failed else "ended")

    async def _advance_locked(self, *, reason: str, record_previous: bool = True) -> None:
        self._finalize_lastfm_track_locked()
        settings = await self.sync_defaults()
        loop_for_pop = (
            LoopMode.OFF
            if reason in {"skip", "error"} and self.loop_mode == LoopMode.TRACK
            else self.loop_mode
        )
        previous_for_pop = self.current if record_previous else None
        next_track = self.queue.pop_next(previous_for_pop, loop_for_pop)

        if next_track is None and self.autoplay and self.current is not None and reason != "error":
            try:
                recent_urls = await self.bot.history_repo.get_recent_track_urls(
                    self.guild_id, limit=30
                )
                skip_repo = getattr(self.bot, "skip_signal_repo", None)
                skipped_urls: set[str] = set()
                skipped_artists: set[str] = set()
                if skip_repo is not None:
                    skipped_urls, skipped_artists = await skip_repo.get_downweighted(self.guild_id)
                autoplay_mode = str(getattr(settings, "autoplay_mode", "balanced") or "balanced")
                related = await self.bot.media_resolver.get_related_tracks(
                    self.current.metadata,
                    exclude_urls=recent_urls | skipped_urls,
                    limit=10,
                    mode=autoplay_mode,
                )
                if related:
                    from szeckbot.providers.autoplay_ranker import choose_autoplay_candidate

                    recent_titles = [
                        str(e.get("title") or "") for e in self.session_log[-30:] if e.get("title")
                    ]
                    recent_artists = [
                        str(e.get("artist") or "") for e in self.session_log[-5:] if e.get("artist")
                    ]
                    preferred_artists: set[str] = {
                        str(e.get("artist") or "")
                        for e in self.session_log[-25:]
                        if e.get("status") == "played" and e.get("artist")
                    }
                    get_guild_stats = getattr(self.bot.history_repo, "get_guild_stats", None)
                    if callable(get_guild_stats):
                        try:
                            stats = await get_guild_stats(self.guild_id, top_n=8)
                            for entry in getattr(stats, "top_artists", ()):
                                label = str(getattr(entry, "label", "") or "").strip()
                                if label:
                                    preferred_artists.add(label)
                        except Exception as stats_exc:
                            logger.debug(
                                "Autoplay taste stats unavailable for guild %s: %s",
                                self.guild_id,
                                stats_exc,
                            )
                    exclude_ids = (
                        {self.current.metadata.track_id}
                        if getattr(self.current.metadata, "track_id", "")
                        else set()
                    )
                    chosen = choose_autoplay_candidate(
                        related,
                        seed_artist=self.current.metadata.artist or "",
                        mode=autoplay_mode,
                        exclude_urls=recent_urls | skipped_urls,
                        exclude_track_ids=exclude_ids,
                        skipped_artists=skipped_artists,
                        recent_titles=recent_titles,
                        recent_artists=recent_artists,
                        preferred_artists=preferred_artists,
                        top_k=3,
                    )
                    if chosen is None:
                        chosen = related[0]
                    next_track = QueuedTrack(
                        metadata=chosen,
                        requester_id=self.bot.user.id if self.bot.user else 0,
                        requester_name=f"Autoplay ({autoplay_mode.title()})",
                        request_channel_id=self.current.request_channel_id,
                    )
                    metrics = self._metrics()
                    if metrics is not None:
                        metrics.autoplay_selections += 1
            except Exception as exc:
                logger.debug("Autoplay lookup failed for guild %s: %s", self.guild_id, exc)

        if next_track is None and reason != "error":
            next_track = await self._resolve_idle_fallback_locked(settings)

        if next_track is not None:
            await self._start_track_locked(next_track, settings=settings, announce_track=True)
            return

        self._stop_playback_locked()
        self.current = None
        self.vote_skips.clear()
        self._schedule_inactivity_check_locked(settings)
        await self._refresh_panel_soon(force=True)

    async def _resolve_idle_fallback_locked(self, settings: GuildSettings) -> QueuedTrack | None:
        """Load the configured server idle fallback (radio station or shared playlist)."""
        fb_type = str(getattr(settings, "idle_fallback_type", "") or "").strip().lower()
        fb_value = str(getattr(settings, "idle_fallback_value", "") or "").strip()
        if fb_type not in {"radio", "playlist"} or not fb_value:
            return None

        now = time.monotonic()
        last_key = getattr(self, "_last_idle_fallback_key", "")
        last_ts = float(getattr(self, "_last_idle_fallback_ts", 0.0) or 0.0)
        current_key = f"{fb_type}:{fb_value.lower()}"
        # Guard against tight restart loops when a stream ends or fails rapidly.
        if last_key == current_key and (now - last_ts) < 15.0:
            return None
        self._last_idle_fallback_key = current_key
        self._last_idle_fallback_ts = now

        requester_id = self.bot.user.id if self.bot.user else 0
        channel_id = self.current.request_channel_id if self.current is not None else 0
        try:
            if fb_type == "radio":
                resolved = await self.bot.media_resolver.resolve_query(
                    f"radio:{fb_value}",
                    guild_id=self.guild_id,
                    enabled_sources_csv=getattr(settings, "enabled_sources", "") or "",
                    disabled_sources_csv=getattr(settings, "disabled_sources", "") or "",
                )
                if isinstance(resolved, TrackMetadata):
                    return QueuedTrack(
                        metadata=resolved,
                        requester_id=requester_id,
                        requester_name="Idle Fallback (Radio)",
                        request_channel_id=channel_id,
                    )
                return None

            playlist_repo = getattr(self.bot, "playlist_repo", None)
            if playlist_repo is None:
                return None
            record = None
            if fb_value.isdigit():
                candidate = await playlist_repo.get_playlist_by_id(int(fb_value))
                if (
                    candidate is not None
                    and candidate.guild_id == self.guild_id
                    and candidate.visibility == "shared"
                ):
                    record = candidate
            if record is None:
                record = await playlist_repo.get_accessible_playlist(self.guild_id, 0, fb_value)
            if record is None:
                return None
            items = await playlist_repo.get_items(record.id)
            if not items:
                return None
            queued: list[QueuedTrack] = []
            registry = getattr(self.bot, "provider_registry", None)
            enabled_csv = getattr(settings, "enabled_sources", "") or ""
            disabled_csv = getattr(settings, "disabled_sources", "") or ""
            for item in items:
                provider = item.provider or "ytdlp"
                if (
                    registry is not None
                    and callable(getattr(registry, "is_source_allowed", None))
                    and not registry.is_source_allowed(
                        provider,
                        enabled_sources_csv=enabled_csv,
                        disabled_sources_csv=disabled_csv,
                    )
                ):
                    continue
                meta = TrackMetadata(
                    track_id=f"pl:{record.id}:{item.id}",
                    title=item.title,
                    artist=item.artist or "Unknown",
                    webpage_url=item.url,
                    provider=provider,
                    duration=item.duration,
                    thumbnail_url=item.thumbnail_url,
                    needs_stream_refresh=True,
                )
                queued.append(
                    QueuedTrack(
                        metadata=meta,
                        requester_id=requester_id,
                        requester_name=f"Idle Fallback ({record.name})",
                        request_channel_id=channel_id,
                    )
                )
            first = queued[0]
            for extra in queued[1:]:
                self.queue.add(extra)
            self.schedule_preresolve()
            return first
        except Exception as exc:
            logger.debug(
                "Idle fallback (%s=%r) failed for guild %s: %s",
                fb_type,
                fb_value,
                self.guild_id,
                exc,
            )
            return None

    def schedule_preresolve(self) -> None:
        """Schedule stream URL pre-resolution for head-of-queue tracks after queue edits."""
        self._schedule_preresolve_locked()

    def _schedule_preresolve_locked(self) -> None:
        from szeckbot.providers.metadata_resolver import is_metadata_only_url

        now = time.monotonic()
        ll = self._lavalink_manager()
        cooled_down_fn = getattr(ll, "is_provider_cooled_down", None) if ll is not None else None
        supports_source_fn = getattr(ll, "supports_source", None) if ll is not None else None
        bridge_cooled_fn = (
            getattr(ll, "is_http_bridge_cooled_down", None) if ll is not None else None
        )
        ll_bridge_cooled = bool(bridge_cooled_fn()) if callable(bridge_cooled_fn) else False
        is_lavalink_active = self._active_backend == "lavalink" and not self._is_ffmpeg_sticky()
        default_search_src = str(
            getattr(getattr(self.bot, "config", None), "default_search_source", "youtube")
            or "youtube"
        ).lower()
        bridge_cache: dict[str, tuple[str, str]] | None = getattr(
            self, "_preresolved_bridge_encoded", None
        )

        candidates: list[tuple[QueuedTrack, bool]] = []
        for track in self.queue.items[:3]:
            key = track.metadata.track_id or track.metadata.webpage_url
            retry_at = self._preresolve_retry_after.get(key, 0.0)
            if retry_at > now:
                continue
            is_meta_only = bool(getattr(track.metadata, "search_query", None)) or bool(
                is_metadata_only_url(track.metadata.webpage_url)
            )
            ll_supports_provider = (
                supports_source_fn(track.metadata.provider)
                if callable(supports_source_fn)
                else None
            )
            meta_unsupported_on_ll = is_meta_only and ll_supports_provider is False
            effective_provider = (
                default_search_src if meta_unsupported_on_ll else track.metadata.provider
            )
            provider_cooled_down = callable(cooled_down_fn) and bool(
                cooled_down_fn(effective_provider)
                if meta_unsupported_on_ll
                else (cooled_down_fn(track.metadata.provider) or cooled_down_fn(effective_provider))
            )
            needs_url = not track.metadata.stream_url or track.metadata.needs_stream_refresh
            is_expiring = (
                track.metadata.stream_expires_at is not None
                and track.metadata.stream_expires_at <= now + 90.0
            )
            if is_lavalink_active and not provider_cooled_down:
                # Lavalink resolves its own native stream URLs; avoid spawning yt-dlp/Deno CPU spikes.
                continue
            need_bridge_preload = (
                is_lavalink_active
                and provider_cooled_down
                and not ll_bridge_cooled
                and track.metadata.provider not in {"direct", "attachment", "radio"}
                and (
                    bridge_cache is None
                    or key not in bridge_cache
                    or bridge_cache[key][0] != track.metadata.stream_url
                )
            )
            if needs_url or is_expiring or need_bridge_preload:
                candidates.append((track, provider_cooled_down))
        if not candidates:
            return
        if self._pre_resolve_task and not self._pre_resolve_task.done():
            return

        async def _worker() -> None:
            ytdlp = getattr(self.bot, "ytdlp_provider", None)
            load_fn = getattr(ll, "load_tracks", None) if ll is not None else None
            for track, provider_cooled_down in candidates:
                key = track.metadata.track_id or track.metadata.webpage_url
                try:
                    check_now = time.monotonic()
                    expiring = (
                        track.metadata.stream_expires_at is not None
                        and track.metadata.stream_expires_at <= check_now + 90.0
                    )
                    if (
                        not track.metadata.stream_url
                        or track.metadata.needs_stream_refresh
                        or expiring
                    ):
                        is_deferred_meta = bool(getattr(track.metadata, "search_query", None)) or (
                            is_metadata_only_url(track.metadata.webpage_url)
                        )
                        force_direct = not is_deferred_meta and (
                            not is_lavalink_active or provider_cooled_down
                        )
                        if (
                            force_direct
                            and ytdlp is not None
                            and track.metadata.provider not in {"direct", "attachment", "radio"}
                        ):
                            resolved = await ytdlp.resolve_stream(track.metadata)
                        else:
                            cur_settings = await self.sync_defaults()
                            resolved = await _call_ensure_stream_ready(
                                self.bot.media_resolver,
                                track.metadata,
                                guild_id=self.guild_id,
                                force_ffmpeg=not is_lavalink_active,
                                enabled_sources_csv=str(
                                    getattr(cur_settings, "enabled_sources", "") or ""
                                ),
                                disabled_sources_csv=str(
                                    getattr(cur_settings, "disabled_sources", "") or ""
                                ),
                            )
                        track.metadata = resolved
                        # If the refreshed URL still expires immediately, cool down to prevent loops.
                        new_exp = getattr(resolved, "stream_expires_at", None)
                        if new_exp is not None and new_exp <= time.monotonic() + 90.0:
                            self._preresolve_retry_after[key] = time.monotonic() + 60.0
                        else:
                            self._preresolve_retry_after.pop(key, None)

                    resolved_key = track.metadata.track_id or track.metadata.webpage_url
                    bridge_cooled_now = (
                        bool(bridge_cooled_fn()) if callable(bridge_cooled_fn) else False
                    )
                    if (
                        is_lavalink_active
                        and provider_cooled_down
                        and not bridge_cooled_now
                        and callable(load_fn)
                        and track.metadata.stream_url
                        and track.metadata.provider not in {"direct", "attachment", "radio"}
                        and isinstance(bridge_cache, dict)
                        and (
                            resolved_key not in bridge_cache
                            or bridge_cache[resolved_key][0] != track.metadata.stream_url
                        )
                    ):
                        bridge_res = await load_fn(track.metadata.stream_url)
                        tracks_loaded = getattr(bridge_res, "tracks", None) or []
                        if tracks_loaded:
                            enc = getattr(tracks_loaded[0], "encoded_track", None)
                            if enc:
                                bridge_cache[resolved_key] = (track.metadata.stream_url, enc)
                        else:
                            # Do NOT trip the global Lavalink HTTP bridge cooldown from a
                            # speculative background queue pre-load while live playback may be
                            # streaming cleanly. Instead, evict the rejected URL and back off
                            # this track so playback refreshes cleanly when its turn arrives.
                            invalidate_fn = getattr(ytdlp, "invalidate_cached_stream", None)
                            if callable(invalidate_fn):
                                invalidate_fn(track.metadata.webpage_url)
                            bridge_cache.pop(resolved_key, None)
                            track.metadata.stream_url = None
                            track.metadata.stream_expires_at = None
                            track.metadata.needs_stream_refresh = True
                            self._preresolve_retry_after[key] = time.monotonic() + 60.0
                            err_msg = getattr(bridge_res, "error_message", None)
                            if err_msg:
                                logger.debug(
                                    "Background HTTP bridge pre-load failed for '%s' (not tripping global cooldown): %s",
                                    track.metadata.title,
                                    err_msg,
                                    extra={"guild_id": self.guild_id},
                                )
                except asyncio.CancelledError:
                    return
                except Exception as exc:
                    self._preresolve_retry_after[key] = time.monotonic() + 60.0
                    logger.debug("Background pre-resolve skipped: %s", exc)
            # Prune expired backoff entries and bound bridge cache size.
            cutoff = time.monotonic()
            if len(self._preresolve_retry_after) > 64:
                self._preresolve_retry_after = {
                    k: v for k, v in self._preresolve_retry_after.items() if v > cutoff
                }
            if isinstance(bridge_cache, dict) and len(bridge_cache) > 64:
                active_keys = {
                    t.metadata.track_id or t.metadata.webpage_url for t in self.queue.items[:16]
                }
                for stale_k in list(bridge_cache.keys()):
                    if stale_k not in active_keys:
                        bridge_cache.pop(stale_k, None)

        self._pre_resolve_task = self.bot.track_task(_worker(), name=f"preresolve:{self.guild_id}")

    def _schedule_sponsorblock_locked(self, track: QueuedTrack, start_seconds: float) -> None:
        vid = extract_youtube_video_id(track.metadata.webpage_url)
        if not vid:
            return

        async def _worker() -> None:
            try:
                settings = await self.bot.settings_repo.get_settings(self.guild_id)
                cats = [c.strip() for c in settings.sponsorblock_categories.split(",") if c.strip()]
                segments = await self.bot.sponsorblock_client.get_segments(
                    self.bot.http_session, vid, categories=cats
                )
                if not segments:
                    return
                track.sponsor_segments = segments

                while True:
                    async with self.lock:
                        if self.current is not track or self.state == PlayerState.IDLE:
                            return
                        if self.state == PlayerState.PAUSED:
                            sleep_for = 1.0
                            target_seg = None
                        else:
                            pos = self.playback_position()
                            target_seg = next(
                                (s for s in segments if s.end_time - 0.5 > pos),
                                None,
                            )
                            if target_seg is None:
                                return
                            if target_seg.start_time <= pos < target_seg.end_time - 0.5:
                                settings_now = await self.sync_defaults()
                                metrics = self._metrics()
                                if metrics is not None:
                                    metrics.sponsorblock_skips += 1
                                if self._active_backend == "lavalink":
                                    ll = self._lavalink_manager()
                                    if ll is not None:
                                        await ll.seek(self.guild_id, target_seg.end_time)
                                        self._base_position = target_seg.end_time
                                        self._started_monotonic = time.monotonic()
                                        await self._refresh_panel_soon(force=True)
                                        continue
                                await self._start_track_locked(
                                    track,
                                    start_seconds=target_seg.end_time,
                                    settings=settings_now,
                                    record_history=False,
                                )
                                return
                            sleep_for = min(
                                2.0,
                                max(
                                    0.1,
                                    (target_seg.start_time - pos)
                                    / self.filter_profile.effective_speed,
                                ),
                            )
                    await asyncio.sleep(sleep_for)
            except asyncio.CancelledError:
                return
            except Exception as exc:
                logger.debug("SponsorBlock worker ended: %s", exc)

        self._sponsor_task = self.bot.track_task(_worker(), name=f"sponsorblock:{self.guild_id}")

    def _cancel_sponsor_task(self) -> None:
        task = self._sponsor_task
        self._sponsor_task = None
        self._cancel_task(task)

    def _schedule_lavalink_watchdog_locked(self, track: QueuedTrack, generation: int) -> None:
        """Guard against a dropped/missed Lavalink TrackEndEvent so the queue never stalls."""
        self._cancel_lavalink_watchdog_task()
        if track.metadata.is_live:
            return
        duration = track.metadata.duration
        duration_ms = int(duration * 1000) if duration and duration > 0 else None

        async def _check_remote_done(ll: Any) -> tuple[bool, int | None]:
            fetch_fn = getattr(ll, "fetch_player", None)
            if not callable(fetch_fn):
                return False, None
            remote = await fetch_fn(self.guild_id)
            if not isinstance(remote, dict):
                return True, None
            if remote.get("track") is None:
                return True, None
            state = remote.get("state")
            if isinstance(state, dict) and state.get("paused"):
                return False, None
            pos_raw = state.get("position") if isinstance(state, dict) else None
            pos_ms = int(pos_raw) if isinstance(pos_raw, (int, float)) else None
            return False, pos_ms

        def _trigger_missed_end() -> None:
            self._lavalink_ended_encoded = self._lavalink_active_encoded
            self._lavalink_ended_gen = generation
            self._lavalink_active_encoded = None
            sched = getattr(self.bot, "schedule_track_end", None)
            if callable(sched):
                if self.assigned_bot_index != 0:
                    sched(self.guild_id, generation, False, bot_index=self.assigned_bot_index)
                else:
                    sched(self.guild_id, generation, False)
            else:
                self.bot.track_task(
                    self.handle_track_end(generation, False),
                    name=f"track_end:{self.guild_id}:{self.assigned_bot_index}:{generation}",
                )

        async def _worker() -> None:
            last_remote_pos: int | None = None
            stalled_checks = 0
            try:
                while True:
                    sleep_for = 4.0
                    if self.state == PlayerState.PLAYING and duration is not None:
                        speed = max(0.25, self.filter_profile.effective_speed)
                        remaining = max(0.0, (duration - self.playback_position()) / speed)
                        if remaining > 12.0:
                            sleep_for = min(10.0, remaining - 4.0)
                    await asyncio.sleep(sleep_for)

                    if generation != self._generation or self._active_backend != "lavalink":
                        return
                    if self.state == PlayerState.IDLE or self.current is not track:
                        return
                    if self.state == PlayerState.PAUSED:
                        last_remote_pos = None
                        stalled_checks = 0
                        continue

                    ll = self._lavalink_manager()
                    if ll is None:
                        return

                    cached_fn = getattr(ll, "cached_player_state", None)
                    cached = cached_fn(self.guild_id) if callable(cached_fn) else None
                    should_probe = False
                    if cached is not None and cached.get("encoded_track") is None:
                        should_probe = True
                    elif duration is not None and duration_ms is not None:
                        speed = max(0.25, self.filter_profile.effective_speed)
                        local_elapsed = self._base_position
                        if self._started_monotonic is not None:
                            local_elapsed += (
                                max(0.0, time.monotonic() - self._started_monotonic) * speed
                            )
                        cached_pos = cached.get("position_ms") if cached is not None else None
                        if (
                            cached is not None
                            and cached_pos is not None
                            and cached_pos >= duration_ms - 1500
                        ):
                            updated_at = float(cached.get("updated_at") or 0.0)
                            if updated_at > 0 and time.monotonic() - updated_at >= 5.0:
                                should_probe = True
                        elif local_elapsed >= float(duration) + 6.0:
                            should_probe = True

                    if not should_probe:
                        continue

                    remote_done, remote_pos = await _check_remote_done(ll)
                    if generation != self._generation or self._active_backend != "lavalink":
                        return
                    if self.state != PlayerState.PLAYING or self.current is not track:
                        return
                    if remote_done:
                        # One extra brief grace moment for a legitimate TrackEndEvent to arrive.
                        await asyncio.sleep(2.0)
                        if (
                            generation != self._generation
                            or self._active_backend != "lavalink"
                            or self.state != PlayerState.PLAYING
                            or self.current is not track
                            or self._lavalink_ended_gen == generation
                        ):
                            return
                        logger.warning(
                            "Lavalink TrackEndEvent missed for '%s' (gen=%d remote_pos=%s); advancing queue.",
                            track.metadata.title,
                            generation,
                            remote_pos,
                            extra={"guild_id": self.guild_id},
                        )
                        _trigger_missed_end()
                        return

                    if remote_pos is not None and duration_ms is not None:
                        if last_remote_pos is not None and remote_pos == last_remote_pos:
                            stalled_checks += 1
                        else:
                            stalled_checks = 0
                        last_remote_pos = remote_pos
                        if stalled_checks >= 2 and remote_pos >= duration_ms - 5000:
                            if self._lavalink_ended_gen == generation:
                                return
                            logger.warning(
                                "Lavalink track '%s' stalled near end (pos=%dms/%dms); advancing queue.",
                                track.metadata.title,
                                remote_pos,
                                duration_ms,
                                extra={"guild_id": self.guild_id},
                            )
                            _trigger_missed_end()
                            return
            except asyncio.CancelledError:
                return
            except Exception as exc:
                logger.debug("Lavalink watchdog ended for guild %s: %s", self.guild_id, exc)

        self._lavalink_watchdog_task = self.bot.track_task(
            _worker(), name=f"ll_watchdog:{self.guild_id}:{generation}"
        )

    def _cancel_lavalink_watchdog_task(self) -> None:
        task = self._lavalink_watchdog_task
        self._lavalink_watchdog_task = None
        self._cancel_task(task)

    def _schedule_inactivity_check_locked(self, settings: GuildSettings) -> None:
        self._cancel_inactivity_task()
        if settings.stay_24_7:
            return
        timeout = max(30, settings.inactivity_timeout)
        vc = self._get_voice_client()
        if vc is None or not vc.is_connected():
            return

        async def _worker() -> None:
            try:
                await asyncio.sleep(timeout)
                async with self.lock:
                    vc_now = self._get_voice_client()
                    if vc_now is None or not vc_now.is_connected():
                        return
                    settings_now = await self.bot.settings_repo.get_settings(self.guild_id)
                    if settings_now.stay_24_7:
                        return
                    listeners = (
                        [m for m in vc_now.channel.members if not m.bot] if vc_now.channel else []
                    )
                    if not listeners or self.state == PlayerState.IDLE:
                        await self._disconnect_locked(reason="Inactivity disconnect")
                        await self._send_notice(
                            "Left Voice Channel",
                            f"Disconnected after {timeout}s of inactivity.",
                        )
                        await self._refresh_panel_soon(force=True)
            except asyncio.CancelledError:
                return

        self._inactivity_task = self.bot.track_task(_worker(), name=f"inactivity:{self.guild_id}")

    @staticmethod
    def _cancel_task(task: asyncio.Task[None] | None) -> None:
        """Cancel a background task unless it is the currently running task.

        Background workers (sleep timer, SponsorBlock seek, inactivity) call code
        paths that cancel their own task handles. Cancelling the current task
        makes the next await raise CancelledError and silently aborts cleanup.
        """
        if task is None or task.done():
            return
        try:
            current = asyncio.current_task()
        except RuntimeError:
            current = None
        if task is not current:
            task.cancel()

    def _cancel_inactivity_task(self) -> None:
        task = self._inactivity_task
        self._inactivity_task = None
        self._cancel_task(task)

    def _cancel_sleep_task(self) -> None:
        task = self._sleep_task
        self._sleep_task = None
        self._cancel_task(task)

    def _schedule_panel_refresh_locked(self) -> None:
        self._cancel_panel_task()

        async def _ticker() -> None:
            try:
                while self.state in {PlayerState.PLAYING, PlayerState.PAUSED}:
                    await asyncio.sleep(2.0)
                    if self.state != PlayerState.PLAYING:
                        continue
                    self._panel_tick_count += 1
                    if self._panel_tick_count % 14 == 0:
                        self._schedule_preresolve_locked()
                    if self._panel_tick_count % 4 == 0:
                        if self.assigned_bot_index != 0:
                            await self.bot.refresh_now_playing_panel(
                                self.guild_id, bot_index=self.assigned_bot_index
                            )
                        else:
                            await self.bot.refresh_now_playing_panel(self.guild_id)
                        continue
                    web_srv = getattr(self.bot, "web_server", None)
                    ws_hub = getattr(web_srv, "ws_hub", None) if web_srv is not None else None
                    has_subs = (
                        getattr(ws_hub, "has_subscribers", None) if ws_hub is not None else None
                    )
                    if callable(has_subs) and has_subs(self.guild_id, self.assigned_bot_index):
                        with contextlib.suppress(Exception):
                            await ws_hub.broadcast_state(  # type: ignore[union-attr]
                                self.guild_id, bot_index=self.assigned_bot_index
                            )
            except asyncio.CancelledError:
                return

        self._panel_task = self.bot.track_task(_ticker(), name=f"panel:{self.guild_id}")

    def _cancel_panel_task(self) -> None:
        task = self._panel_task
        self._panel_task = None
        self._cancel_task(task)

    async def _refresh_panel_soon(self, *, force: bool = False) -> None:
        self._touch_activity()
        now = time.monotonic()
        if not force and now - self._last_panel_update < 2.0:
            return
        self._last_panel_update = now
        if self.assigned_bot_index != 0:
            coro = self.bot.refresh_now_playing_panel(
                self.guild_id, bot_index=self.assigned_bot_index
            )
        else:
            coro = self.bot.refresh_now_playing_panel(self.guild_id)
        self.bot.track_task(coro, name=f"panel_refresh:{self.guild_id}")
        persister = getattr(self.bot, "session_persister", None)
        if persister is not None:
            persister.schedule()

    async def evaluate_voice_presence(self, settings: GuildSettings) -> None:
        """Called on voice_state_update when members join/leave the bot's VC."""
        async with self.lock:
            vc = self._get_voice_client()
            if vc is None or not vc.is_connected() or vc.channel is None:
                return
            listeners = [m for m in vc.channel.members if not m.bot]
            if not listeners and not settings.stay_24_7:
                if self.state == PlayerState.PLAYING and self.current is not None:
                    pause_pos = self.playback_position()
                    paused_ok = False
                    if self._active_backend == "lavalink":
                        ll = self._lavalink_manager()
                        if ll is not None:
                            try:
                                await ll.set_paused(self.guild_id, True)
                                paused_ok = True
                            except Exception as exc:
                                logger.warning(
                                    "Empty-VC auto-pause failed on Lavalink: %s",
                                    exc,
                                    extra={"guild_id": self.guild_id},
                                )
                    elif vc.is_playing():
                        try:
                            vc.pause()
                            paused_ok = True
                        except Exception as exc:
                            logger.warning(
                                "Empty-VC auto-pause failed on voice client: %s",
                                exc,
                                extra={"guild_id": self.guild_id},
                            )
                    if paused_ok:
                        self._base_position = pause_pos
                        self._started_monotonic = None
                        self.transition(PlayerState.PAUSED)
                        self._auto_paused_empty_vc = True
                        await self._refresh_panel_soon(force=True)
                self._schedule_inactivity_check_locked(settings)
            elif listeners:
                if (
                    self._auto_paused_empty_vc
                    and self.state == PlayerState.PAUSED
                    and self.current is not None
                ):
                    self._auto_paused_empty_vc = False
                    self._cancel_inactivity_task()
                    if self._pending_filter_reapply:
                        self._pending_filter_reapply = False
                        await self._start_track_locked(
                            self.current,
                            start_seconds=self._base_position,
                            settings=settings,
                            record_history=False,
                        )
                    elif self._active_backend == "lavalink":
                        ll = self._lavalink_manager()
                        if ll is not None:
                            try:
                                await ll.set_paused(self.guild_id, False)
                                self._started_monotonic = time.monotonic()
                                self.transition(PlayerState.PLAYING)
                                await self._refresh_panel_soon(force=True)
                            except Exception as exc:
                                logger.warning(
                                    "Auto-resume failed on Lavalink: %s",
                                    exc,
                                    extra={"guild_id": self.guild_id},
                                )
                    elif vc.is_paused():
                        vc.resume()
                        vc_player = getattr(vc, "_player", None)
                        if vc_player is not None and hasattr(vc_player, "_start"):
                            vc_player.loops = 0
                            vc_player._start = time.perf_counter()
                        self._started_monotonic = time.monotonic()
                        self.transition(PlayerState.PLAYING)
                        await self._refresh_panel_soon(force=True)
                elif self.state == PlayerState.PLAYING:
                    self._cancel_inactivity_task()

    async def handle_bot_disconnected(
        self, *, expected_voice_generation: int | None = None
    ) -> None:
        """Handle unexpected or intentional bot voice disconnection cleanly."""
        if expected_voice_generation is None:
            expected_voice_generation = self._voice_generation
        async with self.lock:
            if expected_voice_generation != self._voice_generation:
                logger.info(
                    "Ignoring stale voice disconnect event (gen %s != %s)",
                    expected_voice_generation,
                    self._voice_generation,
                    extra={"guild_id": self.guild_id, "event": "voice_disconnect_stale"},
                )
                return
            vc = self._get_voice_client()
            if vc is not None and vc.is_connected() and self._is_bot_in_voice_channel():
                logger.info(
                    "Ignoring stale voice disconnect event; bot is connected to voice",
                    extra={"guild_id": self.guild_id, "event": "voice_disconnect_stale"},
                )
                return
            was_intentional = self.intentional_disconnect
            self.intentional_disconnect = False
            if self.session_tracks_played > 0:
                self.last_session_recap = self.snapshot_session_recap(
                    reason="Disconnected" if was_intentional else "Voice disconnected"
                )
            self._clear_ffmpeg_sticky()
            self._preresolved_bridge_encoded.clear()
            self._finalize_lastfm_track_locked()
            self._stop_playback_locked()
            self.queue.clear(record_undo=False)
            self.current = None
            self.loop_mode = LoopMode.OFF
            self.vote_skips.clear()
            self.sleep_deadline = None
            self.sleep_after_current = False
            self._pending_filter_reapply = False
            vc_channel_id = int(getattr(getattr(vc, "channel", None), "id", 0) or 0)
            self.session_started_at = None
            self.session_tracks_played = 0
            self.session_listeners.clear()
            self.session_log.clear()
            self._current_history_id = None
            self._active_opus_passthrough = False
            self._auto_paused_empty_vc = False
            self._cancel_inactivity_task()
            self._cancel_sleep_task()
            voice_status = getattr(self.bot, "voice_status", None)
            if voice_status is not None and vc_channel_id > 0:
                with contextlib.suppress(Exception):
                    voice_status.forget(vc_channel_id)
            if not was_intentional:
                session_repo = getattr(self.bot, "session_repo", None)
                mark_fn = getattr(session_repo, "mark_session_terminated", None)
                if callable(mark_fn):
                    with contextlib.suppress(Exception):
                        await mark_fn(
                            self.guild_id,
                            bot_index=self.assigned_bot_index,
                            was_kicked=True,
                            destroyed=False,
                        )
            logger.info(
                "Voice disconnected (intentional=%s)",
                was_intentional,
                extra={"guild_id": self.guild_id, "event": "voice_disconnect"},
            )
            await self._refresh_panel_soon(force=True)

    async def _send_notice(self, title: str, description: str) -> None:
        if self.last_text_channel_id is None:
            return
        channel: Any = self.bot.get_channel(self.last_text_channel_id)
        if isinstance(channel, discord.abc.Messageable):
            embed = discord.Embed(title=title, description=description, color=0x5865F2)
            with contextlib.suppress(Exception):
                await channel.send(embed=embed)

    async def play_soundboard_clip(
        self,
        file_path: str,
        voice_channel: discord.VoiceChannel | discord.StageChannel,
    ) -> None:
        """Play a short soundboard clip ephemerally without altering queue or track history."""
        async with self.lock:
            self._touch_activity()
            was_playing = self.state == PlayerState.PLAYING and self.current is not None
            was_paused = self.state == PlayerState.PAUSED and self.current is not None
            saved_track = self.current
            saved_pos = self.playback_position() if (was_playing or was_paused) else 0.0
            saved_state = self.state
            was_lavalink = self._active_backend == "lavalink"

            if was_playing or was_paused:
                self._base_position = saved_pos
                self._started_monotonic = None
            self._cancel_sponsor_task()

            if was_lavalink:
                ll = self._lavalink_manager()
                if ll is not None:
                    with contextlib.suppress(Exception):
                        await ll.stop_player(self.guild_id)
                self._active_backend = "ffmpeg"

            vc = await self.ensure_voice_connected(voice_channel, use_lavalink=False)

            if vc.is_playing() or vc.is_paused():
                self._generation += 1
                vc.stop()
                self._cleanup_active_source()
            else:
                self._generation += 1
                self._cleanup_active_source()
            clip_gen = self._generation

            done = asyncio.Event()
            opts = build_ffmpeg_options(
                file_path,
                start_seconds=0.0,
                filter_profile=FILTER_PRESETS["off"],
            )
            clip_source = ManagedFFmpegAudio(
                file_path,
                before_options=opts.get("before_options", ""),
                options=opts.get("options", "-vn"),
            )
            clip_tx = _create_volume_transformer(clip_source, self.volume / 100.0)
            self._active_source = clip_source
            self._transformer = clip_tx

            def _after_clip(err: Exception | None) -> None:
                loop = getattr(self.bot, "loop", None)
                if loop is None or loop.is_closed():
                    return
                loop.call_soon_threadsafe(done.set)

            try:
                prefill_fn = getattr(clip_source, "ensure_prefilled", None)
                if callable(prefill_fn):
                    await asyncio.gather(
                        self._wait_for_dave_ready(vc, timeout=8.0),
                        asyncio.to_thread(prefill_fn),
                    )
                else:
                    await self._wait_for_dave_ready(vc, timeout=8.0)

                install_audio_player_pacing_patch()
                self._tune_voice_encoder(vc)
                vc.play(clip_tx, **self._build_vc_play_kwargs(vc, after=_after_clip))
                self._tune_voice_encoder(vc)
            except Exception:
                with contextlib.suppress(Exception):
                    clip_source.terminate_process()
                if self._active_source is clip_source:
                    self._active_source = None
                    self._transformer = None
                raise

        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(done.wait(), timeout=12.0)

        async with self.lock:
            if self._active_source is clip_source:
                vc_now = self._get_voice_client()
                if vc_now is not None and (vc_now.is_playing() or vc_now.is_paused()):
                    with contextlib.suppress(Exception):
                        vc_now.stop()
                self._active_source = None
                self._transformer = None
            clip_source.terminate_process()
            # Abort restoration if another clip, skip, stop, or track change occurred while waiting.
            if self._generation != clip_gen:
                return
            if (
                was_playing
                and saved_track is not None
                and self.current is saved_track
                and saved_state == PlayerState.PLAYING
            ):
                settings = await self.sync_defaults()
                await self._start_track_locked(
                    saved_track,
                    start_seconds=saved_pos,
                    settings=settings,
                    record_history=False,
                )
            elif (
                was_paused
                and saved_track is not None
                and self.current is saved_track
                and saved_state == PlayerState.PAUSED
            ):
                # Mark pending reapply so the next /resume restarts cleanly from saved_pos
                self._base_position = saved_pos
                self._started_monotonic = None
                self._pending_filter_reapply = True
                await self._refresh_panel_soon(force=True)
