"""Tests for opt-in weekly server recaps: scheduling window, embed, delivery, settings, API."""

from __future__ import annotations

import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

from helpers import FakeInteraction
from szeckbot.db.database import DatabaseManager
from szeckbot.db.models import AnalyticsSummary, RankedEntry
from szeckbot.db.repositories import HistoryRepository, SettingsRepository
from szeckbot.db.schema import CANONICAL_SCHEMA_SQL
from szeckbot.weekly_recap import (
    build_weekly_recap_embed,
    send_due_weekly_recaps,
    weekly_recap_window,
)


def test_weekly_recap_window_schedule_and_grace() -> None:
    # Monday 08:59 UTC: too early.
    assert weekly_recap_window(datetime(2026, 12, 28, 8, 59, tzinfo=UTC)) is None
    # Monday 09:00 UTC: due for previous Mon-Sun.
    win = weekly_recap_window(datetime(2026, 12, 28, 9, 0, tzinfo=UTC))
    assert win is not None
    since, until, key = win
    assert since == datetime(2026, 12, 21, 0, 0, tzinfo=UTC)
    assert until == datetime(2026, 12, 28, 0, 0, tzinfo=UTC)
    assert key == "2026-12-21"
    # Tuesday catch-up inside 48h grace window uses the same completed week.
    assert weekly_recap_window(datetime(2026, 12, 29, 23, 0, tzinfo=UTC)) == win
    # Wednesday 09:00 UTC: grace window ended exactly.
    assert weekly_recap_window(datetime(2026, 12, 30, 9, 0, tzinfo=UTC)) is None
    # Sunday before schedule: not due.
    assert weekly_recap_window(datetime(2026, 12, 27, 23, 0, tzinfo=UTC)) is None
    # Naive datetimes are treated as UTC.
    naive = weekly_recap_window(datetime(2026, 12, 28, 10, 0))
    assert naive is not None and naive[2] == "2026-12-21"


def test_build_weekly_recap_embed_localized_and_sanitized() -> None:
    summary = AnalyticsSummary(
        total_plays=12,
        total_duration_seconds=3723,
        top_tracks=[RankedEntry(label="@everyone [bad](url)", count=4)],
        top_artists=[RankedEntry(label="Artist", count=5)],
    )
    embed = build_weekly_recap_embed(
        guild_name="My *Server*",
        summary=summary,
        top_provider="youtube",
        locale="en",
        since=datetime(2026, 12, 21, tzinfo=UTC),
        until=datetime(2026, 12, 28, tzinfo=UTC),
    )
    assert "Weekly Server Recap" in embed.title
    assert "2026-12-21" in embed.description and "2026-12-27" in embed.description
    fields = {f.name: f.value for f in embed.fields}
    assert "12" in fields["Week at a Glance"]
    assert "1:02:03" in fields["Week at a Glance"]
    assert "@\u200beveryone" in fields["Top Tracks"]
    assert "Artist" in fields["Top Artists"]
    assert embed.footer.text and "/setup weeklyrecap" in embed.footer.text

    de = build_weekly_recap_embed(
        guild_name="Server",
        summary=summary,
        top_provider="youtube",
        locale="de",
        since=datetime(2026, 12, 21, tzinfo=UTC),
        until=datetime(2026, 12, 28, tzinfo=UTC),
    )
    assert "Wöchentliche Server-Zusammenfassung" in de.title


