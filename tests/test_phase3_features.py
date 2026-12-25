"""Phase 3 behavior tests for 24/7 session recovery, presence handling, and core features."""

from __future__ import annotations

from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import discord
import pytest

from helpers import FakeGuild, FakeVoiceClient
from szeckbot.audio.player import GuildPlayer
from szeckbot.audio.queue import LoopMode, QueuedTrack
from szeckbot.audio.state import PlayerState
from szeckbot.bot import Szeckbot
from szeckbot.config import BotConfig
from szeckbot.db.models import GuildSettings
from szeckbot.providers.models import TrackMetadata


def _track(idx: int, title: str) -> QueuedTrack:
    return QueuedTrack(
        metadata=TrackMetadata(
            track_id=f"t{idx}",
            title=title,
            artist=f"Artist {idx}",
            webpage_url=f"https://example.com/{idx}",
            provider="youtube",
            duration=300,
            thumbnail_url="https://example.com/thumb.jpg",
            needs_stream_refresh=True,
        ),
        requester_id=42,
        requester_name="Listener",
        request_channel_id=999,
    )


def _voice_channel(cid: int, members: list[object] | None = None) -> MagicMock:
    channel = MagicMock(spec=discord.VoiceChannel)
    channel.id = cid
    channel.name = "Music"
    channel.mention = f"<#{cid}>"
    channel.members = members or []
    channel.bitrate = 96_000
    return channel


async def test_247_session_persist_restore_roundtrip(bot_config: BotConfig) -> None:
    cfg = replace(bot_config, worker_tokens=())
    bot = Szeckbot(cfg)
    await bot.db.connect()
    try:
        guild_id = 8801
        voice_channel = _voice_channel(9901)
        fake_guild = FakeGuild(guild_id, "24/7 Guild", voice_client=FakeVoiceClient(voice_channel))
        fake_guild.voice_channels = [voice_channel]
        bot.get_guild = lambda gid: fake_guild if gid == guild_id else None  # type: ignore[method-assign]

        await bot.settings_repo.update_settings(guild_id, stay_24_7=True)
        player = bot.players.get(guild_id)
        player.current = _track(1, "Current Song")
        player.queue.add(_track(2, "Queued Song"))
        player.state = PlayerState.PLAYING
        player.volume = 65
        player.autoplay = True
        player.last_text_channel_id = 5555
        player._base_position = 42.0
        player._started_monotonic = None
        player.loop_mode = LoopMode.QUEUE

        await bot._persist_active_sessions()
        sessions = await bot.session_repo.list_sessions()
        assert len(sessions) == 1
        saved = sessions[0]
        assert saved.guild_id == guild_id
        assert saved.voice_channel_id == voice_channel.id
        assert saved.text_channel_id == 5555
        assert saved.volume == 65 and saved.autoplay is True
        assert saved.loop_mode == "queue"
        assert saved.position_seconds == pytest.approx(42.0)
        assert "Current Song" in (saved.current_json or "")
        assert "Queued Song" in saved.queue_json
        assert '"key": "off"' in saved.filter_json
    finally:
        await bot.close()

    # Fresh client on the same database restores the 24/7 session.
    bot2 = Szeckbot(cfg)
    await bot2.db.connect()
    try:
        restored_channel = _voice_channel(9901)
        restored_guild = FakeGuild(guild_id, "24/7 Guild")
        restored_guild.voice_channels = [restored_channel]
        bot2.get_guild = lambda gid: restored_guild if gid == guild_id else None  # type: ignore[method-assign]
        restored_player = bot2.players.get(guild_id)

        async def _fake_enqueue(tracks, vc):
            restored_player.current = tracks[0]
            restored_player.state = PlayerState.PLAYING
            return True, []

        restored_player.enqueue_and_play = AsyncMock(side_effect=_fake_enqueue)  # type: ignore[method-assign]
        restored_player.seek = AsyncMock()  # type: ignore[method-assign]

        with patch("szeckbot.bot.asyncio.sleep", new=AsyncMock()):
            await bot2._restore_saved_sessions()

        restored_player.enqueue_and_play.assert_awaited_once()
        queued, target_vc = restored_player.enqueue_and_play.await_args.args
        assert [t.metadata.title for t in queued] == ["Current Song", "Queued Song"]
        assert target_vc is restored_channel
        assert restored_player.volume == 65
        assert restored_player.autoplay is True
        assert restored_player.loop_mode.value == "queue"
        assert restored_player.last_text_channel_id == 5555
        restored_player.seek.assert_awaited_once_with(42.0)
        assert await bot2.session_repo.list_sessions() == []
    finally:
        await bot2.close()


