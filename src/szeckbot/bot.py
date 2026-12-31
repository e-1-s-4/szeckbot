"""Core Szeckbot client with AutoShardedBot, Orchestra, Web/Activity API, and graceful shutdown."""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import time
from collections.abc import Coroutine
from typing import Any, cast

import aiohttp
import discord
from discord import app_commands
from discord.ext import commands

from szeckbot.audio.disk_cache import DiskAudioCache
from szeckbot.audio.ffmpeg import ensure_windows_high_res_timer, set_ffmpeg_cap
from szeckbot.audio.lavalink import LavalinkManager
from szeckbot.audio.manager import PlayerManager
from szeckbot.audio.persistence import (
    DebouncedSessionPersister,
    compute_reconnect_backoff,
    serialize_filter_profile,
    should_rejoin_session,
)
from szeckbot.audio.queue import LoopMode, QueuedTrack
from szeckbot.audio.state import PlayerState
from szeckbot.audio.voice_status import VoiceStatusController, format_voice_status_text
from szeckbot.config import BotConfig
from szeckbot.db import (
    DatabaseManager,
    FavoritesRepository,
    FilterPresetRepository,
    HistoryRepository,
    LastFmRepository,
    ListenBrainzRepository,
    MediaLibraryRepository,
    PlaylistRepository,
    PodcastRepository,
    QueueSnapshotRepository,
    QuizRepository,
    ScheduleRepository,
    SessionRepository,
    SettingsRepository,
    SkipSignalRepository,
    SoundboardRepository,
    SpotifyRepository,
    UserPreferencesRepository,
)
from szeckbot.diagnostics import OperationalMetrics, ensure_opus_loaded
from szeckbot.executors import ExecutorPool
from szeckbot.orchestra import BotOrchestrator
from szeckbot.presence import PRESENCE_ROTATION_SECONDS, BotPresenceController
from szeckbot.providers import (
    DirectStreamProvider,
    LrclibClient,
    MediaResolver,
    MetadataResolver,
    PodcastProvider,
    ProviderRegistry,
    RadioProvider,
    SponsorBlockClient,
    TrackMetadata,
    YtDlpProvider,
)
from szeckbot.providers.lastfm import LastFmClient
from szeckbot.providers.listenbrainz import ListenBrainzClient
from szeckbot.providers.resilience import BreakerRegistry
from szeckbot.providers.spotify import SpotifyClient
from szeckbot.providers.ytdlp_updater import YtDlpUpdater
from szeckbot.quiz import QuizManager
from szeckbot.security import UserCooldownLimiter, redact_secrets
from szeckbot.security.pending_links import PendingLinkStore
from szeckbot.security.ssrf import make_safe_http_session, validate_http_url_async
from szeckbot.ui.assets import ensure_ui_application_emojis
from szeckbot.ui.embeds import build_now_playing_embed, error_embed
from szeckbot.ui.player_card import (
    NowPlayingCardView,
    get_cached_accent_color,
    populate_accent_color,
    supports_components_v2,
)
from szeckbot.ui.views import NowPlayingView
from szeckbot.web.server import WebServerManager

logger = logging.getLogger(__name__)

COGS = (
    "szeckbot.cogs.playback",
    "szeckbot.cogs.queue",
    "szeckbot.cogs.playlists",
    "szeckbot.cogs.discovery",
    "szeckbot.cogs.social",
    "szeckbot.cogs.settings",
    "szeckbot.cogs.utility",
    "szeckbot.cogs.lastfm",
    "szeckbot.cogs.spotify",
    "szeckbot.cogs.podcast",
    "szeckbot.cogs.listenbrainz",
    "szeckbot.cogs.library",
    "szeckbot.cogs.schedule",
)


