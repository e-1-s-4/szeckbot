"""Behavioral regressions and coverage tests for the queue management cog."""

from __future__ import annotations

import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from szeckbot.audio.player import GuildPlayer
from szeckbot.audio.queue import QueuedTrack
from szeckbot.audio.state import PlayerState
from szeckbot.cogs.queue import QueueCog, parse_queue_import_payload
from szeckbot.db.database import DatabaseManager
from szeckbot.db.models import GuildSettings
from szeckbot.db.repositories import SettingsRepository
from szeckbot.providers.models import TrackMetadata
from helpers import (
    FakeChannel,
    FakeGuild,
    FakeInteraction,
    FakeMember,
    FakeVoiceClient,
)


def _track(idx: int, *, requester_id: int = 1, title: str | None = None) -> QueuedTrack:
    return QueuedTrack(
        metadata=TrackMetadata(
            track_id=f"t{idx}",
            title=title or f"Track {idx}",
            artist="Artist",
            webpage_url=f"https://example.com/{idx}",
            provider="direct",
            duration=120,
        ),
        requester_id=requester_id,
        requester_name=f"User {requester_id}",
        request_channel_id=1,
    )


async def _make_queue_env(
    db_manager: DatabaseManager,
) -> tuple[Any, GuildPlayer, FakeGuild, FakeChannel]:
    settings_repo = SettingsRepository(db_manager)
    ch = FakeChannel(10, "Music", members=[])
    guild = FakeGuild(50, "Queue Guild")
    guild.voice_client = FakeVoiceClient(ch)
    bot = SimpleNamespace(
        settings_repo=settings_repo,
        players=SimpleNamespace(),
        user_prefs_repo=SimpleNamespace(
            get_preferences=AsyncMock(return_value=SimpleNamespace(locale=""))
        ),
        queue_snapshot_repo=SimpleNamespace(),
        history_repo=SimpleNamespace(get_recent_track_urls=AsyncMock(return_value=set())),
        provider_registry=None,
        cooldowns=SimpleNamespace(check=lambda *a, **k: SimpleNamespace(allowed=True)),
        refresh_now_playing_panel=AsyncMock(),
        track_task=lambda coro, **kwargs: getattr(coro, "close", lambda: None)(),
        get_channel=lambda cid: None,
        get_guild=lambda gid: guild if gid == guild.id else None,
    )
    player = GuildPlayer(bot, 50)  # type: ignore[arg-type]
    bot.players = SimpleNamespace(
        for_interaction=lambda interaction: player,
        for_voice=lambda gid, cid: player,
        get=lambda gid, **kw: player,
    )
    return bot, player, guild, ch


async def test_queue_destructive_commands_require_control_permission(
    db_manager: DatabaseManager,
) -> None:
    bot, player, guild, ch = await _make_queue_env(db_manager)
    settings = await bot.settings_repo.get_settings(50)
    settings.dj_role_id = 777
    await bot.settings_repo.update_settings(50, dj_role_id=777)

    listener = FakeMember(101, "Listener", guild_obj=guild, voice_channel=ch)
    other = FakeMember(102, "Other", guild_obj=guild, voice_channel=ch)
    dj = FakeMember(103, "DJ", guild_obj=guild, voice_channel=ch, dj_role_id=777)
    ch.members = [listener, other, dj]
    player.queue.add_many([_track(1, requester_id=102), _track(2, requester_id=102)])
    player.queue.add(_track(1, requester_id=102))  # duplicate title/url
    cog = QueueCog(bot)  # type: ignore[arg-type]

    inter = FakeInteraction(user=listener, guild=guild, channel=ch, client=bot)
    await cog.dedupe_cmd.callback(cog, inter)  # type: ignore[arg-type]
    assert inter.response.sent
    embed = inter.response.sent[0]["embed"]
    assert "Permission" in embed.title or "Permission" in embed.description
    assert len(player.queue) == 3

    inter2 = FakeInteraction(user=listener, guild=guild, channel=ch, client=bot)
    await cog.leavecleanup_cmd.callback(cog, inter2)  # type: ignore[arg-type]
    assert inter2.response.sent
    embed2 = inter2.response.sent[0]["embed"]
    assert "Permission" in embed2.title or "Permission" in embed2.description
    assert len(player.queue) == 3

    # DJ can dedupe and leavecleanup.
    inter3 = FakeInteraction(user=dj, guild=guild, channel=ch, client=bot)
    await cog.dedupe_cmd.callback(cog, inter3)  # type: ignore[arg-type]
    assert len(player.queue) == 2
    assert "Deduplicated" in inter3.response.sent[0]["embed"].title


