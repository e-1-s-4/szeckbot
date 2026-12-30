"""Persistent playlists, favorites, and listening history cog."""

from __future__ import annotations

import io
import json
import random
from typing import TYPE_CHECKING, Any

import discord
from discord import app_commands
from discord.ext import commands

from szeckbot.audio.queue import QueuedTrack
from szeckbot.db.repositories import TrackInput
from szeckbot.i18n import resolve_locale, resolve_user_locale, translate
from szeckbot.providers.models import PlaylistResolution, ProviderError, TrackMetadata
from szeckbot.security.moderation import check_blocked_content, is_text_channel_allowed
from szeckbot.ui.embeds import error_embed, info_embed, success_embed
from szeckbot.utils.formatting import escape_discord_md, format_compact_duration
from szeckbot.utils.permissions import ensure_same_voice, is_dj_or_admin

if TYPE_CHECKING:
    from szeckbot.bot import Szeckbot


class PlaylistCog(
    commands.GroupCog,
    name="playlist",
    description="Create, manage, and play persistent playlists",
):
    def __init__(self, bot: Szeckbot) -> None:
        self.bot = bot
        super().__init__()

    async def _playlist_name_autocomplete(
        self, interaction: discord.Interaction, current: str
    ) -> list[app_commands.Choice[str]]:
        if interaction.guild is None:
            return []
        playlists = await self.bot.playlist_repo.list_accessible_playlists(
            interaction.guild.id, interaction.user.id
        )
        needle = current.strip().lower()
        choices: list[app_commands.Choice[str]] = []
        for pl in playlists:
            if needle and needle not in pl.name.lower():
                continue
            tag = "Shared" if pl.visibility == "shared" else "Private"
            choices.append(
                app_commands.Choice(
                    name=f"{pl.name} ({tag}, {pl.item_count} tracks)"[:100],
                    value=pl.name[:100],
                )
            )
            if len(choices) >= 25:
                break
        return choices

    @app_commands.command(
        name="create", description="Create a new personal or guild-shared playlist"
    )
    @app_commands.choices(
        visibility=[
            app_commands.Choice(name="Private", value="private"),
            app_commands.Choice(name="Shared in Server", value="shared"),
        ]
    )
    async def create_cmd(
        self,
        interaction: discord.Interaction,
        name: str,
        visibility: app_commands.Choice[str] | None = None,
    ) -> None:
        if interaction.guild is None:
            return
        vis = visibility.value if visibility else "private"
        try:
            pl = await self.bot.playlist_repo.create_playlist(
                interaction.guild.id, interaction.user.id, name, visibility=vis
            )
            await interaction.response.send_message(
                embed=success_embed(
                    "Playlist Created",
                    f"Created **{pl.name}** (`{pl.visibility}`).",
                )
            )
        except ValueError as exc:
            await interaction.response.send_message(
                embed=error_embed("Could Not Create Playlist", str(exc)),
                ephemeral=True,
            )

    @app_commands.command(name="delete", description="Delete one of your playlists")
    @app_commands.autocomplete(name=_playlist_name_autocomplete)
    async def delete_cmd(self, interaction: discord.Interaction, name: str) -> None:
        if interaction.guild is None:
            return
        deleted = await self.bot.playlist_repo.delete_playlist(
            interaction.guild.id, interaction.user.id, name
        )
        if deleted:
            await interaction.response.send_message(
                embed=info_embed("Playlist Deleted", f"Deleted playlist **{name}**.")
            )
        else:
            await interaction.response.send_message(
                embed=error_embed("Not Found", f"You do not own a playlist named **{name}**."),
                ephemeral=True,
            )

    @app_commands.command(name="rename", description="Rename one of your playlists")
    @app_commands.autocomplete(name=_playlist_name_autocomplete)
    async def rename_cmd(self, interaction: discord.Interaction, name: str, new_name: str) -> None:
        if interaction.guild is None:
            return
        try:
            pl = await self.bot.playlist_repo.rename_playlist(
                interaction.guild.id, interaction.user.id, name, new_name
            )
            await interaction.response.send_message(
                embed=success_embed("Playlist Renamed", f"Renamed to **{pl.name}**.")
            )
        except ValueError as exc:
            await interaction.response.send_message(
                embed=error_embed("Rename Failed", str(exc)),
                ephemeral=True,
            )

    @app_commands.command(
        name="visibility", description="Set playlist visibility (private or shared)"
    )
    @app_commands.autocomplete(name=_playlist_name_autocomplete)
    @app_commands.choices(
        visibility=[
            app_commands.Choice(name="Private", value="private"),
            app_commands.Choice(name="Shared in Server", value="shared"),
        ]
    )
    async def visibility_cmd(
        self,
        interaction: discord.Interaction,
        name: str,
        visibility: app_commands.Choice[str],
    ) -> None:
        if interaction.guild is None:
            return
        try:
            pl = await self.bot.playlist_repo.set_visibility(
                interaction.guild.id, interaction.user.id, name, visibility.value
            )
            await interaction.response.send_message(
                embed=success_embed(
                    "Visibility Updated",
                    f"**{pl.name}** is now **{pl.visibility}**.",
                )
            )
        except ValueError as exc:
            await interaction.response.send_message(
                embed=error_embed("Update Failed", str(exc)),
                ephemeral=True,
            )

    @app_commands.command(
        name="list", description="List your playlists and server-shared playlists"
    )
    async def list_cmd(self, interaction: discord.Interaction) -> None:
        if interaction.guild is None:
            return
        playlists = await self.bot.playlist_repo.list_accessible_playlists(
            interaction.guild.id, interaction.user.id
        )
        if not playlists:
            await interaction.response.send_message(
                embed=info_embed(
                    "Playlists", "No playlists yet. Create one with `/playlist create`."
                ),
                ephemeral=True,
            )
            return
        lines = [
            f"• **{pl.name}** — `{pl.item_count}` track(s) • `{pl.visibility}`"
            + (f" • Score `{pl.vote_score:+d}`" if pl.vote_score != 0 else "")
            for pl in playlists[:25]
        ]
        await interaction.response.send_message(
            embed=info_embed("Available Playlists", "\n".join(lines))
        )

    @app_commands.command(name="view", description="View tracks inside a playlist")
    @app_commands.autocomplete(name=_playlist_name_autocomplete)
    async def view_cmd(self, interaction: discord.Interaction, name: str) -> None:
        if interaction.guild is None:
            return
        pl = await self.bot.playlist_repo.get_accessible_playlist(
            interaction.guild.id, interaction.user.id, name
        )
        if pl is None:
            await interaction.response.send_message(
                embed=error_embed("Not Found", f"Playlist **{name}** not found."),
                ephemeral=True,
            )
            return
        items = await self.bot.playlist_repo.get_items(pl.id)
        if not items:
            await interaction.response.send_message(
                embed=info_embed(f"Playlist: {pl.name}", "This playlist is empty.")
            )
            return
        lines: list[str] = []
        for item in items[:20]:
            dur = format_compact_duration(item.duration)
            safe_t = escape_discord_md(item.title, fallback="Untitled Track")
            link = f"[{safe_t}]({item.url})" if item.url.startswith("http") else safe_t
            lines.append(f"`{item.position:02d}` **{link}** · `{dur}`")
        if len(items) > 20:
            lines.append(f"-# ...and **{len(items) - 20}** more track(s)")
        score_note = f"  ·  Score `{pl.vote_score:+d}`" if pl.vote_score != 0 else ""
        embed = info_embed(f"Playlist: {pl.name}", "\n".join(lines))
        embed.set_footer(
            text=f"Szeckbot • {pl.visibility.title()}  ·  {len(items)} track(s){score_note}"
        )
        await interaction.response.send_message(embed=embed)

    @app_commands.command(name="add", description="Add a song or playlist URL to your playlist")
    @app_commands.autocomplete(name=_playlist_name_autocomplete)
    async def add_cmd(self, interaction: discord.Interaction, name: str, query: str) -> None:
        if interaction.guild is None:
            return
        pl = await self.bot.playlist_repo.get_accessible_playlist(
            interaction.guild.id, interaction.user.id, name
        )
        if pl is None or pl.owner_id != interaction.user.id:
            await interaction.response.send_message(
                embed=error_embed(
                    "Permission Required", f"You must own playlist **{name}** to edit it."
                ),
                ephemeral=True,
            )
            return
        settings = await self.bot.settings_repo.get_settings(interaction.guild.id)
        if not is_text_channel_allowed(interaction.channel_id, settings):
            prefs = await self.bot.user_prefs_repo.get_preferences(interaction.user.id)
            await interaction.response.send_message(
                embed=error_embed(
                    "Channel Restricted",
                    translate(
                        "channel_not_allowed",
                        locale=resolve_locale(prefs.locale, settings.locale),
                    ),
                ),
                ephemeral=True,
            )
            return
        try:
            check_blocked_content(query, settings)
        except ValueError as exc:
            await interaction.response.send_message(
                embed=error_embed("Moderation Filter", str(exc)),
                ephemeral=True,
            )
            return
        await interaction.response.defer()
        try:
            resolved = await self.bot.media_resolver.resolve_query(
                query,
                max_playlist_items=100,
                guild_id=interaction.guild.id,
                enabled_sources_csv=settings.enabled_sources,
                disabled_sources_csv=settings.disabled_sources,
            )
            tracks = resolved.tracks if isinstance(resolved, PlaylistResolution) else [resolved]
            inputs: list[TrackInput] = []
            blocked_skipped = 0
            for t in tracks:
                try:
                    check_blocked_content(f"{t.title} {t.artist} {t.webpage_url}", settings)
                except ValueError:
                    blocked_skipped += 1
                    continue
                inputs.append(
                    TrackInput(
                        title=t.title,
                        url=t.webpage_url,
                        artist=t.artist,
                        duration=t.duration,
                        thumbnail_url=t.thumbnail_url,
                        provider=t.provider,
                    )
                )
            if not inputs:
                await interaction.followup.send(
                    embed=error_embed(
                        "Moderation Filter",
                        "No resolved track(s) passed this server's content filter.",
                    ),
                    ephemeral=True,
                )
                return
            added_cnt = await self.bot.playlist_repo.add_items(pl.id, interaction.user.id, inputs)
            note = f" (skipped {blocked_skipped} blocked)" if blocked_skipped else ""
            await interaction.followup.send(
                embed=success_embed(
                    "Playlist Updated",
                    f"Added **{added_cnt}** track(s) to **{pl.name}**{note}.",
                )
            )
        except (ProviderError, ValueError) as exc:
            await interaction.followup.send(
                embed=error_embed("Could Not Add Track", str(exc)),
                ephemeral=True,
            )

    @app_commands.command(
        name="remove", description="Remove a track by 1-based position from your playlist"
    )
    @app_commands.autocomplete(name=_playlist_name_autocomplete)
    async def remove_cmd(
        self, interaction: discord.Interaction, name: str, position: app_commands.Range[int, 1, 500]
    ) -> None:
        if interaction.guild is None:
            return
        pl = await self.bot.playlist_repo.get_accessible_playlist(
            interaction.guild.id, interaction.user.id, name
        )
        if pl is None or pl.owner_id != interaction.user.id:
            await interaction.response.send_message(
                embed=error_embed(
                    "Permission Required", f"You must own playlist **{name}** to edit it."
                ),
                ephemeral=True,
            )
            return
        removed = await self.bot.playlist_repo.remove_item(pl.id, position)
        if removed is None:
            await interaction.response.send_message(
                embed=error_embed("Not Found", f"No track at position #{position}."),
                ephemeral=True,
            )
            return
        await interaction.response.send_message(
            embed=success_embed("Removed Track", f"Removed **{removed.title}** from **{pl.name}**.")
        )

    @app_commands.command(name="move", description="Reorder a track within your playlist")
    @app_commands.autocomplete(name=_playlist_name_autocomplete)
    async def move_cmd(
        self,
        interaction: discord.Interaction,
        name: str,
        from_pos: app_commands.Range[int, 1, 500],
        to_pos: app_commands.Range[int, 1, 500],
    ) -> None:
        if interaction.guild is None:
            return
        pl = await self.bot.playlist_repo.get_accessible_playlist(
            interaction.guild.id, interaction.user.id, name
        )
        if pl is None or pl.owner_id != interaction.user.id:
            await interaction.response.send_message(
                embed=error_embed(
                    "Permission Required", f"You must own playlist **{name}** to edit it."
                ),
                ephemeral=True,
            )
            return
        ok = await self.bot.playlist_repo.move_item(pl.id, from_pos, to_pos)
        if not ok:
            await interaction.response.send_message(
                embed=error_embed(
                    "Invalid Position", "Position is out of bounds for this playlist."
                ),
                ephemeral=True,
            )
            return
        await interaction.response.send_message(
            embed=success_embed(
                "Track Moved", f"Moved track `#{from_pos}` to `#{to_pos}` in **{pl.name}**."
            )
        )

    @app_commands.command(name="play", description="Queue tracks from a saved playlist")
    @app_commands.describe(
        name="Playlist name",
        first="Play only the first N tracks (mutually exclusive with last)",
        last="Play only the last N tracks (mutually exclusive with first)",
    )
    @app_commands.autocomplete(name=_playlist_name_autocomplete)
    async def play_cmd(
        self,
        interaction: discord.Interaction,
        name: str,
        first: app_commands.Range[int, 1, 500] | None = None,
        last: app_commands.Range[int, 1, 500] | None = None,
    ) -> None:
        await self._queue_saved_playlist(interaction, name, shuffle=False, first=first, last=last)

    @app_commands.command(
        name="shuffle", description="Queue and shuffle all tracks from a saved playlist"
    )
    @app_commands.autocomplete(name=_playlist_name_autocomplete)
    async def shuffle_cmd(self, interaction: discord.Interaction, name: str) -> None:
        await self._queue_saved_playlist(interaction, name, shuffle=True)

    async def _queue_saved_playlist(
        self,
        interaction: discord.Interaction,
        name: str,
        *,
        shuffle: bool,
        first: int | None = None,
        last: int | None = None,
    ) -> None:
        vc = await ensure_same_voice(interaction)
        if (
            vc is None
            or interaction.guild is None
            or not isinstance(interaction.user, discord.Member)
        ):
            return
        settings = await self.bot.settings_repo.get_settings(interaction.guild.id)
        prefs = await self.bot.user_prefs_repo.get_preferences(interaction.user.id)
        loc = resolve_locale(prefs.locale, settings.locale)
        if first is not None and last is not None:
            await interaction.response.send_message(
                embed=error_embed(
                    translate("permission_required", locale=loc),
                    translate("playlist_slice_conflict", locale=loc),
                ),
                ephemeral=True,
            )
            return
        pl = await self.bot.playlist_repo.get_accessible_playlist(
            interaction.guild.id, interaction.user.id, name
        )
        if pl is None:
            await interaction.response.send_message(
                embed=error_embed("Not Found", f"Playlist **{name}** not found."),
                ephemeral=True,
            )
            return
        items = await self.bot.playlist_repo.get_items(pl.id)
        if not items:
            await interaction.response.send_message(
                embed=error_embed("Empty Playlist", f"Playlist **{pl.name}** has no tracks."),
                ephemeral=True,
            )
            return
        if first is not None:
            items = items[:first]
        elif last is not None:
            items = items[-last:]
        if not items:
            await interaction.response.send_message(
                embed=error_embed(
                    "Empty Playlist",
                    translate("playlist_slice_empty", locale=loc),
                ),
                ephemeral=True,
            )
            return
        if shuffle:
            random.shuffle(items)

        player = self.bot.players.for_voice(interaction.guild.id, vc.id)
        if not is_text_channel_allowed(interaction.channel_id, settings):
            await interaction.response.send_message(
                embed=error_embed(
                    "Channel Restricted",
                    translate("channel_not_allowed", locale=loc),
                ),
                ephemeral=True,
            )
            return
        is_dj = is_dj_or_admin(interaction.user, settings)
        if settings.dj_only_queue and not is_dj:
            await interaction.response.send_message(
                embed=error_embed(
                    translate("dj_only_queue_title", locale=loc),
                    translate("dj_only_queue_body", locale=loc),
                ),
                ephemeral=True,
            )
            return
        if getattr(player, "is_locked_down", False) and not is_dj:
            mins = max(1, (int(getattr(player, "lockdown_remaining_seconds", 60)) + 59) // 60)
            await interaction.response.send_message(
                embed=error_embed(
                    translate("queue_lockdown_title", locale=loc),
                    translate("queue_lockdown_active", locale=loc, minutes=mins),
                ),
                ephemeral=True,
            )
            return

        registry = getattr(self.bot, "provider_registry", None)
        user_queued = player.queue.count_for_requester(interaction.user.id)
        queued: list[QueuedTrack] = []
        skipped_duration = 0
        for item in items:
            if (
                not is_dj
                and settings.max_track_duration > 0
                and item.duration
                and item.duration > settings.max_track_duration
            ):
                skipped_duration += 1
                continue
            if not is_dj and len(player.queue) + len(queued) >= settings.max_queue_size:
                break
            if (
                not is_dj
                and settings.max_user_queue_items > 0
                and user_queued + len(queued) >= settings.max_user_queue_items
            ):
                break
            if registry is not None and not registry.is_source_allowed(
                item.provider,
                enabled_sources_csv=settings.enabled_sources,
                disabled_sources_csv=settings.disabled_sources,
            ):
                continue
            try:
                check_blocked_content(f"{item.title} {item.artist} {item.url}", settings)
            except ValueError:
                continue
            queued.append(
                QueuedTrack(
                    metadata=TrackMetadata(
                        track_id=item.url,
                        title=item.title,
                        artist=item.artist,
                        webpage_url=item.url,
                        provider=item.provider,
                        duration=item.duration,
                        thumbnail_url=item.thumbnail_url,
                        needs_stream_refresh=True,
                    ),
                    requester_id=interaction.user.id,
                    requester_name=interaction.user.display_name,
                    request_channel_id=interaction.channel_id or 0,
                )
            )
        if not queued:
            await interaction.response.send_message(
                embed=error_embed(
                    "Cannot Queue", "No tracks from this playlist fit the server queue limits."
                ),
                ephemeral=True,
            )
            return

        await interaction.response.defer()
        await player.enqueue_and_play(queued, vc)
        mode_str = "shuffled and queued" if shuffle else "queued"
        note = (
            f" *({skipped_duration} skipped for exceeding max duration.)*"
            if skipped_duration
            else ""
        )
        await interaction.followup.send(
            embed=success_embed(
                "Playlist Queued",
                f"Successfully {mode_str} **{len(queued)}** tracks from **{pl.name}**.{note}",
            )
        )

    @app_commands.command(
        name="save-queue", description="Save the current track and queue as a new playlist"
    )
    @app_commands.choices(
        visibility=[
            app_commands.Choice(name="Private", value="private"),
            app_commands.Choice(name="Shared in Server", value="shared"),
        ]
    )
    async def save_queue_cmd(
        self,
        interaction: discord.Interaction,
        name: str,
        visibility: app_commands.Choice[str] | None = None,
    ) -> None:
        if interaction.guild is None:
            return
        player = self.bot.players.for_interaction(interaction)
        async with player.lock:
            tracks: list[QueuedTrack] = []
            if player.current is not None:
                tracks.append(player.current)
            tracks.extend(player.queue.items)

        if not tracks:
            await interaction.response.send_message(
                embed=error_embed("Empty Queue", "Nothing is playing or queued to save."),
                ephemeral=True,
            )
            return
        vis = visibility.value if visibility else "private"
        try:
            pl = await self.bot.playlist_repo.create_playlist(
                interaction.guild.id, interaction.user.id, name, visibility=vis
            )
            added = await self.bot.playlist_repo.add_items(
                pl.id,
                interaction.user.id,
                [
                    TrackInput(
                        title=t.metadata.title,
                        url=t.metadata.webpage_url,
                        artist=t.metadata.artist,
                        duration=t.metadata.duration,
                        thumbnail_url=t.metadata.thumbnail_url,
                        provider=t.metadata.provider,
                    )
                    for t in tracks
                ],
            )
            await interaction.response.send_message(
                embed=success_embed(
                    "Queue Saved",
                    f"Saved **{added}** track(s) into playlist **{pl.name}** (`{pl.visibility}`).",
                )
            )
        except ValueError as exc:
            await interaction.response.send_message(
                embed=error_embed("Save Failed", str(exc)),
                ephemeral=True,
            )

    @app_commands.command(
        name="addqueue",
        description="Append the current track and queue to an existing playlist you own",
    )
    @app_commands.autocomplete(name=_playlist_name_autocomplete)
    async def addqueue_cmd(self, interaction: discord.Interaction, name: str) -> None:
        if interaction.guild is None:
            return
        pl = await self.bot.playlist_repo.get_accessible_playlist(
            interaction.guild.id, interaction.user.id, name
        )
        if pl is None or pl.owner_id != interaction.user.id:
            await interaction.response.send_message(
                embed=error_embed("Not Found", f"Owned playlist **{name}** not found."),
                ephemeral=True,
            )
            return
        player = self.bot.players.for_interaction(interaction)
        async with player.lock:
            tracks: list[QueuedTrack] = []
            if player.current is not None:
                tracks.append(player.current)
            tracks.extend(player.queue.items)
        if not tracks:
            await interaction.response.send_message(
                embed=error_embed("Empty Queue", "Nothing is playing or queued to append."),
                ephemeral=True,
            )
            return
        try:
            added = await self.bot.playlist_repo.add_items(
                pl.id,
                interaction.user.id,
                [
                    TrackInput(
                        title=t.metadata.title,
                        url=t.metadata.webpage_url,
                        artist=t.metadata.artist,
                        duration=t.metadata.duration,
                        thumbnail_url=t.metadata.thumbnail_url,
                        provider=t.metadata.provider,
                    )
                    for t in tracks
                ],
            )
            await interaction.response.send_message(
                embed=success_embed(
                    "Queue Appended",
                    f"Added **{added}** queued track(s) to **{pl.name}**.",
                )
            )
        except ValueError as exc:
            await interaction.response.send_message(
                embed=error_embed("Save Failed", str(exc)),
                ephemeral=True,
            )

    @app_commands.command(
        name="import",
        description="Import tracks from a playlist URL or uploaded JSON/TXT file",
    )
    @app_commands.choices(
        visibility=[
            app_commands.Choice(name="Private", value="private"),
            app_commands.Choice(name="Shared in Server", value="shared"),
        ]
    )
    async def import_cmd(
        self,
        interaction: discord.Interaction,
        name: str,
        url: str | None = None,
        file: discord.Attachment | None = None,
        visibility: app_commands.Choice[str] | None = None,
    ) -> None:
        if interaction.guild is None:
            return
        if not url and file is None:
            await interaction.response.send_message(
                embed=error_embed(
                    "Missing Source",
                    "Provide either a supported playlist `url` or upload a JSON/TXT `file`.",
                ),
                ephemeral=True,
            )
            return
        settings = await self.bot.settings_repo.get_settings(interaction.guild.id)
        if not is_text_channel_allowed(interaction.channel_id, settings):
            prefs = await self.bot.user_prefs_repo.get_preferences(interaction.user.id)
            await interaction.response.send_message(
                embed=error_embed(
                    "Channel Restricted",
                    translate(
                        "channel_not_allowed",
                        locale=resolve_locale(prefs.locale, settings.locale),
                    ),
                ),
                ephemeral=True,
            )
            return
        if url:
            try:
                check_blocked_content(url, settings)
            except ValueError as exc:
                await interaction.response.send_message(
                    embed=error_embed("Moderation Filter", str(exc)),
                    ephemeral=True,
                )
                return
        await interaction.response.defer()
        try:
            inputs: list[TrackInput] = []
            blocked_skipped = 0
            if file is not None:
                from szeckbot.playlists_io import parse_playlist_import_payload
                from szeckbot.security.ssrf import validate_http_url_async

                raw_bytes = await file.read()
                if len(raw_bytes) > 2 * 1024 * 1024:
                    raise ValueError("Playlist file exceeds the 2 MiB limit.")
                max_items = getattr(self.bot.playlist_repo, "max_items_per_playlist", 100)
                _, parsed_items = parse_playlist_import_payload(raw_bytes, max_items=max_items)
                registry = getattr(self.bot, "provider_registry", None)
                for row in parsed_items:
                    safe_url = await validate_http_url_async(str(row["url"]))
                    if registry is not None and not registry.is_source_allowed(
                        str(row["provider"]),
                        enabled_sources_csv=settings.enabled_sources,
                        disabled_sources_csv=settings.disabled_sources,
                    ):
                        blocked_skipped += 1
                        continue
                    try:
                        check_blocked_content(
                            f"{row['title']} {row['artist']} {safe_url}", settings
                        )
                    except ValueError:
                        blocked_skipped += 1
                        continue
                    inputs.append(
                        TrackInput(
                            title=str(row["title"]),
                            url=safe_url,
                            artist=str(row["artist"]),
                            duration=row["duration"],
                            thumbnail_url=None,
                            provider=str(row["provider"]),
                        )
                    )
            else:
                resolved = await self.bot.media_resolver.resolve_query(
                    url or "",
                    max_playlist_items=getattr(
                        self.bot.playlist_repo, "max_items_per_playlist", 100
                    ),
                    guild_id=interaction.guild.id,
                    enabled_sources_csv=settings.enabled_sources,
                    disabled_sources_csv=settings.disabled_sources,
                )
                tracks = resolved.tracks if isinstance(resolved, PlaylistResolution) else [resolved]
                for t in tracks:
                    try:
                        check_blocked_content(f"{t.title} {t.artist} {t.webpage_url}", settings)
                    except ValueError:
                        blocked_skipped += 1
                        continue
                    inputs.append(
                        TrackInput(
                            title=t.title,
                            url=t.webpage_url,
                            artist=t.artist,
                            duration=t.duration,
                            thumbnail_url=t.thumbnail_url,
                            provider=t.provider,
                        )
                    )
            if not inputs:
                await interaction.followup.send(
                    embed=error_embed(
                        "Moderation Filter",
                        "No resolved track(s) passed this server's content filter.",
                    ),
                    ephemeral=True,
                )
                return
            vis = visibility.value if visibility else "private"
            pl = await self.bot.playlist_repo.create_playlist(
                interaction.guild.id, interaction.user.id, name, visibility=vis
            )
            added = await self.bot.playlist_repo.add_items(
                pl.id,
                interaction.user.id,
                inputs,
            )
            note = f" (skipped {blocked_skipped} blocked)" if blocked_skipped else ""
            await interaction.followup.send(
                embed=success_embed(
                    "Playlist Imported",
                    f"Imported **{added}** track(s) into **{pl.name}**{note}.",
                )
            )
        except (ProviderError, ValueError) as exc:
            await interaction.followup.send(
                embed=error_embed("Import Failed", str(exc)),
                ephemeral=True,
            )

    @app_commands.command(
        name="vote", description="Upvote, downvote, or clear your vote on an accessible playlist"
    )
    @app_commands.autocomplete(name=_playlist_name_autocomplete)
    @app_commands.choices(
        direction=[
            app_commands.Choice(name="Upvote (+1)", value=1),
            app_commands.Choice(name="Downvote (-1)", value=-1),
            app_commands.Choice(name="Clear Vote (0)", value=0),
        ]
    )
    async def vote_cmd(
        self,
        interaction: discord.Interaction,
        name: str,
        direction: app_commands.Choice[int],
    ) -> None:
        if interaction.guild is None:
            return
        pl = await self.bot.playlist_repo.get_accessible_playlist(
            interaction.guild.id, interaction.user.id, name
        )
        if pl is None:
            await interaction.response.send_message(
                embed=error_embed("Not Found", f"Playlist **{name}** not found."),
                ephemeral=True,
            )
            return
        score = await self.bot.playlist_repo.vote_playlist(
            pl.id, interaction.user.id, direction.value
        )
        await interaction.response.send_message(
            embed=success_embed(
                "Vote Recorded",
                f"**{pl.name}** now has a community score of **{score:+d}**.",
            )
        )

    @app_commands.command(
        name="export", description="Export an accessible playlist as JSON or plain-text URL list"
    )
    @app_commands.autocomplete(name=_playlist_name_autocomplete)
    @app_commands.choices(
        format=[
            app_commands.Choice(name="JSON (lossless)", value="json"),
            app_commands.Choice(name="Plain-text URLs (.txt)", value="text"),
        ]
    )
    async def export_cmd(
        self,
        interaction: discord.Interaction,
        name: str,
        format: app_commands.Choice[str] | None = None,
    ) -> None:
        if interaction.guild is None:
            return
        pl = await self.bot.playlist_repo.get_accessible_playlist(
            interaction.guild.id, interaction.user.id, name
        )
        if pl is None:
            await interaction.response.send_message(
                embed=error_embed("Not Found", f"Playlist **{name}** not found."),
                ephemeral=True,
            )
            return
        data = await self.bot.playlist_repo.export_playlist_data(pl.id)
        if data is None:
            await interaction.response.send_message(
                embed=error_embed("Export Failed", "Playlist data could not be loaded."),
                ephemeral=True,
            )
            return
        safe_slug = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in pl.name).strip("_")
        chosen_fmt = format.value if format else "json"
        if chosen_fmt == "text":
            from szeckbot.playlists_io import format_playlist_export_text

            payload_bytes = format_playlist_export_text(data.get("items", [])).encode("utf-8")
            ext = "txt"
        else:
            payload_bytes = json.dumps(data, indent=2, ensure_ascii=False).encode("utf-8")
            ext = "json"
        file = discord.File(
            io.BytesIO(payload_bytes),
            filename=f"szeckbot-playlist-{safe_slug or pl.id}.{ext}",
        )
        await interaction.response.send_message(
            embed=success_embed(
                "Playlist Exported",
                f"Exported **{pl.name}** (`{data['item_count']}` tracks, `{ext}`).",
            ),
            file=file,
            ephemeral=True,
        )

    @app_commands.command(
        name="share", description="Generate a shareable code so others can clone your playlist"
    )
    @app_commands.autocomplete(name=_playlist_name_autocomplete)
    async def share_cmd(self, interaction: discord.Interaction, name: str) -> None:
        if interaction.guild is None:
            return
        try:
            code = await self.bot.playlist_repo.generate_share_code(
                interaction.guild.id, interaction.user.id, name
            )
            await interaction.response.send_message(
                embed=success_embed(
                    "Playlist Share Code",
                    f"Share code for **{name}**: `{code}`\nOthers can import it with `/playlist join code:{code}`.",
                ),
                ephemeral=True,
            )
        except ValueError as exc:
            await interaction.response.send_message(
                embed=error_embed("Share Failed", str(exc)),
                ephemeral=True,
            )

    @app_commands.command(
        name="join", description="Clone a shared playlist into your library using a share code"
    )
    @app_commands.describe(code="Share code (e.g. SZK-A1B2C3)")
    async def join_cmd(self, interaction: discord.Interaction, code: str) -> None:
        if interaction.guild is None:
            return
        try:
            cloned = await self.bot.playlist_repo.clone_by_share_code(
                code,
                target_guild_id=interaction.guild.id,
                new_owner_id=interaction.user.id,
            )
            await interaction.response.send_message(
                embed=success_embed(
                    "Playlist Cloned",
                    f"Imported **{cloned.name}** (`{cloned.item_count}` tracks) into your playlists.",
                )
            )
        except ValueError as exc:
            await interaction.response.send_message(
                embed=error_embed("Invalid Code", str(exc)),
                ephemeral=True,
            )


