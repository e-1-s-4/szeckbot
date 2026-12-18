"""Queue management slash-command group cog."""

from __future__ import annotations

from typing import TYPE_CHECKING

import discord
from discord import app_commands
from discord.ext import commands

from szeckbot.ui.embeds import build_queue_embed, error_embed, info_embed, success_embed
from szeckbot.ui.views import QueuePaginationView
from szeckbot.utils.formatting import parse_range_spec
from szeckbot.utils.permissions import can_control_track, ensure_same_voice, is_dj_or_admin

if TYPE_CHECKING:
    from szeckbot.bot import Szeckbot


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
        player = self.bot.players.get(interaction.guild.id)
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
        player = self.bot.players.get(interaction.guild.id)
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

    @app_commands.command(
        name="view", description="View the paginated queue and total remaining duration"
    )
    @app_commands.describe(page="Optional starting page number")
    async def view_cmd(
        self, interaction: discord.Interaction, page: app_commands.Range[int, 1, 100] = 1
    ) -> None:
        if interaction.guild is None:
            return
        player = self.bot.players.get(interaction.guild.id)
        settings = await self.bot.settings_repo.get_settings(interaction.guild.id)
        embed, safe_page, total_pages = build_queue_embed(player, settings, page=page)
        view = QueuePaginationView(
            self.bot, interaction.guild.id, page=safe_page, total_pages=total_pages
        )
        await interaction.response.send_message(embed=embed, view=view)

    @app_commands.command(
        name="remove", description="Remove a queued track or range (e.g. 3 or 2-5)"
    )
    @app_commands.describe(target="1-based position (e.g. 3) or inclusive range (e.g. 2-5)")
    @app_commands.autocomplete(target=_queue_index_autocomplete)
    async def remove_cmd(self, interaction: discord.Interaction, target: str) -> None:
        vc = await ensure_same_voice(interaction)
        if (
            vc is None
            or interaction.guild is None
            or not isinstance(interaction.user, discord.Member)
        ):
            return
        player = self.bot.players.get(interaction.guild.id)
        settings = await self.bot.settings_repo.get_settings(interaction.guild.id)
        is_dj = is_dj_or_admin(interaction.user, settings)

        async with player.lock:
            try:
                start, end = parse_range_spec(target, len(player.queue))
            except (ValueError, IndexError) as exc:
                await interaction.response.send_message(
                    embed=error_embed("Invalid Position", str(exc)),
                    ephemeral=True,
                )
                return

            if not is_dj:
                items = player.queue.items[start - 1 : end]
                if any(item.requester_id != interaction.user.id for item in items):
                    await interaction.response.send_message(
                        embed=error_embed(
                            "Permission Required",
                            "You can only remove tracks you requested unless you have the DJ role.",
                        ),
                        ephemeral=True,
                    )
                    return

            removed = player.queue.remove_range(start, end)
        await self.bot.refresh_now_playing_panel(interaction.guild.id)
        if len(removed) == 1:
            msg = f"Removed **{removed[0].metadata.title}** from position #{start}."
        else:
            msg = f"Removed **{len(removed)}** tracks (`#{start}-#{end}`)."
        await interaction.response.send_message(embed=success_embed("Queue Updated", msg))

    @app_commands.command(name="move", description="Move a queued track to another position")
    @app_commands.autocomplete(from_pos=_queue_int_autocomplete, to_pos=_queue_int_autocomplete)
    async def move_cmd(self, interaction: discord.Interaction, from_pos: int, to_pos: int) -> None:
        vc = await ensure_same_voice(interaction)
        if (
            vc is None
            or interaction.guild is None
            or not isinstance(interaction.user, discord.Member)
        ):
            return
        player = self.bot.players.get(interaction.guild.id)
        settings = await self.bot.settings_repo.get_settings(interaction.guild.id)
        if not can_control_track(interaction.user, player, settings):
            await interaction.response.send_message(
                embed=error_embed(
                    "Permission Required", "Only a DJ or active controller can reorder the queue."
                ),
                ephemeral=True,
            )
            return
        async with player.lock:
            try:
                moved = player.queue.move(from_pos, to_pos)
            except IndexError as exc:
                await interaction.response.send_message(
                    embed=error_embed("Invalid Position", str(exc)),
                    ephemeral=True,
                )
                return
        await self.bot.refresh_now_playing_panel(interaction.guild.id)
        await interaction.response.send_message(
            embed=success_embed(
                "Track Moved",
                f"Moved **{moved.metadata.title}** from `#{from_pos}` to `#{to_pos}`.",
            )
        )

    @app_commands.command(name="swap", description="Swap two tracks in the queue")
    @app_commands.autocomplete(pos_a=_queue_int_autocomplete, pos_b=_queue_int_autocomplete)
    async def swap_cmd(self, interaction: discord.Interaction, pos_a: int, pos_b: int) -> None:
        vc = await ensure_same_voice(interaction)
        if (
            vc is None
            or interaction.guild is None
            or not isinstance(interaction.user, discord.Member)
        ):
            return
        player = self.bot.players.get(interaction.guild.id)
        settings = await self.bot.settings_repo.get_settings(interaction.guild.id)
        if not can_control_track(interaction.user, player, settings):
            await interaction.response.send_message(
                embed=error_embed(
                    "Permission Required", "Only a DJ or active controller can reorder the queue."
                ),
                ephemeral=True,
            )
            return
        async with player.lock:
            try:
                track_a, track_b = player.queue.swap(pos_a, pos_b)
            except IndexError as exc:
                await interaction.response.send_message(
                    embed=error_embed("Invalid Position", str(exc)),
                    ephemeral=True,
                )
                return
        await self.bot.refresh_now_playing_panel(interaction.guild.id)
        await interaction.response.send_message(
            embed=success_embed(
                "Tracks Swapped",
                f"Swapped `#{pos_a}` (**{track_b.metadata.title}**) and `#{pos_b}` (**{track_a.metadata.title}**).",
            )
        )

    @app_commands.command(
        name="jump", description="Jump directly to a queued track and play it now"
    )
    @app_commands.autocomplete(index=_queue_int_autocomplete)
    async def jump_cmd(self, interaction: discord.Interaction, index: int) -> None:
        vc = await ensure_same_voice(interaction, require_bot_connected=True)
        if (
            vc is None
            or interaction.guild is None
            or not isinstance(interaction.user, discord.Member)
        ):
            return
        player = self.bot.players.get(interaction.guild.id)
        settings = await self.bot.settings_repo.get_settings(interaction.guild.id)
        if not is_dj_or_admin(interaction.user, settings) and not can_control_track(
            interaction.user, player, settings
        ):
            await interaction.response.send_message(
                embed=error_embed(
                    "Permission Required", "DJ permissions required to jump in the queue."
                ),
                ephemeral=True,
            )
            return
        await interaction.response.defer()
        try:
            target = await player.jump(index)
            await interaction.followup.send(
                embed=success_embed("Jumped to Track", f"Now playing **{target.metadata.title}**.")
            )
        except IndexError as exc:
            await interaction.followup.send(
                embed=error_embed("Invalid Position", str(exc)),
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
        player = self.bot.players.get(interaction.guild.id)
        settings = await self.bot.settings_repo.get_settings(interaction.guild.id)
        if not is_dj_or_admin(interaction.user, settings) and not can_control_track(
            interaction.user, player, settings
        ):
            await interaction.response.send_message(
                embed=error_embed(
                    "Permission Required", "DJ permissions required to shuffle the queue."
                ),
                ephemeral=True,
            )
            return
        async with player.lock:
            if len(player.queue) < 2:
                await interaction.response.send_message(
                    embed=error_embed("Nothing to Shuffle", "Need at least 2 upcoming tracks."),
                    ephemeral=True,
                )
                return
            player.queue.shuffle()
        await self.bot.refresh_now_playing_panel(interaction.guild.id)
        await interaction.response.send_message(
            embed=success_embed(
                "Queue Shuffled", f"Shuffled **{len(player.queue)}** queued tracks."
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
        player = self.bot.players.get(interaction.guild.id)
        settings = await self.bot.settings_repo.get_settings(interaction.guild.id)
        if not is_dj_or_admin(interaction.user, settings) and not can_control_track(
            interaction.user, player, settings
        ):
            await interaction.response.send_message(
                embed=error_embed(
                    "Permission Required", "Only a DJ or solo listener can clear the queue."
                ),
                ephemeral=True,
            )
            return
        async with player.lock:
            cleared = player.queue.clear()
        await self.bot.refresh_now_playing_panel(interaction.guild.id)
        await interaction.response.send_message(
            embed=info_embed("Queue Cleared", f"Removed **{cleared}** queued track(s).")
        )

    @app_commands.command(name="dedupe", description="Remove duplicate tracks from the queue")
    async def dedupe_cmd(self, interaction: discord.Interaction) -> None:
        vc = await ensure_same_voice(interaction)
        if vc is None or interaction.guild is None:
            return
        player = self.bot.players.get(interaction.guild.id)
        async with player.lock:
            removed = player.queue.dedupe()
        await self.bot.refresh_now_playing_panel(interaction.guild.id)
        await interaction.response.send_message(
            embed=info_embed("Queue Deduplicated", f"Removed **{removed}** duplicate track(s).")
        )

    @app_commands.command(
        name="leavecleanup", description="Remove tracks queued by users who left the voice channel"
    )
    async def leavecleanup_cmd(self, interaction: discord.Interaction) -> None:
        vc = await ensure_same_voice(interaction, require_bot_connected=True)
        if vc is None or interaction.guild is None:
            return
        present_ids = {m.id for m in vc.members if not m.bot}
        player = self.bot.players.get(interaction.guild.id)
        async with player.lock:
            removed = player.queue.leave_cleanup(present_ids)
        await self.bot.refresh_now_playing_panel(interaction.guild.id)
        await interaction.response.send_message(
            embed=info_embed(
                "Leave Cleanup",
                f"Removed **{removed}** track(s) queued by absent users.",
            )
        )


async def setup(bot: Szeckbot) -> None:
    await bot.add_cog(QueueCog(bot))
