"""Per-guild server settings slash-command group cog."""

from __future__ import annotations

from typing import TYPE_CHECKING

import discord
from discord import app_commands
from discord.ext import commands

from szeckbot.ui.embeds import error_embed, info_embed, success_embed

if TYPE_CHECKING:
    from szeckbot.bot import Szeckbot


@app_commands.default_permissions(manage_guild=True)
class SettingsCog(
    commands.GroupCog,
    name="settings",
    description="Configure Szeckbot settings for this server",
):
    def __init__(self, bot: Szeckbot) -> None:
        self.bot = bot
        super().__init__()

    async def _require_manage_guild(self, interaction: discord.Interaction) -> bool:
        if interaction.guild is None or not isinstance(interaction.user, discord.Member):
            await interaction.response.send_message(
                embed=error_embed("Server Only", "Settings can only be edited inside a server."),
                ephemeral=True,
            )
            return False
        perms = interaction.user.guild_permissions
        if not (perms.administrator or perms.manage_guild):
            await interaction.response.send_message(
                embed=error_embed(
                    "Permission Denied", "You need the **Manage Server** permission."
                ),
                ephemeral=True,
            )
            return False
        return True

    @app_commands.command(name="view", description="Show all current server settings")
    async def view_cmd(self, interaction: discord.Interaction) -> None:
        if interaction.guild is None:
            return
        s = await self.bot.settings_repo.get_settings(interaction.guild.id)
        dj = f"<@&{s.dj_role_id}>" if s.dj_role_id else "Not set (Manage Server only)"
        req = f"<#{s.request_channel_id}>" if s.request_channel_id else "Disabled"
        max_dur = f"{s.max_track_duration // 60} min" if s.max_track_duration else "Unlimited"

        embed = info_embed(
            f"Server Settings — {interaction.guild.name}",
            (
                f"**DJ Role:** {dj}\n"
                f"**Request Channel:** {req}\n"
                f"**Default Volume:** {s.default_volume}%\n"
                f"**Max Queue Size:** {s.max_queue_size} tracks\n"
                f"**Per-User Queue Limit:** {s.max_user_queue_items or 'Unlimited'}\n"
                f"**Max Track Duration:** {max_dur}\n"
                f"**DJ-Only Queueing:** {s.dj_only_queue}\n"
                f"**Inactivity Timeout:** {s.inactivity_timeout}s\n"
                f"**Autoplay Default:** {s.autoplay_default} (`{s.autoplay_mode}`)\n"
                f"**Fade-In / Crossfade:** {s.crossfade_seconds:.1f}s\n"
                f"**Vote-Skip Ratio:** {round(s.vote_skip_ratio * 100)}%\n"
                f"**Fair-Play Queue:** {s.fair_queue}\n"
                f"**24/7 Mode:** {s.stay_24_7}\n"
                f"**Announce Tracks:** {s.announce_tracks}\n"
                f"**Loudness Normalization:** {s.loudnorm}\n"
                f"**SponsorBlock:** {s.sponsorblock} (`{s.sponsorblock_categories}`)"
            ),
        )
        await interaction.response.send_message(embed=embed)

    @app_commands.command(name="dj_role", description="Set or clear the DJ role")
    async def dj_role_cmd(
        self, interaction: discord.Interaction, role: discord.Role | None = None
    ) -> None:
        if not await self._require_manage_guild(interaction) or interaction.guild is None:
            return
        await self.bot.settings_repo.update_settings(
            interaction.guild.id, dj_role_id=role.id if role else None
        )
        msg = f"DJ role set to {role.mention}." if role else "DJ role cleared."
        await interaction.response.send_message(embed=success_embed("Settings Updated", msg))

    @app_commands.command(
        name="request-channel",
        description="Assign or clear the dedicated music request channel with a pinned player panel",
    )
    async def request_channel_cmd(
        self, interaction: discord.Interaction, channel: discord.TextChannel | None = None
    ) -> None:
        if not await self._require_manage_guild(interaction) or interaction.guild is None:
            return
        await interaction.response.defer()
        await self.bot.settings_repo.update_settings(
            interaction.guild.id,
            request_channel_id=channel.id if channel else None,
        )
        if channel is not None:
            await self.bot.ensure_request_channel_panel(interaction.guild.id, channel)
            await interaction.followup.send(
                embed=success_embed(
                    "Request Channel Configured",
                    f"Pinned the live Now-Playing panel in {channel.mention}. Users can type song names or links directly there.",
                )
            )
        else:
            await self.bot.settings_repo.set_now_playing_message(interaction.guild.id, None, None)
            await interaction.followup.send(
                embed=info_embed(
                    "Request Channel Cleared", "Dedicated request channel mode disabled."
                )
            )

    @app_commands.command(name="default_volume", description="Set default guild volume (0-200%)")
    async def default_volume_cmd(
        self, interaction: discord.Interaction, volume: app_commands.Range[int, 0, 200]
    ) -> None:
        if not await self._require_manage_guild(interaction) or interaction.guild is None:
            return
        await self.bot.settings_repo.update_settings(interaction.guild.id, default_volume=volume)
        await interaction.response.send_message(
            embed=success_embed("Settings Updated", f"Default volume set to **{volume}%**.")
        )

    @app_commands.command(name="max_queue_size", description="Set maximum queued tracks (10-2000)")
    async def max_queue_size_cmd(
        self, interaction: discord.Interaction, size: app_commands.Range[int, 10, 2000]
    ) -> None:
        if not await self._require_manage_guild(interaction) or interaction.guild is None:
            return
        await self.bot.settings_repo.update_settings(interaction.guild.id, max_queue_size=size)
        await interaction.response.send_message(
            embed=success_embed("Settings Updated", f"Max queue size set to **{size}** tracks.")
        )

    @app_commands.command(
        name="max_track_duration", description="Set max track length in minutes (0 = unlimited)"
    )
    async def max_track_duration_cmd(
        self, interaction: discord.Interaction, minutes: app_commands.Range[int, 0, 720]
    ) -> None:
        if not await self._require_manage_guild(interaction) or interaction.guild is None:
            return
        await self.bot.settings_repo.update_settings(
            interaction.guild.id, max_track_duration=minutes * 60
        )
        label = "Unlimited" if minutes == 0 else f"{minutes} minutes"
        await interaction.response.send_message(
            embed=success_embed("Settings Updated", f"Max track duration set to **{label}**.")
        )

    @app_commands.command(
        name="inactivity_timeout",
        description="Set empty/idle disconnect delay in seconds (30-3600)",
    )
    async def inactivity_timeout_cmd(
        self, interaction: discord.Interaction, seconds: app_commands.Range[int, 30, 3600]
    ) -> None:
        if not await self._require_manage_guild(interaction) or interaction.guild is None:
            return
        await self.bot.settings_repo.update_settings(
            interaction.guild.id, inactivity_timeout=seconds
        )
        await interaction.response.send_message(
            embed=success_embed("Settings Updated", f"Inactivity timeout set to **{seconds}s**.")
        )

    @app_commands.command(
        name="autoplay_default", description="Set whether autoplay radio starts enabled by default"
    )
    async def autoplay_default_cmd(self, interaction: discord.Interaction, enabled: bool) -> None:
        if not await self._require_manage_guild(interaction) or interaction.guild is None:
            return
        await self.bot.settings_repo.update_settings(interaction.guild.id, autoplay_default=enabled)
        await interaction.response.send_message(
            embed=success_embed("Settings Updated", f"Default autoplay set to **{enabled}**.")
        )

    @app_commands.command(
        name="vote_skip_ratio", description="Set required vote-skip listener percentage (10-100%)"
    )
    async def vote_skip_ratio_cmd(
        self, interaction: discord.Interaction, percent: app_commands.Range[int, 10, 100]
    ) -> None:
        if not await self._require_manage_guild(interaction) or interaction.guild is None:
            return
        await self.bot.settings_repo.update_settings(
            interaction.guild.id, vote_skip_ratio=percent / 100.0
        )
        await interaction.response.send_message(
            embed=success_embed("Settings Updated", f"Vote-skip ratio set to **{percent}%**.")
        )

    @app_commands.command(
        name="fair_queue", description="Toggle round-robin fair-play queue ordering"
    )
    async def fair_queue_cmd(self, interaction: discord.Interaction, enabled: bool) -> None:
        if not await self._require_manage_guild(interaction) or interaction.guild is None:
            return
        await self.bot.settings_repo.update_settings(interaction.guild.id, fair_queue=enabled)
        await interaction.response.send_message(
            embed=success_embed("Settings Updated", f"Fair-Play Queue set to **{enabled}**.")
        )

    @app_commands.command(
        name="stay_24_7", description="Toggle 24/7 mode (disables inactivity disconnects)"
    )
    async def stay_24_7_cmd(self, interaction: discord.Interaction, enabled: bool) -> None:
        if not await self._require_manage_guild(interaction) or interaction.guild is None:
            return
        await self.bot.settings_repo.update_settings(interaction.guild.id, stay_24_7=enabled)
        await interaction.response.send_message(
            embed=success_embed("Settings Updated", f"24/7 mode set to **{enabled}**.")
        )

    @app_commands.command(name="announce_tracks", description="Toggle track announcement updates")
    async def announce_tracks_cmd(self, interaction: discord.Interaction, enabled: bool) -> None:
        if not await self._require_manage_guild(interaction) or interaction.guild is None:
            return
        await self.bot.settings_repo.update_settings(interaction.guild.id, announce_tracks=enabled)
        await interaction.response.send_message(
            embed=success_embed("Settings Updated", f"Announce tracks set to **{enabled}**.")
        )

    @app_commands.command(
        name="loudnorm", description="Toggle EBU R128 loudness normalization by default"
    )
    async def loudnorm_cmd(self, interaction: discord.Interaction, enabled: bool) -> None:
        if not await self._require_manage_guild(interaction) or interaction.guild is None:
            return
        await self.bot.settings_repo.update_settings(interaction.guild.id, loudnorm=enabled)
        await interaction.response.send_message(
            embed=success_embed("Settings Updated", f"Default loudnorm set to **{enabled}**.")
        )

    @app_commands.command(
        name="sponsorblock",
        description="Toggle SponsorBlock non-music segment skipping for YouTube tracks",
    )
    async def sponsorblock_cmd(self, interaction: discord.Interaction, enabled: bool) -> None:
        if not await self._require_manage_guild(interaction) or interaction.guild is None:
            return
        await self.bot.settings_repo.update_settings(interaction.guild.id, sponsorblock=enabled)
        await interaction.response.send_message(
            embed=success_embed("Settings Updated", f"SponsorBlock skipping set to **{enabled}**.")
        )

    @app_commands.command(
        name="autoplay_mode", description="Choose how Autoplay selects related tracks"
    )
    @app_commands.choices(
        mode=[
            app_commands.Choice(name="Balanced (Mix of similar & artist)", value="balanced"),
            app_commands.Choice(name="Artist Radio (Stay close to artist)", value="artist"),
            app_commands.Choice(name="Discovery (Prioritize fresh tracks)", value="discovery"),
        ]
    )
    async def autoplay_mode_cmd(
        self, interaction: discord.Interaction, mode: app_commands.Choice[str]
    ) -> None:
        if not await self._require_manage_guild(interaction) or interaction.guild is None:
            return
        await self.bot.settings_repo.update_settings(
            interaction.guild.id, autoplay_mode=mode.value
        )
        await interaction.response.send_message(
            embed=success_embed("Settings Updated", f"Autoplay mode set to **{mode.name}**.")
        )

    @app_commands.command(
        name="crossfade", description="Set smooth FFmpeg fade-in transition duration (0-5 seconds)"
    )
    async def crossfade_cmd(
        self, interaction: discord.Interaction, seconds: app_commands.Range[float, 0.0, 5.0]
    ) -> None:
        if not await self._require_manage_guild(interaction) or interaction.guild is None:
            return
        rounded = round(float(seconds), 1)
        await self.bot.settings_repo.update_settings(
            interaction.guild.id, crossfade_seconds=rounded
        )
        label = "Off" if rounded <= 0.05 else f"{rounded:.1f}s"
        await interaction.response.send_message(
            embed=success_embed("Settings Updated", f"Track fade-in transition set to **{label}**.")
        )

    @app_commands.command(
        name="user_queue_limit",
        description="Limit queued tracks per non-DJ member (0 = unlimited)",
    )
    async def user_queue_limit_cmd(
        self, interaction: discord.Interaction, limit: app_commands.Range[int, 0, 100]
    ) -> None:
        if not await self._require_manage_guild(interaction) or interaction.guild is None:
            return
        await self.bot.settings_repo.update_settings(
            interaction.guild.id, max_user_queue_items=limit
        )
        label = "Unlimited" if limit == 0 else f"{limit} tracks"
        await interaction.response.send_message(
            embed=success_embed("Settings Updated", f"Per-user queue limit set to **{label}**.")
        )

    @app_commands.command(
        name="dj_only_queue",
        description="Restrict adding tracks to DJs and server managers only",
    )
    async def dj_only_queue_cmd(self, interaction: discord.Interaction, enabled: bool) -> None:
        if not await self._require_manage_guild(interaction) or interaction.guild is None:
            return
        await self.bot.settings_repo.update_settings(interaction.guild.id, dj_only_queue=enabled)
        await interaction.response.send_message(
            embed=success_embed("Settings Updated", f"DJ-Only queue mode set to **{enabled}**.")
        )


async def setup(bot: Szeckbot) -> None:
    await bot.add_cog(SettingsCog(bot))