async def test_weekly_recap_repository_and_history_window(db_manager: DatabaseManager) -> None:
    repo = SettingsRepository(db_manager)
    await repo.update_settings(7, weekly_recap_channel_id=55)
    targets = await repo.list_weekly_recap_guilds()
    assert targets == [(7, 55, "")]
    await repo.mark_weekly_recap_sent(7, "2026-12-21")
    assert await repo.list_weekly_recap_guilds() == [(7, 55, "2026-12-21")]
    await repo.update_settings(7, weekly_recap_channel_id=None)
    assert await repo.list_weekly_recap_guilds() == []

    history = HistoryRepository(db_manager)
    rows = [
        (
            1,
            10,
            "inside-1",
            "Inside One",
            "https://e/1",
            "Artist A",
            120,
            "youtube",
            "2026-12-22 10:00:00",
        ),
        (
            1,
            10,
            "inside-2",
            "Inside Two",
            "https://e/2",
            "Artist B",
            180,
            "radio",
            "2026-12-27 23:59:59",
        ),
        (
            1,
            10,
            "before",
            "Before",
            "https://e/3",
            "Artist C",
            60,
            "youtube",
            "2026-12-20 23:59:59",
        ),
        (1, 10, "after", "After", "https://e/4", "Artist D", 60, "youtube", "2026-12-28 00:00:00"),
    ]
    for row in rows:
        await db_manager.conn.execute(
            "INSERT INTO play_history (guild_id, user_id, track_key, title, url, artist, duration, "
            "provider, played_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            row,
        )
    await db_manager.conn.commit()
    summary, top_provider = await history.get_wrapped_summary(
        guild_id=1,
        since=datetime(2026, 12, 21, tzinfo=UTC),
        until=datetime(2026, 12, 28, tzinfo=UTC),
    )
    assert summary.total_plays == 2
    assert summary.total_duration_seconds == 300
    assert top_provider in {"youtube", "radio"}
    assert {e.label for e in summary.top_tracks} == {"Inside One", "Inside Two"}


class _FakeRecapSettingsRepo:
    def __init__(self, targets: list[tuple[int, int, str]]) -> None:
        self.targets = {gid: [cid, last] for gid, cid, last in targets}
        self.marked: list[tuple[int, str]] = []

    async def list_weekly_recap_guilds(self) -> list[tuple[int, int, str]]:
        return [(gid, cid, last) for gid, (cid, last) in self.targets.items()]

    async def get_settings(self, gid: int) -> SimpleNamespace:
        return SimpleNamespace(locale="en")

    async def mark_weekly_recap_sent(self, gid: int, week_key: str) -> None:
        self.marked.append((gid, week_key))
        self.targets[gid][1] = week_key


class _FakeRecapHistoryRepo:
    def __init__(self, summaries: dict[int, AnalyticsSummary]) -> None:
        self.summaries = summaries
        self.calls: list[dict] = []

    async def get_wrapped_summary(self, **kwargs):
        self.calls.append(kwargs)
        return self.summaries.get(kwargs["guild_id"], AnalyticsSummary(0, 0)), "youtube"


class _FakeRecapChannel:
    def __init__(self, cid: int, guild_id: int, *, fail: bool = False) -> None:
        self.id = cid
        self.guild = SimpleNamespace(id=guild_id)
        self.mention = f"<#{cid}>"
        self.fail = fail
        self.sent: list[dict] = []

    def permissions_for(self, member):
        return SimpleNamespace(send_messages=True, embed_links=True)

    async def send(self, **kwargs):
        if self.fail:
            raise RuntimeError("Missing Access")
        self.sent.append(kwargs)


class _FakeRecapGuild:
    def __init__(self, gid: int, name: str, channel: _FakeRecapChannel | None) -> None:
        self.id = gid
        self.name = name
        self.me = SimpleNamespace(id=999)
        self._channel = channel

    def get_channel(self, cid: int):
        if self._channel is not None and self._channel.id == cid:
            return self._channel
        return None


