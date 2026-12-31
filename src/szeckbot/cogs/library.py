"""Personal media library commands (Navidrome/Subsonic & Jellyfin)."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Literal

import discord
from discord import app_commands
from discord.ext import commands

from szeckbot.audio.queue import QueuedTrack
from szeckbot.i18n import resolve_user_locale, translate
from szeckbot.providers.media_library import (
    JellyfinClient,
    MediaLibraryError,
    SubsonicClient,
    build_library_client,
)
from szeckbot.providers.models import TrackMetadata
from szeckbot.security.ssrf import SSRFError, validate_media_server_url_async
from szeckbot.ui.embeds import error_embed, info_embed, success_embed
from szeckbot.utils.formatting import escape_discord_md, format_duration
from szeckbot.utils.permissions import ensure_same_voice, is_dj_or_admin

if TYPE_CHECKING:
    from szeckbot.bot import Szeckbot

logger = logging.getLogger(__name__)


async def _loc(bot: Szeckbot, interaction: discord.Interaction) -> str:
    guild = getattr(interaction, "guild", None)
    guild_locale = ""
    if guild is not None and hasattr(bot, "settings_repo"):
        try:
            settings = await bot.settings_repo.get_settings(guild.id)
            guild_locale = settings.locale
        except Exception:
            guild_locale = ""
    return await resolve_user_locale(bot, interaction.user.id, guild_locale)


def _allowlisted_hosts(bot: Szeckbot) -> tuple[str, ...]:
    cfg = getattr(bot, "config", None)
    hosts = getattr(cfg, "allowlisted_lan_hosts", ())
    return tuple(hosts) if hosts else ()


async def _load_client(
    bot: Szeckbot,
    user_id: int,
) -> tuple[SubsonicClient | JellyfinClient | None, str | None]:
    repo = getattr(bot, "media_library_repo", None)
    if repo is None or not getattr(repo, "can_store", False):
        return None, "storage"
    account = await repo.get_account(user_id)
    if account is None:
        meta = await repo.get_metadata(user_id) if hasattr(repo, "get_metadata") else None
        if meta and meta.get("needs_relink"):
            return None, "relink"
        return None, "not_linked"
    hosts = _allowlisted_hosts(bot)
    try:
        await validate_media_server_url_async(account.server_url, allowlisted_lan_hosts=hosts)
    except SSRFError as exc:
        return None, str(exc)
    client = build_library_client(
        service=account.service,
        server_url=account.server_url,
        username=account.username,
        secret=account.secret,
        owner_user_id=user_id,
        allowlisted_lan_hosts=hosts,
    )
    return client, None


async def _send_client_error(
    interaction: discord.Interaction,
    *,
    loc: str,
    reason: str | None,
    use_followup: bool = False,
) -> None:
    if reason == "storage":
        embed = error_embed(
            translate("storage_unavailable_title", locale=loc),
            translate("storage_unavailable_body", locale=loc),
        )
    elif reason == "relink":
        embed = error_embed(
            translate("library_error_title", locale=loc),
            translate("library_needs_relink", locale=loc),
        )
    elif reason == "not_linked":
        embed = info_embed(
            translate("library_title", locale=loc),
            translate("library_not_linked", locale=loc),
        )
    else:
        embed = error_embed(
            translate("library_error_title", locale=loc),
            translate("library_request_failed", locale=loc, message=(reason or "error")[:240]),
        )
    if use_followup:
        await interaction.followup.send(embed=embed, ephemeral=True)
    else:
        await interaction.response.send_message(embed=embed, ephemeral=True)


async def _queue_library_tracks(
    bot: Szeckbot,
    interaction: discord.Interaction,
    tracks: list[TrackMetadata],
    *,
    label: str,
    loc: str,
) -> None:
    if interaction.guild is None or not isinstance(interaction.user, discord.Member):
        await interaction.followup.send(
            embed=error_embed(
                translate("server_only_title", locale=loc),
                translate("library_server_only", locale=loc),
            ),
            ephemeral=True,
        )
        return
    vc = await ensure_same_voice(interaction, require_bot_connected=False)
    if vc is None:
        return
    settings = await bot.settings_repo.get_settings(interaction.guild.id)
    if not bot.provider_registry.is_source_allowed(
        "library",
        enabled_sources_csv=settings.enabled_sources,
        disabled_sources_csv=settings.disabled_sources,
    ):
        await interaction.followup.send(
            embed=error_embed(
                translate("library_error_title", locale=loc),
                translate("library_source_disabled", locale=loc),
            ),
            ephemeral=True,
        )
        return
    if settings.dj_only_queue and not is_dj_or_admin(interaction.user, settings):
        await interaction.followup.send(
            embed=error_embed(
                translate("library_error_title", locale=loc),
                translate("library_dj_only", locale=loc),
            ),
            ephemeral=True,
        )
        return

    player = bot.players.for_interaction(interaction)
    available = max(0, settings.max_queue_size - len(player.queue))
    if available <= 0:
        await interaction.followup.send(
            embed=error_embed(
                translate("queue_full_title", locale=loc),
                translate("queue_full_desc", locale=loc, limit=settings.max_queue_size),
            ),
            ephemeral=True,
        )
        return

    filtered = [
        t
        for t in tracks
        if settings.max_track_duration <= 0
        or not t.duration
        or t.duration <= settings.max_track_duration
    ]
    if not filtered:
        await interaction.followup.send(
            embed=error_embed(
                translate("library_error_title", locale=loc),
                translate("library_no_tracks_match", locale=loc),
            ),
            ephemeral=True,
        )
        return

    to_add = filtered[:available]
    if settings.max_user_queue_items > 0 and not is_dj_or_admin(interaction.user, settings):
        existing = player.queue.count_for_requester(interaction.user.id)
        remaining_quota = max(0, settings.max_user_queue_items - existing)
        if remaining_quota <= 0:
            await interaction.followup.send(
                embed=error_embed(
                    translate("queue_limit_title", locale=loc),
                    translate("queue_limit_desc", locale=loc, limit=settings.max_user_queue_items),
                ),
                ephemeral=True,
            )
            return
        to_add = to_add[:remaining_quota]

    ch_id = interaction.channel_id or 0
    queued = [
        QueuedTrack(
            metadata=t,
            requester_id=interaction.user.id,
            requester_name=interaction.user.display_name,
            request_channel_id=ch_id,
        )
        for t in to_add
    ]
    await player.enqueue_and_play(queued, vc)
    await interaction.followup.send(
        embed=success_embed(
            translate("library_queued_title", locale=loc),
            translate(
                "library_queued_body",
                locale=loc,
                count=len(queued),
                label=escape_discord_md(label, fallback="Library", max_len=120),
            ),
        ),
        ephemeral=False,
    )


class _LibraryLinkModal(discord.ui.Modal):
    """Collects server URL and credentials via modal so secrets stay out of slash history."""

    server_url_input: discord.ui.TextInput[_LibraryLinkModal] = discord.ui.TextInput(
        label="Server URL (https://... or allowlisted LAN)",
        placeholder="https://music.example.com",
        min_length=8,
        max_length=256,
    )
    username_input: discord.ui.TextInput[_LibraryLinkModal] = discord.ui.TextInput(
        label="Username (required for Subsonic/Navidrome)",
        placeholder="alice",
        required=False,
        max_length=128,
    )
    secret_input: discord.ui.TextInput[_LibraryLinkModal] = discord.ui.TextInput(
        label="Password or Jellyfin API Key",
        placeholder="Stored encrypted with SecretBox",
        min_length=1,
        max_length=256,
    )

    def __init__(self, bot: Szeckbot, *, service: str, title: str) -> None:
        super().__init__(title=title[:45], timeout=180)
        self.bot = bot
        self.service = service

    async def on_submit(self, interaction: discord.Interaction) -> None:
        loc = await _loc(self.bot, interaction)
        repo = getattr(self.bot, "media_library_repo", None)
        if repo is None or not getattr(repo, "can_store", False):
            await interaction.response.send_message(
                embed=error_embed(
                    translate("storage_unavailable_title", locale=loc),
                    translate("storage_unavailable_body", locale=loc),
                ),
                ephemeral=True,
            )
            return

        server_url = str(self.server_url_input.value).strip().rstrip("/")
        username = str(self.username_input.value or "").strip()
        secret = str(self.secret_input.value).strip()
        if self.service == "subsonic" and not username:
            await interaction.response.send_message(
                embed=error_embed(
                    translate("library_error_title", locale=loc),
                    translate("library_username_required", locale=loc),
                ),
                ephemeral=True,
            )
            return

        hosts = _allowlisted_hosts(self.bot)
        try:
            validated_url = await validate_media_server_url_async(
                server_url, allowlisted_lan_hosts=hosts
            )
        except SSRFError as exc:
            await interaction.response.send_message(
                embed=error_embed(
                    translate("library_error_title", locale=loc),
                    translate("library_url_rejected", locale=loc, message=str(exc)[:240]),
                ),
                ephemeral=True,
            )
            return

        await interaction.response.defer(ephemeral=True)
        client = build_library_client(
            service=self.service,
            server_url=validated_url,
            username=username,
            secret=secret,
            owner_user_id=interaction.user.id,
            allowlisted_lan_hosts=hosts,
        )
        try:
            await client.ping()
        except MediaLibraryError as exc:
            await interaction.followup.send(
                embed=error_embed(
                    translate("library_error_title", locale=loc),
                    translate("library_request_failed", locale=loc, message=str(exc)[:240]),
                ),
                ephemeral=True,
            )
            return

        await repo.link_account(
            interaction.user.id,
            service=self.service,
            server_url=validated_url,
            username=username,
            secret=secret,
        )
        await interaction.followup.send(
            embed=success_embed(
                translate("library_linked_title", locale=loc),
                translate(
                    "library_linked_body",
                    locale=loc,
                    service=self.service.title(),
                    server_url=validated_url,
                ),
            ),
            ephemeral=True,
        )


class LibraryCog(
    commands.GroupCog,
    name="library",
    description="Connect and play from your Navidrome/Subsonic or Jellyfin library",
):
    def __init__(self, bot: Szeckbot) -> None:
        self.bot = bot
        super().__init__()

    @app_commands.command(
        name="link",
        description="Link your Navidrome/Subsonic or Jellyfin server using encrypted storage",
    )
    @app_commands.describe(service="Choose Subsonic/Navidrome or Jellyfin")
    async def link_cmd(
        self,
        interaction: discord.Interaction,
        service: Literal["subsonic", "jellyfin"],
    ) -> None:
        loc = await _loc(self.bot, interaction)
        repo = getattr(self.bot, "media_library_repo", None)
        if repo is None or not getattr(repo, "can_store", False):
            await interaction.response.send_message(
                embed=error_embed(
                    translate("storage_unavailable_title", locale=loc),
                    translate("storage_unavailable_body", locale=loc),
                ),
                ephemeral=True,
            )
            return
        title = translate("library_modal_title", locale=loc, service=service.title())
        await interaction.response.send_modal(
            _LibraryLinkModal(self.bot, service=service, title=title)
        )

    @app_commands.command(
        name="status", description="Show your linked personal media library status"
    )
    async def status_cmd(self, interaction: discord.Interaction) -> None:
        loc = await _loc(self.bot, interaction)
        repo = getattr(self.bot, "media_library_repo", None)
        meta = (
            await repo.get_metadata(interaction.user.id)
            if repo is not None and hasattr(repo, "get_metadata")
            else None
        )
        if meta is None:
            await interaction.response.send_message(
                embed=info_embed(
                    translate("library_title", locale=loc),
                    translate("library_not_linked", locale=loc),
                ),
                ephemeral=True,
            )
            return
        body = translate(
            "library_status_relink" if meta.get("needs_relink") else "library_status_linked",
            locale=loc,
            service=str(meta["service"]).title(),
            server_url=str(meta["server_url"]),
            username=str(meta["username"] or "-"),
        )
        await interaction.response.send_message(
            embed=info_embed(translate("library_title", locale=loc), body),
            ephemeral=True,
        )

    @app_commands.command(
        name="unlink",
        description="Remove your linked media library and delete encrypted credentials",
    )
    async def unlink_cmd(self, interaction: discord.Interaction) -> None:
        loc = await _loc(self.bot, interaction)
        repo = getattr(self.bot, "media_library_repo", None)
        removed = (
            await repo.unlink_account(interaction.user.id)
            if repo is not None and hasattr(repo, "unlink_account")
            else False
        )
        if removed:
            await interaction.response.send_message(
                embed=success_embed(
                    translate("library_unlinked_title", locale=loc),
                    translate("library_unlinked_body", locale=loc),
                ),
                ephemeral=True,
            )
            return
        await interaction.response.send_message(
            embed=info_embed(
                translate("library_title", locale=loc),
                translate("library_not_linked", locale=loc),
            ),
            ephemeral=True,
        )

    @app_commands.command(name="search", description="Search tracks in your linked media library")
    @app_commands.describe(query="Song title or artist to search")
    async def search_cmd(self, interaction: discord.Interaction, query: str) -> None:
        loc = await _loc(self.bot, interaction)
        client, err = await _load_client(self.bot, interaction.user.id)
        if client is None:
            await _send_client_error(interaction, loc=loc, reason=err)
            return
        await interaction.response.defer(ephemeral=True)
        try:
            tracks = await client.search_songs(query, limit=10)
        except MediaLibraryError as exc:
            await _send_client_error(interaction, loc=loc, reason=str(exc), use_followup=True)
            return
        if not tracks:
            await interaction.followup.send(
                embed=info_embed(
                    translate("library_title", locale=loc),
                    translate("library_no_tracks_match", locale=loc),
                ),
                ephemeral=True,
            )
            return
        lines = [
            f"`{i}.` **{escape_discord_md(t.title, max_len=60)}** — "
            f"{escape_discord_md(t.artist, max_len=40)} ({format_duration(t.duration)})"
            for i, t in enumerate(tracks, start=1)
        ]
        await interaction.followup.send(
            embed=info_embed(
                translate(
                    "library_search_title", locale=loc, query=escape_discord_md(query, max_len=60)
                ),
                "\n".join(lines)[:3900],
            ),
            ephemeral=True,
        )

    async def _play_autocomplete(
        self, interaction: discord.Interaction, current: str
    ) -> list[app_commands.Choice[str]]:
        if len((current or "").strip()) < 2:
            return []
        client, _ = await _load_client(self.bot, interaction.user.id)
        if client is None:
            return []
        try:
            tracks = await client.search_songs(current.strip(), limit=10)
        except Exception:
            return []
        return [
            app_commands.Choice(
                name=f"{t.title} — {t.artist}"[:100],
                value=t.title[:100],
            )
            for t in tracks[:25]
        ]

    @app_commands.command(name="play", description="Play a track from your linked media library")
    @app_commands.describe(query="Song title or artist from your library")
    @app_commands.autocomplete(query=_play_autocomplete)
    async def play_cmd(self, interaction: discord.Interaction, query: str) -> None:
        loc = await _loc(self.bot, interaction)
        client, err = await _load_client(self.bot, interaction.user.id)
        if client is None:
            await _send_client_error(interaction, loc=loc, reason=err)
            return
        await interaction.response.defer(ephemeral=False)
        try:
            tracks = await client.search_songs(query, limit=1)
        except MediaLibraryError as exc:
            await _send_client_error(interaction, loc=loc, reason=str(exc), use_followup=True)
            return
        if not tracks:
            await interaction.followup.send(
                embed=info_embed(
                    translate("library_title", locale=loc),
                    translate("library_no_tracks_match", locale=loc),
                ),
                ephemeral=True,
            )
            return
        await _queue_library_tracks(
            self.bot,
            interaction,
            tracks[:1],
            label=tracks[0].title,
            loc=loc,
        )

    @app_commands.command(name="album", description="Queue an album from your linked media library")
    @app_commands.describe(query="Album name to search and queue")
    async def album_cmd(self, interaction: discord.Interaction, query: str) -> None:
        loc = await _loc(self.bot, interaction)
        client, err = await _load_client(self.bot, interaction.user.id)
        if client is None:
            await _send_client_error(interaction, loc=loc, reason=err)
            return
        await interaction.response.defer(ephemeral=False)
        try:
            albums = await client.search_albums(query, limit=1)
            if not albums:
                await interaction.followup.send(
                    embed=info_embed(
                        translate("library_title", locale=loc),
                        translate("library_no_albums_match", locale=loc),
                    ),
                    ephemeral=True,
                )
                return
            title, tracks = await client.get_album_tracks(albums[0].id)
        except MediaLibraryError as exc:
            await _send_client_error(interaction, loc=loc, reason=str(exc), use_followup=True)
            return
        await _queue_library_tracks(self.bot, interaction, tracks, label=title, loc=loc)

    @app_commands.command(
        name="playlists", description="List playlists in your linked personal media library"
    )
    async def playlists_cmd(self, interaction: discord.Interaction) -> None:
        loc = await _loc(self.bot, interaction)
        client, err = await _load_client(self.bot, interaction.user.id)
        if client is None:
            await _send_client_error(interaction, loc=loc, reason=err)
            return
        await interaction.response.defer(ephemeral=True)
        try:
            playlists = await client.list_playlists()
        except MediaLibraryError as exc:
            await _send_client_error(interaction, loc=loc, reason=str(exc), use_followup=True)
            return
        if not playlists:
            await interaction.followup.send(
                embed=info_embed(
                    translate("library_title", locale=loc),
                    translate("library_no_playlists", locale=loc),
                ),
                ephemeral=True,
            )
            return
        lines = [
            f"• **{escape_discord_md(p.name, max_len=60)}** (`{p.track_count}`)"
            for p in playlists[:25]
        ]
        await interaction.followup.send(
            embed=info_embed(
                translate("library_playlists_title", locale=loc),
                "\n".join(lines)[:3900],
            ),
            ephemeral=True,
        )

    @app_commands.command(
        name="play_playlist", description="Queue a playlist from your linked media library"
    )
    @app_commands.describe(name="Playlist name (or ID)")
    async def play_playlist_cmd(self, interaction: discord.Interaction, name: str) -> None:
        loc = await _loc(self.bot, interaction)
        client, err = await _load_client(self.bot, interaction.user.id)
        if client is None:
            await _send_client_error(interaction, loc=loc, reason=err)
            return
        await interaction.response.defer(ephemeral=False)
        try:
            playlists = await client.list_playlists()
            needle = name.strip().lower()
            target = next(
                (p for p in playlists if p.id.lower() == needle or p.name.lower() == needle),
                None,
            )
            if target is None:
                target = next((p for p in playlists if needle in p.name.lower()), None)
            if target is None:
                await interaction.followup.send(
                    embed=info_embed(
                        translate("library_title", locale=loc),
                        translate("library_no_playlists", locale=loc),
                    ),
                    ephemeral=True,
                )
                return
            pl_name, tracks = await client.get_playlist_tracks(target.id)
        except MediaLibraryError as exc:
            await _send_client_error(interaction, loc=loc, reason=str(exc), use_followup=True)
            return
        await _queue_library_tracks(self.bot, interaction, tracks, label=pl_name, loc=loc)


async def setup(bot: Szeckbot) -> None:
    await bot.add_cog(LibraryCog(bot))
