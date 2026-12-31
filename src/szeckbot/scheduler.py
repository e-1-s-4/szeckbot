"""Timezone-aware persistent playback scheduler with DST safety and missed-run handling."""

from __future__ import annotations

import logging
import re
from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import discord

from szeckbot.audio.queue import QueuedTrack
from szeckbot.audio.state import PlayerState
from szeckbot.db.models import ScheduledPlayback
from szeckbot.providers.models import PlaylistResolution, TrackMetadata

logger = logging.getLogger(__name__)

SCHEDULE_POLL_INTERVAL_SECONDS = 30.0
MISSED_RUN_GRACE_SECONDS = 300.0

_DAY_NAMES: dict[str, int] = {
    "mon": 0,
    "monday": 0,
    "tue": 1,
    "tues": 1,
    "tuesday": 1,
    "wed": 2,
    "wednesday": 2,
    "thu": 3,
    "thur": 3,
    "thurs": 3,
    "thursday": 3,
    "fri": 4,
    "friday": 4,
    "sat": 5,
    "saturday": 5,
    "sun": 6,
    "sunday": 6,
}


def validate_timezone(raw: str) -> ZoneInfo:
    """Validate an IANA timezone name (e.g. ``America/New_York``, ``UTC``)."""
    name = (raw or "").strip()
    if not name:
        raise ValueError("Timezone must not be empty (e.g. UTC, America/New_York, Europe/Berlin).")
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, KeyError, ValueError) as exc:
        raise ValueError(
            f"Unknown timezone {name!r}. Use an IANA name like UTC or America/New_York."
        ) from exc


def parse_schedule_time(raw: str) -> tuple[int, int]:
    """Parse strict 24-hour ``HH:MM`` time."""
    match = re.fullmatch(r"(\d{1,2}):(\d{2})", (raw or "").strip())
    if not match:
        raise ValueError("Time must be in 24-hour HH:MM format (e.g. 09:00 or 18:30).")
    hour = int(match.group(1))
    minute = int(match.group(2))
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        raise ValueError("Time must be between 00:00 and 23:59.")
    return hour, minute


def format_schedule_time(hour: int, minute: int) -> str:
    return f"{hour:02d}:{minute:02d}"


def parse_days_of_week(raw: str) -> tuple[int, ...]:
    """Parse days into sorted weekday integers (Monday=0 .. Sunday=6)."""
    cleaned = (raw or "").strip().lower()
    if not cleaned or cleaned in {"daily", "everyday", "all", "*"}:
        return (0, 1, 2, 3, 4, 5, 6)
    if cleaned in {"weekday", "weekdays"}:
        return (0, 1, 2, 3, 4)
    if cleaned in {"weekend", "weekends"}:
        return (5, 6)

    days: set[int] = set()
    for token in re.split(r"[\s,]+", cleaned):
        if not token:
            continue
        if "-" in token:
            parts = token.split("-", 1)
            start = _parse_single_day(parts[0])
            end = _parse_single_day(parts[1])
            if start <= end:
                days.update(range(start, end + 1))
            else:
                days.update(range(start, 7))
                days.update(range(0, end + 1))
        else:
            days.add(_parse_single_day(token))
    if not days:
        raise ValueError("Specify at least one valid day (daily, weekdays, weekends, mon,wed,fri).")
    return tuple(sorted(days))


def _parse_single_day(token: str) -> int:
    t = token.strip().lower()
    if t in _DAY_NAMES:
        return _DAY_NAMES[t]
    if t.isdigit():
        num = int(t)
        if 0 <= num <= 6:
            return num
    raise ValueError(f"Unrecognized weekday {token!r}.")


def format_days_of_week(days: tuple[int, ...]) -> str:
    return ",".join(str(d) for d in sorted(set(days)))


def _resolve_local_datetime_dst_safe(
    target_date: date, hour: int, minute: int, tz: ZoneInfo
) -> datetime:
    """Convert a local wall-clock date/time into a UTC-aware datetime safely across DST changes.

    - Spring-forward gap (non-existent local time): moves forward to the exact moment the
      transition completes so the schedule still runs once that day instead of silently skipping
      or shifting arbitrarily.
    - Fall-back overlap (ambiguous local time): uses ``fold=0`` (first occurrence) consistently
      so the schedule runs once instead of duplicating.
    """
    naive = datetime.combine(target_date, time(hour=hour, minute=minute))
    candidate = naive.replace(tzinfo=tz, fold=0)
    roundtrip = candidate.astimezone(UTC).astimezone(tz)
    if (roundtrip.hour, roundtrip.minute) != (hour, minute):
        # Local wall-clock time fell inside a DST spring-forward gap.
        # Walk backwards minute-by-minute from roundtrip to find the exact transition instant.
        probe_utc = candidate.astimezone(UTC)
        while probe_utc > datetime.combine(target_date, time(0, 0), tzinfo=tz).astimezone(UTC):
            prev_utc = probe_utc - timedelta(minutes=1)
            prev_local = prev_utc.astimezone(tz)
            if prev_local.replace(tzinfo=None) < naive:
                return probe_utc
            probe_utc = prev_utc
        return candidate.astimezone(UTC)
    return candidate.astimezone(UTC)


