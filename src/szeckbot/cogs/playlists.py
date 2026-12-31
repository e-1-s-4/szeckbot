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
from szeckbot.i18n import resolve_interaction_locale, resolve_locale, resolve_user_locale, translate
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
        loc = await resolve_interaction_locale(self.bot, interaction)
        if interaction.guild is None:
            return
        vis = visibility.value if visibility else "private"
        try:
            pl = await self.bot.playlist_repo.create_playlist(
                interaction.guild.id, interaction.user.id, name, visibility=vis
            )
            await interaction.response.send_message(
                embed=success_embed(
                    translate("play_playlist_created_0be315", locale=loc),
                    translate("play_created_1ff8db", locale=loc, v0=pl.name, v1=pl.visibility),
                )
            )
        except ValueError as exc:
            await interaction.response.send_message(
                embed=error_embed(
                    translate("play_could_not_create_playlist_957832", locale=loc), str(exc)
                ),
                ephemeral=True,
            )

    @app_commands.command(name="delete", description="Delete one of your playlists")
    @app_commands.autocomplete(name=_playlist_name_autocomplete)
    async def delete_cmd(self, interaction: discord.Interaction, name: str) -> None:
        loc = await resolve_interaction_locale(self.bot, interaction)
        if interaction.guild is None:
            return
        deleted = await self.bot.playlist_repo.delete_playlist(
            interaction.guild.id, interaction.user.id, name
        )
        if deleted:
            await interaction.response.send_message(
                embed=info_embed(
                    translate("play_playlist_deleted_ceea2f", locale=loc),
                    translate("play_deleted_playlist_bb66c6", locale=loc, name=name),
                )
            )
        else:
            await interaction.response.send_message(
                embed=error_embed(
                    translate("disc_not_found_d205cb", locale=loc),
                    translate("play_you_do_not_own_a_390672", locale=loc, name=name),
                ),
                ephemeral=True,
            )

    @app_commands.command(name="rename", description="Rename one of your playlists")
    @app_commands.autocomplete(name=_playlist_name_autocomplete)
    async def rename_cmd(self, interaction: discord.Interaction, name: str, new_name: str) -> None:
        loc = await resolve_interaction_locale(self.bot, interaction)
        if interaction.guild is None:
            return
        try:
            pl = await self.bot.playlist_repo.rename_playlist(
                interaction.guild.id, interaction.user.id, name, new_name
            )
            await interaction.response.send_message(
                embed=success_embed(
                    translate("play_playlist_renamed_eb3f82", locale=loc),
                    translate("play_renamed_to_3d3179", locale=loc, v0=pl.name),
                )
            )
        except ValueError as exc:
            await interaction.response.send_message(
                embed=error_embed(translate("play_rename_failed_420ac7", locale=loc), str(exc)),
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
        loc = await resolve_interaction_locale(self.bot, interaction)
        if interaction.guild is None:
            return
        try:
            pl = await self.bot.playlist_repo.set_visibility(
                interaction.guild.id, interaction.user.id, name, visibility.value
            )
            await interaction.response.send_message(
                embed=success_embed(
                    translate("play_visibility_updated_7bccb9", locale=loc),
                    translate("play_is_now_32b338", locale=loc, v0=pl.name, v1=pl.visibility),
                )
            )
        except ValueError as exc:
            await interaction.response.send_message(
                embed=error_embed(translate("play_update_failed_9d4741", locale=loc), str(exc)),
                ephemeral=True,
            )

    @app_commands.command(
        name="list", description="List your playlists and server-shared playlists"
    )
    async def list_cmd(self, interaction: discord.Interaction) -> None:
        loc = await resolve_interaction_locale(self.bot, interaction)
        if interaction.guild is None:
            return
        playlists = await self.bot.playlist_repo.list_accessible_playlists(
            interaction.guild.id, interaction.user.id
        )
        if not playlists:
            await interaction.response.send_message(
                embed=info_embed(
                    translate("play_playlists_77b69f", locale=loc),
                    translate("play_no_playlists_yet_create_one_c52baa", locale=loc),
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
            embed=info_embed(
                translate("play_available_playlists_5f708a", locale=loc), "\n".join(lines)
            )
        )

    @app_commands.command(name="view", description="View tracks inside a playlist")
    @app_commands.autocomplete(name=_playlist_name_autocomplete)
    async def view_cmd(self, interaction: discord.Interaction, name: str) -> None:
        loc = await resolve_interaction_locale(self.bot, interaction)
        if interaction.guild is None:
            return
        pl = await self.bot.playlist_repo.get_accessible_playlist(
            interaction.guild.id, interaction.user.id, name
        )
        if pl is None:
            await interaction.response.send_message(
                embed=error_embed(
                    translate("disc_not_found_d205cb", locale=loc),
                    translate("play_playlist_not_found_b4f5cd", locale=loc, name=name),
                ),
                ephemeral=True,
            )
            return
        items = await self.bot.playlist_repo.get_items(pl.id)
        if not items:
            await interaction.response.send_message(
                embed=info_embed(
                    translate("play_playlist_92fcf1", locale=loc, v0=pl.name),
                    translate("play_this_playlist_is_empty_4c4846", locale=loc),
                )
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
        embed = info_embed(
            translate("play_playlist_92fcf1", locale=loc, v0=pl.name), "\n".join(lines)
        )
        embed.set_footer(
            text=f"Szeckbot • {pl.visibility.title()}  ·  {len(items)} track(s){score_note}"
        )
        await interaction.response.send_message(embed=embed)

    @app_commands.command(name="add", description="Add a song or playlist URL to your playlist")
    @app_commands.autocomplete(name=_playlist_name_autocomplete)
    async def add_cmd(self, interaction: discord.Interaction, name: str, query: str) -> None:
        loc = await resolve_interaction_locale(self.bot, interaction)
        if interaction.guild is None:
            return
        pl = await self.bot.playlist_repo.get_accessible_playlist(
            interaction.guild.id, interaction.user.id, name
        )
        if pl is None or pl.owner_id != interaction.user.id:
            await interaction.response.send_message(
                embed=error_embed(
                    translate("permission_required", locale=loc),
                    translate("play_you_must_own_playlist_to_48769e", locale=loc, name=name),
                ),
                ephemeral=True,
            )
            return
        settings = await self.bot.settings_repo.get_settings(interaction.guild.id)
        if not is_text_channel_allowed(interaction.channel_id, settings):
            prefs = await self.bot.user_prefs_repo.get_preferences(interaction.user.id)
            await interaction.response.send_message(
                embed=error_embed(
                    translate("disc_channel_restricted_f69032", locale=loc),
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
                embed=error_embed(translate("disc_moderation_filter_de2be5", locale=loc), str(exc)),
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
                        translate("disc_moderation_filter_de2be5", locale=loc),
                        translate("play_no_resolved_track_s_passed_d93f10", locale=loc),
                    ),
                    ephemeral=True,
                )
                return
            added_cnt = await self.bot.playlist_repo.add_items(pl.id, interaction.user.id, inputs)
            note = f" (skipped {blocked_skipped} blocked)" if blocked_skipped else ""
            await interaction.followup.send(
                embed=success_embed(
                    translate("play_playlist_updated_e625d0", locale=loc),
                    translate(
                        "play_added_track_s_to_feb766",
                        locale=loc,
                        added_cnt=added_cnt,
                        v1=pl.name,
                        note=note,
                    ),
                )
            )
        except (ProviderError, ValueError) as exc:
            await interaction.followup.send(
                embed=error_embed(
                    translate("play_could_not_add_track_5dac42", locale=loc), str(exc)
                ),
                ephemeral=True,
            )

    @app_commands.command(
        name="remove", description="Remove a track by 1-based position from your playlist"
    )
    @app_commands.autocomplete(name=_playlist_name_autocomplete)
    async def remove_cmd(
        self, interaction: discord.Interaction, name: str, position: app_commands.Range[int, 1, 500]
    ) -> None:
        loc = await resolve_interaction_locale(self.bot, interaction)
        if interaction.guild is None:
            return
        pl = await self.bot.playlist_repo.get_accessible_playlist(
            interaction.guild.id, interaction.user.id, name
        )
        if pl is None or pl.owner_id != interaction.user.id:
            await interaction.response.send_message(
                embed=error_embed(
                    translate("permission_required", locale=loc),
                    translate("play_you_must_own_playlist_to_48769e", locale=loc, name=name),
                ),
                ephemeral=True,
            )
            return
        removed = await self.bot.playlist_repo.remove_item(pl.id, position)
        if removed is None:
            await interaction.response.send_message(
                embed=error_embed(
                    translate("disc_not_found_d205cb", locale=loc),
                    translate("play_no_track_at_position_558266", locale=loc, position=position),
                ),
                ephemeral=True,
            )
            return
        await interaction.response.send_message(
            embed=success_embed(
                translate("play_removed_track_c565a8", locale=loc),
                translate("play_removed_from_689739", locale=loc, v0=removed.title, v1=pl.name),
            )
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
        loc = await resolve_interaction_locale(self.bot, interaction)
        if interaction.guild is None:
            return
        pl = await self.bot.playlist_repo.get_accessible_playlist(
            interaction.guild.id, interaction.user.id, name
        )
        if pl is None or pl.owner_id != interaction.user.id:
            await interaction.response.send_message(
                embed=error_embed(
                    translate("permission_required", locale=loc),
                    translate("play_you_must_own_playlist_to_48769e", locale=loc, name=name),
                ),
                ephemeral=True,
            )
            return
        ok = await self.bot.playlist_repo.move_item(pl.id, from_pos, to_pos)
        if not ok:
            await interaction.response.send_message(
                embed=error_embed(
                    translate("play_invalid_position_e07bfe", locale=loc),
                    translate("play_position_is_out_of_bounds_9a065b", locale=loc),
                ),
                ephemeral=True,
            )
            return
        await interaction.response.send_message(
            embed=success_embed(
                translate("play_track_moved_60f0db", locale=loc),
                translate(
                    "play_moved_track_to_in_ba20ae",
                    locale=loc,
                    from_pos=from_pos,
                    to_pos=to_pos,
                    v2=pl.name,
                ),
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
                embed=error_embed(
                    translate("disc_not_found_d205cb", locale=loc),
                    translate("play_playlist_not_found_b4f5cd", locale=loc, name=name),
                ),
                ephemeral=True,
            )
            return
        items = await self.bot.playlist_repo.get_items(pl.id)
        if not items:
            await interaction.response.send_message(
                embed=error_embed(
                    translate("spotify_empty_playlist_title", locale=loc),
                    translate("play_playlist_has_no_tracks_a98ef6", locale=loc, v0=pl.name),
                ),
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
                    translate("spotify_empty_playlist_title", locale=loc),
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
                    translate("disc_channel_restricted_f69032", locale=loc),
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
                    translate("play_cannot_queue_d03763", locale=loc),
                    translate("play_no_tracks_from_this_playlist_b4abe8", locale=loc),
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
                translate("play_playlist_queued_e4d226", locale=loc),
                translate(
                    "play_successfully_tracks_from_591719",
                    locale=loc,
                    mode_str=mode_str,
                    v1=len(queued),
                    v2=pl.name,
                    note=note,
                ),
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
        loc = await resolve_interaction_locale(self.bot, interaction)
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
                embed=error_embed(
                    translate("play_empty_queue_62a109", locale=loc),
                    translate("play_nothing_is_playing_or_queued_5a8a11", locale=loc),
                ),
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
                    translate("play_queue_saved_e1df77", locale=loc),
                    translate(
                        "play_saved_track_s_into_playlist_63eb48",
                        locale=loc,
                        added=added,
                        v1=pl.name,
                        v2=pl.visibility,
                    ),
                )
            )
        except ValueError as exc:
            await interaction.response.send_message(
                embed=error_embed(translate("disc_save_failed_c52c35", locale=loc), str(exc)),
                ephemeral=True,
            )

    @app_commands.command(
        name="addqueue",
        description="Append the current track and queue to an existing playlist you own",
    )
    @app_commands.autocomplete(name=_playlist_name_autocomplete)
    async def addqueue_cmd(self, interaction: discord.Interaction, name: str) -> None:
        loc = await resolve_interaction_locale(self.bot, interaction)
        if interaction.guild is None:
            return
        pl = await self.bot.playlist_repo.get_accessible_playlist(
            interaction.guild.id, interaction.user.id, name
        )
        if pl is None or pl.owner_id != interaction.user.id:
            await interaction.response.send_message(
                embed=error_embed(
                    translate("disc_not_found_d205cb", locale=loc),
                    translate("play_owned_playlist_not_found_8a2205", locale=loc, name=name),
                ),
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
                embed=error_embed(
                    translate("play_empty_queue_62a109", locale=loc),
                    translate("play_nothing_is_playing_or_queued_52fd51", locale=loc),
                ),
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
                    translate("play_queue_appended_0314f9", locale=loc),
                    translate(
                        "play_added_queued_track_s_to_babf52", locale=loc, added=added, v1=pl.name
                    ),
                )
            )
        except ValueError as exc:
            await interaction.response.send_message(
                embed=error_embed(translate("disc_save_failed_c52c35", locale=loc), str(exc)),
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
        loc = await resolve_interaction_locale(self.bot, interaction)
        if interaction.guild is None:
            return
        if not url and file is None:
            await interaction.response.send_message(
                embed=error_embed(
                    translate("play_missing_source_5abce0", locale=loc),
                    translate("play_provide_either_a_supported_playlist_601d0d", locale=loc),
                ),
                ephemeral=True,
            )
            return
        settings = await self.bot.settings_repo.get_settings(interaction.guild.id)
        if not is_text_channel_allowed(interaction.channel_id, settings):
            prefs = await self.bot.user_prefs_repo.get_preferences(interaction.user.id)
            await interaction.response.send_message(
                embed=error_embed(
                    translate("disc_channel_restricted_f69032", locale=loc),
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
                    embed=error_embed(
                        translate("disc_moderation_filter_de2be5", locale=loc), str(exc)
                    ),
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
                        translate("disc_moderation_filter_de2be5", locale=loc),
                        translate("play_no_resolved_track_s_passed_d93f10", locale=loc),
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
                    translate("playlist_imported_title", locale=loc),
                    translate(
                        "play_imported_track_s_into_7faf3e",
                        locale=loc,
                        added=added,
                        v1=pl.name,
                        note=note,
                    ),
                )
            )
        except (ProviderError, ValueError) as exc:
            await interaction.followup.send(
                embed=error_embed(translate("play_import_failed_4c1ed2", locale=loc), str(exc)),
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
        loc = await resolve_interaction_locale(self.bot, interaction)
        if interaction.guild is None:
            return
        pl = await self.bot.playlist_repo.get_accessible_playlist(
            interaction.guild.id, interaction.user.id, name
        )
        if pl is None:
            await interaction.response.send_message(
                embed=error_embed(
                    translate("disc_not_found_d205cb", locale=loc),
                    translate("play_playlist_not_found_b4f5cd", locale=loc, name=name),
                ),
                ephemeral=True,
            )
            return
        score = await self.bot.playlist_repo.vote_playlist(
            pl.id, interaction.user.id, direction.value
        )
        await interaction.response.send_message(
            embed=success_embed(
                translate("play_vote_recorded_a2605d", locale=loc),
                translate(
                    "play_now_has_a_community_score_1df550",
                    locale=loc,
                    v0=pl.name,
                    v1=f"{score:+d}",
                ),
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
        loc = await resolve_interaction_locale(self.bot, interaction)
        if interaction.guild is None:
            return
        pl = await self.bot.playlist_repo.get_accessible_playlist(
            interaction.guild.id, interaction.user.id, name
        )
        if pl is None:
            await interaction.response.send_message(
                embed=error_embed(
                    translate("disc_not_found_d205cb", locale=loc),
                    translate("play_playlist_not_found_b4f5cd", locale=loc, name=name),
                ),
                ephemeral=True,
            )
            return
        data = await self.bot.playlist_repo.export_playlist_data(pl.id)
        if data is None:
            await interaction.response.send_message(
                embed=error_embed(
                    translate("play_export_failed_6aa6a7", locale=loc),
                    translate("play_playlist_data_could_not_be_31c160", locale=loc),
                ),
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
                translate("playlist_exported_title", locale=loc),
                translate(
                    "play_exported_tracks_c3f105",
                    locale=loc,
                    v0=pl.name,
                    v1=data["item_count"],
                    ext=ext,
                ),
            ),
            file=file,
            ephemeral=True,
        )

    @app_commands.command(
        name="share", description="Generate a shareable code so others can clone your playlist"
    )
    @app_commands.autocomplete(name=_playlist_name_autocomplete)
    async def share_cmd(self, interaction: discord.Interaction, name: str) -> None:
        loc = await resolve_interaction_locale(self.bot, interaction)
        if interaction.guild is None:
            return
        try:
            code = await self.bot.playlist_repo.generate_share_code(
                interaction.guild.id, interaction.user.id, name
            )
            await interaction.response.send_message(
                embed=success_embed(
                    translate("play_playlist_share_code_6f74b2", locale=loc),
                    translate(
                        "play_share_code_for_others_can_8538e2", locale=loc, name=name, code=code
                    ),
                ),
                ephemeral=True,
            )
        except ValueError as exc:
            await interaction.response.send_message(
                embed=error_embed(translate("play_share_failed_8a5c67", locale=loc), str(exc)),
                ephemeral=True,
            )

    @app_commands.command(
        name="join", description="Clone a shared playlist into your library using a share code"
    )
    @app_commands.describe(code="Share code (e.g. SZK-A1B2C3)")
    async def join_cmd(self, interaction: discord.Interaction, code: str) -> None:
        loc = await resolve_interaction_locale(self.bot, interaction)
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
                    translate("play_playlist_cloned_970ec3", locale=loc),
                    translate(
                        "play_imported_tracks_into_your_playlists_6fc740",
                        locale=loc,
                        v0=cloned.name,
                        v1=cloned.item_count,
                    ),
                )
            )
        except ValueError as exc:
            await interaction.response.send_message(
                embed=error_embed(translate("play_invalid_code_98ba7c", locale=loc), str(exc)),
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
                        translate("disc_no_track_e394d2", locale=loc),
                        translate("play_nothing_is_playing_pass_a_fcf673", locale=loc),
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
                embed=success_embed(translate("play_favorites_07b3e4", locale=loc), msg),
                ephemeral=True,
            )
            return

        if not is_text_channel_allowed(interaction.channel_id, settings):
            await interaction.response.send_message(
                embed=error_embed(
                    translate("disc_channel_restricted_f69032", locale=loc),
                    translate("channel_not_allowed", locale=loc),
                ),
                ephemeral=True,
            )
            return
        try:
            check_blocked_content(query, settings)
        except ValueError as exc:
            await interaction.response.send_message(
                embed=error_embed(translate("disc_moderation_filter_de2be5", locale=loc), str(exc)),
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
            await interaction.followup.send(
                embed=success_embed(translate("play_favorites_07b3e4", locale=loc), msg),
                ephemeral=True,
            )
        except (ProviderError, ValueError) as exc:
            await interaction.followup.send(
                embed=error_embed(translate("play_failed_09fef5", locale=loc), str(exc)),
                ephemeral=True,
            )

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
                embed=error_embed(
                    translate("disc_not_found_d205cb", locale=loc),
                    translate("play_no_favorite_at_position_2823d2", locale=loc, index=index),
                ),
                ephemeral=True,
            )
            return
        await interaction.response.send_message(
            embed=info_embed(
                translate("play_removed_favorite_429345", locale=loc),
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
        loc = await resolve_interaction_locale(self.bot, interaction)
        favs = await self.bot.favorites_repo.list_favorites(interaction.user.id, limit=25)
        if not favs:
            await interaction.response.send_message(
                embed=info_embed(
                    translate("play_favorites_07b3e4", locale=loc),
                    translate("play_you_have_no_favorite_tracks_a4a38d", locale=loc),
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
        embed = info_embed(
            translate("play_s_favorites_33b7b0", locale=loc, v0=interaction.user.display_name),
            "\n".join(lines),
        )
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
        loc = await resolve_interaction_locale(self.bot, interaction)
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
                embed=error_embed(
                    translate("play_empty_favorites_646f2c", locale=loc),
                    translate("play_you_have_no_favorite_tracks_52fc2f", locale=loc),
                ),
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
                    translate("disc_channel_restricted_f69032", locale=loc),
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
                    translate("dj_only_queue_title", locale=loc),
                    translate("dj_only_queue_body", locale=loc),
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
                    translate("play_cannot_queue_d03763", locale=loc),
                    translate("play_no_favorite_tracks_fit_the_f96654", locale=loc),
                ),
                ephemeral=True,
            )
            return
        await interaction.response.defer()
        await player.enqueue_and_play(queued, vc)
        await interaction.followup.send(
            embed=success_embed(
                translate("play_favorites_queued_d56b44", locale=loc),
                translate("play_queued_favorite_track_s_22422e", locale=loc, v0=len(queued)),
            )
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
        loc = await resolve_interaction_locale(self.bot, interaction)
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
                embed=info_embed(
                    translate("play_playback_history_e30e94", locale=loc),
                    translate("play_no_recently_played_tracks_recorded_97e44b", locale=loc),
                ),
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
        loc = await resolve_interaction_locale(self.view.bot, interaction)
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
                    translate("disc_channel_restricted_f69032", locale=loc),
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
                    translate("disc_dj_mode_active_4433cc", locale=loc),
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
                    translate("play_source_disabled_ea7572", locale=loc),
                    translate("play_the_source_is_disabled_in_675558", locale=loc, v0=rec.provider),
                ),
                ephemeral=True,
            )
            return
        try:
            check_blocked_content(f"{rec.title} {rec.artist}", settings)
        except ValueError as exc:
            await interaction.response.send_message(
                embed=error_embed(translate("play_blocked_content_7ca2d5", locale=loc), str(exc)),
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
                    translate("play_track_too_long_2a3a39", locale=loc),
                    translate("play_exceeds_this_server_s_max_0a7bd6", locale=loc, v0=rec.title),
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
                    translate("queue_full_title", locale=loc),
                    translate(
                        "play_queue_has_reached_the_server_87d6c6",
                        locale=loc,
                        v0=settings.max_queue_size,
                    ),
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
                    translate("queue_limit_title", locale=loc),
                    translate(
                        "play_you_already_have_the_maximum_f80f38",
                        locale=loc,
                        v0=settings.max_user_queue_items,
                    ),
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
