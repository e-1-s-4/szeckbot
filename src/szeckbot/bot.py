"""Core Szeckbot client with persistent views, task tracking, and graceful shutdown."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from collections.abc import Coroutine
from typing import Any

import aiohttp
import discord
from discord import app_commands
from discord.ext import commands

from szeckbot.audio.manager import PlayerManager
from szeckbot.config import BotConfig
from szeckbot.db import (
    DatabaseManager,
    FavoritesRepository,
    FilterPresetRepository,
    HistoryRepository,
    PlaylistRepository,
    QueueSnapshotRepository,
    SettingsRepository,
    UserPreferencesRepository,
)
from szeckbot.diagnostics import OperationalMetrics
from szeckbot.providers import (
    DirectStreamProvider,
    LrclibClient,
    MediaResolver,
    MetadataResolver,
    SponsorBlockClient,
    YtDlpProvider,
)
from szeckbot.security import UserCooldownLimiter, redact_secrets
from szeckbot.ui.embeds import build_now_playing_embed, error_embed
from szeckbot.ui.views import NowPlayingView

logger = logging.getLogger(__name__)

COGS = (
    "szeckbot.cogs.playback",
    "szeckbot.cogs.queue",
    "szeckbot.cogs.playlists",
    "szeckbot.cogs.discovery",
    "szeckbot.cogs.settings",
    "szeckbot.cogs.utility",
)


class Szeckbot(commands.Bot):
    """Multi-server Discord music bot client."""

    def __init__(self, config: BotConfig) -> None:
        intents = discord.Intents.default()
        intents.voice_states = True
        intents.message_content = True  # Required only for dedicated request-channel mode

        super().__init__(
            command_prefix=commands.when_mentioned,
            intents=intents,
            help_command=None,
        )
        self.config = config
        self.started_at = time.monotonic()
        self.metrics = OperationalMetrics()

        self.db = DatabaseManager(config.db_path)
        self.settings_repo = SettingsRepository(self.db)
        self.playlist_repo = PlaylistRepository(self.db)
        self.favorites_repo = FavoritesRepository(self.db)
        self.history_repo = HistoryRepository(self.db)
        self.filter_repo = FilterPresetRepository(self.db)
        self.queue_snapshot_repo = QueueSnapshotRepository(self.db)
        self.user_prefs_repo = UserPreferencesRepository(self.db)

        self.cooldowns = UserCooldownLimiter(max_calls=6, window_seconds=10.0)
        self.players = PlayerManager(self)

        self._http_session: aiohttp.ClientSession | None = None
        self.ytdlp_provider = YtDlpProvider()
        self.direct_provider = DirectStreamProvider(user_agent=config.user_agent)
        self.metadata_resolver = MetadataResolver(user_agent=config.user_agent)
        self.lyrics_client = LrclibClient(user_agent=config.user_agent)
        self.sponsorblock_client = SponsorBlockClient(user_agent=config.user_agent)
        self._media_resolver: MediaResolver | None = None

        self._background_tasks: set[asyncio.Task[Any]] = set()
        self._persistent_view: NowPlayingView | None = None
        self._commands_synced: bool = False

    @property
    def http_session(self) -> aiohttp.ClientSession:
        if self._http_session is None or self._http_session.closed:
            self._http_session = aiohttp.ClientSession(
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
            )
        return self._media_resolver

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

    def schedule_track_end(self, guild_id: int, generation: int, had_error: bool) -> None:
        player = self.players.get(guild_id)
        self.track_task(
            player.handle_track_end(generation, had_error),
            name=f"track_end:{guild_id}:{generation}",
        )

    async def setup_hook(self) -> None:
        await self.db.connect()
        _ = self.http_session  # Initialize shared HTTP session

        self._persistent_view = NowPlayingView(self)
        self.add_view(self._persistent_view)

        for ext in COGS:
            await self.load_extension(ext)

        self.tree.error(self._on_app_command_error)
        await self._sync_slash_commands()
        self.track_task(self._heartbeat_loop(), name="szeckbot:heartbeat")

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
            synced_global = await self.tree.sync()
            self._commands_synced = True
            logger.info("Synced %d global slash commands", len(synced_global))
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
        await self.change_presence(
            activity=discord.Activity(
                type=discord.ActivityType.listening,
                name="Szeckbot | /play",
            )
        )

    async def ensure_request_channel_panel(
        self, guild_id: int, channel: discord.TextChannel
    ) -> None:
        settings = await self.settings_repo.get_settings(guild_id)
        player = self.players.get(guild_id)
        embed = build_now_playing_embed(player, settings)
        view = self._persistent_view or NowPlayingView(self)

        msg: discord.Message | None = None
        if settings.now_playing_message_id and settings.now_playing_channel_id == channel.id:
            with contextlib.suppress(discord.NotFound, discord.Forbidden, discord.HTTPException):
                msg = await channel.fetch_message(settings.now_playing_message_id)
                await msg.edit(embed=embed, view=view)
                return

        try:
            msg = await channel.send(embed=embed, view=view)
            with contextlib.suppress(discord.Forbidden, discord.HTTPException):
                await msg.pin()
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
    ) -> None:
        settings = await self.settings_repo.get_settings(guild_id)
        player = self.players.get(guild_id)
        embed = build_now_playing_embed(player, settings)
        view = self._persistent_view or NowPlayingView(self)

        if interaction is not None:
            msg = await interaction.followup.send(embed=embed, view=view, wait=True)
            await self.settings_repo.set_now_playing_message(guild_id, msg.channel.id, msg.id)
            return

        if channel is None:
            return
        try:
            sent_msg = await channel.send(embed=embed, view=view)
            await self.settings_repo.set_now_playing_message(
                guild_id, sent_msg.channel.id, sent_msg.id
            )
        except (discord.Forbidden, discord.HTTPException) as exc:
            logger.debug("Could not send Now-Playing panel: %s", exc)

    async def on_guild_remove(self, guild: discord.Guild) -> None:
        logger.info("Removed from guild %s (%s); cleaning up player state", guild.name, guild.id)
        await self.players.cleanup_guild(guild.id)

    async def refresh_now_playing_panel(self, guild_id: int) -> None:
        settings = await self.settings_repo.get_settings(guild_id)
        if not settings.now_playing_channel_id or not settings.now_playing_message_id:
            return
        channel = self.get_channel(settings.now_playing_channel_id)
        if channel is None:
            with contextlib.suppress(discord.NotFound, discord.Forbidden, discord.HTTPException):
                channel = await self.fetch_channel(settings.now_playing_channel_id)
        if not isinstance(channel, discord.abc.Messageable):
            return

        player = self.players.get(guild_id)
        embed = build_now_playing_embed(player, settings)
        view = self._persistent_view or NowPlayingView(self)
        try:
            msg = await channel.fetch_message(settings.now_playing_message_id)
            await msg.edit(embed=embed, view=view)
        except discord.NotFound:
            # Panel message was deleted; clear reference cleanly unless request channel requires one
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
                if tick % 4 == 0:
                    with contextlib.suppress(Exception):
                        await self.players.prune_idle(max_idle_seconds=3600.0)
                await asyncio.sleep(15.0)
        except asyncio.CancelledError:
            return

    async def close(self) -> None:
        logger.info("Shutting down Szeckbot gracefully...")
        with contextlib.suppress(Exception):
            await self.players.shutdown_all()

        for task in list(self._background_tasks):
            if not task.done():
                task.cancel()
        if self._background_tasks:
            await asyncio.gather(*self._background_tasks, return_exceptions=True)

        if self._http_session is not None and not self._http_session.closed:
            await self._http_session.close()

        await self.db.close()
        with contextlib.suppress(OSError):
            self.config.health_file.unlink(missing_ok=True)
        await super().close()
