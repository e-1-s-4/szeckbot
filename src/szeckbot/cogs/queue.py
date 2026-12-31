"""Queue management slash-command group cog."""

from __future__ import annotations

import io
import json
from typing import TYPE_CHECKING, Any

import discord
from discord import app_commands
from discord.ext import commands

from szeckbot.audio.queue import QueuedTrack
from szeckbot.i18n import resolve_interaction_locale, resolve_locale, resolve_user_locale, translate
from szeckbot.providers.models import TrackMetadata
from szeckbot.security.moderation import (
    check_blocked_content,
    is_text_channel_allowed,
    log_audit_event,
)
from szeckbot.security.ssrf import SSRFError, validate_http_url_async
from szeckbot.ui.embeds import build_queue_embed, error_embed, info_embed, success_embed
from szeckbot.ui.views import QueuePaginationView
from szeckbot.utils.formatting import format_duration, parse_range_spec
from szeckbot.utils.permissions import can_control_track, ensure_same_voice, is_dj_or_admin

if TYPE_CHECKING:
    from szeckbot.bot import Szeckbot

MAX_QUEUE_IMPORT_BYTES = 512 * 1024  # 512 KiB
MAX_QUEUE_IMPORT_TRACKS = 100
MAX_TRACK_DURATION_SECONDS = 86_400


def _parse_optional_duration(value: Any) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    if value < 0 or value > MAX_TRACK_DURATION_SECONDS:
        return None
    return value