def compute_next_run_utc(
    days_of_week: str,
    time_hhmm: str,
    tz_name: str,
    *,
    after_utc: datetime | None = None,
) -> datetime:
    """Compute the next UTC run instant strictly after ``after_utc``."""
    tz = validate_timezone(tz_name)
    days = set(parse_days_of_week(days_of_week))
    hour, minute = parse_schedule_time(time_hhmm)
    base_utc = (after_utc or datetime.now(UTC)).astimezone(UTC)
    local_base_date = base_utc.astimezone(tz).date()

    for offset in range(0, 15):
        candidate_date = local_base_date + timedelta(days=offset)
        if candidate_date.weekday() not in days:
            continue
        candidate_utc = _resolve_local_datetime_dst_safe(candidate_date, hour, minute, tz)
        if candidate_utc > base_utc:
            return candidate_utc
    raise ValueError("Could not compute next scheduled run within 14 days.")


def _parse_iso_utc(raw: str | None) -> datetime | None:
    if not raw:
        return None
    try:
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed.replace(tzinfo=UTC) if parsed.tzinfo is None else parsed.astimezone(UTC)


def _tracks_from_resolution(
    result: TrackMetadata | PlaylistResolution,
    *,
    requester_id: int,
    text_channel_id: int,
    max_tracks: int,
) -> list[QueuedTrack]:
    items = result.tracks[:max_tracks] if isinstance(result, PlaylistResolution) else [result]
    return [
        QueuedTrack(
            metadata=meta,
            requester_id=requester_id,
            requester_name="Schedule",
            request_channel_id=text_channel_id,
        )
        for meta in items
    ]


async def execute_schedule(
    bot: Any,
    schedule: ScheduledPlayback,
    *,
    now_utc: datetime | None = None,
    ignore_missed_window: bool = False,
) -> str:
    """Execute one scheduled playback entry and update its DB status and next_run_utc.

    Returns the short status code recorded in ``scheduled_playbacks.last_status``.
    """
    current = (now_utc or datetime.now(UTC)).astimezone(UTC)
    next_run_dt = compute_next_run_utc(
        schedule.days_of_week,
        schedule.time_hhmm,
        schedule.timezone,
        after_utc=current,
    )
    repo = getattr(bot, "schedule_repo", None)

    async def _finish(status: str) -> str:
        if repo is not None:
            await repo.mark_run(
                schedule.id,
                last_run_utc=current.isoformat(),
                last_status=status,
                next_run_utc=next_run_dt.isoformat(),
            )
        return status

    if not ignore_missed_window:
        due_dt = _parse_iso_utc(schedule.next_run_utc)
        if due_dt is not None and (current - due_dt).total_seconds() > MISSED_RUN_GRACE_SECONDS:
            logger.info(
                "Skipping missed schedule '%s' (guild %s): overdue by %.0fs",
                schedule.name,
                schedule.guild_id,
                (current - due_dt).total_seconds(),
            )
            return await _finish("missed")

    guild = bot.get_guild(schedule.guild_id) if hasattr(bot, "get_guild") else None
    if guild is None:
        return await _finish("guild_unavailable")

    vc = guild.get_channel(schedule.voice_channel_id)
    if vc is None or not isinstance(vc, (discord.VoiceChannel, discord.StageChannel)):
        return await _finish("channel_missing")

    me = getattr(guild, "me", None)
    if me is not None:
        perms = vc.permissions_for(me)
        if not getattr(perms, "connect", True) or not getattr(perms, "speak", True):
            return await _finish("missing_permissions")

    player = bot.players.get(schedule.guild_id)
    is_busy = player.current is not None and player.state in {
        PlayerState.PLAYING,
        PlayerState.PAUSED,
        PlayerState.LOADING,
    }
    if is_busy and schedule.busy_policy == "skip":
        return await _finish("skipped_busy")

    settings = None
    settings_repo = getattr(bot, "settings_repo", None)
    if settings_repo is not None:
        settings = await settings_repo.get_settings(schedule.guild_id)

    try:
        resolved = await bot.media_resolver.resolve_query(
            schedule.query,
            max_playlist_items=min(25, settings.max_queue_size if settings else 25),
            guild_id=schedule.guild_id,
            enabled_sources_csv=settings.enabled_sources if settings else "",
            disabled_sources_csv=settings.disabled_sources if settings else "",
        )
    except Exception as exc:
        logger.debug("Schedule '%s' failed to resolve query: %s", schedule.name, exc)
        return await _finish("resolve_failed")

    max_q = settings.max_queue_size if settings else 500
    text_ch_id = schedule.text_channel_id or 0
    queued = _tracks_from_resolution(
        resolved,
        requester_id=schedule.created_by,
        text_channel_id=text_ch_id,
        max_tracks=max(1, min(25, max_q)),
    )
    if not queued:
        return await _finish("empty_result")

    try:
        if schedule.busy_policy == "replace" and is_busy:
            await player.stop(disconnect=False)
        else:
            available_slots = max(0, max_q - len(player.queue))
            if available_slots == 0:
                return await _finish("queue_full")
            queued = queued[:available_slots]
        await player.enqueue_and_play(queued, vc)
    except Exception as exc:
        logger.debug("Schedule '%s' playback start failed: %s", schedule.name, exc)
        return await _finish("playback_failed")

    return await _finish("played" if schedule.busy_policy != "queue" or not is_busy else "queued")


async def run_due_schedules(bot: Any, *, now_utc: datetime | None = None) -> list[tuple[str, str]]:
    """Find and process all enabled schedules whose ``next_run_utc <= now_utc``."""
    repo = getattr(bot, "schedule_repo", None)
    if repo is None:
        return []
    current = (now_utc or datetime.now(UTC)).astimezone(UTC)
    due_rows = await repo.list_due(current.isoformat())
    results: list[tuple[str, str]] = []
    for sched in due_rows:
        status = await execute_schedule(bot, sched, now_utc=current)
        results.append((sched.name, status))
    return results
