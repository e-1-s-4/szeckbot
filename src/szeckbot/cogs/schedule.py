"""Persistent timezone-aware scheduled playback commands."""

from __future__ import annotations

from typing import TYPE_CHECKING, Literal

import discord
from discord import app_commands
from discord.ext import commands

from szeckbot.i18n import resolve_user_locale, translate
from szeckbot.scheduler import (
    compute_next_run_utc,
    execute_schedule,
    format_days_of_week,
    format_schedule_time,
    parse_days_of_week,
    parse_schedule_time,
    validate_timezone,
)
from szeckbot.ui.embeds import error_embed, info_embed, success_embed
from szeckbot.utils.formatting import escape_discord_md
from szeckbot.utils.permissions import is_dj_or_admin

if TYPE_CHECKING:
    from szeckbot.bot import Szeckbot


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


async def _require_manager(bot: Szeckbot, interaction: discord.Interaction, loc: str) -> bool:
    if interaction.guild is None or not isinstance(interaction.user, discord.Member):
        await interaction.response.send_message(
            embed=error_embed(
                translate("server_only_title", locale=loc),
                translate("schedule_server_only", locale=loc),
            ),
            ephemeral=True,
        )
        return False
    settings = await bot.settings_repo.get_settings(interaction.guild.id)
    if not is_dj_or_admin(interaction.user, settings):
        await interaction.response.send_message(
            embed=error_embed(
                translate("schedule_error_title", locale=loc),
                translate("schedule_permission_denied", locale=loc),
            ),
            ephemeral=True,
        )
        return False
    return True


