"""Opt-in weekly server recap scheduling and embed building (Mondays 09:00 UTC)."""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from typing import Any

import discord

from szeckbot.db.models import AnalyticsSummary
from szeckbot.i18n import resolve_locale, translate
from szeckbot.ui.embeds import PRIMARY_COLOR
from szeckbot.utils.formatting import escape_discord_md, format_duration

logger = logging.getLogger(__name__)

WEEKLY_RECAP_WEEKDAY = 0  # Monday
WEEKLY_RECAP_HOUR_UTC = 9
WEEKLY_RECAP_GRACE_HOURS = 48
WEEKLY_RECAP_INTERVAL_SECONDS = 1800.0


def weekly_recap_window(now: datetime | None = None) -> tuple[datetime, datetime, str] | None:
    """Return (window_start, window_end, week_key) when a recap is due.

    The recap covers the previous Monday 00:00 UTC through Sunday 23:59:59 UTC and is
    scheduled for Monday 09:00 UTC with a 48-hour grace/catch-up window. ``week_key``
    identifies the completed week so restarts and overlapping ticks never double-post.
    """
    current = now or datetime.now(UTC)
    current = current.replace(tzinfo=UTC) if current.tzinfo is None else current.astimezone(UTC)
    this_monday = current.replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(
        days=current.weekday()
    )
    scheduled = this_monday + timedelta(hours=WEEKLY_RECAP_HOUR_UTC)
    if current < scheduled or current >= scheduled + timedelta(hours=WEEKLY_RECAP_GRACE_HOURS):
        return None
    previous_monday = this_monday - timedelta(days=7)
    return previous_monday, this_monday, previous_monday.strftime("%Y-%m-%d")


def _ranked_lines(entries: list[Any], *, locale: str) -> str:
    if not entries:
        return translate("weekly_recap_no_tracks", locale=locale)
    lines: list[str] = []
    for idx, entry in enumerate(entries[:5], start=1):
        label = escape_discord_md(str(getattr(entry, "label", "") or ""), max_len=70)
        count = int(getattr(entry, "count", 0) or 0)
        lines.append(
            translate("weekly_recap_entry", locale=locale, rank=idx, label=label, count=count)
        )
    return "\n".join(lines)[:1024]


def build_weekly_recap_embed(
    *,
    guild_name: str,
    summary: AnalyticsSummary,
    top_provider: str,
    locale: str,
    since: datetime,
    until: datetime,
) -> discord.Embed:
    """Build the localized server recap embed for one completed UTC week."""
    loc = resolve_locale(locale)
    safe_guild = escape_discord_md(guild_name, fallback="Server", max_len=100)
    start_label = since.strftime("%Y-%m-%d")
    end_label = (until - timedelta(seconds=1)).strftime("%Y-%m-%d")
    embed = discord.Embed(
        title=translate("weekly_recap_title", locale=loc, guild=safe_guild),
        description=translate(
            "weekly_recap_description", locale=loc, start=start_label, end=end_label
        ),
        color=PRIMARY_COLOR,
    )
    embed.add_field(
        name=translate("weekly_recap_stats_title", locale=loc),
        value=translate(
            "weekly_recap_stats",
            locale=loc,
            plays=f"{summary.total_plays:,}",
            duration=format_duration(summary.total_duration_seconds),
            provider=escape_discord_md(top_provider, fallback="unknown", max_len=32),
        ),
        inline=False,
    )
    embed.add_field(
        name=translate("weekly_recap_top_tracks", locale=loc),
        value=_ranked_lines(list(summary.top_tracks), locale=loc),
        inline=True,
    )
    embed.add_field(
        name=translate("weekly_recap_top_artists", locale=loc),
        value=_ranked_lines(list(summary.top_artists), locale=loc),
        inline=True,
    )
    embed.set_footer(text=translate("weekly_recap_footer", locale=loc))
    return embed