def parse_queue_import_payload(raw_bytes: bytes) -> list[dict[str, Any]]:
    """Validate and extract track dicts from a /queue export JSON file."""
    if len(raw_bytes) == 0 or len(raw_bytes) > MAX_QUEUE_IMPORT_BYTES:
        raise ValueError("Queue JSON file must be between 1 byte and 512 KiB.")
    try:
        parsed = json.loads(raw_bytes.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("Uploaded file is not valid UTF-8 JSON.") from exc

    raw_tracks = parsed.get("tracks") if isinstance(parsed, dict) else None
    if not isinstance(raw_tracks, list) or not raw_tracks:
        raise ValueError("JSON must be an object containing a non-empty 'tracks' array.")

    cleaned: list[dict[str, Any]] = []
    for entry in raw_tracks[:MAX_QUEUE_IMPORT_TRACKS]:
        if not isinstance(entry, dict):
            continue
        url = str(entry.get("url") or "").strip()
        if not url:
            continue
        cleaned.append(
            {
                "url": url[:600],
                "title": str(entry.get("title") or "Unknown Title").strip()[:200],
                "artist": str(entry.get("artist") or "Unknown").strip()[:120],
                "provider": str(entry.get("provider") or "youtube").strip()[:40],
                "duration": _parse_optional_duration(entry.get("duration")),
                "thumbnail_url": (
                    str(entry["thumbnail_url"]).strip()[:500]
                    if entry.get("thumbnail_url")
                    else None
                ),
            }
        )
    if not cleaned:
        raise ValueError("No valid track entries with URLs were found in JSON.")
    return cleaned


class QueueCog(
    commands.GroupCog, name="queue", description="Inspect and manage the playback queue"
):
    def __init__(self, bot: Szeckbot) -> None:
        self.bot = bot
        super().__init__()

    async def _queue_index_autocomplete(
        self, interaction: discord.Interaction, current: str
    ) -> list[app_commands.Choice[str]]:
        if interaction.guild is None:
            return []
        player = self.bot.players.for_interaction(interaction)
        needle = current.strip().lower()
        choices: list[app_commands.Choice[str]] = []
        for idx, track in enumerate(player.queue.items, start=1):
            label = f"{idx}. {track.metadata.title}"
            if needle and needle not in label.lower():
                continue
            choices.append(app_commands.Choice(name=label[:100], value=str(idx)))
            if len(choices) >= 25:
                break
        return choices

    async def _queue_int_autocomplete(
        self, interaction: discord.Interaction, current: str
    ) -> list[app_commands.Choice[int]]:
        if interaction.guild is None:
            return []
        player = self.bot.players.for_interaction(interaction)
        needle = current.strip().lower()
        choices: list[app_commands.Choice[int]] = []
        for idx, track in enumerate(player.queue.items, start=1):
            label = f"{idx}. {track.metadata.title}"
            if needle and needle not in label.lower():
                continue
            choices.append(app_commands.Choice(name=label[:100], value=idx))
            if len(choices) >= 25:
                break
        return choices

    async def _snapshot_name_autocomplete(
        self, interaction: discord.Interaction, current: str
    ) -> list[app_commands.Choice[str]]:
        if interaction.guild is None:
            return []
        snapshots = await self.bot.queue_snapshot_repo.list_snapshots(interaction.guild.id)
        needle = current.strip().lower()
        return [
            app_commands.Choice(
                name=f"{s.name} ({s.track_count} tracks)"[:100],
                value=s.name[:100],
            )
            for s in snapshots
            if not needle or needle in s.name.lower()
        ][:25]

    @app_commands.command(
        name="view", description="View the paginated queue and total remaining duration"
    )
    @app_commands.describe(page="Optional starting page number")
    async def view_cmd(
        self, interaction: discord.Interaction, page: app_commands.Range[int, 1, 100] = 1
    ) -> None:
        if interaction.guild is None:
            return
        player = self.bot.players.for_interaction(interaction)
        settings = await self.bot.settings_repo.get_settings(interaction.guild.id)
        embed, safe_page, total_pages = build_queue_embed(player, settings, page=page)
        view = QueuePaginationView(
            self.bot,
            interaction.guild.id,
            page=safe_page,
            total_pages=total_pages,
            bot_index=player.bot_index,
        )
        await interaction.response.send_message(embed=embed, view=view)

    @app_commands.command(
        name="remove", description="Remove a queued track or range (e.g. 3 or 2-5)"
    )
    @app_commands.describe(target="1-based position (e.g. 3) or inclusive range (e.g. 2-5)")
    @app_commands.autocomplete(target=_queue_index_autocomplete)
    async def remove_cmd(self, interaction: discord.Interaction, target: str) -> None:
        loc = await resolve_interaction_locale(self.bot, interaction)
        vc = await ensure_same_voice(interaction)
        if (
            vc is None
            or interaction.guild is None
            or not isinstance(interaction.user, discord.Member)
        ):
            return
        player = self.bot.players.for_interaction(interaction)
        settings = await self.bot.settings_repo.get_settings(interaction.guild.id)
        is_dj = is_dj_or_admin(interaction.user, settings)

        async with player.lock:
            try:
                start, end = parse_range_spec(target, len(player.queue))
            except (ValueError, IndexError) as exc:
                await interaction.response.send_message(
                    embed=error_embed(
                        translate("play_invalid_position_e07bfe", locale=loc), str(exc)
                    ),
                    ephemeral=True,
                )
                return

            if not is_dj:
                items = player.queue.items[start - 1 : end]
                if any(item.requester_id != interaction.user.id for item in items):
                    await interaction.response.send_message(
                        embed=error_embed(
                            translate("permission_required", locale=loc),
                            translate("queu_you_can_only_remove_tracks_e3b3e2", locale=loc),
                        ),
                        ephemeral=True,
                    )
                    return

            removed = player.queue.remove_range(start, end)
            player.schedule_preresolve()
        await self.bot.refresh_now_playing_panel(interaction.guild.id, bot_index=player.bot_index)
        if len(removed) == 1:
            msg = f"Removed **{removed[0].metadata.title}** from position #{start}."
        else:
            msg = f"Removed **{len(removed)}** tracks (`#{start}-#{end}`)."
        await interaction.response.send_message(
            embed=success_embed(translate("queu_queue_updated_9b1457", locale=loc), msg)
        )

    @app_commands.command(name="move", description="Move a queued track to another position")
    @app_commands.autocomplete(from_pos=_queue_int_autocomplete, to_pos=_queue_int_autocomplete)
    async def move_cmd(self, interaction: discord.Interaction, from_pos: int, to_pos: int) -> None:
        loc = await resolve_interaction_locale(self.bot, interaction)
        vc = await ensure_same_voice(interaction)
        if (
            vc is None
            or interaction.guild is None
            or not isinstance(interaction.user, discord.Member)
        ):
            return
        player = self.bot.players.for_interaction(interaction)
        settings = await self.bot.settings_repo.get_settings(interaction.guild.id)
        if not can_control_track(interaction.user, player, settings):
            await interaction.response.send_message(
                embed=error_embed(
                    translate("permission_required", locale=loc),
                    translate("queu_only_a_dj_or_active_e8a778", locale=loc),
                ),
                ephemeral=True,
            )
            return
        async with player.lock:
            try:
                moved = player.queue.move(from_pos, to_pos)
                player.schedule_preresolve()
            except IndexError as exc:
                await interaction.response.send_message(
                    embed=error_embed(
                        translate("play_invalid_position_e07bfe", locale=loc), str(exc)
                    ),
                    ephemeral=True,
                )
                return
        await self.bot.refresh_now_playing_panel(interaction.guild.id, bot_index=player.bot_index)
        await interaction.response.send_message(
            embed=success_embed(
                translate("play_track_moved_60f0db", locale=loc),
                translate(
                    "queu_moved_from_to_dcd8f7",
                    locale=loc,
                    v0=moved.metadata.title,
                    from_pos=from_pos,
                    to_pos=to_pos,
                ),
            )
        )

    @app_commands.command(name="swap", description="Swap two tracks in the queue")
    @app_commands.autocomplete(pos_a=_queue_int_autocomplete, pos_b=_queue_int_autocomplete)
    async def swap_cmd(self, interaction: discord.Interaction, pos_a: int, pos_b: int) -> None:
        loc = await resolve_interaction_locale(self.bot, interaction)
        vc = await ensure_same_voice(interaction)
        if (
            vc is None
            or interaction.guild is None
            or not isinstance(interaction.user, discord.Member)
        ):
            return
        player = self.bot.players.for_interaction(interaction)
        settings = await self.bot.settings_repo.get_settings(interaction.guild.id)
        if not can_control_track(interaction.user, player, settings):
            await interaction.response.send_message(
                embed=error_embed(
                    translate("permission_required", locale=loc),
                    translate("queu_only_a_dj_or_active_e8a778", locale=loc),
                ),
                ephemeral=True,
            )
            return
        async with player.lock:
            try:
                track_a, track_b = player.queue.swap(pos_a, pos_b)
                player.schedule_preresolve()
            except IndexError as exc:
                await interaction.response.send_message(
                    embed=error_embed(
                        translate("play_invalid_position_e07bfe", locale=loc), str(exc)
                    ),
                    ephemeral=True,
                )
                return
        await self.bot.refresh_now_playing_panel(interaction.guild.id, bot_index=player.bot_index)
        await interaction.response.send_message(
            embed=success_embed(
                translate("queu_tracks_swapped_6c8e32", locale=loc),
                translate(
                    "queu_swapped_and_c64a48",
                    locale=loc,
                    pos_a=pos_a,
                    v1=track_b.metadata.title,
                    pos_b=pos_b,
                    v3=track_a.metadata.title,
                ),
            )
        )

    @app_commands.command(
        name="jump", description="Jump directly to a queued track and play it now"
    )
    @app_commands.autocomplete(index=_queue_int_autocomplete)
    async def jump_cmd(self, interaction: discord.Interaction, index: int) -> None:
        loc = await resolve_interaction_locale(self.bot, interaction)
        vc = await ensure_same_voice(interaction, require_bot_connected=True)
        if (
            vc is None
            or interaction.guild is None
            or not isinstance(interaction.user, discord.Member)
        ):
            return
        player = self.bot.players.for_interaction(interaction)
        settings = await self.bot.settings_repo.get_settings(interaction.guild.id)
        if not is_dj_or_admin(interaction.user, settings) and not can_control_track(
            interaction.user, player, settings
        ):
            await interaction.response.send_message(
                embed=error_embed(
                    translate("permission_required", locale=loc),
                    translate("queu_dj_permissions_required_to_jump_743f23", locale=loc),
                ),
                ephemeral=True,
            )
            return
        await interaction.response.defer()
        try:
            target = await player.jump(index)
            await interaction.followup.send(
                embed=success_embed(
                    translate("queu_jumped_to_track_9266df", locale=loc),
                    translate("queu_now_playing_6074ac", locale=loc, v0=target.metadata.title),
                )
            )
        except IndexError as exc:
            await interaction.followup.send(
                embed=error_embed(translate("play_invalid_position_e07bfe", locale=loc), str(exc)),
                ephemeral=True,
            )

    @app_commands.command(name="shuffle", description="Shuffle all upcoming tracks in the queue")
    async def shuffle_cmd(self, interaction: discord.Interaction) -> None:
        vc = await ensure_same_voice(interaction)
        if (
            vc is None
            or interaction.guild is None
            or not isinstance(interaction.user, discord.Member)
        ):
            return
        player = self.bot.players.for_interaction(interaction)
        settings = await self.bot.settings_repo.get_settings(interaction.guild.id)
        loc = await resolve_user_locale(self.bot, interaction.user.id, settings.locale)
        if not is_dj_or_admin(interaction.user, settings) and not can_control_track(
            interaction.user, player, settings
        ):
            await interaction.response.send_message(
                embed=error_embed(
                    translate("permission_required", locale=loc),
                    translate("permission_dj_only", locale=loc),
                ),
                ephemeral=True,
            )
            return
        async with player.lock:
            if len(player.queue) < 2:
                await interaction.response.send_message(
                    embed=error_embed(
                        translate("queu_nothing_to_shuffle_5bed0a", locale=loc),
                        translate(
                            "queu_need_at_least_2_upcoming_76ea85",
                            locale=loc,
                            v0=translate("queue_empty", locale=loc),
                        ),
                    ),
                    ephemeral=True,
                )
                return
            player.queue.shuffle()
            player.schedule_preresolve()
        await self.bot.refresh_now_playing_panel(interaction.guild.id, bot_index=player.bot_index)
        await interaction.response.send_message(
            embed=success_embed(
                translate("queu_queue_shuffled_e7fa85", locale=loc),
                translate("queue_shuffled", locale=loc, count=len(player.queue)),
            )
        )

    @app_commands.command(
        name="reverse", description="Reverse the order of upcoming tracks in the queue"
    )
    async def reverse_cmd(self, interaction: discord.Interaction) -> None:
        vc = await ensure_same_voice(interaction)
        if (
            vc is None
            or interaction.guild is None
            or not isinstance(interaction.user, discord.Member)
        ):
            return
        player = self.bot.players.for_interaction(interaction)
        settings = await self.bot.settings_repo.get_settings(interaction.guild.id)
        loc = await resolve_user_locale(self.bot, interaction.user.id, settings.locale)
        if not is_dj_or_admin(interaction.user, settings) and not can_control_track(
            interaction.user, player, settings
        ):
            await interaction.response.send_message(
                embed=error_embed(
                    translate("permission_required", locale=loc),
                    translate("permission_dj_only", locale=loc),
                ),
                ephemeral=True,
            )
            return
        async with player.lock:
            if len(player.queue) < 2:
                await interaction.response.send_message(
                    embed=error_embed(
                        translate("queu_nothing_to_reverse_2f7a3b", locale=loc),
                        translate(
                            "queu_need_at_least_2_upcoming_76ea85",
                            locale=loc,
                            v0=translate("queue_empty", locale=loc),
                        ),
                    ),
                    ephemeral=True,
                )
                return
            count = player.queue.reverse()
            player.schedule_preresolve()
        await self.bot.refresh_now_playing_panel(interaction.guild.id, bot_index=player.bot_index)
        await interaction.response.send_message(
            embed=success_embed(
                translate("queu_queue_reversed_cc02c8", locale=loc),
                translate("queue_reversed", locale=loc) + f" ({count})",
            )
        )

    @app_commands.command(name="clear", description="Remove all upcoming tracks from the queue")
    async def clear_cmd(self, interaction: discord.Interaction) -> None:
        vc = await ensure_same_voice(interaction)
        if (
            vc is None
            or interaction.guild is None
            or not isinstance(interaction.user, discord.Member)
        ):
            return
        player = self.bot.players.for_interaction(interaction)
        settings = await self.bot.settings_repo.get_settings(interaction.guild.id)
        loc = await resolve_user_locale(self.bot, interaction.user.id, settings.locale)
        if not is_dj_or_admin(interaction.user, settings) and not can_control_track(
            interaction.user, player, settings
        ):
            await interaction.response.send_message(
                embed=error_embed(
                    translate("permission_required", locale=loc),
                    translate("permission_dj_or_requester", locale=loc),
                ),
                ephemeral=True,
            )
            return
        async with player.lock:
            cleared = player.queue.clear()
        await self.bot.refresh_now_playing_panel(interaction.guild.id, bot_index=player.bot_index)
        await log_audit_event(
            self.bot,
            interaction.guild.id,
            "Queue Cleared",
            f"Cleared **{cleared}** track(s) from the queue.",
            actor_id=interaction.user.id,
        )
        clear_desc = translate("queue_cleared", locale=loc)
        if cleared:
            clear_desc += f" ({cleared}) Run `/queue undo` to restore."
        await interaction.response.send_message(
            embed=info_embed(translate("queu_queue_cleared_da8740", locale=loc), clear_desc)
        )

    @app_commands.command(
        name="undo", description="Undo the last destructive or reordering queue change"
    )
    async def undo_cmd(self, interaction: discord.Interaction) -> None:
        loc = await resolve_interaction_locale(self.bot, interaction)
        vc = await ensure_same_voice(interaction)
        if (
            vc is None
            or interaction.guild is None
            or not isinstance(interaction.user, discord.Member)
        ):
            return
        player = self.bot.players.for_interaction(interaction)
        settings = await self.bot.settings_repo.get_settings(interaction.guild.id)
        if not is_dj_or_admin(interaction.user, settings) and not can_control_track(
            interaction.user, player, settings
        ):
            await interaction.response.send_message(
                embed=error_embed(
                    translate("permission_required", locale=loc),
                    translate("queu_only_a_dj_or_requester_2f1f37", locale=loc),
                ),
                ephemeral=True,
            )
            return
        async with player.lock:
            result = player.queue.undo()
            if result is not None:
                player.schedule_preresolve()
        if result is None:
            await interaction.response.send_message(
                embed=error_embed(
                    translate("queu_nothing_to_undo_8e3167", locale=loc),
                    translate("queu_no_recent_queue_change_is_e91902", locale=loc),
                ),
                ephemeral=True,
            )
            return
        label, count = result
        await self.bot.refresh_now_playing_panel(interaction.guild.id, bot_index=player.bot_index)
        await interaction.response.send_message(
            embed=success_embed(
                translate("queu_queue_restored_623b57", locale=loc),
                translate(
                    "queu_undid_track_s_are_back_dde42f", locale=loc, label=label, count=count
                ),
            )
        )

    @app_commands.command(name="dedupe", description="Remove duplicate tracks from the queue")
    async def dedupe_cmd(self, interaction: discord.Interaction) -> None:
        vc = await ensure_same_voice(interaction)
        if (
            vc is None
            or interaction.guild is None
            or not isinstance(interaction.user, discord.Member)
        ):
            return
        player = self.bot.players.for_interaction(interaction)
        settings = await self.bot.settings_repo.get_settings(interaction.guild.id)
        loc = await resolve_user_locale(self.bot, interaction.user.id, settings.locale)
        if not is_dj_or_admin(interaction.user, settings) and not can_control_track(
            interaction.user, player, settings
        ):
            await interaction.response.send_message(
                embed=error_embed(
                    translate("permission_required", locale=loc),
                    translate("permission_dj_or_requester", locale=loc),
                ),
                ephemeral=True,
            )
            return
        async with player.lock:
            removed = player.queue.dedupe()
            player.schedule_preresolve()
        await self.bot.refresh_now_playing_panel(interaction.guild.id, bot_index=player.bot_index)
        await interaction.response.send_message(
            embed=info_embed(
                translate("queu_queue_deduplicated_bdb133", locale=loc),
                translate("queue_deduped", locale=loc, count=removed),
            )
        )

    @app_commands.command(
        name="leavecleanup", description="Remove tracks queued by users who left the voice channel"
    )
    async def leavecleanup_cmd(self, interaction: discord.Interaction) -> None:
        loc = await resolve_interaction_locale(self.bot, interaction)
        vc = await ensure_same_voice(interaction, require_bot_connected=True)
        if (
            vc is None
            or interaction.guild is None
            or not isinstance(interaction.user, discord.Member)
        ):
            return
        player = self.bot.players.for_interaction(interaction)
        settings = await self.bot.settings_repo.get_settings(interaction.guild.id)
        if not is_dj_or_admin(interaction.user, settings) and not can_control_track(
            interaction.user, player, settings
        ):
            await interaction.response.send_message(
                embed=error_embed(
                    translate("permission_required", locale=loc),
                    translate("queu_only_a_dj_or_active_d96b11", locale=loc),
                ),
                ephemeral=True,
            )
            return
        present_ids = {m.id for m in vc.members if not m.bot}
        async with player.lock:
            removed = player.queue.leave_cleanup(present_ids)
        await self.bot.refresh_now_playing_panel(interaction.guild.id, bot_index=player.bot_index)
        await interaction.response.send_message(
            embed=info_embed(
                translate("queu_leave_cleanup_60e999", locale=loc),
                translate("queu_removed_track_s_queued_by_107b7a", locale=loc, removed=removed),
            )
        )

    @app_commands.command(
        name="smartshuffle",
        description="Smart-shuffle queued tracks with artist spacing and history awareness",
    )
    async def smartshuffle_cmd(self, interaction: discord.Interaction) -> None:
        loc = await resolve_interaction_locale(self.bot, interaction)
        vc = await ensure_same_voice(interaction)
        if (
            vc is None
            or interaction.guild is None
            or not isinstance(interaction.user, discord.Member)
        ):
            return
        player = self.bot.players.for_interaction(interaction)
        settings = await self.bot.settings_repo.get_settings(interaction.guild.id)
        if not is_dj_or_admin(interaction.user, settings) and not can_control_track(
            interaction.user, player, settings
        ):
            await interaction.response.send_message(
                embed=error_embed(
                    translate("permission_required", locale=loc),
                    translate("queu_dj_permissions_required_to_smart_1e6557", locale=loc),
                ),
                ephemeral=True,
            )
            return
        recent_urls = await self.bot.history_repo.get_recent_track_urls(
            interaction.guild.id, limit=25
        )
        async with player.lock:
            if len(player.queue) < 2:
                await interaction.response.send_message(
                    embed=error_embed(
                        translate("queu_nothing_to_shuffle_5bed0a", locale=loc),
                        translate("queu_need_at_least_2_upcoming_022d94", locale=loc),
                    ),
                    ephemeral=True,
                )
                return
            player.queue.smart_shuffle(recent_urls=recent_urls)
            player.schedule_preresolve()
        await self.bot.refresh_now_playing_panel(interaction.guild.id, bot_index=player.bot_index)
        await interaction.response.send_message(
            embed=success_embed(
                translate("queu_smart_shuffle_applied_eff770", locale=loc),
                translate(
                    "queu_reordered_tracks_with_artist_spacing_fe0b71",
                    locale=loc,
                    v0=len(player.queue),
                ),
            )
        )

    @app_commands.command(
        name="search", description="Search upcoming tracks in the queue by title or artist"
    )
    async def search_queue_cmd(self, interaction: discord.Interaction, query: str) -> None:
        loc = await resolve_interaction_locale(self.bot, interaction)
        if interaction.guild is None:
            return
        player = self.bot.players.for_interaction(interaction)
        matches = player.queue.search(query)
        if not matches:
            await interaction.response.send_message(
                embed=info_embed(
                    translate("queu_no_matches_897ce4", locale=loc),
                    translate("queu_no_queued_tracks_matched_fe0db4", locale=loc, query=query),
                ),
                ephemeral=True,
            )
            return
        lines = [
            f"`#{pos}` **{track.metadata.title}** (`{format_duration(track.metadata.duration)}`) — {track.requester_name}"
            for pos, track in matches[:20]
        ]
        if len(matches) > 20:
            lines.append(f"*...and {len(matches) - 20} more match(es).*")
        await interaction.response.send_message(
            embed=info_embed(
                translate("queu_queue_matches_for_2f17ec", locale=loc, query=query),
                "\n".join(lines),
            ),
            ephemeral=True,
        )

    @app_commands.command(
        name="removeuser", description="Remove all queued tracks requested by a specific member"
    )
    async def removeuser_cmd(
        self, interaction: discord.Interaction, member: discord.Member
    ) -> None:
        loc = await resolve_interaction_locale(self.bot, interaction)
        vc = await ensure_same_voice(interaction)
        if (
            vc is None
            or interaction.guild is None
            or not isinstance(interaction.user, discord.Member)
        ):
            return
        player = self.bot.players.for_interaction(interaction)
        settings = await self.bot.settings_repo.get_settings(interaction.guild.id)
        if member.id != interaction.user.id and not is_dj_or_admin(interaction.user, settings):
            await interaction.response.send_message(
                embed=error_embed(
                    translate("permission_required", locale=loc),
                    translate("queu_you_need_the_dj_role_b73976", locale=loc),
                ),
                ephemeral=True,
            )
            return
        async with player.lock:
            removed = player.queue.remove_by_requester(member.id)
        await self.bot.refresh_now_playing_panel(interaction.guild.id, bot_index=player.bot_index)
        if member.id != interaction.user.id:
            await log_audit_event(
                self.bot,
                interaction.guild.id,
                "Requester Tracks Removed",
                f"Removed **{removed}** track(s) requested by <@{member.id}>.",
                actor_id=interaction.user.id,
            )
        await interaction.response.send_message(
            embed=info_embed(
                translate("queu_queue_updated_9b1457", locale=loc),
                translate(
                    "queu_removed_track_s_requested_by_974d8b",
                    locale=loc,
                    removed=removed,
                    v1=member.mention,
                ),
            )
        )

    @app_commands.command(
        name="snapshot-save",
        description="Save the current active track and queue as a reusable server snapshot",
    )
    async def snapshot_save_cmd(self, interaction: discord.Interaction, name: str) -> None:
        loc = await resolve_interaction_locale(self.bot, interaction)
        if interaction.guild is None:
            return
        player = self.bot.players.for_interaction(interaction)
        async with player.lock:
            exported = player.queue.export_tracks(current=player.current)
        if not exported:
            await interaction.response.send_message(
                embed=error_embed(
                    translate("play_empty_queue_62a109", locale=loc),
                    translate("queu_nothing_is_playing_or_queued_23e518", locale=loc),
                ),
                ephemeral=True,
            )
            return
        try:
            snap = await self.bot.queue_snapshot_repo.save_snapshot(
                guild_id=interaction.guild.id,
                owner_id=interaction.user.id,
                name=name,
                tracks_json=json.dumps(exported, ensure_ascii=False),
                track_count=len(exported),
            )
            await interaction.response.send_message(
                embed=success_embed(
                    translate("queu_queue_snapshot_saved_5e1e5f", locale=loc),
                    translate(
                        "queu_saved_track_s_to_snapshot_bc64a3",
                        locale=loc,
                        v0=snap.track_count,
                        v1=snap.name,
                    ),
                )
            )
        except ValueError as exc:
            await interaction.response.send_message(
                embed=error_embed(translate("queu_snapshot_failed_da6760", locale=loc), str(exc)),
                ephemeral=True,
            )

    @app_commands.command(
        name="snapshot-load", description="Restore a previously saved queue snapshot into the queue"
    )
    @app_commands.autocomplete(name=_snapshot_name_autocomplete)
    async def snapshot_load_cmd(self, interaction: discord.Interaction, name: str) -> None:
        loc = await resolve_interaction_locale(self.bot, interaction)
        vc = await ensure_same_voice(interaction)
        if (
            vc is None
            or interaction.guild is None
            or not isinstance(interaction.user, discord.Member)
        ):
            return
        snap = await self.bot.queue_snapshot_repo.get_snapshot(interaction.guild.id, name)
        if snap is None:
            await interaction.response.send_message(
                embed=error_embed(
                    translate("disc_not_found_d205cb", locale=loc),
                    translate("queu_no_snapshot_named_in_this_854bfc", locale=loc, name=name),
                ),
                ephemeral=True,
            )
            return
        try:
            raw_tracks = json.loads(snap.tracks_json)
        except json.JSONDecodeError:
            await interaction.response.send_message(
                embed=error_embed(
                    translate("queu_corrupt_snapshot_16d46b", locale=loc),
                    translate("queu_stored_snapshot_data_could_not_90d7f7", locale=loc),
                ),
                ephemeral=True,
            )
            return
        if not isinstance(raw_tracks, list):
            await interaction.response.send_message(
                embed=error_embed(
                    translate("queu_corrupt_snapshot_16d46b", locale=loc),
                    translate("queu_stored_snapshot_data_is_not_797001", locale=loc),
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
        is_dj = is_dj_or_admin(interaction.user, settings)
        if settings.dj_only_queue and not is_dj:
            await interaction.response.send_message(
                embed=error_embed(
                    translate("dj_only_queue_title", locale=loc),
                    translate("queu_this_server_currently_restricts_queueing_8a5909", locale=loc),
                ),
                ephemeral=True,
            )
            return

        await interaction.response.defer()
        player = self.bot.players.for_voice(interaction.guild.id, vc.id)
        if getattr(player, "is_locked_down", False) and not is_dj:
            loc = resolve_locale(
                (await self.bot.user_prefs_repo.get_preferences(interaction.user.id)).locale,
                settings.locale,
            )
            mins = max(1, (int(getattr(player, "lockdown_remaining_seconds", 60)) + 59) // 60)
            await interaction.followup.send(
                embed=error_embed(
                    translate("queue_lockdown_title", locale=loc),
                    translate("queue_lockdown_active", locale=loc, minutes=mins),
                ),
                ephemeral=True,
            )
            return
        user_queued = player.queue.count_for_requester(interaction.user.id)
        registry = getattr(self.bot, "provider_registry", None)
        queued: list[QueuedTrack] = []
        skipped = 0
        for item in raw_tracks:
            if not isinstance(item, dict) or not item.get("url"):
                skipped += 1
                continue
            if not is_dj and len(player.queue) + len(queued) >= settings.max_queue_size:
                skipped += 1
                continue
            if (
                not is_dj
                and settings.max_user_queue_items > 0
                and user_queued + len(queued) >= settings.max_user_queue_items
            ):
                skipped += 1
                continue
            dur = _parse_optional_duration(item.get("duration"))
            if (
                not is_dj
                and settings.max_track_duration > 0
                and isinstance(dur, int)
                and dur > settings.max_track_duration
            ):
                skipped += 1
                continue
            provider_name = str(item.get("provider") or "youtube")
            if registry is not None and not registry.is_source_allowed(
                provider_name,
                enabled_sources_csv=settings.enabled_sources,
                disabled_sources_csv=settings.disabled_sources,
            ):
                skipped += 1
                continue
            title = str(item.get("title") or "Unknown Title")[:200]
            raw_url = str(item["url"])
            try:
                check_blocked_content(f"{title} {raw_url}", settings)
                safe_url = await validate_http_url_async(raw_url)
            except (ValueError, SSRFError):
                skipped += 1
                continue
            queued.append(
                QueuedTrack(
                    metadata=TrackMetadata(
                        track_id=safe_url,
                        title=title,
                        artist=str(item.get("artist") or "Unknown")[:120],
                        webpage_url=safe_url,
                        provider=provider_name,
                        duration=int(dur) if isinstance(dur, int) else None,
                        thumbnail_url=(
                            str(item["thumbnail_url"]) if item.get("thumbnail_url") else None
                        ),
                        needs_stream_refresh=True,
                    ),
                    requester_id=interaction.user.id,
                    requester_name=interaction.user.display_name,
                    request_channel_id=interaction.channel_id or 0,
                )
            )
        if not queued:
            await interaction.followup.send(
                embed=error_embed(
                    translate("queu_cannot_load_5c3cab", locale=loc),
                    translate("queu_no_tracks_in_snapshot_passed_05d504", locale=loc),
                ),
                ephemeral=True,
            )
            return
        await player.enqueue_and_play(queued, vc)
        note = f" *({skipped} skipped by limits/filters.)*" if skipped else ""
        await interaction.followup.send(
            embed=success_embed(
                translate("queu_snapshot_loaded_36b7c9", locale=loc),
                translate(
                    "queu_queued_track_s_from_snapshot_14ce2a",
                    locale=loc,
                    v0=len(queued),
                    v1=snap.name,
                    note=note,
                ),
            )
        )

    @app_commands.command(
        name="export", description="Export the active track and upcoming queue as a JSON file"
    )
    async def export_cmd(self, interaction: discord.Interaction) -> None:
        loc = await resolve_interaction_locale(self.bot, interaction)
        if interaction.guild is None:
            return
        player = self.bot.players.for_interaction(interaction)
        async with player.lock:
            exported = player.queue.export_tracks(current=player.current)
        if not exported:
            await interaction.response.send_message(
                embed=error_embed(
                    translate("play_empty_queue_62a109", locale=loc),
                    translate("queu_nothing_is_playing_or_queued_b0e4eb", locale=loc),
                ),
                ephemeral=True,
            )
            return
        payload = json.dumps(
            {
                "guild_id": interaction.guild.id,
                "track_count": len(exported),
                "tracks": exported,
            },
            indent=2,
            ensure_ascii=False,
        )
        file = discord.File(
            io.BytesIO(payload.encode("utf-8")),
            filename=f"szeckbot-queue-{interaction.guild.id}.json",
        )
        await interaction.response.send_message(
            embed=success_embed(
                translate("queu_queue_exported_707756", locale=loc),
                translate("queu_exported_track_s_as_json_17af3a", locale=loc, v0=len(exported)),
            ),
            file=file,
            ephemeral=True,
        )

    @app_commands.command(
        name="import", description="Import tracks from a JSON file produced by /queue export"
    )
    @app_commands.describe(file="JSON queue file (<= 512 KiB)")
    async def import_cmd(self, interaction: discord.Interaction, file: discord.Attachment) -> None:
        loc = await resolve_interaction_locale(self.bot, interaction)
        vc = await ensure_same_voice(interaction)
        if (
            vc is None
            or interaction.guild is None
            or not isinstance(interaction.user, discord.Member)
        ):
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

        if file.size > MAX_QUEUE_IMPORT_BYTES:
            await interaction.response.send_message(
                embed=error_embed(
                    translate("queu_file_too_large_dfeb21", locale=loc),
                    translate("queu_queue_import_files_must_be_71776e", locale=loc),
                ),
                ephemeral=True,
            )
            return

        await interaction.response.defer()
        try:
            raw_bytes = await file.read()
            entries = parse_queue_import_payload(raw_bytes)
        except ValueError as exc:
            await interaction.followup.send(
                embed=error_embed(
                    translate("queu_invalid_queue_file_eb8d85", locale=loc), str(exc)
                ),
                ephemeral=True,
            )
            return

        player = self.bot.players.for_voice(interaction.guild.id, vc.id)
        if getattr(player, "is_locked_down", False) and not is_dj:
            loc = resolve_locale(
                (await self.bot.user_prefs_repo.get_preferences(interaction.user.id)).locale,
                settings.locale,
            )
            mins = max(1, (int(getattr(player, "lockdown_remaining_seconds", 60)) + 59) // 60)
            await interaction.followup.send(
                embed=error_embed(
                    translate("queue_lockdown_title", locale=loc),
                    translate("queue_lockdown_active", locale=loc, minutes=mins),
                ),
                ephemeral=True,
            )
            return
        user_queued = player.queue.count_for_requester(interaction.user.id)
        registry = getattr(self.bot, "provider_registry", None)
        queued: list[QueuedTrack] = []
        skipped = 0

        for item in entries:
            if not is_dj and len(player.queue) + len(queued) >= settings.max_queue_size:
                skipped += 1
                continue
            if (
                not is_dj
                and settings.max_user_queue_items > 0
                and user_queued + len(queued) >= settings.max_user_queue_items
            ):
                skipped += 1
                continue
            dur = item["duration"]
            if (
                not is_dj
                and settings.max_track_duration > 0
                and isinstance(dur, int)
                and dur > settings.max_track_duration
            ):
                skipped += 1
                continue
            if registry is not None and not registry.is_source_allowed(
                item["provider"],
                enabled_sources_csv=settings.enabled_sources,
                disabled_sources_csv=settings.disabled_sources,
            ):
                skipped += 1
                continue
            try:
                check_blocked_content(f"{item['title']} {item['url']}", settings)
                safe_url = await validate_http_url_async(item["url"])
            except (ValueError, SSRFError):
                skipped += 1
                continue

            queued.append(
                QueuedTrack(
                    metadata=TrackMetadata(
                        track_id=safe_url,
                        title=item["title"],
                        artist=item["artist"],
                        webpage_url=safe_url,
                        provider=item["provider"],
                        duration=dur,
                        thumbnail_url=item["thumbnail_url"],
                        needs_stream_refresh=True,
                    ),
                    requester_id=interaction.user.id,
                    requester_name=interaction.user.display_name,
                    request_channel_id=interaction.channel_id or 0,
                )
            )

        if not queued:
            await interaction.followup.send(
                embed=error_embed(
                    translate("queu_import_skipped_b65042", locale=loc),
                    translate("queu_no_tracks_in_the_json_c16e47", locale=loc),
                ),
                ephemeral=True,
            )
            return

        await player.enqueue_and_play(queued, vc)
        note = f" *({skipped} skipped by limits/filters.)*" if skipped else ""
        await interaction.followup.send(
            embed=success_embed(
                translate("queu_queue_imported_5b544e", locale=loc),
                translate(
                    "queu_queued_track_s_from_0a0274",
                    locale=loc,
                    v0=len(queued),
                    v1=file.filename,
                    note=note,
                ),
            )
        )

    @app_commands.command(
        name="sort",
        description="Sort upcoming queued tracks by title, artist, duration, or requester",
    )
    @app_commands.choices(
        by=[
            app_commands.Choice(name="Title", value="title"),
            app_commands.Choice(name="Artist", value="artist"),
            app_commands.Choice(name="Duration", value="duration"),
            app_commands.Choice(name="Requester", value="requester"),
        ]
    )
    async def sort_cmd(
        self,
        interaction: discord.Interaction,
        by: app_commands.Choice[str],
        descending: bool = False,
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
        if not is_dj_or_admin(interaction.user, settings):
            await interaction.response.send_message(
                embed=error_embed(
                    translate("permission_required", locale=loc),
                    translate("permission_dj_only", locale=loc),
                ),
                ephemeral=True,
            )
            return
        player = self.bot.players.for_voice(interaction.guild.id, vc.id)
        async with player.lock:
            if len(player.queue) < 2:
                await interaction.response.send_message(
                    embed=error_embed(
                        translate("queue_sorted_title", locale=loc),
                        translate("queue_empty", locale=loc),
                    ),
                    ephemeral=True,
                )
                return
            count = player.queue.sort_by(by.value, reverse=descending)
            player.schedule_preresolve()
        await self.bot.refresh_now_playing_panel(interaction.guild.id, bot_index=player.bot_index)
        await log_audit_event(
            self.bot,
            interaction.guild.id,
            "Queue Sorted",
            f"Sorted **{count}** track(s) by **{by.value}** (desc={descending}).",
            actor_id=interaction.user.id,
        )
        order = translate("queue_order_desc" if descending else "queue_order_asc", locale=loc)
        await interaction.response.send_message(
            embed=success_embed(
                translate("queue_sorted_title", locale=loc),
                translate(
                    "queue_sorted_body",
                    locale=loc,
                    count=count,
                    field=by.value,
                    order=order,
                ),
            )
        )

    @app_commands.command(
        name="moveuser", description="Move all queued tracks from a member to the top or bottom"
    )
    @app_commands.choices(
        position=[
            app_commands.Choice(name="Top", value="top"),
            app_commands.Choice(name="Bottom", value="bottom"),
        ]
    )
    async def moveuser_cmd(
        self,
        interaction: discord.Interaction,
        member: discord.Member,
        position: app_commands.Choice[str] | None = None,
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
        if not is_dj_or_admin(interaction.user, settings):
            await interaction.response.send_message(
                embed=error_embed(
                    translate("permission_required", locale=loc),
                    translate("permission_dj_only", locale=loc),
                ),
                ephemeral=True,
            )
            return
        to_top = (position.value if position is not None else "top") == "top"
        player = self.bot.players.for_voice(interaction.guild.id, vc.id)
        async with player.lock:
            moved = player.queue.move_user_tracks(member.id, to_top=to_top)
            if moved:
                player.schedule_preresolve()
        if not moved:
            await interaction.response.send_message(
                embed=info_embed(
                    translate("queue_moveuser_title", locale=loc),
                    translate("queue_moveuser_none", locale=loc, member=member.display_name),
                ),
                ephemeral=True,
            )
            return
        await self.bot.refresh_now_playing_panel(interaction.guild.id, bot_index=player.bot_index)
        await log_audit_event(
            self.bot,
            interaction.guild.id,
            "Member Tracks Moved",
            f"Moved **{moved}** track(s) from <@{member.id}> to {'top' if to_top else 'bottom'}.",
            actor_id=interaction.user.id,
        )
        pos_label = translate("queue_pos_top" if to_top else "queue_pos_bottom", locale=loc)
        await interaction.response.send_message(
            embed=success_embed(
                translate("queue_moveuser_title", locale=loc),
                translate(
                    "queue_moveuser_body",
                    locale=loc,
                    count=moved,
                    member=member.display_name,
                    position=pos_label,
                ),
            )
        )

    @app_commands.command(
        name="lockdown",
        description="Temporarily restrict queueing to DJs and managers (0 clears lockdown)",
    )
    @app_commands.describe(minutes="Duration in minutes (1-1440), or 0 to lift lockdown")
    async def lockdown_cmd(
        self,
        interaction: discord.Interaction,
        minutes: app_commands.Range[int, 0, 1440],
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
        if not is_dj_or_admin(interaction.user, settings):
            await interaction.response.send_message(
                embed=error_embed(
                    translate("permission_required", locale=loc),
                    translate("permission_dj_only", locale=loc),
                ),
                ephemeral=True,
            )
            return
        player = self.bot.players.for_voice(interaction.guild.id, vc.id)
        if minutes <= 0:
            player.clear_lockdown()
            await log_audit_event(
                self.bot,
                interaction.guild.id,
                "Queue Lockdown Cleared",
                "Temporary queue lockdown was lifted.",
                actor_id=interaction.user.id,
            )
            await interaction.response.send_message(
                embed=success_embed(
                    translate("queue_lockdown_title", locale=loc),
                    translate("queue_lockdown_cleared", locale=loc),
                )
            )
            return
        applied = player.set_lockdown(minutes)
        await log_audit_event(
            self.bot,
            interaction.guild.id,
            "Queue Lockdown Enabled",
            f"Queue locked for **{applied}** minute(s) (DJs and managers only).",
            actor_id=interaction.user.id,
        )
        await interaction.response.send_message(
            embed=success_embed(
                translate("queue_lockdown_title", locale=loc),
                translate("queue_lockdown_set", locale=loc, minutes=applied),
            )
        )


async def setup(bot: Szeckbot) -> None:
    await bot.add_cog(QueueCog(bot))
