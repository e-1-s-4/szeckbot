"""Per-guild server settings slash-command group cog."""

from __future__ import annotations

import io
import json
import math
from typing import TYPE_CHECKING

import discord
from discord import app_commands
from discord.ext import commands

from szeckbot.i18n import (
    LOCALE_NAMES,
    SUPPORTED_LOCALES,
    resolve_interaction_locale,
    resolve_user_locale,
    translate,
)
from szeckbot.providers.registry import DEFAULT_PROVIDERS
from szeckbot.security.moderation import (
    log_audit_event,
    parse_allowed_channel_ids,
    parse_blocked_words,
)
from szeckbot.ui.embeds import error_embed, info_embed, success_embed

if TYPE_CHECKING:
    from szeckbot.bot import Szeckbot

MAX_BOT_PROFILE_IMAGE_BYTES = 5 * 1024 * 1024
MAX_BOT_PROFILE_IMAGE_DIMENSION = 4096
ALLOWED_BOT_PROFILE_IMAGE_FORMATS = frozenset({"PNG", "JPEG", "WEBP", "GIF"})


def validate_bot_profile_image(raw: bytes) -> str:
    """Validate per-server avatar/banner bytes; return the detected image format."""
    if not raw or len(raw) > MAX_BOT_PROFILE_IMAGE_BYTES:
        raise ValueError("Image must be between 1 byte and 5 MiB.")
    from PIL import Image

    try:
        with Image.open(io.BytesIO(raw)) as img:
            fmt = str(img.format or "").upper()
            width, height = img.size
            img.verify()
    except Exception as exc:
        raise ValueError("Could not read image file; upload a PNG, JPEG, WEBP, or GIF.") from exc
    if fmt not in ALLOWED_BOT_PROFILE_IMAGE_FORMATS:
        raise ValueError("Unsupported image format. Use PNG, JPEG, WEBP, or GIF.")
    if (
        width < 1
        or height < 1
        or width > MAX_BOT_PROFILE_IMAGE_DIMENSION
        or height > MAX_BOT_PROFILE_IMAGE_DIMENSION
    ):
        raise ValueError(
            f"Image dimensions must be between 1x1 and {MAX_BOT_PROFILE_IMAGE_DIMENSION}x{MAX_BOT_PROFILE_IMAGE_DIMENSION}."
        )
    return fmt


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
        loc = await resolve_interaction_locale(self.bot, interaction)
        if interaction.guild is None or not isinstance(interaction.user, discord.Member):
            await interaction.response.send_message(
                embed=error_embed(
                    translate("server_only_title", locale=loc),
                    translate("sett_settings_can_only_be_edited_f75cd9", locale=loc),
                ),
                ephemeral=True,
            )
            return False
        perms = interaction.user.guild_permissions
        if not (perms.administrator or perms.manage_guild):
            await interaction.response.send_message(
                embed=error_embed(
                    translate("sett_permission_denied_244fbf", locale=loc),
                    translate("sett_you_need_the_manage_server_d5c1e8", locale=loc),
                ),
                ephemeral=True,
            )
            return False
        return True

    @app_commands.command(name="view", description="Show all current server settings")
    async def view_cmd(self, interaction: discord.Interaction) -> None:
        loc = await resolve_interaction_locale(self.bot, interaction)
        if interaction.guild is None:
            return
        s = await self.bot.settings_repo.get_settings(interaction.guild.id)
        dj = f"<@&{s.dj_role_id}>" if s.dj_role_id else "Not set (Manage Server only)"
        req = f"<#{s.request_channel_id}>" if s.request_channel_id else "Disabled"
        if s.request_channel_id and not getattr(self.bot.intents, "message_content", False):
            req += " (⚠ Message Content Intent is disabled)"
        audit = f"<#{s.audit_channel_id}>" if s.audit_channel_id else "Disabled"
        recap = f"<#{s.weekly_recap_channel_id}>" if s.weekly_recap_channel_id else "Disabled"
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
            translate("sett_server_settings_d82bcd", locale=loc, v0=interaction.guild.name),
            translate(
                "sett_language_player_blocked_terms_8bfb94",
                locale=loc,
                v0=s.locale,
                v1=s.player_style,
                blocked_count=blocked_count,
            ),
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
                f"**Weekly Recap:** {recap}\n"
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
        loc = await resolve_interaction_locale(self.bot, interaction)
        if not await self._require_manage_guild(interaction) or interaction.guild is None:
            return
        await self.bot.settings_repo.update_settings(
            interaction.guild.id, dj_role_id=role.id if role else None
        )
        msg = f"DJ role set to {role.mention}." if role else "DJ role cleared."
        await interaction.response.send_message(
            embed=success_embed(translate("settings_updated", locale=loc), msg)
        )

    @app_commands.command(
        name="request-channel",
        description="Assign or clear the dedicated music request channel with a pinned player panel",
    )
    async def request_channel_cmd(
        self, interaction: discord.Interaction, channel: discord.TextChannel | None = None
    ) -> None:
        loc = await resolve_interaction_locale(self.bot, interaction)
        if not await self._require_manage_guild(interaction) or interaction.guild is None:
            return
        if channel is not None and not getattr(self.bot.intents, "message_content", False):
            await interaction.response.send_message(
                embed=error_embed(
                    translate("sett_message_content_intent_required_abb0b0", locale=loc),
                    translate("sett_dedicated_request_channels_read_ordinary_6d2e43", locale=loc),
                ),
                ephemeral=True,
            )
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
                    translate("sett_request_channel_configured_8fd39a", locale=loc),
                    translate(
                        "sett_pinned_the_live_now_playing_5ad81e", locale=loc, v0=channel.mention
                    ),
                )
            )
        else:
            await self.bot.settings_repo.set_now_playing_message(interaction.guild.id, None, None)
            await interaction.followup.send(
                embed=info_embed(
                    translate("sett_request_channel_cleared_35be24", locale=loc),
                    translate("sett_dedicated_request_channel_mode_disabled_6a2ef6", locale=loc),
                )
            )

    @app_commands.command(name="default_volume", description="Set default guild volume (0-200%)")
    async def default_volume_cmd(
        self, interaction: discord.Interaction, volume: app_commands.Range[int, 0, 200]
    ) -> None:
        loc = await resolve_interaction_locale(self.bot, interaction)
        if not await self._require_manage_guild(interaction) or interaction.guild is None:
            return
        await self.bot.settings_repo.update_settings(interaction.guild.id, default_volume=volume)
        await interaction.response.send_message(
            embed=success_embed(
                translate("settings_updated", locale=loc),
                translate("sett_default_volume_set_to_9752df", locale=loc, volume=volume),
            )
        )

    @app_commands.command(name="max_queue_size", description="Set maximum queued tracks (10-2000)")
    async def max_queue_size_cmd(
        self, interaction: discord.Interaction, size: app_commands.Range[int, 10, 2000]
    ) -> None:
        loc = await resolve_interaction_locale(self.bot, interaction)
        if not await self._require_manage_guild(interaction) or interaction.guild is None:
            return
        await self.bot.settings_repo.update_settings(interaction.guild.id, max_queue_size=size)
        await interaction.response.send_message(
            embed=success_embed(
                translate("settings_updated", locale=loc),
                translate("sett_max_queue_size_set_to_6d2ad5", locale=loc, size=size),
            )
        )

    @app_commands.command(
        name="max_track_duration", description="Set max track length in minutes (0 = unlimited)"
    )
    async def max_track_duration_cmd(
        self, interaction: discord.Interaction, minutes: app_commands.Range[int, 0, 720]
    ) -> None:
        loc = await resolve_interaction_locale(self.bot, interaction)
        if not await self._require_manage_guild(interaction) or interaction.guild is None:
            return
        await self.bot.settings_repo.update_settings(
            interaction.guild.id, max_track_duration=minutes * 60
        )
        label = "Unlimited" if minutes == 0 else f"{minutes} minutes"
        await interaction.response.send_message(
            embed=success_embed(
                translate("settings_updated", locale=loc),
                translate("sett_max_track_duration_set_to_3bec67", locale=loc, label=label),
            )
        )

    @app_commands.command(
        name="inactivity_timeout",
        description="Set empty/idle disconnect delay in seconds (30-3600)",
    )
    async def inactivity_timeout_cmd(
        self, interaction: discord.Interaction, seconds: app_commands.Range[int, 30, 3600]
    ) -> None:
        loc = await resolve_interaction_locale(self.bot, interaction)
        if not await self._require_manage_guild(interaction) or interaction.guild is None:
            return
        await self.bot.settings_repo.update_settings(
            interaction.guild.id, inactivity_timeout=seconds
        )
        await interaction.response.send_message(
            embed=success_embed(
                translate("settings_updated", locale=loc),
                translate("sett_inactivity_timeout_set_to_s_e0c1a0", locale=loc, seconds=seconds),
            )
        )

    @app_commands.command(
        name="autoplay_default", description="Set whether autoplay radio starts enabled by default"
    )
    async def autoplay_default_cmd(self, interaction: discord.Interaction, enabled: bool) -> None:
        loc = await resolve_interaction_locale(self.bot, interaction)
        if not await self._require_manage_guild(interaction) or interaction.guild is None:
            return
        await self.bot.settings_repo.update_settings(interaction.guild.id, autoplay_default=enabled)
        await interaction.response.send_message(
            embed=success_embed(
                translate("settings_updated", locale=loc),
                translate("sett_default_autoplay_set_to_df4b61", locale=loc, enabled=enabled),
            )
        )

    @app_commands.command(
        name="vote_skip_ratio", description="Set required vote-skip listener percentage (10-100%)"
    )
    async def vote_skip_ratio_cmd(
        self, interaction: discord.Interaction, percent: app_commands.Range[int, 10, 100]
    ) -> None:
        loc = await resolve_interaction_locale(self.bot, interaction)
        if not await self._require_manage_guild(interaction) or interaction.guild is None:
            return
        await self.bot.settings_repo.update_settings(
            interaction.guild.id, vote_skip_ratio=percent / 100.0
        )
        await interaction.response.send_message(
            embed=success_embed(
                translate("settings_updated", locale=loc),
                translate("sett_vote_skip_ratio_set_to_6cf2ae", locale=loc, percent=percent),
            )
        )

    @app_commands.command(
        name="fair_queue", description="Toggle round-robin fair-play queue ordering"
    )
    async def fair_queue_cmd(self, interaction: discord.Interaction, enabled: bool) -> None:
        loc = await resolve_interaction_locale(self.bot, interaction)
        if not await self._require_manage_guild(interaction) or interaction.guild is None:
            return
        await self.bot.settings_repo.update_settings(interaction.guild.id, fair_queue=enabled)
        await interaction.response.send_message(
            embed=success_embed(
                translate("settings_updated", locale=loc),
                translate("sett_fair_play_queue_set_to_b463d2", locale=loc, enabled=enabled),
            )
        )

    @app_commands.command(
        name="stay_24_7", description="Toggle 24/7 mode (disables inactivity disconnects)"
    )
    async def stay_24_7_cmd(self, interaction: discord.Interaction, enabled: bool) -> None:
        loc = await resolve_interaction_locale(self.bot, interaction)
        if not await self._require_manage_guild(interaction) or interaction.guild is None:
            return
        await self.bot.settings_repo.update_settings(interaction.guild.id, stay_24_7=enabled)
        await interaction.response.send_message(
            embed=success_embed(
                translate("settings_updated", locale=loc),
                translate("sett_24_7_mode_set_to_89eea1", locale=loc, enabled=enabled),
            )
        )

    @app_commands.command(name="announce_tracks", description="Toggle track announcement updates")
    async def announce_tracks_cmd(self, interaction: discord.Interaction, enabled: bool) -> None:
        loc = await resolve_interaction_locale(self.bot, interaction)
        if not await self._require_manage_guild(interaction) or interaction.guild is None:
            return
        await self.bot.settings_repo.update_settings(interaction.guild.id, announce_tracks=enabled)
        await interaction.response.send_message(
            embed=success_embed(
                translate("settings_updated", locale=loc),
                translate("sett_announce_tracks_set_to_efd48e", locale=loc, enabled=enabled),
            )
        )

    @app_commands.command(
        name="loudnorm", description="Toggle EBU R128 loudness normalization by default"
    )
    async def loudnorm_cmd(self, interaction: discord.Interaction, enabled: bool) -> None:
        loc = await resolve_interaction_locale(self.bot, interaction)
        if not await self._require_manage_guild(interaction) or interaction.guild is None:
            return
        await self.bot.settings_repo.update_settings(interaction.guild.id, loudnorm=enabled)
        await interaction.response.send_message(
            embed=success_embed(
                translate("settings_updated", locale=loc),
                translate("sett_default_loudnorm_set_to_6b9bbe", locale=loc, enabled=enabled),
            )
        )

    @app_commands.command(
        name="sponsorblock",
        description="Toggle SponsorBlock non-music segment skipping for YouTube tracks",
    )
    async def sponsorblock_cmd(self, interaction: discord.Interaction, enabled: bool) -> None:
        loc = await resolve_interaction_locale(self.bot, interaction)
        if not await self._require_manage_guild(interaction) or interaction.guild is None:
            return
        await self.bot.settings_repo.update_settings(interaction.guild.id, sponsorblock=enabled)
        await interaction.response.send_message(
            embed=success_embed(
                translate("settings_updated", locale=loc),
                translate("sett_sponsorblock_skipping_set_to_6a45b1", locale=loc, enabled=enabled),
            )
        )

    @app_commands.command(
        name="autoplay_mode", description="Choose how Autoplay selects related tracks"
    )
    @app_commands.choices(
        mode=[
            app_commands.Choice(name="Balanced (Mix of similar & artist)", value="balanced"),
            app_commands.Choice(name="Artist Radio (Stay close to artist)", value="artist"),
            app_commands.Choice(name="Discovery (Prioritize fresh tracks)", value="discovery"),
            app_commands.Choice(name="Chill (Acoustic & Lo-Fi)", value="chill"),
        ]
    )
    async def autoplay_mode_cmd(
        self, interaction: discord.Interaction, mode: app_commands.Choice[str]
    ) -> None:
        loc = await resolve_interaction_locale(self.bot, interaction)
        if not await self._require_manage_guild(interaction) or interaction.guild is None:
            return
        await self.bot.settings_repo.update_settings(interaction.guild.id, autoplay_mode=mode.value)
        await interaction.response.send_message(
            embed=success_embed(
                translate("settings_updated", locale=loc),
                translate("sett_autoplay_mode_set_to_67814f", locale=loc, v0=mode.name),
            )
        )

    @app_commands.command(
        name="crossfade", description="Set smooth FFmpeg fade-in transition duration (0-5 seconds)"
    )
    async def crossfade_cmd(
        self, interaction: discord.Interaction, seconds: app_commands.Range[float, 0.0, 5.0]
    ) -> None:
        loc = await resolve_interaction_locale(self.bot, interaction)
        if not await self._require_manage_guild(interaction) or interaction.guild is None:
            return
        if not math.isfinite(float(seconds)):
            settings = await self.bot.settings_repo.get_settings(interaction.guild.id)
            loc = await resolve_user_locale(self.bot, interaction.user.id, settings.locale)
            await interaction.response.send_message(
                embed=error_embed(
                    translate("invalid_value_title", locale=loc),
                    translate("finite_number_required", locale=loc),
                ),
                ephemeral=True,
            )
            return
        rounded = max(0.0, min(5.0, round(float(seconds), 1)))
        await self.bot.settings_repo.update_settings(
            interaction.guild.id, crossfade_seconds=rounded
        )
        label = "Off" if rounded <= 0.05 else f"{rounded:.1f}s"
        await interaction.response.send_message(
            embed=success_embed(
                translate("settings_updated", locale=loc),
                translate("sett_track_fade_in_transition_set_a3cac3", locale=loc, label=label),
            )
        )

    @app_commands.command(
        name="user_queue_limit",
        description="Limit queued tracks per non-DJ member (0 = unlimited)",
    )
    async def user_queue_limit_cmd(
        self, interaction: discord.Interaction, limit: app_commands.Range[int, 0, 100]
    ) -> None:
        loc = await resolve_interaction_locale(self.bot, interaction)
        if not await self._require_manage_guild(interaction) or interaction.guild is None:
            return
        await self.bot.settings_repo.update_settings(
            interaction.guild.id, max_user_queue_items=limit
        )
        label = "Unlimited" if limit == 0 else f"{limit} tracks"
        await interaction.response.send_message(
            embed=success_embed(
                translate("settings_updated", locale=loc),
                translate("sett_per_user_queue_limit_set_d8ba29", locale=loc, label=label),
            )
        )

    @app_commands.command(
        name="dj_only_queue",
        description="Restrict adding tracks to DJs and server managers only",
    )
    async def dj_only_queue_cmd(self, interaction: discord.Interaction, enabled: bool) -> None:
        loc = await resolve_interaction_locale(self.bot, interaction)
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
            embed=success_embed(
                translate("settings_updated", locale=loc),
                translate("sett_dj_only_queue_mode_set_b04fac", locale=loc, enabled=enabled),
            )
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
        loc = await resolve_interaction_locale(self.bot, interaction)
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
                        translate("sett_unknown_source_key_3acb7a", locale=loc),
                        translate(
                            "sett_unsupported_key_s_valid_ca895a",
                            locale=loc,
                            v0=", ".join(unknown),
                            v1=", ".join(sorted(DEFAULT_PROVIDERS)),
                        ),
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
                        translate("sett_unknown_source_key_3acb7a", locale=loc),
                        translate(
                            "sett_unsupported_key_s_valid_ca895a",
                            locale=loc,
                            v0=", ".join(unknown_d),
                            v1=", ".join(sorted(DEFAULT_PROVIDERS)),
                        ),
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
                translate("sett_source_policy_updated_1fa068", locale=loc),
                translate(
                    "sett_allowed_blocked_99d2ae",
                    locale=loc,
                    v0=s.enabled_sources or "All",
                    v1=s.disabled_sources or "None",
                ),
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
        loc = await resolve_interaction_locale(self.bot, interaction)
        if not await self._require_manage_guild(interaction) or interaction.guild is None:
            return
        s = await self.bot.settings_repo.get_settings(interaction.guild.id)
        words = parse_blocked_words(s.blocked_words_json)

        if action.value == "list":
            body = ", ".join(f"`{w}`" for w in words) if words else "Blocklist is empty."
            await interaction.response.send_message(
                embed=info_embed(
                    translate("sett_blocked_terms_37dffd", locale=loc, v0=len(words)), body
                ),
                ephemeral=True,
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
                embed=success_embed(
                    translate("sett_blocklist_cleared_8063a8", locale=loc),
                    translate("sett_removed_all_blocked_terms_23360b", locale=loc),
                )
            )
            return

        clean = (term or "").strip().lower()[:64]
        if not clean:
            await interaction.response.send_message(
                embed=error_embed(
                    translate("sett_term_required_6a8386", locale=loc),
                    translate("sett_provide_a_word_or_phrase_6a71d4", locale=loc),
                ),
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
                embed=success_embed(
                    translate("sett_blocklist_updated_9e0405", locale=loc),
                    translate("sett_added_total_e706f0", locale=loc, clean=clean, v1=len(words)),
                )
            )
            return

        updated = [w for w in words if w != clean]
        await self.bot.settings_repo.update_settings(
            interaction.guild.id, blocked_words_json=json.dumps(updated)
        )
        await interaction.response.send_message(
            embed=success_embed(
                translate("sett_blocklist_updated_9e0405", locale=loc),
                translate(
                    "sett_removed_remaining_7cfb9b", locale=loc, clean=clean, v1=len(updated)
                ),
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
        loc = await resolve_interaction_locale(self.bot, interaction)
        if not await self._require_manage_guild(interaction) or interaction.guild is None:
            return
        if action.value == "clear":
            await self.bot.settings_repo.update_settings(
                interaction.guild.id, allowed_text_channel_ids=""
            )
            await interaction.response.send_message(
                embed=success_embed(
                    translate("sett_channel_whitelist_cleared_1ec4e4", locale=loc),
                    translate("sett_music_commands_allowed_in_all_847d15", locale=loc),
                )
            )
            return
        if channel is None:
            await interaction.response.send_message(
                embed=error_embed(
                    translate("sett_channel_required_4472c5", locale=loc),
                    translate("sett_select_a_text_channel_to_aae93c", locale=loc),
                ),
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
            embed=success_embed(
                translate("sett_allowed_channels_updated_783bff", locale=loc),
                translate("sett_active_whitelist_d8fbc4", locale=loc, summary=summary),
            )
        )

    @app_commands.command(
        name="audit_channel", description="Set or clear the moderation & DJ audit log channel"
    )
    async def audit_channel_cmd(
        self, interaction: discord.Interaction, channel: discord.TextChannel | None = None
    ) -> None:
        loc = await resolve_interaction_locale(self.bot, interaction)
        if not await self._require_manage_guild(interaction) or interaction.guild is None:
            return
        await self.bot.settings_repo.update_settings(
            interaction.guild.id, audit_channel_id=channel.id if channel else None
        )
        msg = (
            f"Audit log channel set to {channel.mention}." if channel else "Audit logging disabled."
        )
        await interaction.response.send_message(
            embed=success_embed(translate("sett_audit_channel_updated_2f159c", locale=loc), msg)
        )

    @app_commands.command(
        name="soundboard", description="Enable or disable the server soundboard clips feature"
    )
    async def soundboard_cmd(self, interaction: discord.Interaction, enabled: bool) -> None:
        loc = await resolve_interaction_locale(self.bot, interaction)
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
            embed=success_embed(
                translate("settings_updated", locale=loc),
                translate("sett_server_soundboard_set_to_999eeb", locale=loc, enabled=enabled),
            )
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
        loc = await resolve_interaction_locale(self.bot, interaction)
        if not await self._require_manage_guild(interaction) or interaction.guild is None:
            return
        await self.bot.settings_repo.update_settings(interaction.guild.id, player_style=style.value)
        await interaction.response.send_message(
            embed=success_embed(
                translate("settings_updated", locale=loc),
                translate("sett_now_playing_player_style_set_132a9a", locale=loc, v0=style.name),
            )
        )


@app_commands.default_permissions(manage_guild=True)
class SetupCog(
    commands.GroupCog,
    name="setup",
    description="Configure idle fallback, custom Now-Playing controls, and optional TTS",
):
    """Overflow group keeping /settings within Discord's 25-subcommand cap."""

    def __init__(self, bot: Szeckbot) -> None:
        self.bot = bot
        super().__init__()

    async def _loc(self, interaction: discord.Interaction) -> str:
        guild = getattr(interaction, "guild", None)
        guild_locale = ""
        if guild is not None and hasattr(self.bot, "settings_repo"):
            try:
                settings = await self.bot.settings_repo.get_settings(guild.id)
                guild_locale = settings.locale
            except Exception:
                guild_locale = ""
        return await resolve_user_locale(self.bot, interaction.user.id, guild_locale)

    async def _require_manage_guild(self, interaction: discord.Interaction) -> bool:
        loc = await self._loc(interaction)
        if interaction.guild is None or not isinstance(interaction.user, discord.Member):
            await interaction.response.send_message(
                embed=error_embed(
                    translate("server_only_title", locale=loc),
                    translate("server_only_body", locale=loc),
                ),
                ephemeral=True,
            )
            return False
        perms = interaction.user.guild_permissions
        if perms.administrator or perms.manage_guild:
            return True
        await interaction.response.send_message(
            embed=error_embed(
                translate("permission_required", locale=loc),
                translate("manage_guild_required", locale=loc),
            ),
            ephemeral=True,
        )
        return False

    @app_commands.command(
        name="idlefallback",
        description="Set a radio station or shared server playlist to play when the queue empties",
    )
    @app_commands.describe(
        mode="Fallback mode (off, radio station, or shared server playlist)",
        value="Station key/search (for radio) or shared playlist name/ID (for playlist)",
    )
    @app_commands.choices(
        mode=[
            app_commands.Choice(name="Off", value="off"),
            app_commands.Choice(name="Radio Station", value="radio"),
            app_commands.Choice(name="Shared Playlist", value="playlist"),
        ]
    )
    async def idlefallback_cmd(
        self,
        interaction: discord.Interaction,
        mode: app_commands.Choice[str],
        value: str | None = None,
    ) -> None:
        if not await self._require_manage_guild(interaction) or interaction.guild is None:
            return
        loc = await self._loc(interaction)
        chosen_mode = "none" if mode.value == "off" else mode.value
        clean_val = (value or "").strip()[:160]
        if chosen_mode != "none" and not clean_val:
            body_key = (
                "setup_missing_target_radio"
                if chosen_mode == "radio"
                else "setup_missing_target_playlist"
            )
            await interaction.response.send_message(
                embed=error_embed(
                    translate("setup_missing_target_title", locale=loc),
                    translate(body_key, locale=loc),
                ),
                ephemeral=True,
            )
            return
        if chosen_mode == "playlist":
            record = None
            if clean_val.isdigit():
                candidate = await self.bot.playlist_repo.get_playlist_by_id(int(clean_val))
                if (
                    candidate is not None
                    and candidate.guild_id == interaction.guild.id
                    and candidate.visibility == "shared"
                ):
                    record = candidate
            if record is None:
                record = await self.bot.playlist_repo.get_accessible_playlist(
                    interaction.guild.id, 0, clean_val
                )
            if record is None:
                await interaction.response.send_message(
                    embed=error_embed(
                        translate("setup_playlist_not_found_title", locale=loc),
                        translate("setup_playlist_not_found_body", locale=loc, name=clean_val),
                    ),
                    ephemeral=True,
                )
                return
            clean_val = record.name

        await self.bot.settings_repo.update_settings(
            interaction.guild.id,
            idle_fallback_type=chosen_mode,
            idle_fallback_value=clean_val if chosen_mode != "none" else "",
        )
        current_settings = await self.bot.settings_repo.get_settings(interaction.guild.id)
        loc = await resolve_user_locale(self.bot, interaction.user.id, current_settings.locale)
        await log_audit_event(
            self.bot,
            interaction.guild.id,
            "Idle Fallback Updated",
            f"Idle fallback set to **{chosen_mode}** {clean_val if chosen_mode != 'none' else ''}".strip(),
            actor_id=interaction.user.id,
        )
        if chosen_mode == "none":
            await interaction.response.send_message(
                embed=success_embed(
                    translate("setup_idle_disabled_title", locale=loc),
                    translate("idle_fallback_disabled", locale=loc),
                )
            )
            return
        await interaction.response.send_message(
            embed=success_embed(
                translate("setup_idle_updated_title", locale=loc),
                translate(
                    "idle_fallback_updated",
                    locale=loc,
                    mode=chosen_mode,
                    value=clean_val,
                ),
            )
        )

    @app_commands.command(
        name="controls",
        description="Customize which buttons appear on the Now-Playing controller and their order",
    )
    @app_commands.describe(
        buttons="Comma-separated keys (e.g. prev,pause_resume,skip,loop,shuffle,queue,favorite,lyrics) or 'default'"
    )
    async def controls_cmd(self, interaction: discord.Interaction, buttons: str) -> None:
        if not await self._require_manage_guild(interaction) or interaction.guild is None:
            return
        loc = await self._loc(interaction)
        from szeckbot.ui.views import DEFAULT_NP_CONTROLS, VALID_NP_CONTROLS, parse_np_controls

        raw = buttons.strip()
        if raw.lower() in {"default", "reset", "all"}:
            await self.bot.settings_repo.update_settings(interaction.guild.id, np_controls="")
            await self.bot.refresh_now_playing_panel(interaction.guild.id)
            await interaction.response.send_message(
                embed=success_embed(
                    translate("setup_controls_reset_title", locale=loc),
                    translate("setup_controls_reset_body", locale=loc),
                )
            )
            return

        parsed = parse_np_controls(raw)
        if parsed == list(DEFAULT_NP_CONTROLS) and not any(
            tok.strip().lower().replace("-", "_") in VALID_NP_CONTROLS for tok in raw.split(",")
        ):
            valid_list = ", ".join(f"`{k}`" for k in DEFAULT_NP_CONTROLS)
            await interaction.response.send_message(
                embed=error_embed(
                    translate("setup_controls_invalid_title", locale=loc),
                    translate("setup_controls_invalid_body", locale=loc, keys=valid_list),
                ),
                ephemeral=True,
            )
            return
        csv_val = ",".join(parsed)
        await self.bot.settings_repo.update_settings(interaction.guild.id, np_controls=csv_val)
        await self.bot.refresh_now_playing_panel(interaction.guild.id)
        await log_audit_event(
            self.bot,
            interaction.guild.id,
            "Now-Playing Controls Updated",
            f"Layout set to `{csv_val}`.",
            actor_id=interaction.user.id,
        )
        await interaction.response.send_message(
            embed=success_embed(
                translate("setup_controls_updated_title", locale=loc),
                translate(
                    "setup_controls_updated_body",
                    locale=loc,
                    keys=", ".join(f"`{k}`" for k in parsed),
                ),
            )
        )

    @app_commands.command(
        name="tts",
        description="Enable or disable optional text-to-speech announcements (/tts, off by default)",
    )
    async def tts_cmd(self, interaction: discord.Interaction, enabled: bool) -> None:
        if not await self._require_manage_guild(interaction) or interaction.guild is None:
            return
        loc = await self._loc(interaction)
        await self.bot.settings_repo.update_settings(interaction.guild.id, tts_enabled=enabled)
        await log_audit_event(
            self.bot,
            interaction.guild.id,
            "TTS Toggled",
            f"Server TTS set to **{enabled}**.",
            actor_id=interaction.user.id,
        )
        state = translate("state_enabled" if enabled else "state_paused", locale=loc)
        await interaction.response.send_message(
            embed=success_embed(
                translate("settings_updated", locale=loc),
                translate("setup_tts_updated_body", locale=loc, state=state),
            )
        )

    @app_commands.command(
        name="weeklyrecap",
        description="Enable or disable the opt-in Monday weekly server recap in a text channel",
    )
    @app_commands.describe(channel="Text channel for weekly recaps (omit to disable)")
    async def weeklyrecap_cmd(
        self, interaction: discord.Interaction, channel: discord.TextChannel | None = None
    ) -> None:
        if not await self._require_manage_guild(interaction) or interaction.guild is None:
            return
        loc = await self._loc(interaction)
        if channel is None:
            await self.bot.settings_repo.update_settings(
                interaction.guild.id, weekly_recap_channel_id=None
            )
            await log_audit_event(
                self.bot,
                interaction.guild.id,
                "Weekly Recap Updated",
                "Weekly recap disabled.",
                actor_id=interaction.user.id,
            )
            await interaction.response.send_message(
                embed=success_embed(
                    translate("setup_weekly_recap_updated_title", locale=loc),
                    translate("setup_weekly_recap_disabled_body", locale=loc),
                )
            )
            return
        channel_guild = getattr(channel, "guild", None)
        channel_guild_id = getattr(channel_guild, "id", interaction.guild.id)
        me = getattr(interaction.guild, "me", None)
        perms = (
            channel.permissions_for(me)
            if me is not None and hasattr(channel, "permissions_for")
            else None
        )
        if int(channel_guild_id or 0) != interaction.guild.id or (
            perms is not None
            and not (
                getattr(perms, "send_messages", False) and getattr(perms, "embed_links", False)
            )
        ):
            mention = getattr(channel, "mention", f"<#{getattr(channel, 'id', '?')}>")
            await interaction.response.send_message(
                embed=error_embed(
                    translate("setup_weekly_recap_channel_missing_title", locale=loc),
                    translate(
                        "setup_weekly_recap_channel_missing_body",
                        locale=loc,
                        channel=mention,
                    ),
                ),
                ephemeral=True,
            )
            return
        await self.bot.settings_repo.update_settings(
            interaction.guild.id, weekly_recap_channel_id=channel.id
        )
        await log_audit_event(
            self.bot,
            interaction.guild.id,
            "Weekly Recap Updated",
            f"Weekly recap enabled in <#{channel.id}>.",
            actor_id=interaction.user.id,
        )
        mention = getattr(channel, "mention", f"<#{channel.id}>")
        await interaction.response.send_message(
            embed=success_embed(
                translate("setup_weekly_recap_updated_title", locale=loc),
                translate("setup_weekly_recap_enabled_body", locale=loc, channel=mention),
            )
        )

    @app_commands.command(
        name="botprofile",
        description="Set this server's bot nickname, avatar, banner, and bio (per-server profile)",
    )
    @app_commands.describe(
        nickname="Bot nickname in this server (1-32 characters; blank clears it)",
        bio="Bot bio in this server (up to 190 characters)",
        avatar="Image attachment for the bot's avatar in this server (PNG/JPEG/WEBP/GIF)",
        banner="Image attachment for the bot's banner in this server (PNG/JPEG/WEBP/GIF)",
        reset="Clear this server's bot nickname, avatar, banner, and bio",
    )
    async def botprofile_cmd(
        self,
        interaction: discord.Interaction,
        nickname: str | None = None,
        bio: str | None = None,
        avatar: discord.Attachment | None = None,
        banner: discord.Attachment | None = None,
        reset: bool = False,
    ) -> None:
        if not await self._require_manage_guild(interaction) or interaction.guild is None:
            return
        loc = await self._loc(interaction)
        me = getattr(interaction.guild, "me", None)
        if me is None or not hasattr(me, "edit"):
            await interaction.response.send_message(
                embed=error_embed(
                    translate("setup_bot_unavailable_title", locale=loc),
                    translate("setup_bot_unavailable_body", locale=loc),
                ),
                ephemeral=True,
            )
            return
        kwargs: dict[str, object] = {}
        if reset:
            kwargs = {"nick": None, "avatar": None, "banner": None, "bio": None}
        else:
            if nickname is None and bio is None and avatar is None and banner is None:
                await interaction.response.send_message(
                    embed=error_embed(
                        translate("setup_nothing_update_title", locale=loc),
                        translate("setup_nothing_update_body", locale=loc),
                    ),
                    ephemeral=True,
                )
                return
            if nickname is not None:
                clean_nick = nickname.strip()
                if len(clean_nick) > 32:
                    await interaction.response.send_message(
                        embed=error_embed(
                            translate("setup_nick_long_title", locale=loc),
                            translate("setup_nick_long_body", locale=loc),
                        ),
                        ephemeral=True,
                    )
                    return
                kwargs["nick"] = clean_nick or None
            if bio is not None:
                clean_bio = bio.strip()
                if len(clean_bio) > 190:
                    await interaction.response.send_message(
                        embed=error_embed(
                            translate("setup_bio_long_title", locale=loc),
                            translate("setup_bio_long_body", locale=loc),
                        ),
                        ephemeral=True,
                    )
                    return
                kwargs["bio"] = clean_bio
            for label, attachment, key in (
                ("Avatar", avatar, "avatar"),
                ("Banner", banner, "banner"),
            ):
                if attachment is None:
                    continue
                if attachment.size > MAX_BOT_PROFILE_IMAGE_BYTES:
                    await interaction.response.send_message(
                        embed=error_embed(
                            translate("setup_image_large_title", locale=loc, label=label),
                            translate("setup_image_large_body", locale=loc),
                        ),
                        ephemeral=True,
                    )
                    return
                try:
                    raw = await attachment.read()
                    validate_bot_profile_image(raw)
                except ValueError as exc:
                    await interaction.response.send_message(
                        embed=error_embed(
                            translate("setup_image_invalid_title", locale=loc, label=label),
                            str(exc),
                        ),
                        ephemeral=True,
                    )
                    return
                kwargs[key] = raw
        await interaction.response.defer(ephemeral=True)
        try:
            await me.edit(**kwargs)
        except discord.Forbidden:
            await interaction.followup.send(
                embed=error_embed(
                    translate("missing_permission_title", locale=loc),
                    translate("setup_profile_forbidden_body", locale=loc),
                ),
                ephemeral=True,
            )
            return
        except discord.HTTPException as exc:
            await interaction.followup.send(
                embed=error_embed(
                    translate("setup_profile_failed_title", locale=loc),
                    translate(
                        "setup_profile_http_body",
                        locale=loc,
                        status=getattr(exc, "status", "?"),
                        code=getattr(exc, "code", "unknown"),
                    ),
                ),
                ephemeral=True,
            )
            return
        except ValueError as exc:
            await interaction.followup.send(
                embed=error_embed(translate("setup_profile_failed_title", locale=loc), str(exc)),
                ephemeral=True,
            )
            return
        await log_audit_event(
            self.bot,
            interaction.guild.id,
            "Bot Profile Updated",
            f"Updated per-server bot profile fields: {', '.join(sorted(kwargs.keys()))}.",
            actor_id=interaction.user.id,
        )
        if reset:
            summary = translate("setup_profile_reset_body", locale=loc)
        else:
            changed = ", ".join(f"`{k}`" for k in sorted(kwargs.keys()))
            summary = translate("setup_profile_changed_body", locale=loc, fields=changed)
        await interaction.followup.send(
            embed=success_embed(translate("setup_profile_updated_title", locale=loc), summary),
            ephemeral=True,
        )


class LanguageCog(commands.Cog):
    """Top-level /language command for quick server or personal locale switching."""

    def __init__(self, bot: Szeckbot) -> None:
        self.bot = bot

    @app_commands.command(
        name="language",
        description="Set the server default language or your personal language",
    )
    @app_commands.choices(
        locale=[app_commands.Choice(name=LOCALE_NAMES[k], value=k) for k in SUPPORTED_LOCALES],
        scope=[
            app_commands.Choice(name="Personal Preference", value="user"),
            app_commands.Choice(name="Server Default (Manage Server)", value="guild"),
        ],
    )
    async def language_cmd(
        self,
        interaction: discord.Interaction,
        locale: app_commands.Choice[str],
        scope: app_commands.Choice[str] | None = None,
    ) -> None:
        target_scope = scope.value if scope else "user"
        if target_scope == "user" or interaction.guild is None:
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

        if not isinstance(interaction.user, discord.Member) or not (
            interaction.user.guild_permissions.manage_guild
            or interaction.user.guild_permissions.administrator
        ):
            await interaction.response.send_message(
                embed=error_embed(
                    translate("missing_permission_title", locale=locale.value),
                    translate("manage_guild_required", locale=locale.value),
                ),
                ephemeral=True,
            )
            return
        await self.bot.settings_repo.update_settings(interaction.guild.id, locale=locale.value)
        await interaction.response.send_message(
            embed=success_embed(
                translate("settings_updated", locale=locale.value),
                translate("language_updated", locale=locale.value, language=locale.name),
            )
        )


async def setup(bot: Szeckbot) -> None:
    await bot.add_cog(SettingsCog(bot))
    await bot.add_cog(SetupCog(bot))
    await bot.add_cog(LanguageCog(bot))