async def send_due_weekly_recaps(bot: Any, *, now: datetime | None = None) -> int:
    """Send at most one weekly recap per opted-in guild for the completed week.

    Returns the number of recaps posted. Quiet weeks with zero recorded plays are marked
    handled without posting. Delivery failures leave the week unmarked so the next poll
    within the grace window can retry.
    """
    window = weekly_recap_window(now)
    if window is None:
        return 0
    since, until, week_key = window
    settings_repo = getattr(bot, "settings_repo", None)
    history_repo = getattr(bot, "history_repo", None)
    if (
        settings_repo is None
        or history_repo is None
        or not hasattr(settings_repo, "list_weekly_recap_guilds")
        or not hasattr(settings_repo, "mark_weekly_recap_sent")
    ):
        return 0
    try:
        targets = await settings_repo.list_weekly_recap_guilds()
    except Exception as exc:
        logger.warning("Could not list guilds for weekly recap: %s", exc)
        return 0

    sent_count = 0
    for guild_id, channel_id, last_week in targets:
        if last_week == week_key:
            continue
        try:
            guild = bot.get_guild(guild_id) if hasattr(bot, "get_guild") else None
            if guild is None:
                continue
            channel = None
            if hasattr(guild, "get_channel"):
                channel = guild.get_channel(channel_id)
            if channel is None and hasattr(bot, "get_channel"):
                channel = bot.get_channel(channel_id)
            if channel is None and hasattr(bot, "fetch_channel"):
                try:
                    channel = await bot.fetch_channel(channel_id)
                except Exception:
                    channel = None
            if channel is None:
                logger.debug(
                    "Weekly recap channel %s missing for guild %s; will retry within grace window",
                    channel_id,
                    guild_id,
                )
                continue
            channel_guild = getattr(channel, "guild", None)
            channel_guild_id = getattr(channel_guild, "id", None)
            if channel_guild_id is not None and int(channel_guild_id) != int(guild_id):
                logger.debug(
                    "Weekly recap channel %s does not belong to guild %s; skipping",
                    channel_id,
                    guild_id,
                )
                continue
            from szeckbot.audio.persistence import is_obfuscated_channel

            if is_obfuscated_channel(channel):
                logger.debug(
                    "Weekly recap channel %s is obfuscated for guild %s; skipping",
                    channel_id,
                    guild_id,
                )
                continue
            me = getattr(guild, "me", None)
            if me is not None and hasattr(channel, "permissions_for"):
                perms = channel.permissions_for(me)
                if not (
                    getattr(perms, "view_channel", True)
                    and getattr(perms, "send_messages", False)
                    and getattr(perms, "embed_links", False)
                ):
                    logger.debug(
                        "Missing view/send/embed permission for weekly recap channel %s in guild %s",
                        channel_id,
                        guild_id,
                    )
                    continue
            settings = await settings_repo.get_settings(guild_id)
            locale = resolve_locale(str(getattr(settings, "locale", "en") or "en"))
            summary, top_provider = await history_repo.get_wrapped_summary(
                guild_id=guild_id,
                since=since,
                until=until,
                top_n=5,
            )
            if int(getattr(summary, "total_plays", 0) or 0) <= 0:
                await settings_repo.mark_weekly_recap_sent(guild_id, week_key)
                continue
            embed = build_weekly_recap_embed(
                guild_name=str(getattr(guild, "name", "") or "Server"),
                summary=summary,
                top_provider=str(top_provider or "unknown"),
                locale=locale,
                since=since,
                until=until,
            )
            await channel.send(embed=embed)
        except Exception as exc:
            logger.warning("Could not send weekly recap for guild %s: %s", guild_id, exc)
            continue
        try:
            await settings_repo.mark_weekly_recap_sent(guild_id, week_key)
        except Exception as exc:
            logger.warning("Could not mark weekly recap sent for guild %s: %s", guild_id, exc)
            continue
        sent_count += 1
    return sent_count