class ScheduleCog(
    commands.GroupCog,
    name="schedule",
    description="Manage persistent timezone-aware scheduled playback",
):
    def __init__(self, bot: Szeckbot) -> None:
        self.bot = bot
        super().__init__()

    @app_commands.command(
        name="create", description="Create a recurring scheduled playback entry for this server"
    )
    @app_commands.describe(
        name="Short unique schedule name",
        voice_channel="Voice channel to join",
        query="Song, radio station (radio:...), or URL to play",
        time_hhmm="24-hour local time (HH:MM, e.g. 09:00)",
        timezone="IANA timezone (e.g. UTC, America/New_York, Europe/Berlin)",
        days="daily, weekdays, weekends, or comma list (mon,wed,fri)",
        busy_policy="What to do if a track is already playing",
    )
    async def create_cmd(
        self,
        interaction: discord.Interaction,
        name: str,
        voice_channel: discord.VoiceChannel | discord.StageChannel,
        query: str,
        time_hhmm: str,
        timezone: str = "UTC",
        days: str = "daily",
        busy_policy: Literal["skip", "queue", "replace"] = "skip",
    ) -> None:
        loc = await _loc(self.bot, interaction)
        if not await _require_manager(self.bot, interaction, loc):
            return
        assert interaction.guild is not None
        try:
            tz = validate_timezone(timezone)
            hour, minute = parse_schedule_time(time_hhmm)
            parsed_days = parse_days_of_week(days)
            days_str = format_days_of_week(parsed_days)
            hhmm = format_schedule_time(hour, minute)
            next_run = compute_next_run_utc(days_str, hhmm, tz.key)
            record = await self.bot.schedule_repo.create(
                guild_id=interaction.guild.id,
                name=name.strip(),
                voice_channel_id=voice_channel.id,
                text_channel_id=interaction.channel_id,
                query=query.strip(),
                days_of_week=days_str,
                time_hhmm=hhmm,
                timezone=tz.key,
                busy_policy=busy_policy,
                next_run_utc=next_run.isoformat(),
                created_by=interaction.user.id,
            )
        except ValueError as exc:
            await interaction.response.send_message(
                embed=error_embed(
                    translate("schedule_error_title", locale=loc),
                    translate("schedule_invalid_input", locale=loc, message=str(exc)[:240]),
                ),
                ephemeral=True,
            )
            return

        await interaction.response.send_message(
            embed=success_embed(
                translate("schedule_created_title", locale=loc),
                translate(
                    "schedule_created_body",
                    locale=loc,
                    name=escape_discord_md(record.name, max_len=64),
                    time=record.time_hhmm,
                    timezone=record.timezone,
                    channel=voice_channel.mention,
                    policy=record.busy_policy,
                ),
            ),
            ephemeral=True,
        )

    @app_commands.command(name="list", description="List scheduled playback jobs in this server")
    async def list_cmd(self, interaction: discord.Interaction) -> None:
        loc = await _loc(self.bot, interaction)
        if interaction.guild is None:
            await interaction.response.send_message(
                embed=error_embed(
                    translate("server_only_title", locale=loc),
                    translate("schedule_server_only", locale=loc),
                ),
                ephemeral=True,
            )
            return
        rows = await self.bot.schedule_repo.list_for_guild(interaction.guild.id)
        if not rows:
            await interaction.response.send_message(
                embed=info_embed(
                    translate("schedule_list_title", locale=loc),
                    translate("schedule_empty", locale=loc),
                ),
                ephemeral=True,
            )
            return
        lines = [
            translate(
                "schedule_list_row",
                locale=loc,
                state=translate("state_enabled" if r.enabled else "state_paused", locale=loc),
                name=escape_discord_md(r.name, max_len=64),
                time=r.time_hhmm,
                timezone=r.timezone,
                policy=r.busy_policy,
                status=r.last_status or "-",
            )
            for r in rows
        ]
        await interaction.response.send_message(
            embed=info_embed(
                translate("schedule_list_title", locale=loc),
                "\n".join(lines)[:3900],
            ),
            ephemeral=True,
        )

    @app_commands.command(name="toggle", description="Enable or pause a scheduled playback job")
    @app_commands.describe(name="Schedule name", enabled="True to enable, False to pause")
    async def toggle_cmd(self, interaction: discord.Interaction, name: str, enabled: bool) -> None:
        loc = await _loc(self.bot, interaction)
        if not await _require_manager(self.bot, interaction, loc):
            return
        assert interaction.guild is not None
        existing = await self.bot.schedule_repo.get_by_name(interaction.guild.id, name)
        if existing is None:
            await interaction.response.send_message(
                embed=error_embed(
                    translate("schedule_error_title", locale=loc),
                    translate(
                        "schedule_not_found", locale=loc, name=escape_discord_md(name, max_len=64)
                    ),
                ),
                ephemeral=True,
            )
            return
        next_run_iso = (
            compute_next_run_utc(
                existing.days_of_week, existing.time_hhmm, existing.timezone
            ).isoformat()
            if enabled
            else None
        )
        updated = await self.bot.schedule_repo.set_enabled(
            interaction.guild.id, name, enabled=enabled, next_run_utc=next_run_iso
        )
        state = translate(
            "state_enabled" if (updated and updated.enabled) else "state_paused", locale=loc
        )
        await interaction.response.send_message(
            embed=success_embed(
                translate("schedule_updated_title", locale=loc),
                translate(
                    "schedule_updated_body",
                    locale=loc,
                    name=escape_discord_md(existing.name, max_len=64),
                    state=state,
                ),
            ),
            ephemeral=True,
        )

    @app_commands.command(name="delete", description="Delete a scheduled playback job")
    @app_commands.describe(name="Schedule name to remove")
    async def delete_cmd(self, interaction: discord.Interaction, name: str) -> None:
        loc = await _loc(self.bot, interaction)
        if not await _require_manager(self.bot, interaction, loc):
            return
        assert interaction.guild is not None
        removed = await self.bot.schedule_repo.delete(interaction.guild.id, name)
        if not removed:
            await interaction.response.send_message(
                embed=error_embed(
                    translate("schedule_error_title", locale=loc),
                    translate(
                        "schedule_not_found", locale=loc, name=escape_discord_md(name, max_len=64)
                    ),
                ),
                ephemeral=True,
            )
            return
        await interaction.response.send_message(
            embed=success_embed(
                translate("schedule_deleted_title", locale=loc),
                translate(
                    "schedule_deleted_body", locale=loc, name=escape_discord_md(name, max_len=64)
                ),
            ),
            ephemeral=True,
        )

    @app_commands.command(name="run", description="Run a scheduled playback job immediately")
    @app_commands.describe(name="Schedule name to trigger right now")
    async def run_cmd(self, interaction: discord.Interaction, name: str) -> None:
        loc = await _loc(self.bot, interaction)
        if not await _require_manager(self.bot, interaction, loc):
            return
        assert interaction.guild is not None
        existing = await self.bot.schedule_repo.get_by_name(interaction.guild.id, name)
        if existing is None:
            await interaction.response.send_message(
                embed=error_embed(
                    translate("schedule_error_title", locale=loc),
                    translate(
                        "schedule_not_found", locale=loc, name=escape_discord_md(name, max_len=64)
                    ),
                ),
                ephemeral=True,
            )
            return
        await interaction.response.defer(ephemeral=True)
        status = await execute_schedule(self.bot, existing, ignore_missed_window=True)
        await interaction.followup.send(
            embed=info_embed(
                translate("schedule_ran_title", locale=loc),
                translate(
                    "schedule_ran_body",
                    locale=loc,
                    name=escape_discord_md(existing.name, max_len=64),
                    status=status,
                ),
            ),
            ephemeral=True,
        )


async def setup(bot: Szeckbot) -> None:
    await bot.add_cog(ScheduleCog(bot))
