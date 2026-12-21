"""Per-guild server settings slash-command group cog."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

import discord
from discord import app_commands
from discord.ext import commands

from szeckbot.i18n import LOCALE_NAMES, SUPPORTED_LOCALES, translate
from szeckbot.providers.registry import DEFAULT_PROVIDERS
from szeckbot.security.moderation import (
    log_audit_event,
    parse_allowed_channel_ids,
    parse_blocked_words,
)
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
        audit = f"<#{s.audit_channel_id}>" if s.audit_channel_id else "Disabled"
        max_dur = f"{s.max_track_duration // 60} min" if s.max_track_duration else "Unlimited"
        allowed_chans = parse_allowed_channel_ids(s.allowed_text_channel_ids)
        chan_label = (
            ", ".join(f"<#{cid}>" for cid in sorted(allowed_chans))
            if allowed_chans
            else "All text channels"
        )
        blocked_count = len(parse_blocked_words(s.blocked_words_json))

        def _badge(flag: bool) -> str:
            return "✅ On" if flag else "⭘ Off"

        embed = info_embed(
            f"Server Settings — {interaction.guild.name}",
            f"-# Language `{s.locale}`  ·  Player `{s.player_style}`  ·  Blocked Terms **{blocked_count}**",
        )
        if interaction.guild.icon:
            embed.set_thumbnail(url=interaction.guild.icon.url)

        embed.add_field(
            name="Playback & Audio",
            value=(
                f"**Default Volume:** {s.default_volume}%\n"
                f"**Fade / Crossfade:** {s.crossfade_seconds:.1f}s\n"
                f"**Loudness Norm:** {_badge(s.loudnorm)}\n"
                f"**SponsorBlock:** {_badge(s.sponsorblock)} (`{s.sponsorblock_categories}`)\n"
                f"**Announce Tracks:** {_badge(s.announce_tracks)}"
            ),
            inline=True,
        )
        embed.add_field(
            name="Queue & Access",
            value=(
                f"**DJ Role:** {dj}\n"
                f"**DJ-Only Queue:** {_badge(s.dj_only_queue)}\n"
                f"**Max Queue:** {s.max_queue_size} tracks\n"
                f"**Per-User Limit:** {s.max_user_queue_items or 'Unlimited'}\n"
                f"**Max Duration:** {max_dur}"
            ),
            inline=True,
        )
        embed.add_field(
            name="Automation & Channels",
            value=(
                f"**Request Channel:** {req}\n"
                f"**Bot Channels:** {chan_label}\n"
                f"**Audit Log:** {audit}\n"
                f"**Fair-Play Queue:** {_badge(s.fair_queue)}\n"
                f"**Autoplay:** {_badge(s.autoplay_default)} (`{s.autoplay_mode}`)\n"
                f"**24/7 Mode:** {_badge(s.stay_24_7)} · Timeout `{s.inactivity_timeout}s`\n"
                f"**Vote-Skip:** {round(s.vote_skip_ratio * 100)}% · Soundboard {_badge(s.soundboard_enabled)}"
            ),
            inline=False,
        )
        embed.set_footer(
            text=(
                f"Sources: {s.enabled_sources or 'All enabled'}  ·  "
                f"Blocked: {s.disabled_sources or 'None'}"
            )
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
        await self.bot.settings_repo.update_settings(interaction.guild.id, autoplay_mode=mode.value)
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
        await log_audit_event(
            self.bot,
            interaction.guild.id,
            "DJ-Only Queue Updated",
            f"DJ-Only queue set to **{enabled}**.",
            actor_id=interaction.user.id,
        )
        await interaction.response.send_message(
            embed=success_embed("Settings Updated", f"DJ-Only queue mode set to **{enabled}**.")
        )

    @app_commands.command(
        name="sources",
        description="Allow or block audio providers for this server (comma-separated keys)",
    )
    @app_commands.describe(
        enabled="Optional allowlist (e.g. 'youtube,radio,direct' or 'all' to clear)",
        disabled="Optional blocklist (e.g. 'spotify,tiktok' or 'none' to clear)",
    )
    async def sources_cmd(
        self,
        interaction: discord.Interaction,
        enabled: str | None = None,
        disabled: str | None = None,
    ) -> None:
        if not await self._require_manage_guild(interaction) or interaction.guild is None:
            return
        updates: dict[str, str] = {}
        valid_keys = set(DEFAULT_PROVIDERS) | {"all", "none", ""}
        if enabled is not None:
            norm = (
                "" if enabled.strip().lower() in {"all", "none", "*"} else enabled.strip().lower()
            )
            parts = [p.strip() for p in norm.split(",") if p.strip()]
            unknown = [p for p in parts if p not in valid_keys]
            if unknown:
                await interaction.response.send_message(
                    embed=error_embed(
                        "Unknown Source Key",
                        f"Unsupported key(s): {', '.join(unknown)}. Valid: {', '.join(sorted(DEFAULT_PROVIDERS))}",
                    ),
                    ephemeral=True,
                )
                return
            updates["enabled_sources"] = ",".join(parts)
        if disabled is not None:
            norm_d = (
                "" if disabled.strip().lower() in {"none", "clear"} else disabled.strip().lower()
            )
            parts_d = [p.strip() for p in norm_d.split(",") if p.strip()]
            unknown_d = [p for p in parts_d if p not in valid_keys]
            if unknown_d:
                await interaction.response.send_message(
                    embed=error_embed(
                        "Unknown Source Key",
                        f"Unsupported key(s): {', '.join(unknown_d)}. Valid: {', '.join(sorted(DEFAULT_PROVIDERS))}",
                    ),
                    ephemeral=True,
                )
                return
            updates["disabled_sources"] = ",".join(parts_d)

        s = await self.bot.settings_repo.update_settings(interaction.guild.id, **updates)
        await log_audit_event(
            self.bot,
            interaction.guild.id,
            "Source Policy Updated",
            f"Allowlist: `{s.enabled_sources or 'All'}` • Blocklist: `{s.disabled_sources or 'None'}`",
            actor_id=interaction.user.id,
        )
        await interaction.response.send_message(
            embed=success_embed(
                "Source Policy Updated",
                f"**Allowed:** `{s.enabled_sources or 'All'}`\n**Blocked:** `{s.disabled_sources or 'None'}`",
            )
        )

    @app_commands.command(
        name="blocklist",
        description="Add, remove, list, or clear blocked words/phrases in song requests",
    )
    @app_commands.choices(
        action=[
            app_commands.Choice(name="Add Term", value="add"),
            app_commands.Choice(name="Remove Term", value="remove"),
            app_commands.Choice(name="List Terms", value="list"),
            app_commands.Choice(name="Clear All", value="clear"),
        ]
    )
    async def blocklist_cmd(
        self,
        interaction: discord.Interaction,
        action: app_commands.Choice[str],
        term: str | None = None,
    ) -> None:
        if not await self._require_manage_guild(interaction) or interaction.guild is None:
            return
        s = await self.bot.settings_repo.get_settings(interaction.guild.id)
        words = parse_blocked_words(s.blocked_words_json)

        if action.value == "list":
            body = ", ".join(f"`{w}`" for w in words) if words else "Blocklist is empty."
            await interaction.response.send_message(
                embed=info_embed(f"Blocked Terms ({len(words)})", body), ephemeral=True
            )
            return
        if action.value == "clear":
            await self.bot.settings_repo.update_settings(
                interaction.guild.id, blocked_words_json="[]"
            )
            await log_audit_event(
                self.bot,
                interaction.guild.id,
                "Blocklist Cleared",
                "Cleared all blocked request terms.",
                actor_id=interaction.user.id,
            )
            await interaction.response.send_message(
                embed=success_embed("Blocklist Cleared", "Removed all blocked terms.")
            )
            return

        clean = (term or "").strip().lower()[:64]
        if not clean:
            await interaction.response.send_message(
                embed=error_embed("Term Required", "Provide a word or phrase to add or remove."),
                ephemeral=True,
            )
            return

        if action.value == "add":
            if clean not in words:
                words.append(clean)
            await self.bot.settings_repo.update_settings(
                interaction.guild.id, blocked_words_json=json.dumps(words[:100])
            )
            await log_audit_event(
                self.bot,
                interaction.guild.id,
                "Blocklist Term Added",
                f"Added blocked term `{clean}`.",
                actor_id=interaction.user.id,
            )
            await interaction.response.send_message(
                embed=success_embed("Blocklist Updated", f"Added `{clean}` (`{len(words)}` total).")
            )
            return

        updated = [w for w in words if w != clean]
        await self.bot.settings_repo.update_settings(
            interaction.guild.id, blocked_words_json=json.dumps(updated)
        )
        await interaction.response.send_message(
            embed=success_embed(
                "Blocklist Updated", f"Removed `{clean}` (`{len(updated)}` remaining)."
            )
        )

    @app_commands.command(
        name="command_channels",
        description="Whitelist a bot command channel, remove one, or allow all channels",
    )
    @app_commands.choices(
        action=[
            app_commands.Choice(name="Allow Channel", value="add"),
            app_commands.Choice(name="Remove Channel", value="remove"),
            app_commands.Choice(name="Allow All Channels (Clear)", value="clear"),
        ]
    )
    async def command_channels_cmd(
        self,
        interaction: discord.Interaction,
        action: app_commands.Choice[str],
        channel: discord.TextChannel | None = None,
    ) -> None:
        if not await self._require_manage_guild(interaction) or interaction.guild is None:
            return
        if action.value == "clear":
            await self.bot.settings_repo.update_settings(
                interaction.guild.id, allowed_text_channel_ids=""
            )
            await interaction.response.send_message(
                embed=success_embed(
                    "Channel Whitelist Cleared", "Music commands allowed in all channels."
                )
            )
            return
        if channel is None:
            await interaction.response.send_message(
                embed=error_embed("Channel Required", "Select a text channel to add or remove."),
                ephemeral=True,
            )
            return
        s = await self.bot.settings_repo.get_settings(interaction.guild.id)
        allowed = parse_allowed_channel_ids(s.allowed_text_channel_ids)
        if action.value == "add":
            allowed.add(channel.id)
        else:
            allowed.discard(channel.id)
        csv_val = ",".join(str(cid) for cid in sorted(allowed))
        await self.bot.settings_repo.update_settings(
            interaction.guild.id, allowed_text_channel_ids=csv_val
        )
        summary = ", ".join(f"<#{cid}>" for cid in sorted(allowed)) if allowed else "All channels"
        await interaction.response.send_message(
            embed=success_embed("Allowed Channels Updated", f"Active whitelist: {summary}")
        )

    @app_commands.command(
        name="audit_channel", description="Set or clear the moderation & DJ audit log channel"
    )
    async def audit_channel_cmd(
        self, interaction: discord.Interaction, channel: discord.TextChannel | None = None
    ) -> None:
        if not await self._require_manage_guild(interaction) or interaction.guild is None:
            return
        await self.bot.settings_repo.update_settings(
            interaction.guild.id, audit_channel_id=channel.id if channel else None
        )
        msg = (
            f"Audit log channel set to {channel.mention}." if channel else "Audit logging disabled."
        )
        await interaction.response.send_message(embed=success_embed("Audit Channel Updated", msg))

    @app_commands.command(
        name="soundboard", description="Enable or disable the server soundboard clips feature"
    )
    async def soundboard_cmd(self, interaction: discord.Interaction, enabled: bool) -> None:
        if not await self._require_manage_guild(interaction) or interaction.guild is None:
            return
        await self.bot.settings_repo.update_settings(
            interaction.guild.id, soundboard_enabled=enabled
        )
        await log_audit_event(
            self.bot,
            interaction.guild.id,
            "Soundboard Toggled",
            f"Server soundboard set to **{enabled}**.",
            actor_id=interaction.user.id,
        )
        await interaction.response.send_message(
            embed=success_embed("Settings Updated", f"Server soundboard set to **{enabled}**.")
        )

    @app_commands.command(
        name="language", description="Set the server default language or your personal language"
    )
    @app_commands.choices(
        locale=[app_commands.Choice(name=LOCALE_NAMES[k], value=k) for k in SUPPORTED_LOCALES],
        scope=[
            app_commands.Choice(name="Server Default (Manage Server)", value="guild"),
            app_commands.Choice(name="Personal Preference", value="user"),
        ],
    )
    async def language_cmd(
        self,
        interaction: discord.Interaction,
        locale: app_commands.Choice[str],
        scope: app_commands.Choice[str] | None = None,
    ) -> None:
        target_scope = scope.value if scope else "guild"
        if target_scope == "user":
            await self.bot.user_prefs_repo.update_preferences(
                interaction.user.id, locale=locale.value
            )
            await interaction.response.send_message(
                embed=success_embed(
                    translate("settings_updated", locale=locale.value),
                    translate("user_language_updated", locale=locale.value, language=locale.name),
                ),
                ephemeral=True,
            )
            return

        if not await self._require_manage_guild(interaction) or interaction.guild is None:
            return
        await self.bot.settings_repo.update_settings(interaction.guild.id, locale=locale.value)
        await interaction.response.send_message(
            embed=success_embed(
                translate("settings_updated", locale=locale.value),
                translate("language_updated", locale=locale.value, language=locale.name),
            )
        )

    @app_commands.command(
        name="player_style",
        description="Choose the Now-Playing controller look (modern card or classic embed)",
    )
    @app_commands.choices(
        style=[
            app_commands.Choice(name="Modern (Sleek Card)", value="modern"),
            app_commands.Choice(name="Classic (Full Embed)", value="classic"),
        ]
    )
    async def player_style_cmd(
        self, interaction: discord.Interaction, style: app_commands.Choice[str]
    ) -> None:
        if not await self._require_manage_guild(interaction) or interaction.guild is None:
            return
        await self.bot.settings_repo.update_settings(
            interaction.guild.id, player_style=style.value
        )
        await interaction.response.send_message(
            embed=success_embed(
                "Settings Updated",
                f"Now-Playing player style set to **{style.name}**.",
            )
        )


async def setup(bot: Szeckbot) -> None:
    await bot.add_cog(SettingsCog(bot))