async def test_restore_deletes_sessions_when_24_7_disabled_or_channel_missing(
    bot_config: BotConfig,
) -> None:
    cfg = replace(bot_config, worker_tokens=())
    bot = Szeckbot(cfg)
    await bot.db.connect()
    try:
        guild_off, guild_missing = 8802, 8803
        missing_channel = _voice_channel(9902)
        guild_obj = FakeGuild(guild_missing, "Missing Channel Guild")
        bot.get_guild = lambda gid: guild_obj if gid == guild_missing else None  # type: ignore[method-assign]
        await bot.settings_repo.update_settings(guild_off, stay_24_7=False)
        await bot.settings_repo.update_settings(guild_missing, stay_24_7=True)
        await bot.session_repo.save_session(
            guild_id=guild_off,
            voice_channel_id=9901,
            text_channel_id=1,
            current_json=None,
            queue_json="[]",
            loop_mode="off",
            volume=80,
            autoplay=False,
        )
        await bot.session_repo.save_session(
            guild_id=guild_missing,
            voice_channel_id=missing_channel.id,
            text_channel_id=1,
            current_json=None,
            queue_json="[]",
            loop_mode="off",
            volume=80,
            autoplay=False,
        )
        with patch("szeckbot.bot.asyncio.sleep", new=AsyncMock()):
            await bot._restore_saved_sessions()
        assert await bot.session_repo.list_sessions() == []
        assert bot.players.get_existing(guild_off) is None
        assert bot.players.get_existing(guild_missing) is None
    finally:
        await bot.close()


async def test_247_holds_and_plays_while_empty_voice_channel() -> None:
    channel = _voice_channel(9910, members=[])
    vc = FakeVoiceClient(channel)
    vc._playing = True
    guild = FakeGuild(8810, "Hold Guild", voice_client=vc)
    bot = SimpleNamespace(
        user=SimpleNamespace(id=1),
        get_guild=lambda gid: guild if gid == 8810 else None,
        settings_repo=SimpleNamespace(
            get_settings=AsyncMock(return_value=GuildSettings(guild_id=8810))
        ),
        track_task=lambda coro, **kw: getattr(coro, "close", lambda: None)(),
        refresh_now_playing_panel=AsyncMock(),
        voice_status=None,
    )
    player = GuildPlayer(bot, guild_id=8810)  # type: ignore[arg-type]
    player.current = _track(1, "Always On")
    player.state = PlayerState.PLAYING
    player._base_position = 5.0
    player._started_monotonic = None

    settings_247 = GuildSettings(guild_id=8810, stay_24_7=True)
    await player.evaluate_voice_presence(settings_247)
    assert player.state == PlayerState.PLAYING
    assert vc.is_paused() is False
    player._schedule_inactivity_check_locked(settings_247)
    assert player._inactivity_task is None

    settings_off = GuildSettings(guild_id=8810, stay_24_7=False)
    await player.evaluate_voice_presence(settings_off)
    assert player.state == PlayerState.PAUSED
    assert vc.is_paused() is True
    assert player._auto_paused_empty_vc is True

    # A listener returning resumes playback and clears the auto-pause marker.
    channel.members = [SimpleNamespace(id=77, bot=False)]
    await player.evaluate_voice_presence(settings_off)
    assert player.state == PlayerState.PLAYING
    assert vc.is_paused() is False
    assert player._auto_paused_empty_vc is False