def test_queue_import_payload_rejects_invalid_durations() -> None:
    payload = json.dumps(
        {
            "tracks": [
                {"url": "https://example.com/a", "duration": True},
                {"url": "https://example.com/b", "duration": -30},
                {"url": "https://example.com/c", "duration": 180},
            ]
        }
    ).encode()
    parsed = parse_queue_import_payload(payload)
    assert [p["url"] for p in parsed] == [
        "https://example.com/a",
        "https://example.com/b",
        "https://example.com/c",
    ]
    assert parsed[0]["duration"] is None
    assert parsed[1]["duration"] is None
    assert parsed[2]["duration"] == 180


async def test_snapshot_load_handles_non_list_snapshot_data(db_manager: DatabaseManager) -> None:
    bot, player, guild, ch = await _make_queue_env(db_manager)
    bot.queue_snapshot_repo = SimpleNamespace(
        get_snapshot=AsyncMock(
            return_value=SimpleNamespace(name="bad", tracks_json="123", track_count=1)
        )
    )
    user = FakeMember(201, "User", guild_obj=guild, voice_channel=ch)
    ch.members = [user]
    cog = QueueCog(bot)  # type: ignore[arg-type]
    inter = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await cog.snapshot_load_cmd.callback(cog, inter, "bad")  # type: ignore[arg-type]
    assert inter.response.sent
    embed = inter.response.sent[0]["embed"]
    assert "Corrupt Snapshot" in embed.title or "Invalid" in embed.title


async def test_snapshot_load_filters_unsafe_urls_and_limits(db_manager: DatabaseManager) -> None:
    bot, player, guild, ch = await _make_queue_env(db_manager)
    user = FakeMember(202, "User", guild_obj=guild, voice_channel=ch)
    ch.members = [user]
    await bot.settings_repo.update_settings(
        50, max_queue_size=10, max_track_duration=120, max_user_queue_items=1
    )
    tracks = [
        {
            "url": "https://example.com/ok",
            "title": "Okay",
            "artist": "A",
            "provider": "direct",
            "duration": 60,
        },
        {
            "url": "http://127.0.0.1/secret",
            "title": "SSRF",
            "artist": "B",
            "provider": "direct",
            "duration": 60,
        },
        {
            "url": "https://example.com/long",
            "title": "Long",
            "artist": "C",
            "provider": "direct",
            "duration": 999,
        },
        {
            "url": "https://example.com/over-limit",
            "title": "Extra",
            "artist": "D",
            "provider": "direct",
            "duration": 60,
        },
    ]
    bot.queue_snapshot_repo = SimpleNamespace(
        get_snapshot=AsyncMock(
            return_value=SimpleNamespace(name="snap", tracks_json=json.dumps(tracks), track_count=4)
        )
    )
    player.enqueue_and_play = AsyncMock(return_value=(True, []))  # type: ignore[method-assign]
    cog = QueueCog(bot)  # type: ignore[arg-type]
    inter = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await cog.snapshot_load_cmd.callback(cog, inter, "snap")  # type: ignore[arg-type]
    assert inter.response.deferred
    queued = player.enqueue_and_play.await_args.args[0]
    assert len(queued) == 1
    assert queued[0].metadata.title == "Okay"
    assert "1" in inter.followup.sent[0]["embed"].description