class FavoritesCog(
    commands.GroupCog,
    name="favorites",
    description="Manage and play your favorite tracks",
):
    def __init__(self, bot: Szeckbot) -> None:
        self.bot = bot
        super().__init__()

    @app_commands.command(
        name="add", description="Save the current track or a searched song to your favorites"
    )
    async def add_cmd(self, interaction: discord.Interaction, query: str | None = None) -> None:
        if interaction.guild is None:
            return
        settings = await self.bot.settings_repo.get_settings(interaction.guild.id)
        loc = await resolve_user_locale(self.bot, interaction.user.id, settings.locale)
        if query is None:
            player = self.bot.players.for_interaction(interaction)
            if player.current is None:
                await interaction.response.send_message(
                    embed=error_embed(
                        "No Track", "Nothing is playing. Pass a `query` or play a track first."
                    ),
                    ephemeral=True,
                )
                return
            meta = player.current.metadata
            saved = await self.bot.favorites_repo.add_favorite(
                interaction.user.id,
                TrackInput(
                    title=meta.title,
                    url=meta.webpage_url,
                    artist=meta.artist,
                    duration=meta.duration,
                    thumbnail_url=meta.thumbnail_url,
                    provider=meta.provider,
                ),
            )
            msg = (
                translate("favorite_added", locale=loc, title=escape_discord_md(meta.title))
                if saved
                else f"**{escape_discord_md(meta.title)}** is already in your favorites."
            )
            await interaction.response.send_message(
                embed=success_embed("Favorites", msg), ephemeral=True
            )
            return

        if not is_text_channel_allowed(interaction.channel_id, settings):
            await interaction.response.send_message(
                embed=error_embed(
                    "Channel Restricted",
                    translate("channel_not_allowed", locale=loc),
                ),
                ephemeral=True,
            )
            return
        try:
            check_blocked_content(query, settings)
        except ValueError as exc:
            await interaction.response.send_message(
                embed=error_embed("Moderation Filter", str(exc)),
                ephemeral=True,
            )
            return
        await interaction.response.defer(ephemeral=True)
        try:
            resolved = await self.bot.media_resolver.resolve_query(
                query,
                max_playlist_items=1,
                guild_id=interaction.guild.id,
                enabled_sources_csv=settings.enabled_sources,
                disabled_sources_csv=settings.disabled_sources,
            )
            meta = resolved.tracks[0] if isinstance(resolved, PlaylistResolution) else resolved
            saved = await self.bot.favorites_repo.add_favorite(
                interaction.user.id,
                TrackInput(
                    title=meta.title,
                    url=meta.webpage_url,
                    artist=meta.artist,
                    duration=meta.duration,
                    thumbnail_url=meta.thumbnail_url,
                    provider=meta.provider,
                ),
            )
            msg = (
                translate("favorite_added", locale=loc, title=escape_discord_md(meta.title))
                if saved
                else f"**{escape_discord_md(meta.title)}** is already in your favorites."
            )
            await interaction.followup.send(embed=success_embed("Favorites", msg), ephemeral=True)
        except (ProviderError, ValueError) as exc:
            await interaction.followup.send(embed=error_embed("Failed", str(exc)), ephemeral=True)

    @app_commands.command(
        name="remove", description="Remove a track from your favorites by list number"
    )
    async def remove_cmd(
        self, interaction: discord.Interaction, index: app_commands.Range[int, 1, 500]
    ) -> None:
        settings = (
            await self.bot.settings_repo.get_settings(interaction.guild.id)
            if interaction.guild is not None
            else None
        )
        loc = await resolve_user_locale(
            self.bot,
            interaction.user.id,
            getattr(settings, "locale", "en"),
        )
        removed = await self.bot.favorites_repo.remove_favorite_by_index(interaction.user.id, index)
        if removed is None:
            await interaction.response.send_message(
                embed=error_embed("Not Found", f"No favorite at position #{index}."),
                ephemeral=True,
            )
            return
        await interaction.response.send_message(
            embed=info_embed(
                "Removed Favorite",
                translate(
                    "favorite_removed",
                    locale=loc,
                    title=escape_discord_md(removed.title),
                ),
            ),
            ephemeral=True,
        )

    @app_commands.command(name="list", description="List your favorite tracks")
    async def list_cmd(self, interaction: discord.Interaction) -> None:
        favs = await self.bot.favorites_repo.list_favorites(interaction.user.id, limit=25)
        if not favs:
            await interaction.response.send_message(
                embed=info_embed(
                    "Favorites",
                    "You have no favorite tracks yet. Click ♥ on the Now-Playing panel!",
                ),
                ephemeral=True,
            )
            return
        lines = []
        for idx, f in enumerate(favs, start=1):
            dur = format_compact_duration(f.duration)
            safe_t = escape_discord_md(f.title, fallback="Untitled Track")
            safe_a = escape_discord_md(f.artist, fallback="Unknown Artist")
            link = f"[{safe_t}]({f.url})" if f.url.startswith("http") else safe_t
            lines.append(f"`{idx:02d}` **{link}** · {safe_a} · `{dur}`")
        embed = info_embed(f"{interaction.user.display_name}'s Favorites", "\n".join(lines))
        embed.set_thumbnail(url=interaction.user.display_avatar.url)
        embed.set_footer(text=f"Szeckbot • {len(favs)} saved favorite(s)")
        await interaction.response.send_message(embed=embed, ephemeral=True)

    @app_commands.command(name="play", description="Queue all your favorite tracks")
    async def play_cmd(self, interaction: discord.Interaction) -> None:
        await self._play_favorites(interaction, shuffle=False)

    @app_commands.command(name="shuffle", description="Queue and shuffle all your favorite tracks")
    async def shuffle_cmd(self, interaction: discord.Interaction) -> None:
        await self._play_favorites(interaction, shuffle=True)

    async def _play_favorites(self, interaction: discord.Interaction, *, shuffle: bool) -> None:
        vc = await ensure_same_voice(interaction)
        if (
            vc is None
            or interaction.guild is None
            or not isinstance(interaction.user, discord.Member)
        ):
            return
        favs = await self.bot.favorites_repo.list_favorites(interaction.user.id, limit=100)
        if not favs:
            await interaction.response.send_message(
                embed=error_embed("Empty Favorites", "You have no favorite tracks saved."),
                ephemeral=True,
            )
            return
        if shuffle:
            random.shuffle(favs)
        player = self.bot.players.for_voice(interaction.guild.id, vc.id)
        settings = await self.bot.settings_repo.get_settings(interaction.guild.id)
        if not is_text_channel_allowed(interaction.channel_id, settings):
            prefs = await self.bot.user_prefs_repo.get_preferences(interaction.user.id)
            await interaction.response.send_message(
                embed=error_embed(
                    "Channel Restricted",
                    translate(
                        "channel_not_allowed",
                        locale=resolve_locale(prefs.locale, settings.locale),
                    ),
                ),
                ephemeral=True,
            )
            return
        is_dj = is_dj_or_admin(interaction.user, settings)
        if settings.dj_only_queue and not is_dj:
            await interaction.response.send_message(
                embed=error_embed(
                    "DJ-Only Queue",
                    "This server currently restricts queueing to DJs and server managers.",
                ),
                ephemeral=True,
            )
            return
        if getattr(player, "is_locked_down", False) and not is_dj:
            prefs = await self.bot.user_prefs_repo.get_preferences(interaction.user.id)
            loc = resolve_locale(prefs.locale, settings.locale)
            mins = max(1, (int(getattr(player, "lockdown_remaining_seconds", 60)) + 59) // 60)
            await interaction.response.send_message(
                embed=error_embed(
                    translate("queue_lockdown_title", locale=loc),
                    translate("queue_lockdown_active", locale=loc, minutes=mins),
                ),
                ephemeral=True,
            )
            return

        registry = getattr(self.bot, "provider_registry", None)
        user_queued = player.queue.count_for_requester(interaction.user.id)
        queued: list[QueuedTrack] = []
        for f in favs:
            if (
                not is_dj
                and settings.max_track_duration > 0
                and f.duration
                and f.duration > settings.max_track_duration
            ):
                continue
            if not is_dj and len(player.queue) + len(queued) >= settings.max_queue_size:
                break
            if (
                not is_dj
                and settings.max_user_queue_items > 0
                and user_queued + len(queued) >= settings.max_user_queue_items
            ):
                break
            if registry is not None and not registry.is_source_allowed(
                f.provider,
                enabled_sources_csv=settings.enabled_sources,
                disabled_sources_csv=settings.disabled_sources,
            ):
                continue
            try:
                check_blocked_content(f"{f.title} {f.artist} {f.url}", settings)
            except ValueError:
                continue
            queued.append(
                QueuedTrack(
                    metadata=TrackMetadata(
                        track_id=f.url,
                        title=f.title,
                        artist=f.artist,
                        webpage_url=f.url,
                        provider=f.provider,
                        duration=f.duration,
                        thumbnail_url=f.thumbnail_url,
                        needs_stream_refresh=True,
                    ),
                    requester_id=interaction.user.id,
                    requester_name=interaction.user.display_name,
                    request_channel_id=interaction.channel_id or 0,
                )
            )
        if not queued:
            await interaction.response.send_message(
                embed=error_embed(
                    "Cannot Queue", "No favorite tracks fit the server queue limits."
                ),
                ephemeral=True,
            )
            return
        await interaction.response.defer()
        await player.enqueue_and_play(queued, vc)
        await interaction.followup.send(
            embed=success_embed("Favorites Queued", f"Queued **{len(queued)}** favorite track(s).")
        )


class HistoryCog(commands.Cog):
    def __init__(self, bot: Szeckbot) -> None:
        self.bot = bot

    @staticmethod
    def _build_history_embed(
        *,
        records: list[Any],
        total: int,
        page: int,
        page_size: int,
        selected: str,
        user: discord.abc.User,
        guild: discord.Guild,
    ) -> discord.Embed:
        lines = []
        for r in records:
            dur = format_compact_duration(r.duration)
            safe_t = escape_discord_md(r.title, fallback="Untitled Track")
            safe_a = escape_discord_md(r.artist, fallback="Unknown Artist")
            link = f"[{safe_t}]({r.url})" if r.url.startswith("http") else safe_t
            status_tag = " *(skipped)*" if getattr(r, "status", "played") == "skipped" else ""
            lines.append(f"`#{r.id}` **{link}** · {safe_a} · `{dur}`{status_tag}")
        title = "Your Recent Plays" if selected == "me" else "Server Playback History"
        embed = info_embed(title, "\n".join(lines))
        if selected == "me":
            embed.set_thumbnail(url=user.display_avatar.url)
        elif guild.icon:
            embed.set_thumbnail(url=guild.icon.url)
        total_pages = max(1, (total + page_size - 1) // page_size)
        embed.set_footer(
            text=f"Page {page}/{total_pages} · {total} recorded · Replay with /play #45 or /play 45 16 15"
        )
        return embed

    @app_commands.command(
        name="history", description="Show recently played tracks in this server or your history"
    )
    @app_commands.choices(
        scope=[
            app_commands.Choice(name="This Server", value="server"),
            app_commands.Choice(name="My Plays", value="me"),
        ]
    )
    @app_commands.describe(
        scope="Show history for this server or just your plays",
        page="Page number (15 entries per page)",
    )
    async def history_cmd(
        self,
        interaction: discord.Interaction,
        scope: app_commands.Choice[str] | None = None,
        page: app_commands.Range[int, 1, 200] = 1,
    ) -> None:
        if interaction.guild is None:
            return
        selected = scope.value if scope else "server"
        page_size = 15
        get_user_page = getattr(self.bot.history_repo, "get_user_history_page", None)
        get_guild_page = getattr(self.bot.history_repo, "get_guild_history_page", None)
        if selected == "me" and callable(get_user_page):
            records, total = await get_user_page(
                interaction.user.id,
                guild_id=interaction.guild.id,
                page=page,
                page_size=page_size,
            )
        elif selected != "me" and callable(get_guild_page):
            records, total = await get_guild_page(
                interaction.guild.id, page=page, page_size=page_size
            )
        else:
            records = (
                await self.bot.history_repo.get_user_history(
                    interaction.user.id, guild_id=interaction.guild.id, limit=page_size
                )
                if selected == "me"
                else await self.bot.history_repo.get_guild_history(
                    interaction.guild.id, limit=page_size
                )
            )
            total = len(records)
        if not records:
            await interaction.response.send_message(
                embed=info_embed("Playback History", "No recently played tracks recorded yet."),
                ephemeral=True,
            )
            return
        embed = self._build_history_embed(
            records=records,
            total=total,
            page=page,
            page_size=page_size,
            selected=selected,
            user=interaction.user,
            guild=interaction.guild,
        )
        view = HistoryReplayView(
            self.bot,
            records=records,
            guild_id=interaction.guild.id,
            channel_id=interaction.channel_id or 0,
            scope=selected,
            page=page,
            total=total,
            page_size=page_size,
            user_id=interaction.user.id,
        )
        await interaction.response.send_message(embed=embed, view=view)


class _HistoryReplaySelect(discord.ui.Select["HistoryReplayView"]):
    def __init__(self, records: list[Any]) -> None:
        options = [
            discord.SelectOption(
                label=f"#{r.id} · {r.title}"[:100],
                description=f"{r.artist} · {format_compact_duration(r.duration)}"[:100],
                value=str(idx),
            )
            for idx, r in enumerate(records[:15])
        ]
        super().__init__(
            placeholder="Quick re-queue from history...",
            min_values=1,
            max_values=1,
            options=options,
        )

    async def callback(self, interaction: discord.Interaction) -> None:
        if self.view is None:
            return
        idx = int(self.values[0])
        if idx < 0 or idx >= len(self.view.records):
            return
        rec = self.view.records[idx]
        vc = await ensure_same_voice(interaction)
        if (
            vc is None
            or interaction.guild is None
            or not isinstance(interaction.user, discord.Member)
        ):
            return
        settings = await self.view.bot.settings_repo.get_settings(self.view.guild_id)
        if not is_text_channel_allowed(interaction.channel_id, settings):
            prefs = await self.view.bot.user_prefs_repo.get_preferences(interaction.user.id)
            await interaction.response.send_message(
                embed=error_embed(
                    "Channel Restricted",
                    translate(
                        "channel_not_allowed",
                        locale=resolve_locale(prefs.locale, settings.locale),
                    ),
                ),
                ephemeral=True,
            )
            return
        is_dj = is_dj_or_admin(interaction.user, settings)
        if settings.dj_only_queue and not is_dj:
            prefs = await self.view.bot.user_prefs_repo.get_preferences(interaction.user.id)
            await interaction.response.send_message(
                embed=error_embed(
                    "DJ Mode Active",
                    translate(
                        "permission_dj_only",
                        locale=resolve_locale(prefs.locale, settings.locale),
                    ),
                ),
                ephemeral=True,
            )
            return
        registry = getattr(self.view.bot, "provider_registry", None)
        if registry is not None and not registry.is_source_allowed(
            rec.provider,
            enabled_sources_csv=settings.enabled_sources,
            disabled_sources_csv=settings.disabled_sources,
        ):
            await interaction.response.send_message(
                embed=error_embed(
                    "Source Disabled",
                    f"The `{rec.provider}` source is disabled in this server.",
                ),
                ephemeral=True,
            )
            return
        try:
            check_blocked_content(f"{rec.title} {rec.artist}", settings)
        except ValueError as exc:
            await interaction.response.send_message(
                embed=error_embed("Blocked Content", str(exc)),
                ephemeral=True,
            )
            return
        if (
            not is_dj
            and settings.max_track_duration > 0
            and rec.duration
            and rec.duration > settings.max_track_duration
        ):
            await interaction.response.send_message(
                embed=error_embed(
                    "Track Too Long",
                    f"**{rec.title}** exceeds this server's max track duration limit.",
                ),
                ephemeral=True,
            )
            return
        player = self.view.bot.players.for_voice(self.view.guild_id, vc.id)
        if getattr(player, "is_locked_down", False) and not is_dj:
            prefs = await self.view.bot.user_prefs_repo.get_preferences(interaction.user.id)
            loc = resolve_locale(prefs.locale, settings.locale)
            mins = max(1, (int(getattr(player, "lockdown_remaining_seconds", 60)) + 59) // 60)
            await interaction.response.send_message(
                embed=error_embed(
                    translate("queue_lockdown_title", locale=loc),
                    translate("queue_lockdown_active", locale=loc, minutes=mins),
                ),
                ephemeral=True,
            )
            return
        if not is_dj and len(player.queue) >= settings.max_queue_size:
            await interaction.response.send_message(
                embed=error_embed(
                    "Queue Full",
                    f"Queue has reached the server limit of **{settings.max_queue_size}** tracks.",
                ),
                ephemeral=True,
            )
            return
        if (
            not is_dj
            and settings.max_user_queue_items > 0
            and player.queue.count_for_requester(interaction.user.id)
            >= settings.max_user_queue_items
        ):
            await interaction.response.send_message(
                embed=error_embed(
                    "Queue Limit Reached",
                    f"You already have the maximum of **{settings.max_user_queue_items}** queued tracks.",
                ),
                ephemeral=True,
            )
            return
        await interaction.response.defer()
        meta = TrackMetadata(
            track_id=rec.track_key or rec.url,
            title=rec.title,
            artist=rec.artist,
            webpage_url=rec.url,
            provider=rec.provider,
            duration=rec.duration,
            needs_stream_refresh=True,
        )
        queued = QueuedTrack(
            metadata=meta,
            requester_id=interaction.user.id,
            requester_name=interaction.user.display_name,
            request_channel_id=self.view.channel_id,
        )
        started_now, positions = await player.enqueue_and_play([queued], vc)
        await self.view.bot.refresh_now_playing_panel(
            self.view.guild_id, bot_index=player.bot_index
        )
        if started_now:
            await self.view.bot.send_now_playing_panel(
                self.view.guild_id,
                interaction.channel,  # type: ignore[arg-type]
                interaction=interaction,
                bot_index=player.bot_index,
            )
            return
        pos = positions[0] if positions else len(player.queue)
        await interaction.followup.send(
            embed=discord.Embed(
                description=f"✅ <@{interaction.user.id}> · Re-queued **{rec.title}** · Queue **#{pos}**",
                color=0x57F287,
            )
        )


class HistoryReplayView(discord.ui.View):
    """Paginated quick re-queue dropdown for /history entries."""

    def __init__(
        self,
        bot: Szeckbot,
        *,
        records: list[Any],
        guild_id: int,
        channel_id: int,
        scope: str = "server",
        page: int = 1,
        total: int | None = None,
        page_size: int = 15,
        user_id: int = 0,
    ) -> None:
        super().__init__(timeout=120)
        self.bot = bot
        self.records = records
        self.guild_id = guild_id
        self.channel_id = channel_id
        self.scope = scope
        self.page = max(1, page)
        self.page_size = max(1, page_size)
        self.total = total if total is not None else len(records)
        self.user_id = user_id
        self._rebuild()

    @property
    def _total_pages(self) -> int:
        return max(1, (self.total + self.page_size - 1) // self.page_size)

    def _rebuild(self) -> None:
        self.clear_items()
        if self.records:
            self.add_item(_HistoryReplaySelect(self.records))
        if self._total_pages > 1:
            prev_btn: discord.ui.Button[HistoryReplayView] = discord.ui.Button(
                label="Prev",
                style=discord.ButtonStyle.secondary,
                disabled=self.page <= 1,
                row=1,
            )
            next_btn: discord.ui.Button[HistoryReplayView] = discord.ui.Button(
                label="Next",
                style=discord.ButtonStyle.secondary,
                disabled=self.page >= self._total_pages,
                row=1,
            )

            async def _on_prev(interaction: discord.Interaction) -> None:
                await self._change_page(interaction, self.page - 1)

            async def _on_next(interaction: discord.Interaction) -> None:
                await self._change_page(interaction, self.page + 1)

            prev_btn.callback = _on_prev  # type: ignore[method-assign]
            next_btn.callback = _on_next  # type: ignore[method-assign]
            self.add_item(prev_btn)
            self.add_item(next_btn)

    async def _change_page(self, interaction: discord.Interaction, target_page: int) -> None:
        if interaction.guild is None:
            return
        safe_page = max(1, min(self._total_pages, target_page))
        get_user_page = getattr(self.bot.history_repo, "get_user_history_page", None)
        get_guild_page = getattr(self.bot.history_repo, "get_guild_history_page", None)
        if self.scope == "me" and callable(get_user_page):
            records, total = await get_user_page(
                self.user_id or interaction.user.id,
                guild_id=self.guild_id,
                page=safe_page,
                page_size=self.page_size,
            )
        elif callable(get_guild_page):
            records, total = await get_guild_page(
                self.guild_id, page=safe_page, page_size=self.page_size
            )
        else:
            return
        self.records = records
        self.total = total
        self.page = safe_page
        self._rebuild()
        embed = HistoryCog._build_history_embed(
            records=records,
            total=total,
            page=safe_page,
            page_size=self.page_size,
            selected=self.scope,
            user=interaction.user,
            guild=interaction.guild,
        )
        await interaction.response.edit_message(embed=embed, view=self)


async def setup(bot: Szeckbot) -> None:
    await bot.add_cog(PlaylistCog(bot))
    await bot.add_cog(FavoritesCog(bot))
    await bot.add_cog(HistoryCog(bot))