class Szeckbot(commands.AutoShardedBot):
    """Multi-server Discord music bot client with sharding, orchestra, and Activity API."""

    def __init__(self, config: BotConfig) -> None:
        intents = discord.Intents.default()
        intents.voice_states = True
        # Privileged intent: only requested when explicitly enabled (request-channel mode).
        intents.message_content = bool(config.message_content_intent)

        shard_kwargs: dict[str, Any] = {}
        if config.sharded and config.shard_count is not None:
            shard_kwargs["shard_count"] = config.shard_count

        super().__init__(
            command_prefix=commands.when_mentioned,
            intents=intents,
            help_command=None,
            **shard_kwargs,
        )
        self.config = config
        self.started_at = time.monotonic()
        self.metrics = OperationalMetrics()
        set_ffmpeg_cap(config.max_concurrent_ffmpeg)

        self.executors = ExecutorPool(extract_workers=config.max_concurrent_extractions)
        self.breakers = BreakerRegistry()

        self.db = DatabaseManager(config.db_path)
        self.settings_repo = SettingsRepository(self.db)
        self.playlist_repo = PlaylistRepository(
            self.db,
            max_playlists_per_user=config.max_playlists_per_user,
            max_items_per_playlist=config.max_tracks_per_playlist,
        )
        self.favorites_repo = FavoritesRepository(self.db)
        self.history_repo = HistoryRepository(self.db)
        self.filter_repo = FilterPresetRepository(self.db)
        self.queue_snapshot_repo = QueueSnapshotRepository(self.db)
        self.user_prefs_repo = UserPreferencesRepository(self.db)
        self.session_repo = SessionRepository(self.db)
        self.soundboard_repo = SoundboardRepository(self.db)
        self.quiz_repo = QuizRepository(self.db)
        self.podcast_repo = PodcastRepository(self.db)
        self.skip_signal_repo = SkipSignalRepository(self.db)
        self.lastfm_repo = LastFmRepository(
            self.db,
            encryption_secret=config.session_secret,
            legacy_secret=config.discord_token,
        )
        self.spotify_repo = SpotifyRepository(
            self.db,
            encryption_secret=config.session_secret,
            legacy_secret=config.discord_token,
        )
        self.listenbrainz_repo = ListenBrainzRepository(
            self.db,
            encryption_secret=config.session_secret,
        )
        self.media_library_repo = MediaLibraryRepository(
            self.db,
            encryption_secret=config.session_secret,
        )
        self.schedule_repo = ScheduleRepository(self.db)
        self.pending_links: PendingLinkStore[dict[str, Any]] = PendingLinkStore()

        self.cooldowns = UserCooldownLimiter(max_calls=6, window_seconds=10.0)
        self.players = PlayerManager(self)
        self.orchestrator = BotOrchestrator(self, worker_tokens=config.worker_tokens)
        self.provider_registry = ProviderRegistry(
            breakers=self.breakers, youtube_disabled=config.disable_youtube
        )
        self.lavalink = LavalinkManager(
            config.lavalink_nodes,
            client_name=config.lavalink_client_name,
            resume_timeout=config.lavalink_resume_timeout,
            retry_amount=config.lavalink_retry_amount,
            search_prefix=config.lavalink_search_prefix,
        )
        self.lavalink.add_event_listener(self._handle_lavalink_event)
        self._lavalink_started = False

        self._http_session: aiohttp.ClientSession | None = None
        self.ytdlp_provider = YtDlpProvider(
            executor=self.executors,
            metrics=self.metrics,
            breakers=self.breakers,
            cookies_file=config.ytdlp_cookies_file,
            cookies_from_browser=config.ytdlp_cookies_from_browser,
            default_search_source=config.default_search_source,
            youtube_disabled=config.disable_youtube,
            pot_provider_url=config.pot_provider_url,
            youtube_po_token=config.youtube_po_token,
            proxy_urls=config.proxy_urls,
            yt_fallback=config.yt_fallback,
        )
        self.ytdlp_updater = YtDlpUpdater(
            config.db_path.parent,
            enabled=config.ytdlp_autoupdate,
            interval_hours=config.ytdlp_update_interval_hours,
            is_busy=lambda: self.players.active_count() > 0,
        )
        self.session_persister = DebouncedSessionPersister(
            self._persist_active_sessions,
            debounce_seconds=2.0,
        )
        self.direct_provider = DirectStreamProvider(user_agent=config.user_agent)
        self.metadata_resolver = MetadataResolver(user_agent=config.user_agent)
        self.radio_provider = RadioProvider(user_agent=config.user_agent)
        self.podcast_provider = PodcastProvider(user_agent=config.user_agent)
        self.lyrics_client = LrclibClient(user_agent=config.user_agent)
        self.sponsorblock_client = SponsorBlockClient(user_agent=config.user_agent)
        self.disk_cache: DiskAudioCache | None = (
            DiskAudioCache(
                config.disk_cache_dir,
                max_bytes=config.disk_cache_max_mb * 1024 * 1024,
            )
            if config.disk_cache_dir is not None
            else None
        )
        self.lastfm_client = LastFmClient(
            api_key=config.lastfm_api_key,
            api_secret=config.lastfm_api_secret,
        )
        self.listenbrainz_client = ListenBrainzClient()
        self.spotify_client = SpotifyClient(
            client_id=config.spotify_client_id,
            client_secret=config.spotify_client_secret,
            redirect_uri=config.spotify_redirect_uri,
        )
        self._media_resolver: MediaResolver | None = None
        self.quiz_manager = QuizManager(self)
        self.web_server = WebServerManager(self)

        self._background_tasks: set[asyncio.Task[Any]] = set()
        self._persistent_view: NowPlayingView | None = None
        self._persistent_card_view: Any = None
        self._commands_synced: bool = False
        self._sessions_restored: bool = False
        self._emojis_bootstrapped: bool = False
        self._alert_last_sent: dict[str, float] = {}
        self._panel_edit_locks: dict[int, asyncio.Lock] = {}
        self._panel_edit_dirty: set[int] = set()
        self._panel_is_cv2: dict[int, bool] = {}
        self.voice_status = VoiceStatusController()
        self.presence = BotPresenceController()

    @property
    def voice_ducking_active(self) -> bool:
        if not hasattr(self, "players"):
            return False
        players = getattr(self.players, "_players", None)
        if not isinstance(players, dict):
            return False
        return any(bool(getattr(p, "voice_ducking_active", False)) for p in players.values())

    @property
    def http_session(self) -> aiohttp.ClientSession:
        if self._http_session is None or self._http_session.closed:
            self._http_session = make_safe_http_session(
                headers={"User-Agent": self.config.user_agent}
            )
        return self._http_session

    @property
    def media_resolver(self) -> MediaResolver:
        if self._media_resolver is None:
            self._media_resolver = MediaResolver(
                ytdlp=self.ytdlp_provider,
                direct=self.direct_provider,
                metadata=self.metadata_resolver,
                http_session=self.http_session,
                radio=self.radio_provider,
                podcast=self.podcast_provider,
                registry=self.provider_registry,
                lavalink=self.lavalink,
                audio_backend=self.config.audio_backend,
                library_repo=self.media_library_repo,
                allowlisted_lan_hosts=self.config.allowlisted_lan_hosts,
            )
        return self._media_resolver

    @staticmethod
    def _lavalink_event_matches_player(player: Any, payload_track: Any) -> bool:
        """Match a Lavalink track event against the active track with URI/identifier fallback."""
        active_encoded = getattr(player, "_lavalink_active_encoded", None)
        if not isinstance(payload_track, dict):
            return True
        evt_encoded = str(payload_track.get("encoded") or "").strip()
        if not evt_encoded:
            return True
        if active_encoded and active_encoded == evt_encoded:
            return True
        info = payload_track.get("info")
        if active_encoded and isinstance(info, dict):
            current_track = getattr(player, "current", None)
            meta = getattr(current_track, "metadata", None) if current_track is not None else None
            if meta is not None:
                evt_uri = str(info.get("uri") or "").strip()
                evt_id = str(info.get("identifier") or "").strip()
                known_refs = {
                    str(getattr(meta, "stream_url", "") or "").strip(),
                    str(getattr(meta, "webpage_url", "") or "").strip(),
                    str(getattr(meta, "track_id", "") or "").strip(),
                }
                known_refs.discard("")
                if (evt_uri and evt_uri in known_refs) or (evt_id and evt_id in known_refs):
                    logger.debug(
                        "Matched Lavalink event by track URI/identifier after encoded mismatch"
                    )
                    return True
        return False

    def _record_lavalink_exception(
        self,
        guild_id: int,
        player: Any,
        gen: int,
        payload: dict[str, Any],
    ) -> None:
        player._lavalink_exception_gen = gen
        raw_exc = payload.get("exception")
        exc_info: dict[str, Any] = raw_exc if isinstance(raw_exc, dict) else {}
        exc_msg = str(exc_info.get("message") or payload)
        current_track = getattr(player, "current", None)
        active_ll_provider = getattr(player, "_lavalink_active_provider", None)
        raw_provider = (
            getattr(getattr(current_track, "metadata", None), "provider", "youtube")
            if current_track is not None
            else "youtube"
        )
        provider = str(active_ll_provider or raw_provider or "youtube")
        used_bridge = bool(getattr(player, "_lavalink_used_http_bridge", False))
        tripped = False
        lavalink_mgr = getattr(self, "lavalink", None)
        if not active_ll_provider and not used_bridge and lavalink_mgr is not None:
            supports_source = getattr(lavalink_mgr, "supports_source", None)
            if callable(supports_source) and supports_source(provider) is False:
                provider = str(
                    getattr(getattr(self, "config", None), "default_search_source", "youtube")
                    or "youtube"
                ).lower()
        if used_bridge:
            record_bridge_fail = getattr(lavalink_mgr, "record_http_bridge_failure", None)
            tripped = bool(record_bridge_fail(exc_msg)) if callable(record_bridge_fail) else False
        else:
            record_fail = getattr(lavalink_mgr, "record_provider_failure", None)
            tripped = bool(record_fail(provider, exc_msg)) if callable(record_fail) else False
        hint = ""
        low_msg = exc_msg.lower()
        if "must find sig function" in low_msg or "script extraction failed" in low_msg:
            hint = " (YouTube updated its player script; enable remoteCipher/yt-cipher in lavalink/application.yml or update youtube-plugin.)"
        elif "all clients failed" in low_msg:
            hint = " (All Lavalink YouTube clients failed; configure remoteCipher/yt-cipher or update OAuth/clients in lavalink/application.yml.)"
        logger.warning(
            "Lavalink TrackExceptionEvent in guild %s (provider=%s bridge=%s cooldown=%s): %s%s",
            guild_id,
            provider,
            used_bridge,
            tripped,
            exc_msg,
            hint,
        )
        if getattr(getattr(self, "config", None), "alert_webhook_url", ""):
            self.track_task(
                self.send_alert(
                    "Lavalink Track Exception",
                    f"Guild `{guild_id}`: {exc_msg}",
                    key=f"ll_exc:{guild_id}",
                    cooldown_seconds=120.0,
                ),
                name=f"alert-ll-exc-{guild_id}",
            )

    async def _handle_lavalink_event(
        self, event_type: str, guild_id: int, payload: dict[str, Any]
    ) -> None:
        get_existing = getattr(self.players, "get_existing", None)
        player = get_existing(guild_id) if callable(get_existing) else self.players.get(guild_id)
        if player is None or getattr(player, "active_backend", "ffmpeg") != "lavalink":
            return
        gen = player._generation
        if event_type == "WebSocketClosedEvent":
            code = payload.get("code")
            reason = str(payload.get("reason") or "")
            by_remote = bool(payload.get("byRemote", False))
            logger.warning(
                "Lavalink WebSocketClosedEvent in guild %s (code=%s byRemote=%s reason=%s)",
                guild_id,
                code,
                by_remote,
                reason,
            )
            if (
                by_remote
                and code in {4006, 4009, 4015}
                and not getattr(player, "intentional_disconnect", False)
                and getattr(player, "current", None) is not None
                and str(getattr(player, "state", "")) == "playing"
                and getattr(player, "_lavalink_ended_gen", None) != gen
            ):
                player._lavalink_ended_encoded = getattr(player, "_lavalink_active_encoded", None)
                player._lavalink_ended_gen = gen
                player._lavalink_active_encoded = None
                self.schedule_track_end(guild_id, gen, True)
            return

        payload_track = payload.get("track")
        evt_encoded = (
            str(payload_track.get("encoded") or "").strip()
            if isinstance(payload_track, dict)
            else ""
        )
        active_encoded = getattr(player, "_lavalink_active_encoded", None)
        matches_active = Szeckbot._lavalink_event_matches_player(player, payload_track)

        if not matches_active:
            # Lavalink can emit TrackExceptionEvent right after TrackEndEvent cleared active_encoded.
            ended_encoded = getattr(player, "_lavalink_ended_encoded", None)
            ended_gen = getattr(player, "_lavalink_ended_gen", None)
            if (
                event_type == "TrackExceptionEvent"
                and evt_encoded
                and ended_encoded == evt_encoded
                and ended_gen == gen
                and getattr(player, "_lavalink_exception_gen", None) != gen
            ):
                Szeckbot._record_lavalink_exception(self, guild_id, player, gen, payload)
                return
            logger.debug(
                "Ignoring unmatched Lavalink %s in guild %s (gen=%s active=%s event=%s)",
                event_type,
                guild_id,
                gen,
                bool(active_encoded),
                bool(evt_encoded),
            )
            return

        if event_type == "TrackEndEvent":
            reason = str(payload.get("reason") or "").lower()
            if reason in {"replaced", "stopped"}:
                logger.debug(
                    "Ignoring Lavalink TrackEndEvent reason=%s in guild %s (gen=%s)",
                    reason,
                    guild_id,
                    gen,
                )
                return
            had_error = reason in {"loadfailed", "load_failed", "cleanup"}
            if had_error and getattr(player, "_lavalink_exception_gen", None) == gen:
                return
            if getattr(player, "_lavalink_ended_gen", None) == gen:
                return
            player._lavalink_ended_encoded = active_encoded or evt_encoded or None
            player._lavalink_ended_gen = gen
            player._lavalink_active_encoded = None
            self.schedule_track_end(guild_id, gen, had_error)
        elif event_type == "TrackExceptionEvent":
            already_ended = getattr(player, "_lavalink_ended_gen", None) == gen
            player._lavalink_ended_encoded = active_encoded or evt_encoded or None
            player._lavalink_ended_gen = gen
            player._lavalink_active_encoded = None
            Szeckbot._record_lavalink_exception(self, guild_id, player, gen, payload)
            if not already_ended:
                self.schedule_track_end(guild_id, gen, True)
        elif event_type == "TrackStuckEvent":
            if getattr(player, "_lavalink_ended_gen", None) == gen:
                return
            player._lavalink_ended_encoded = active_encoded or evt_encoded or None
            player._lavalink_ended_gen = gen
            player._lavalink_active_encoded = None
            player._lavalink_exception_gen = gen
            threshold = payload.get("thresholdMs")
            logger.warning(
                "Lavalink TrackStuckEvent in guild %s (thresholdMs=%s)",
                guild_id,
                threshold,
            )
            if self.config.alert_webhook_url:
                self.track_task(
                    self.send_alert(
                        "Lavalink Track Stuck",
                        f"Guild `{guild_id}` (thresholdMs={threshold})",
                        key=f"ll_stuck:{guild_id}",
                        cooldown_seconds=120.0,
                    ),
                    name=f"alert-ll-stuck-{guild_id}",
                )
            self.schedule_track_end(guild_id, gen, True)

    async def send_alert(
        self,
        title: str,
        detail: str,
        *,
        key: str | None = None,
        cooldown_seconds: float = 60.0,
    ) -> bool:
        """Send an SSRF-checked, rate-limited operational alert to SZECKBOT_ALERT_WEBHOOK_URL."""
        raw_url = (self.config.alert_webhook_url or "").strip()
        if not raw_url:
            return False
        bucket = key or title
        now = time.monotonic()
        last = self._alert_last_sent.get(bucket)
        if last is not None and now - last < max(5.0, cooldown_seconds):
            return False
        try:
            safe_url = await validate_http_url_async(raw_url)
        except Exception as exc:
            logger.debug("Alert webhook URL rejected by SSRF guard: %s", exc)
            return False
        self._alert_last_sent[bucket] = now
        safe_title = redact_secrets(title, [self.config.discord_token])[:200]
        safe_detail = redact_secrets(detail, [self.config.discord_token])[:1500]
        payload = {
            "content": f"**[Szeckbot Alert] {safe_title}**\n{safe_detail}",
        }
        try:
            timeout = aiohttp.ClientTimeout(total=8.0)
            async with self.http_session.post(
                safe_url, json=payload, timeout=timeout, allow_redirects=False
            ) as resp:
                return 200 <= resp.status < 300
        except Exception as exc:
            logger.debug("Failed sending alert webhook: %s", exc)
            return False

    def track_task(
        self, coro: Coroutine[Any, Any, Any], *, name: str | None = None
    ) -> asyncio.Task[Any]:
        """Schedule and track a background task for structured error logging and shutdown."""
        task = asyncio.create_task(coro, name=name)
        self._background_tasks.add(task)

        def _on_done(done_task: asyncio.Task[Any]) -> None:
            self._background_tasks.discard(done_task)
            if done_task.cancelled():
                return
            exc = done_task.exception()
            if exc is not None:
                logger.error(
                    "Background task %s failed: %s",
                    done_task.get_name(),
                    exc,
                    exc_info=exc,
                )

        task.add_done_callback(_on_done)
        return task

    def schedule_track_end(
        self, guild_id: int, generation: int, had_error: bool, *, bot_index: int = 0
    ) -> None:
        player = self.players.get(guild_id, bot_index=bot_index)
        self.track_task(
            player.handle_track_end(generation, had_error),
            name=f"track_end:{guild_id}:{bot_index}:{generation}",
        )

    async def setup_hook(self) -> None:
        ensure_windows_high_res_timer()
        if (self.config.audio_backend or "ffmpeg").strip().lower() != "lavalink":
            from szeckbot.audio.dave_compat import install_davey_compat_patch
            from szeckbot.audio.player import install_audio_player_pacing_patch

            install_davey_compat_patch()
            install_audio_player_pacing_patch()
            opus_ok, opus_detail = ensure_opus_loaded()
            if opus_ok:
                logger.info("Opus ready for voice playback: %s", opus_detail)
            else:
                logger.warning("Opus could not be loaded during startup: %s", opus_detail)
        await self.db.connect()
        l_mig, l_relink = await self.lastfm_repo.migrate_legacy_accounts()
        if l_mig or l_relink:
            logger.info(
                "Last.fm account migration: %d re-encrypted, %d marked needs_relink",
                l_mig,
                l_relink,
            )
        s_mig, s_relink = await self.spotify_repo.migrate_legacy_accounts()
        if s_mig or s_relink:
            logger.info(
                "Spotify account migration: %d re-encrypted, %d marked needs_relink",
                s_mig,
                s_relink,
            )
        _ = self.http_session
        if not self.config.message_content_intent:
            configured_channels = await self.settings_repo.list_request_channel_guilds()
            if configured_channels:
                logger.warning(
                    "Message Content intent is disabled, but %d server(s) have a request channel configured (%s). "
                    "Enable the intent in the Discord Developer Portal, set SZECKBOT_MESSAGE_CONTENT_INTENT=true, "
                    "and restart to receive song requests from those channels.",
                    len(configured_channels),
                    ", ".join(str(gid) for gid in configured_channels),
                )

        self._persistent_view = NowPlayingView(self)
        self.add_view(self._persistent_view)
        if supports_components_v2():
            self._persistent_card_view = NowPlayingCardView(self)
            self.add_view(self._persistent_card_view)

        for ext in COGS:
            await self.load_extension(ext)

        self.tree.error(self._on_app_command_error)
        await self._sync_slash_commands()
        self.orchestrator.start_workers()
        if self.config.api_enabled:
            await self.web_server.start()
        with contextlib.suppress(Exception):
            from szeckbot.i18n import log_unreviewed_locales

            log_unreviewed_locales()
        with contextlib.suppress(Exception):
            self.ytdlp_updater.ensure_seeded()
        self.track_task(self._heartbeat_loop(), name="szeckbot:heartbeat")
        self.track_task(self._presence_loop(), name="szeckbot:presence")
        self.track_task(self._weekly_recap_loop(), name="szeckbot:weekly_recap")
        self.track_task(self._schedule_loop(), name="szeckbot:scheduler")
        if self.config.ytdlp_autoupdate:
            self.track_task(self._ytdlp_autoupdate_loop(), name="szeckbot:ytdlp_autoupdate")

    async def _sync_global_preserving_entry_points(self) -> int:
        app_id = self.application_id
        if app_id is None:
            app_info = await self.application_info()
            app_id = app_info.id

        commands = self.tree._get_all_commands(guild=None)
        translator = self.tree.translator
        if translator:
            payload: list[dict[str, Any]] = [
                await cmd.get_translated_payload(self.tree, translator) for cmd in commands
            ]
        else:
            payload = [cmd.to_dict(self.tree) for cmd in commands]

        existing = await self.http.get_global_commands(app_id)
        existing_keys = {(str(item.get("name", "")), int(item.get("type", 1))) for item in payload}
        preserved_fields = (
            "id",
            "name",
            "type",
            "description",
            "handler",
            "contexts",
            "integration_types",
            "default_member_permissions",
            "dm_permission",
            "nsfw",
        )
        preserved = 0
        for raw in existing:
            raw_map = cast(dict[str, Any], raw)
            if int(raw_map.get("type", 1)) != 4:
                continue
            key = (str(raw_map.get("name", "")), 4)
            if key in existing_keys:
                continue
            entry_payload = {
                field: raw_map[field]
                for field in preserved_fields
                if field in raw_map and raw_map[field] is not None
            }
            payload.append(entry_payload)
            existing_keys.add(key)
            preserved += 1

        data = await self.http.bulk_upsert_global_commands(app_id, payload=payload)
        logger.info(
            "Synced %d global slash commands (preserved %d Activity entry point command(s))",
            len(data),
            preserved,
        )
        return len(data)

    async def _sync_slash_commands(self) -> None:
        if self._commands_synced:
            return
        try:
            if self.config.dev_guild_id is not None:
                dev_guild = discord.Object(id=self.config.dev_guild_id)
                self.tree.copy_global_to(guild=dev_guild)
                synced_dev = await self.tree.sync(guild=dev_guild)
                logger.info(
                    "Synced %d slash commands to dev guild %s",
                    len(synced_dev),
                    self.config.dev_guild_id,
                )
            try:
                synced_global = await self.tree.sync()
                logger.info("Synced %d global slash commands", len(synced_global))
            except discord.HTTPException as exc:
                if exc.code == 50240:
                    await self._sync_global_preserving_entry_points()
                else:
                    raise
            self._commands_synced = True
        except Exception as exc:
            logger.warning("Slash command sync failed: %s", exc)

    async def _on_app_command_error(
        self, interaction: discord.Interaction, error: app_commands.AppCommandError
    ) -> None:
        self.metrics.record_api_error()
        original = getattr(error, "original", error)
        logger.error(
            "App command error in %s: %s",
            interaction.command.name if interaction.command else "unknown",
            original,
            extra={
                "guild_id": interaction.guild_id,
                "user_id": interaction.user.id if interaction.user else None,
            },
            exc_info=original,
        )
        safe_msg = redact_secrets(str(original), [self.config.discord_token])
        if len(safe_msg) > 350:
            safe_msg = safe_msg[:347] + "..."
        embed = error_embed("Command Error", safe_msg or "An unexpected error occurred.")
        with contextlib.suppress(Exception):
            if interaction.response.is_done():
                await interaction.followup.send(embed=embed, ephemeral=True)
            else:
                await interaction.response.send_message(embed=embed, ephemeral=True)

    async def on_ready(self) -> None:
        logger.info("Connected to Discord as %s across %d guild(s)", self.user, len(self.guilds))
        if (
            not self._lavalink_started
            and self.user is not None
            and self.config.audio_backend in {"lavalink", "auto"}
            and self.lavalink.configured
        ):
            self._lavalink_started = True
            self.track_task(self.lavalink.start(self.user.id), name="szeckbot:lavalink_start")
        await self.presence.update(self, force=True)
        if not self._emojis_bootstrapped and getattr(self.config, "auto_sync_emojis", True):
            self._emojis_bootstrapped = True
            self.track_task(
                ensure_ui_application_emojis(self),
                name="szeckbot:ui_emojis",
            )
        if not self._sessions_restored:
            self._sessions_restored = True
            self.track_task(self._restore_saved_sessions(), name="szeckbot:restore_sessions")

    async def _restore_saved_sessions(self) -> None:
        await asyncio.sleep(2.0)
        sessions = await self.session_repo.list_sessions()
        for sess in sessions:
            try:
                settings = await self.settings_repo.get_settings(sess.guild_id)
                guild = self.orchestrator.get_guild(sess.guild_id, sess.bot_index)
                if guild is None:
                    if not settings.stay_24_7 and not getattr(sess, "stay_24_7", False):
                        logger.info(
                            "Pruning stale session for unavailable guild %s (bot=%d): 24/7 disabled",
                            sess.guild_id,
                            sess.bot_index,
                        )
                        await self.session_repo.delete_session(
                            sess.guild_id, bot_index=sess.bot_index
                        )
                    continue
                vc_chan = (
                    guild.get_channel(sess.voice_channel_id)
                    if sess.voice_channel_id is not None
                    else None
                )
                bot_member = getattr(guild, "me", None)
                allowed, reason = should_rejoin_session(
                    sess,
                    channel=vc_chan,
                    bot_member=bot_member,
                    stay_24_7=settings.stay_24_7,
                    restore_enabled=self.config.restore_players,
                )
                if not allowed:
                    logger.info(
                        "Skipping session restore for guild %s (bot=%d): %s",
                        sess.guild_id,
                        sess.bot_index,
                        reason,
                    )
                    await self.session_repo.delete_session(sess.guild_id, bot_index=sess.bot_index)
                    continue
                assert isinstance(vc_chan, (discord.VoiceChannel, discord.StageChannel))

                raw_items: list[dict[str, Any]] = []
                if sess.current_json:
                    try:
                        cur_obj = json.loads(sess.current_json)
                    except (TypeError, ValueError):
                        logger.warning(
                            "Ignoring corrupt current track snapshot for guild %s",
                            sess.guild_id,
                        )
                        cur_obj = None
                    if isinstance(cur_obj, dict):
                        raw_items.append(cur_obj)
                try:
                    q_obj = json.loads(sess.queue_json)
                except (TypeError, ValueError):
                    logger.warning("Ignoring corrupt queue snapshot for guild %s", sess.guild_id)
                    q_obj = []
                if isinstance(q_obj, list):
                    raw_items.extend(item for item in q_obj if isinstance(item, dict))

                restored_tracks: list[QueuedTrack] = []
                for row in raw_items:
                    url = str(row.get("url") or "").strip()
                    title = str(row.get("title") or "").strip()[:200]
                    if not url or not title:
                        continue
                    raw_duration = row.get("duration")
                    try:
                        duration_val = (
                            int(raw_duration)
                            if raw_duration is not None
                            and not isinstance(raw_duration, bool)
                            and int(raw_duration) > 0
                            else None
                        )
                    except (TypeError, ValueError):
                        duration_val = None
                    try:
                        requester_id = int(row.get("requester_id") or 0)
                    except (TypeError, ValueError):
                        requester_id = 0
                    meta = TrackMetadata(
                        track_id=str(row.get("track_id") or url),
                        title=title,
                        artist=str(row.get("artist") or "Unknown")[:120],
                        webpage_url=url,
                        provider=str(row.get("provider") or "youtube")[:40],
                        duration=duration_val,
                        thumbnail_url=row.get("thumbnail_url"),
                        needs_stream_refresh=True,
                    )
                    restored_tracks.append(
                        QueuedTrack(
                            metadata=meta,
                            requester_id=requester_id,
                            requester_name=str(row.get("requester_name") or "Restored Session")[
                                :80
                            ],
                            request_channel_id=sess.text_channel_id or 0,
                            play_next=bool(row.get("play_next", False)),
                        )
                    )

                player = self.players.get(sess.guild_id, bot_index=sess.bot_index)
                player.volume = max(0, min(200, sess.volume))
                player.autoplay = sess.autoplay
                if sess.text_channel_id:
                    player.last_text_channel_id = sess.text_channel_id
                with contextlib.suppress(ValueError):
                    player.loop_mode = LoopMode(sess.loop_mode)
                if sess.filter_json and sess.filter_json != "{}":
                    with contextlib.suppress(Exception):
                        from szeckbot.audio.filters import (
                            FILTER_PRESETS,
                            FilterProfile,
                            clamp_extended_values,
                            clamp_filter_values,
                            normalize_eq_bands,
                        )

                        fdata = json.loads(sess.filter_json)
                        if isinstance(fdata, dict):
                            fkey = str(fdata.get("key") or "off")
                            if fkey in FILTER_PRESETS and fkey != "custom":
                                base_fp = FILTER_PRESETS[fkey]
                            else:
                                base_fp = FilterProfile(
                                    key=fkey[:32], label=str(fdata.get("label") or fkey)[:64]
                                )

                            def _finite_str(value: Any, fallback: float) -> float:
                                try:
                                    parsed = float(value)
                                except (TypeError, ValueError):
                                    return fallback
                                return (
                                    parsed
                                    if parsed == parsed and abs(parsed) != float("inf")
                                    else fallback
                                )

                            speed, pitch, bass, treble = clamp_filter_values(
                                speed=_finite_str(fdata.get("speed"), base_fp.speed),
                                pitch=_finite_str(fdata.get("pitch"), base_fp.pitch),
                                bass=_finite_str(fdata.get("bass"), base_fp.bass),
                                treble=_finite_str(fdata.get("treble"), base_fp.treble),
                            )
                            stereo_width, reverb = clamp_extended_values(
                                stereo_width=_finite_str(
                                    fdata.get("stereo_width"), base_fp.stereo_width
                                ),
                                reverb=_finite_str(fdata.get("reverb"), base_fp.reverb),
                            )
                            player.filter_profile = FilterProfile(
                                key=base_fp.key,
                                label=base_fp.label,
                                speed=speed,
                                pitch=pitch,
                                bass=bass,
                                treble=treble,
                                loudnorm=bool(fdata.get("loudnorm", base_fp.loudnorm)),
                                compressor=bool(fdata.get("compressor", base_fp.compressor)),
                                stereo_width=stereo_width,
                                mono=bool(fdata.get("mono", base_fp.mono)),
                                vocal_boost=bool(fdata.get("vocal_boost", base_fp.vocal_boost)),
                                reverb=reverb,
                                echo=bool(fdata.get("echo", base_fp.echo)),
                                eq_bands=normalize_eq_bands(
                                    fdata.get("eq_bands") or base_fp.eq_bands
                                ),
                            )

                connected = False
                for attempt in range(3):
                    try:
                        await player.ensure_voice_connected(vc_chan)
                        connected = True
                        break
                    except Exception as conn_exc:
                        delay = compute_reconnect_backoff(
                            attempt, base_seconds=2.0, cap_seconds=30.0
                        )
                        logger.warning(
                            "Reconnect attempt %d/3 failed for guild %s (%s); retrying in %.1fs",
                            attempt + 1,
                            sess.guild_id,
                            conn_exc,
                            delay,
                        )
                        if attempt < 2:
                            await asyncio.sleep(delay)
                if not connected:
                    continue

                if restored_tracks:
                    resume_pos = max(0.0, float(getattr(sess, "position_seconds", 0.0) or 0.0))
                    try:
                        await player.enqueue_and_play(restored_tracks, vc_chan)
                        if (
                            resume_pos >= 2.0
                            and player.current is not None
                            and not player.current.metadata.is_live
                        ):
                            with contextlib.suppress(Exception):
                                await player.seek(resume_pos)
                    except Exception as play_exc:
                        logger.warning(
                            "Restored track failed for guild %s (%s); attempting skip-and-notify",
                            sess.guild_id,
                            play_exc,
                        )
                        if len(restored_tracks) > 1:
                            with contextlib.suppress(Exception):
                                await player.enqueue_and_play(restored_tracks[1:], vc_chan)
                        text_ch = (
                            guild.get_channel(sess.text_channel_id)
                            if sess.text_channel_id
                            else None
                        )
                        if isinstance(text_ch, discord.abc.Messageable):
                            with contextlib.suppress(Exception):
                                await text_ch.send(
                                    embed=error_embed(
                                        "Skipped Dead Track",
                                        "Could not restore the previous track after restart; moving on to the next queued song.",
                                    )
                                )
                await self.session_repo.delete_session(sess.guild_id, bot_index=sess.bot_index)
            except Exception as exc:
                logger.debug("Session restore skipped for guild %s: %s", sess.guild_id, exc)

    async def _persist_active_sessions(self) -> None:
        for guild_id, b_idx, player in self.players.all_entries():
            vc = player.get_voice_client()
            vc_chan = getattr(vc, "channel", None) if vc is not None else None
            if vc is None or not vc.is_connected() or vc_chan is None:
                continue
            settings = await self.settings_repo.get_settings(guild_id)
            if not settings.stay_24_7 and player.current is None and len(player.queue) == 0:
                continue
            exported = player.queue.export_tracks(current=player.current)
            cur_json = json.dumps(exported[0]) if player.current is not None and exported else None
            q_rows = exported[1:] if player.current is not None and exported else exported
            filter_payload = serialize_filter_profile(player.filter_profile)
            podcast_repo = getattr(self, "podcast_repo", None)
            if (
                podcast_repo is not None
                and player.current is not None
                and player.current.metadata.provider == "podcast"
                and player.current.metadata.podcast_feed_url
            ):
                with contextlib.suppress(Exception):
                    await podcast_repo.save_progress(
                        user_id=player.current.requester_id,
                        feed_url=player.current.metadata.podcast_feed_url,
                        episode_key=(
                            player.current.metadata.podcast_episode_guid
                            or player.current.metadata.track_id
                        ),
                        title=player.current.metadata.title,
                        position_seconds=player.playback_position(),
                        duration=player.current.metadata.duration,
                    )
            await self.session_repo.save_session(
                guild_id=guild_id,
                bot_index=b_idx,
                voice_channel_id=int(vc_chan.id),
                text_channel_id=player.last_text_channel_id,
                current_json=cur_json,
                queue_json=json.dumps(q_rows),
                loop_mode=player.loop_mode.value,
                volume=player.volume,
                autoplay=player.autoplay,
                position_seconds=player.playback_position() if player.current is not None else 0.0,
                filter_json=filter_payload,
                stay_24_7=bool(settings.stay_24_7),
                was_kicked=False,
                destroyed=False,
            )

    def _use_modern_player_card(self, settings: Any) -> bool:
        return supports_components_v2() and getattr(settings, "player_style", "modern") != "classic"

    def build_synced_now_playing_view(
        self, player: Any, settings: Any, *, is_favorited: bool = False
    ) -> NowPlayingView:
        view = NowPlayingView(self)
        sync_fn = getattr(view, "sync_for_player", None)
        if callable(sync_fn):
            sync_fn(player, settings, is_favorited=is_favorited)
        return view

    def build_now_playing_card_view(
        self, player: Any, settings: Any, *, is_favorited: bool = False
    ) -> Any:
        return NowPlayingCardView(self, player, settings, is_favorited=is_favorited)

    async def _retire_previous_now_playing_panel(
        self, settings: Any, *, delete_old: bool = False
    ) -> None:
        prev_ch_id = getattr(settings, "now_playing_channel_id", None)
        prev_msg_id = getattr(settings, "now_playing_message_id", None)
        req_ch_id = getattr(settings, "request_channel_id", None)
        if not prev_ch_id or not prev_msg_id or prev_ch_id == req_ch_id:
            return
        channel = self.get_channel(prev_ch_id)
        if channel is None:
            with contextlib.suppress(discord.NotFound, discord.Forbidden, discord.HTTPException):
                channel = await self.fetch_channel(prev_ch_id)
        if not isinstance(channel, discord.abc.Messageable):
            return
        with contextlib.suppress(discord.NotFound, discord.Forbidden, discord.HTTPException):
            get_partial = getattr(channel, "get_partial_message", None)
            if callable(get_partial):
                msg = get_partial(prev_msg_id)
            else:
                msg = await channel.fetch_message(prev_msg_id)
            if delete_old and hasattr(msg, "delete"):
                try:
                    await msg.delete()
                    return
                except (discord.Forbidden, discord.HTTPException, TypeError):
                    pass
            await msg.edit(view=None)

    async def register_now_playing_message(
        self, guild_id: int, channel_id: int, message_id: int, *, is_cv2: bool = False
    ) -> None:
        settings = await self.settings_repo.get_settings(guild_id)
        if (
            settings.request_channel_id
            and settings.request_channel_id == settings.now_playing_channel_id
        ):
            return
        if settings.now_playing_message_id and settings.now_playing_message_id != message_id:
            prev_is_cv2 = self._panel_is_cv2.get(guild_id, is_cv2)
            await self._retire_previous_now_playing_panel(settings, delete_old=prev_is_cv2)
        self._panel_is_cv2[guild_id] = is_cv2
        await self.settings_repo.set_now_playing_message(guild_id, channel_id, message_id)

    async def announce_now_playing_panel(
        self,
        guild_id: int,
        *,
        channel_id: int | None = None,
        bot_index: int = 0,
    ) -> None:
        if bot_index != 0:
            return
        settings = await self.settings_repo.get_settings(guild_id)
        if (
            settings.request_channel_id
            and settings.request_channel_id == settings.now_playing_channel_id
        ):
            await self.refresh_now_playing_panel(guild_id, bot_index=0)
            return
        if not getattr(settings, "announce_tracks", True):
            await self.refresh_now_playing_panel(guild_id, bot_index=0)
            return

        target_channel_id = channel_id or settings.now_playing_channel_id
        if not target_channel_id:
            return
        channel = self.get_channel(target_channel_id)
        if channel is None:
            with contextlib.suppress(discord.NotFound, discord.Forbidden, discord.HTTPException):
                channel = await self.fetch_channel(target_channel_id)
        if not isinstance(channel, discord.abc.Messageable):
            return

        player = self.players.get(guild_id, bot_index=0)
        if player.current is None:
            await self.refresh_now_playing_panel(guild_id, bot_index=0)
            return

        use_cv2 = self._use_modern_player_card(settings)
        await self._retire_previous_now_playing_panel(settings, delete_old=use_cv2)
        try:
            if use_cv2:
                card_view = self.build_now_playing_card_view(player, settings)
                sent_msg = await channel.send(view=card_view)
            else:
                embed = build_now_playing_embed(player, settings)
                view = self.build_synced_now_playing_view(player, settings)
                sent_msg = await channel.send(embed=embed, view=view)
            self._panel_is_cv2[guild_id] = use_cv2
            await self.settings_repo.set_now_playing_message(
                guild_id, sent_msg.channel.id, sent_msg.id
            )
        except (discord.Forbidden, discord.HTTPException) as exc:
            logger.debug("Could not announce Now-Playing panel for guild %s: %s", guild_id, exc)

    async def ensure_request_channel_panel(
        self, guild_id: int, channel: discord.TextChannel
    ) -> None:
        settings = await self.settings_repo.get_settings(guild_id)
        player = self.players.get(guild_id)
        use_cv2 = self._use_modern_player_card(settings)

        msg: discord.Message | None = None
        if settings.now_playing_message_id and settings.now_playing_channel_id == channel.id:
            with contextlib.suppress(discord.NotFound, discord.Forbidden, discord.HTTPException):
                msg = await channel.fetch_message(settings.now_playing_message_id)
                prev_is_cv2 = self._panel_is_cv2.get(guild_id)
                msg_flags = getattr(msg, "flags", None)
                if prev_is_cv2 is None and msg_flags is not None:
                    prev_is_cv2 = bool(getattr(msg_flags, "components_v2", False))
                if prev_is_cv2 is not None and prev_is_cv2 != use_cv2:
                    # Discord rejects editing a message across legacy Embed <-> Components V2 flags.
                    with contextlib.suppress(
                        discord.NotFound, discord.Forbidden, discord.HTTPException
                    ):
                        await msg.delete()
                else:
                    if use_cv2:
                        await msg.edit(view=self.build_now_playing_card_view(player, settings))
                    else:
                        embed = build_now_playing_embed(player, settings)
                        view = self.build_synced_now_playing_view(player, settings)
                        await msg.edit(embed=embed, view=view)
                    self._panel_is_cv2[guild_id] = use_cv2
                    return

        try:
            if use_cv2:
                msg = await channel.send(view=self.build_now_playing_card_view(player, settings))
            else:
                embed = build_now_playing_embed(player, settings)
                view = self.build_synced_now_playing_view(player, settings)
                msg = await channel.send(embed=embed, view=view)
            with contextlib.suppress(discord.Forbidden, discord.HTTPException):
                await msg.pin()
            self._panel_is_cv2[guild_id] = use_cv2
            await self.settings_repo.set_now_playing_message(guild_id, channel.id, msg.id)
        except discord.Forbidden:
            logger.warning(
                "Missing permissions to post Now-Playing panel in channel %s",
                channel.id,
                extra={"guild_id": guild_id},
            )

    async def send_now_playing_panel(
        self,
        guild_id: int,
        channel: discord.abc.Messageable | None,
        *,
        interaction: discord.Interaction | None = None,
        bot_index: int = 0,
    ) -> None:
        settings = await self.settings_repo.get_settings(guild_id)
        player = self.players.get(guild_id, bot_index=bot_index)
        use_cv2 = self._use_modern_player_card(settings)

        if interaction is not None:
            if use_cv2:
                msg = await interaction.followup.send(
                    view=self.build_now_playing_card_view(player, settings),
                    wait=True,
                )
            else:
                embed = build_now_playing_embed(player, settings)
                view = self.build_synced_now_playing_view(player, settings)
                msg = await interaction.followup.send(embed=embed, view=view, wait=True)
            if bot_index == 0:
                await self.register_now_playing_message(
                    guild_id, msg.channel.id, msg.id, is_cv2=use_cv2
                )
            return

        if channel is None:
            return
        try:
            if use_cv2:
                sent_msg = await channel.send(
                    view=self.build_now_playing_card_view(player, settings)
                )
            else:
                embed = build_now_playing_embed(player, settings)
                view = self.build_synced_now_playing_view(player, settings)
                sent_msg = await channel.send(embed=embed, view=view)
            if bot_index == 0:
                await self.register_now_playing_message(
                    guild_id, sent_msg.channel.id, sent_msg.id, is_cv2=use_cv2
                )
        except (discord.Forbidden, discord.HTTPException) as exc:
            logger.debug("Could not send Now-Playing panel: %s", exc)

    async def on_guild_remove(self, guild: discord.Guild) -> None:
        logger.info("Removed from guild %s (%s); cleaning up player state", guild.name, guild.id)
        self._panel_is_cv2.pop(guild.id, None)
        self._panel_edit_locks.pop(guild.id, None)
        self._panel_edit_dirty.discard(guild.id)
        self._alert_last_sent.pop(f"ll_exc:{guild.id}", None)
        self._alert_last_sent.pop(f"ll_stuck:{guild.id}", None)
        await self.players.cleanup_guild(guild.id)

    async def refresh_now_playing_panel(self, guild_id: int, *, bot_index: int = 0) -> None:
        if hasattr(self, "web_server"):
            with contextlib.suppress(Exception):
                await self.web_server.ws_hub.broadcast_state(guild_id, bot_index=bot_index)

        # Update live Voice Channel Status when enabled (Stage channels & missing perms skipped safely).
        if hasattr(self, "voice_status") and hasattr(self, "players"):
            with contextlib.suppress(Exception):
                vc_player = (
                    self.players.get_existing(guild_id, bot_index=bot_index)
                    if hasattr(self.players, "get_existing")
                    else self.players.get(guild_id, bot_index=bot_index)
                )
                vc = vc_player.get_voice_client() if vc_player is not None else None
                vc_channel = getattr(vc, "channel", None) if vc is not None else None
                if vc_player is not None and vc_channel is not None:
                    vc_settings = await self.settings_repo.get_settings(guild_id)
                    if vc_settings.voice_channel_status and vc_player.current is not None:
                        meta = vc_player.current.metadata
                        status_txt = format_voice_status_text(
                            title=meta.title,
                            artist=meta.artist,
                            paused=(vc_player.state == PlayerState.PAUSED),
                            is_live=meta.is_live,
                        )
                        await self.voice_status.set_status(vc_channel, status_txt)
                    elif vc_settings.voice_channel_status:
                        await self.voice_status.clear(vc_channel)

        if hasattr(self, "presence"):
            with contextlib.suppress(Exception):
                await self.presence.update(self)

        # Populate dominant album-art accent color asynchronously when uncached.
        if hasattr(self, "players") and bot_index == 0:
            with contextlib.suppress(Exception):
                art_player = (
                    self.players.get_existing(guild_id, bot_index=0)
                    if hasattr(self.players, "get_existing")
                    else None
                )
                art_url = (
                    art_player.current.metadata.thumbnail_url
                    if art_player is not None and art_player.current is not None
                    else None
                )
                if (
                    art_url
                    and art_url.startswith(("http://", "https://"))
                    and not art_player.current.metadata.is_live  # type: ignore[union-attr]
                    and get_cached_accent_color(art_url) == 0x6366F1
                    and hasattr(self, "_http_session")
                ):
                    self._schedule_accent_fetch(guild_id, art_url)

        # Only the primary bot instance owns the guild's single pinned Now-Playing embed.
        if bot_index != 0:
            return

        edit_locks = getattr(self, "_panel_edit_locks", None)
        edit_dirty = getattr(self, "_panel_edit_dirty", None)
        if edit_locks is None or edit_dirty is None:
            await self._edit_now_playing_embed_once(guild_id)
            return

        lock = edit_locks.setdefault(guild_id, asyncio.Lock())
        if lock.locked():
            edit_dirty.add(guild_id)
            return

        async with lock:
            while True:
                edit_dirty.discard(guild_id)
                await self._edit_now_playing_embed_once(guild_id)
                if guild_id not in edit_dirty:
                    break

    def _schedule_accent_fetch(self, guild_id: int, thumbnail_url: str) -> None:
        async def _run() -> None:
            color = await populate_accent_color(self.http_session, thumbnail_url)
            if color is not None:
                await self._edit_now_playing_embed_once(guild_id)

        try:
            task = asyncio.create_task(_run())
            self._background_tasks.add(task)
            task.add_done_callback(self._background_tasks.discard)
        except RuntimeError:
            pass

    async def _edit_now_playing_embed_once(self, guild_id: int) -> None:
        settings = await self.settings_repo.get_settings(guild_id)
        if not settings.now_playing_channel_id or not settings.now_playing_message_id:
            return
        channel = self.get_channel(settings.now_playing_channel_id)
        if channel is None:
            with contextlib.suppress(discord.NotFound, discord.Forbidden, discord.HTTPException):
                channel = await self.fetch_channel(settings.now_playing_channel_id)
        if not isinstance(channel, discord.abc.Messageable):
            return

        player = self.players.get(guild_id, bot_index=0)
        use_cv2 = self._panel_is_cv2.get(guild_id, self._use_modern_player_card(settings))
        try:
            get_partial = getattr(channel, "get_partial_message", None)
            if callable(get_partial):
                msg = get_partial(settings.now_playing_message_id)
            else:
                msg = await channel.fetch_message(settings.now_playing_message_id)

            if use_cv2 and supports_components_v2():
                await msg.edit(view=self.build_now_playing_card_view(player, settings))
            else:
                embed = build_now_playing_embed(player, settings)
                view = self.build_synced_now_playing_view(player, settings)
                await msg.edit(embed=embed, view=view)
        except discord.NotFound:
            if settings.request_channel_id == settings.now_playing_channel_id and isinstance(
                channel, discord.TextChannel
            ):
                await self.ensure_request_channel_panel(guild_id, channel)
            else:
                await self.settings_repo.set_now_playing_message(guild_id, None, None)
        except (discord.Forbidden, discord.HTTPException) as exc:
            logger.debug("Could not refresh Now-Playing panel for guild %s: %s", guild_id, exc)

    async def _heartbeat_loop(self) -> None:
        tick = 0
        try:
            while not self.is_closed():
                tick += 1
                with contextlib.suppress(OSError):
                    self.config.health_file.parent.mkdir(parents=True, exist_ok=True)
                    self.config.health_file.write_text(str(int(time.time())), encoding="utf-8")
                with contextlib.suppress(Exception):
                    latency = await self.db.measure_latency_ms()
                    self.metrics.record_db_latency(latency)
                if tick % 2 == 0:
                    with contextlib.suppress(Exception):
                        await self._persist_active_sessions()
                if tick % 4 == 0:
                    with contextlib.suppress(Exception):
                        self.players.prune_idle(max_idle_seconds=3600.0)
                await asyncio.sleep(15.0)
        except asyncio.CancelledError:
            return

    async def _presence_loop(self) -> None:
        try:
            await asyncio.sleep(PRESENCE_ROTATION_SECONDS)
            while not self.is_closed():
                with contextlib.suppress(Exception):
                    await self.presence.update(self, advance=True)
                await asyncio.sleep(PRESENCE_ROTATION_SECONDS)
        except asyncio.CancelledError:
            return

    async def _weekly_recap_loop(self) -> None:
        from szeckbot.weekly_recap import WEEKLY_RECAP_INTERVAL_SECONDS, send_due_weekly_recaps

        try:
            await asyncio.sleep(45.0)
            while not self.is_closed():
                with contextlib.suppress(Exception):
                    await send_due_weekly_recaps(self)
                await asyncio.sleep(WEEKLY_RECAP_INTERVAL_SECONDS)
        except asyncio.CancelledError:
            return

    async def _schedule_loop(self) -> None:
        from szeckbot.scheduler import SCHEDULE_POLL_INTERVAL_SECONDS, run_due_schedules

        try:
            await asyncio.sleep(20.0)
            while not self.is_closed():
                with contextlib.suppress(Exception):
                    await run_due_schedules(self)
                await asyncio.sleep(SCHEDULE_POLL_INTERVAL_SECONDS)
        except asyncio.CancelledError:
            return

    async def _ytdlp_autoupdate_loop(self) -> None:
        interval_seconds = max(3600, int(self.config.ytdlp_update_interval_hours) * 3600)
        try:
            await asyncio.sleep(30.0)
            while not self.is_closed():
                with contextlib.suppress(Exception):
                    await self.ytdlp_updater.check_and_update(self.http_session)
                await asyncio.sleep(interval_seconds)
        except asyncio.CancelledError:
            return

    async def close(self) -> None:
        logger.info("Shutting down Szeckbot gracefully...")
        with contextlib.suppress(Exception):
            await self.session_persister.flush_now()
            self.session_persister.close()
        if hasattr(self, "voice_status") and hasattr(self, "players"):
            with contextlib.suppress(Exception):
                for player in list(getattr(self.players, "_players", {}).values()):
                    vc = player.get_voice_client()
                    vc_channel = getattr(vc, "channel", None) if vc is not None else None
                    if vc_channel is not None:
                        await player._clear_voice_status_before_disconnect(vc)
        with contextlib.suppress(Exception):
            await self.players.shutdown_all()
        with contextlib.suppress(Exception):
            await self.lavalink.close()
        with contextlib.suppress(Exception):
            await self.orchestrator.close_workers()
        with contextlib.suppress(Exception):
            await self.web_server.stop()

        for task in list(self._background_tasks):
            if not task.done():
                task.cancel()
        if self._background_tasks:
            await asyncio.gather(*self._background_tasks, return_exceptions=True)

        self.executors.shutdown(wait=False)

        if self._http_session is not None and not self._http_session.closed:
            await self._http_session.close()

        await self.db.close()
        with contextlib.suppress(OSError):
            self.config.health_file.unlink(missing_ok=True)
        if hasattr(self, "_AutoShardedClient__queue"):
            await super().close()
        else:
            with contextlib.suppress(Exception):
                await self.http.close()