async def test_send_due_weekly_recaps_idempotent_quiet_and_failures() -> None:
    ch1 = _FakeRecapChannel(55, 1)
    ch2 = _FakeRecapChannel(66, 2)
    ch3 = _FakeRecapChannel(77, 3)
    ch_fail = _FakeRecapChannel(88, 4, fail=True)
    guilds = {
        1: _FakeRecapGuild(1, "Guild One", ch1),
        2: _FakeRecapGuild(2, "Guild Two", ch2),
        3: _FakeRecapGuild(3, "Guild Three", ch3),
        4: _FakeRecapGuild(4, "Guild Four", ch_fail),
        5: _FakeRecapGuild(5, "Guild Five", None),
    }
    settings_repo = _FakeRecapSettingsRepo(
        [
            (1, 55, ""),
            (2, 66, "2026-12-21"),
            (3, 77, ""),
            (4, 88, ""),
            (5, 99, ""),
        ]
    )
    history_repo = _FakeRecapHistoryRepo(
        {
            1: AnalyticsSummary(
                3,
                600,
                top_tracks=[RankedEntry("Song", 3)],
                top_artists=[RankedEntry("Artist", 3)],
            ),
            3: AnalyticsSummary(0, 0),
            4: AnalyticsSummary(2, 200),
        }
    )
    bot = SimpleNamespace(
        settings_repo=settings_repo,
        history_repo=history_repo,
        get_guild=lambda gid: guilds.get(gid),
        get_channel=lambda cid: None,
        fetch_channel=AsyncMock(return_value=None),
    )
    due = datetime(2026, 12, 28, 9, 0, tzinfo=UTC)
    sent = await send_due_weekly_recaps(bot, now=due)
    assert sent == 1
    assert len(ch1.sent) == 1
    assert "Weekly Server Recap" in ch1.sent[0]["embed"].title
    assert ch2.sent == []  # already delivered this week
    assert ch3.sent == []  # quiet week skipped
    assert ch_fail.sent == []
    # gid 2 was already sent; gid 1 and quiet gid 3 marked; failed gid 4 and missing gid 5 not.
    assert (1, "2026-12-21") in settings_repo.marked
    assert (3, "2026-12-21") in settings_repo.marked
    assert all(gid not in {4, 5} for gid, _ in settings_repo.marked)
    call = next(c for c in history_repo.calls if c["guild_id"] == 1)
    assert call["since"] == datetime(2026, 12, 21, tzinfo=UTC)
    assert call["until"] == datetime(2026, 12, 28, tzinfo=UTC)

    # Second call in the same week does not duplicate gid 1; failed still retried.
    sent_again = await send_due_weekly_recaps(bot, now=datetime(2026, 12, 28, 10, 0, tzinfo=UTC))
    assert sent_again == 0
    assert len(ch1.sent) == 1

    # Outside the delivery window nothing happens.
    assert await send_due_weekly_recaps(bot, now=datetime(2026, 12, 31, 9, 0, tzinfo=UTC)) == 0


async def test_setup_weeklyrecap_command_and_settings_view(db_manager: DatabaseManager) -> None:
    from szeckbot.cogs.settings import SettingsCog, SetupCog
    from test_settings_cog import _env

    bot, guild, ch, admin, member = await _env(db_manager)
    # Register the recap channel as a text channel on the fake guild.
    guild.text_channels.append(ch)
    setup_cog = SetupCog(bot)  # type: ignore[arg-type]
    inter = FakeInteraction(user=admin, guild=guild, channel=ch, client=bot)
    await setup_cog.weeklyrecap_cmd.callback(setup_cog, inter, ch)  # type: ignore[arg-type]
    assert "Weekly Recap Updated" in inter.response.sent[0]["embed"].title
    assert "Weekly server recaps will post" in inter.response.sent[0]["embed"].description
    settings = await bot.settings_repo.get_settings(120)
    assert settings.weekly_recap_channel_id == ch.id

    view_inter = FakeInteraction(user=admin, guild=guild, channel=ch, client=bot)
    await SettingsCog(bot).view_cmd.callback(SettingsCog(bot), view_inter)  # type: ignore[arg-type]
    fields = {f.name: f.value for f in view_inter.response.sent[0]["embed"].fields}
    assert f"<#{ch.id}>" in fields["Automation & Channels"]

    # Permission denial from member.
    denied = FakeInteraction(user=member, guild=guild, channel=ch, client=bot)
    await setup_cog.weeklyrecap_cmd.callback(setup_cog, denied, ch)  # type: ignore[arg-type]
    assert "Permission" in denied.response.sent[0]["embed"].title

    # Channel where bot lacks embed/send permissions is rejected.
    guild.me = SimpleNamespace(id=999)
    bad_ch = SimpleNamespace(
        id=1202,
        mention="<#1202>",
        guild=guild,
        permissions_for=lambda me: SimpleNamespace(send_messages=False, embed_links=False),
    )
    bad_inter = FakeInteraction(user=admin, guild=guild, channel=ch, client=bot)
    await setup_cog.weeklyrecap_cmd.callback(setup_cog, bad_inter, bad_ch)  # type: ignore[arg-type]
    assert "Invalid Recap Channel" in bad_inter.response.sent[0]["embed"].title
    assert (await bot.settings_repo.get_settings(120)).weekly_recap_channel_id == ch.id

    # Omitting channel disables it.
    off_inter = FakeInteraction(user=admin, guild=guild, channel=ch, client=bot)
    await setup_cog.weeklyrecap_cmd.callback(setup_cog, off_inter, None)  # type: ignore[arg-type]
    assert "disabled" in off_inter.response.sent[0]["embed"].description
    assert (await bot.settings_repo.get_settings(120)).weekly_recap_channel_id is None


