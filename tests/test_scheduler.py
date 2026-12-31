"""Tests for timezone-aware scheduled playback, DST handling, persistence, and permissions."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import discord
import pytest

from szeckbot.audio.state import PlayerState
from szeckbot.cogs.schedule import ScheduleCog
from szeckbot.db import (
    DatabaseManager,
    ScheduleRepository,
    SettingsRepository,
    UserPreferencesRepository,
)
from szeckbot.providers.models import TrackMetadata
from szeckbot.scheduler import (
    compute_next_run_utc,
    execute_schedule,
    parse_days_of_week,
    parse_schedule_time,
    run_due_schedules,
    validate_timezone,
)


def test_schedule_parsers_and_validation() -> None:
    assert parse_days_of_week("daily") == (0, 1, 2, 3, 4, 5, 6)
    assert parse_days_of_week("weekdays") == (0, 1, 2, 3, 4)
    assert parse_days_of_week("weekends") == (5, 6)
    assert parse_days_of_week("mon,wed,fri") == (0, 2, 4)
    assert parse_schedule_time("09:05") == (9, 5)
    assert validate_timezone("America/New_York").key == "America/New_York"

    with pytest.raises(ValueError):
        parse_days_of_week("funday")
    with pytest.raises(ValueError):
        parse_schedule_time("25:00")
    with pytest.raises(ValueError):
        validate_timezone("Mars/Olympus_Mons")


def test_dst_spring_forward_and_fall_back() -> None:
    # America/New_York 2026-03-08 springs forward from 02:00 EST -> 03:00 EDT (07:00 UTC).
    # 02:30 local does not exist; scheduler moves cleanly to 03:00 EDT (07:00 UTC).
    before_spring = datetime(2026, 3, 8, 5, 0, tzinfo=UTC)
    spring_next = compute_next_run_utc(
        "daily", "02:30", "America/New_York", after_utc=before_spring
    )
    assert spring_next == datetime(2026, 3, 8, 7, 0, tzinfo=UTC)

    # America/New_York 2026-11-01 falls back from 02:00 EDT -> 01:00 EST.
    # 01:30 local occurs twice; scheduler picks fold=0 (05:30 UTC) and then advances to next day.
    before_fall = datetime(2026, 11, 1, 4, 0, tzinfo=UTC)
    fall_first = compute_next_run_utc("daily", "01:30", "America/New_York", after_utc=before_fall)
    assert fall_first == datetime(2026, 11, 1, 5, 30, tzinfo=UTC)

    after_fall_first = compute_next_run_utc(
        "daily", "01:30", "America/New_York", after_utc=fall_first
    )
    assert after_fall_first == datetime(2026, 11, 2, 6, 30, tzinfo=UTC)


@pytest.mark.asyncio
async def test_schedule_persistence_across_restart_and_legacy_db_upgrade(tmp_path: Path) -> None:
    db_path = tmp_path / "legacy.db"
    db1 = DatabaseManager(db_path)
    await db1.connect()
    settings_repo = SettingsRepository(db1)
    await settings_repo.update_settings(123, default_volume=65)
    # Simulate an older populated DB before new tables existed
    await db1.conn.execute("DROP TABLE scheduled_playbacks")
    await db1.conn.execute("DROP TABLE media_library_accounts")
    await db1.conn.commit()
    await db1.close()

    # Reopen triggers canonical CREATE TABLE IF NOT EXISTS without losing existing settings
    db2 = DatabaseManager(db_path)
    await db2.connect()
    try:
        migrated_settings = await SettingsRepository(db2).get_settings(123)
        assert migrated_settings.default_volume == 65

        sched_repo = ScheduleRepository(db2)
        created = await sched_repo.create(
            guild_id=123,
            name="Morning Lo-Fi",
            voice_channel_id=555,
            text_channel_id=666,
            query="radio:lofi",
            days_of_week="0,1,2,3,4",
            time_hhmm="09:00",
            timezone="UTC",
            busy_policy="skip",
            next_run_utc="2026-12-31T09:00:00+00:00",
            created_by=99,
        )
        assert created.enabled is True
    finally:
        await db2.close()

    # Reopen again to verify schedule survives restart
    db3 = DatabaseManager(db_path)
    await db3.connect()
    try:
        sched_repo3 = ScheduleRepository(db3)
        rows = await sched_repo3.list_for_guild(123)
        assert len(rows) == 1
        assert rows[0].name == "Morning Lo-Fi"
        assert rows[0].next_run_utc == "2026-12-31T09:00:00+00:00"

        prefs = UserPreferencesRepository(db3)
        exported = await prefs.export_user_data(99)
        assert len(exported["scheduled_playbacks"]) == 1
        deleted = await prefs.delete_user_data(99)
        assert deleted["scheduled_playbacks"] == 1
        assert await sched_repo3.list_for_guild(123) == []
    finally:
        await db3.close()


def _make_voice_channel(vc_id: int, *, can_connect: bool = True, can_speak: bool = True):
    vc = MagicMock(spec=discord.VoiceChannel)
    vc.id = vc_id
    vc.mention = f"<#{vc_id}>"
    vc.permissions_for.return_value = SimpleNamespace(connect=can_connect, speak=can_speak)
    return vc


@pytest.mark.asyncio
async def test_execute_schedule_missed_busy_policies_and_permissions(tmp_path: Path) -> None:
    db = DatabaseManager(tmp_path / "exec.db")
    await db.connect()
    try:
        sched_repo = ScheduleRepository(db)
        settings_repo = SettingsRepository(db)
        vc = _make_voice_channel(555)
        no_perm_vc = _make_voice_channel(777, can_connect=False)
        guild = SimpleNamespace(
            id=1,
            me=SimpleNamespace(id=999),
            get_channel=lambda cid: vc if cid == 555 else (no_perm_vc if cid == 777 else None),
        )
        player = SimpleNamespace(
            current=None,
            state=PlayerState.IDLE,
            queue=[],
            stop=AsyncMock(),
            enqueue_and_play=AsyncMock(return_value=(True, [])),
        )
        meta = TrackMetadata(
            track_id="t1",
            title="Sunrise",
            artist="DJ",
            webpage_url="https://example.com/sunrise.mp3",
            provider="direct",
            stream_url="https://example.com/sunrise.mp3",
            needs_stream_refresh=False,
        )
        bot = SimpleNamespace(
            schedule_repo=sched_repo,
            settings_repo=settings_repo,
            get_guild=lambda gid: guild if gid == 1 else None,
            players=SimpleNamespace(get=lambda gid: player),
            media_resolver=SimpleNamespace(resolve_query=AsyncMock(return_value=meta)),
        )

        # 1. Missed run (> 5 minutes overdue)
        missed = await sched_repo.create(
            guild_id=1,
            name="missed_job",
            voice_channel_id=555,
            text_channel_id=666,
            query="radio:lofi",
            days_of_week="0,1,2,3,4,5,6",
            time_hhmm="09:00",
            timezone="UTC",
            busy_policy="skip",
            next_run_utc="2026-12-31T09:00:00+00:00",
            created_by=10,
        )
        status = await execute_schedule(
            bot, missed, now_utc=datetime(2026, 12, 31, 9, 10, tzinfo=UTC)
        )
        assert status == "missed"
        player.enqueue_and_play.assert_not_awaited()

        # 2. Missing permissions
        noperm = await sched_repo.create(
            guild_id=1,
            name="noperm_job",
            voice_channel_id=777,
            text_channel_id=666,
            query="radio:lofi",
            days_of_week="0,1,2,3,4,5,6",
            time_hhmm="10:00",
            timezone="UTC",
            busy_policy="skip",
            next_run_utc="2026-12-31T10:00:00+00:00",
            created_by=10,
        )
        assert (
            await execute_schedule(bot, noperm, now_utc=datetime(2026, 12, 31, 10, 1, tzinfo=UTC))
            == "missing_permissions"
        )

        # 3. Busy channel policies: skip / queue / replace
        player.current = SimpleNamespace()
        player.state = PlayerState.PLAYING

        skip_job = await sched_repo.create(
            guild_id=1,
            name="skip_job",
            voice_channel_id=555,
            text_channel_id=666,
            query="radio:lofi",
            days_of_week="0,1,2,3,4,5,6",
            time_hhmm="11:00",
            timezone="UTC",
            busy_policy="skip",
            next_run_utc="2026-12-31T11:00:00+00:00",
            created_by=10,
        )
        assert (
            await execute_schedule(bot, skip_job, now_utc=datetime(2026, 12, 31, 11, 1, tzinfo=UTC))
            == "skipped_busy"
        )

        queue_job = await sched_repo.create(
            guild_id=1,
            name="queue_job",
            voice_channel_id=555,
            text_channel_id=666,
            query="radio:lofi",
            days_of_week="0,1,2,3,4,5,6",
            time_hhmm="12:00",
            timezone="UTC",
            busy_policy="queue",
            next_run_utc="2026-12-31T12:00:00+00:00",
            created_by=10,
        )
        assert (
            await execute_schedule(
                bot, queue_job, now_utc=datetime(2026, 12, 31, 12, 1, tzinfo=UTC)
            )
            == "queued"
        )
        player.stop.assert_not_awaited()
        player.enqueue_and_play.assert_awaited_once()

        replace_job = await sched_repo.create(
            guild_id=1,
            name="replace_job",
            voice_channel_id=555,
            text_channel_id=666,
            query="radio:lofi",
            days_of_week="0,1,2,3,4,5,6",
            time_hhmm="13:00",
            timezone="UTC",
            busy_policy="replace",
            next_run_utc="2026-12-31T13:00:00+00:00",
            created_by=10,
        )
        assert (
            await execute_schedule(
                bot, replace_job, now_utc=datetime(2026, 12, 31, 13, 1, tzinfo=UTC)
            )
            == "played"
        )
        player.stop.assert_awaited_once_with(disconnect=False)

        # 4. run_due_schedules picks only due jobs
        results = await run_due_schedules(bot, now_utc=datetime(2026, 12, 31, 14, 0, tzinfo=UTC))
        assert results == []
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_schedule_cog_enforces_manager_permission(tmp_path: Path) -> None:
    db = DatabaseManager(tmp_path / "cog.db")
    await db.connect()
    try:
        sched_repo = ScheduleRepository(db)
        settings_repo = SettingsRepository(db)
        bot = SimpleNamespace(schedule_repo=sched_repo, settings_repo=settings_repo)
        cog = ScheduleCog(bot)  # type: ignore[arg-type]

        def _member(*, manage_guild: bool):
            m = MagicMock(spec=discord.Member)
            m.id = 50
            m.roles = []
            m.guild_permissions = SimpleNamespace(administrator=False, manage_guild=manage_guild)
            return m

        def _ix(member):
            sent: list[dict] = []
            resp = SimpleNamespace(send_message=AsyncMock(side_effect=lambda **kw: sent.append(kw)))
            return SimpleNamespace(
                guild=SimpleNamespace(id=1),
                channel_id=2,
                user=member,
                response=resp,
                sent=sent,
            )

        vc = _make_voice_channel(555)
        denied = _ix(_member(manage_guild=False))
        await cog.create_cmd.callback(  # type: ignore[arg-type]
            cog, denied, "morning", vc, "radio:lofi", "09:00", "UTC", "daily", "skip"
        )
        assert await sched_repo.list_for_guild(1) == []
        assert "Only DJs" in (denied.sent[0]["embed"].description or "")

        allowed = _ix(_member(manage_guild=True))
        await cog.create_cmd.callback(  # type: ignore[arg-type]
            cog, allowed, "morning", vc, "radio:lofi", "09:00", "UTC", "weekdays", "queue"
        )
        rows = await sched_repo.list_for_guild(1)
        assert len(rows) == 1
        assert rows[0].name == "morning"
    finally:
        await db.close()
