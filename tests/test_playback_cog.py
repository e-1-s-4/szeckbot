"""Behavior and coverage tests for playback commands, panels, and listeners."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import discord
import pytest

from szeckbot.audio.player import GuildPlayer
from szeckbot.audio.queue import QueuedTrack
from szeckbot.audio.state import PlayerState
from szeckbot.cogs.playback import PlaybackCog
from szeckbot.db.database import DatabaseManager
from szeckbot.db.repositories import SettingsRepository, UserPreferencesRepository
from szeckbot.providers.models import TrackMetadata
from helpers import (
    FakeChannel,
    FakeGuild,
    FakeInteraction,
    FakeMember,
    FakeResponseMessage,
    FakeVoiceClient,
)


def _track(idx: int = 1, title: str = "Song", requester_id: int = 501) -> QueuedTrack:
    return QueuedTrack(
        metadata=TrackMetadata(
            track_id=f"t{idx}",
            title=title,
            artist="Artist",
            webpage_url=f"https://example.com/{idx}",
            provider="youtube",
            duration=180,
        ),
        requester_id=requester_id,
        requester_name="User",
        request_channel_id=1,
    )


async def _make_env(db_manager: DatabaseManager):
    settings_repo = SettingsRepository(db_manager)
    prefs_repo = UserPreferencesRepository(db_manager)
    ch = FakeChannel(31, "Music", members=[])
    guild = FakeGuild(80, "Playback Guild")
    guild.voice_client = FakeVoiceClient(ch)
    user = FakeMember(501, "Listener", guild_obj=guild, voice_channel=ch)
    ch.members = [user]
    bot = SimpleNamespace(
        user=SimpleNamespace(id=9999),
        settings_repo=settings_repo,
        user_prefs_repo=prefs_repo,
        history_repo=SimpleNamespace(
            get_guild_history=AsyncMock(return_value=[]),
            get_by_ids=AsyncMock(return_value=[]),
            record_play=AsyncMock(return_value=1),
            mark_status=AsyncMock(),
        ),
        favorites_repo=SimpleNamespace(list_favorites=AsyncMock(return_value=[])),
        cooldowns=SimpleNamespace(check=lambda *a, **k: SimpleNamespace(allowed=True)),
        intents=SimpleNamespace(message_content=True),
        config=SimpleNamespace(
            audio_backend="ffmpeg",
            sponsorblock_enabled=False,
            default_search_source="youtube",
            disable_youtube=False,
        ),
        metrics=None,
        lavalink=None,
        orchestrator=None,
        skip_signal_repo=None,
        provider_registry=None,
        track_task=lambda coro, **kw: getattr(coro, "close", lambda: None)(),
        refresh_now_playing_panel=AsyncMock(),
        announce_now_playing_panel=AsyncMock(),
        send_now_playing_panel=AsyncMock(),
        get_guild=lambda gid: guild if gid == guild.id else None,
        get_channel=lambda cid: ch if cid == ch.id else None,
        get_user=lambda uid: None,
    )
    player = GuildPlayer(bot, guild.id)  # type: ignore[arg-type]
    bot.players = SimpleNamespace(
        for_interaction=lambda interaction: player,
        for_voice=lambda gid, cid: player,
        get=lambda gid, **kw: player,
        get_existing=lambda gid, **kw: player,
        all_for_guild=lambda gid: [player],
    )
    return bot, player, guild, ch, user


async def test_voice_state_listener_does_not_create_players_for_other_guilds(
    db_manager: DatabaseManager,
) -> None:
    bot, player, guild, ch, user = await _make_env(db_manager)
    created: list[int] = []
    bot.players = SimpleNamespace(
        get=lambda gid, **kw: created.append(gid),  # type: ignore[arg-type]
        get_existing=lambda gid, **kw: None,
        all_for_guild=lambda gid: [],
    )
    cog = PlaybackCog(bot)  # type: ignore[arg-type]
    after = SimpleNamespace(channel=None)
    before = SimpleNamespace(channel=ch)
    await cog.on_voice_state_update(user, before, after)  # type: ignore[arg-type]
    assert created == []


async def test_join_command_targets_selected_orchestra_voice_player(
    db_manager: DatabaseManager,
) -> None:
    bot, player, guild, ch, user = await _make_env(db_manager)
    guild.voice_client = None
    worker = SimpleNamespace(
        active_backend="ffmpeg",
        lock=__import__("asyncio").Lock(),
        ensure_voice_connected=AsyncMock(),
    )
    bot.players = SimpleNamespace(
        for_voice=lambda gid, cid: worker,
        for_interaction=lambda interaction: (_ for _ in ()).throw(
            AssertionError("join must resolve by voice channel, not interaction fallback")
        ),
    )
    cog = PlaybackCog(bot)  # type: ignore[arg-type]
    inter = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await cog.join_cmd.callback(cog, inter)  # type: ignore[arg-type]
    assert inter.response.deferred
    worker.ensure_voice_connected.assert_awaited_once_with(ch)
    assert inter.followup.sent


async def test_request_channel_enforces_play_cooldown(db_manager: DatabaseManager) -> None:
    bot, player, guild, ch, user = await _make_env(db_manager)
    await bot.settings_repo.update_settings(80, request_channel_id=ch.id)
    bot.cooldowns = SimpleNamespace(
        check=lambda *a, **k: SimpleNamespace(allowed=False, retry_after=4.2)
    )
    cog = PlaybackCog(bot)  # type: ignore[arg-type]
    cog._enqueue_from_source = AsyncMock()  # type: ignore[method-assign]
    channel = ch
    send_mock = AsyncMock(return_value=FakeResponseMessage(ch))
    channel.send = send_mock  # type: ignore[method-assign]
    msg = SimpleNamespace(
        author=user,
        guild=guild,
        type=discord.MessageType.default,
        content="some song",
        channel=channel,
        attachments=[],
        delete=AsyncMock(),
    )
    await cog.on_message(msg)  # type: ignore[arg-type]
    cog._enqueue_from_source.assert_not_awaited()
    send_mock.assert_awaited_once()
    assert msg.delete.await_count >= 1