async def test_web_settings_weekly_recap_channel_validation(bot_config) -> None:
    from test_web_api import _make_test_env
    from test_web_api_routes import _admin_headers

    bot, client, sessions, _ = await _make_test_env(bot_config)
    try:
        admin = _admin_headers(sessions)
        guild = bot.get_guild(4200)
        assert guild is not None
        channel = SimpleNamespace(id=777, send=AsyncMock())
        guild.get_channel = lambda cid: channel if cid == 777 else None  # type: ignore[attr-defined]
        initial = await client.get("/api/guilds/4200/settings", headers=admin)
        assert (await initial.json())["settings"]["weeklyRecapChannelId"] is None
        ok = await client.patch(
            "/api/guilds/4200/settings", json={"weeklyRecapChannelId": "777"}, headers=admin
        )
        assert ok.status == 200
        assert (await ok.json())["settings"]["weeklyRecapChannelId"] == "777"
        bad = await client.patch(
            "/api/guilds/4200/settings", json={"weeklyRecapChannelId": "abc"}, headers=admin
        )
        assert bad.status == 400
        missing = await client.patch(
            "/api/guilds/4200/settings", json={"weeklyRecapChannelId": "999"}, headers=admin
        )
        assert missing.status == 400
        cleared = await client.patch(
            "/api/guilds/4200/settings", json={"weeklyRecapChannelId": ""}, headers=admin
        )
        assert cleared.status == 200
        assert (await cleared.json())["settings"]["weeklyRecapChannelId"] is None
    finally:
        await client.close()
        await bot.close()


async def test_legacy_db_gains_weekly_recap_and_listenbrainz_columns(tmp_path: Path) -> None:
    legacy_schema = CANONICAL_SCHEMA_SQL.replace(
        "    listenbrainz_enabled INTEGER NOT NULL DEFAULT 1 CHECK (listenbrainz_enabled IN (0, 1)),\n",
        "",
    ).replace(
        "    weekly_recap_channel_id INTEGER,\n    weekly_recap_last_week TEXT NOT NULL DEFAULT '',\n",
        "",
    )
    assert "weekly_recap_channel_id" not in legacy_schema
    assert "listenbrainz_enabled" not in legacy_schema
    db_path = tmp_path / "legacy_recap.db"
    conn = sqlite3.connect(db_path)
    conn.executescript(legacy_schema)
    conn.execute("INSERT INTO guild_settings (guild_id, default_volume) VALUES (7, 55)")
    conn.execute("INSERT INTO user_preferences (user_id, preferred_source) VALUES (42, 'youtube')")
    conn.commit()
    conn.close()

    db = DatabaseManager(db_path)
    await db.connect()
    try:
        cur = await db.conn.execute("PRAGMA table_info(guild_settings)")
        gcols = {str(r[1]) for r in await cur.fetchall()}
        assert {"weekly_recap_channel_id", "weekly_recap_last_week"} <= gcols
        cur = await db.conn.execute("PRAGMA table_info(user_preferences)")
        ucols = {str(r[1]) for r in await cur.fetchall()}
        assert "listenbrainz_enabled" in ucols
        settings = await SettingsRepository(db).get_settings(7)
        assert settings.default_volume == 55
        assert settings.weekly_recap_channel_id is None
        await SettingsRepository(db).update_settings(7, weekly_recap_channel_id=123)
        assert (await SettingsRepository(db).list_weekly_recap_guilds()) == [(7, 123, "")]
    finally:
        await db.close()
