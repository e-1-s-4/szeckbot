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
from szeckbot.db.database import DatabaseManager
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
        restored_channel.connect = AsyncMock(return_value=FakeVoiceClient(restored_channel))
        restored_guild = FakeGuild(guild_id, "24/7 Guild", me=MagicMock())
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


async def test_localized_user_locale_applies_to_playback_and_queue_commands(
    db_manager: DatabaseManager,
) -> None:
    from unittest.mock import AsyncMock

    from helpers import FakeInteraction, FakeMember
    from szeckbot.cogs.playback import PlaybackCog
    from szeckbot.cogs.queue import QueueCog
    from test_playback_cog import _make_env
    from test_playback_cog import _track as _playback_track

    bot, player, guild, ch, _user = await _make_env(db_manager)
    await bot.settings_repo.update_settings(80, locale="en")
    admin = FakeMember(901, "Admin", admin=True, guild_obj=guild, voice_channel=ch)
    ch.members = [admin]
    await bot.user_prefs_repo.update_preferences(admin.id, locale="es")

    playback = PlaybackCog(bot)  # type: ignore[arg-type]
    player.pause = AsyncMock(return_value=True)  # type: ignore[method-assign]
    pause = FakeInteraction(user=admin, guild=guild, channel=ch, client=bot)
    await playback.pause_cmd.callback(playback, pause)  # type: ignore[arg-type]
    assert "Reproducción en pausa" in pause.response.sent[0]["embed"].description

    player.set_volume = AsyncMock(return_value=55)  # type: ignore[method-assign]
    volume = FakeInteraction(user=admin, guild=guild, channel=ch, client=bot)
    await playback.volume_cmd.callback(playback, volume, 55)  # type: ignore[arg-type]
    assert "Volumen ajustado a **55%**" in volume.response.sent[0]["embed"].description

    queue_cog = QueueCog(bot)  # type: ignore[arg-type]
    player.queue.add_many([_playback_track(1), _playback_track(2)])
    shuffled = FakeInteraction(user=admin, guild=guild, channel=ch, client=bot)
    await queue_cog.shuffle_cmd.callback(queue_cog, shuffled)  # type: ignore[arg-type]
    assert "Se mezclaron **2** pistas" in shuffled.response.sent[0]["embed"].description

    # Guild locale applies when the user has no personal override.
    await bot.settings_repo.update_settings(80, locale="fr")
    await bot.user_prefs_repo.update_preferences(admin.id, locale="")
    fallback = FakeInteraction(user=admin, guild=guild, channel=ch, client=bot)
    await playback.pause_cmd.callback(playback, fallback)  # type: ignore[arg-type]
    assert "Lecture en pause." in fallback.response.sent[0]["embed"].description


async def test_queue_failure_guidance_and_unexpected_play_error(
    db_manager: DatabaseManager,
) -> None:
    from unittest.mock import AsyncMock

    from helpers import FakeInteraction
    from szeckbot.cogs.playback import PlaybackCog
    from szeckbot.providers.models import (
        BotCheckError,
        ProviderRateLimitError,
        TrackNotFoundError,
    )
    from test_playback_cog import _make_env

    not_found = PlaybackCog._queue_failure_embed(TrackNotFoundError("No matches"))
    assert not_found.title == "Track Not Found"
    assert "/search" in (not_found.description or "")

    blocked = PlaybackCog._queue_failure_embed(BotCheckError("YouTube bot check"))
    assert blocked.title == "Provider Blocked"
    assert "SZECKBOT_YTDLP_COOKIES_FILE" in (blocked.description or "")

    limited = PlaybackCog._queue_failure_embed(ProviderRateLimitError("429"))
    assert limited.title == "Rate Limited"
    assert "Wait a few seconds" in (limited.description or "")

    invalid = PlaybackCog._queue_failure_embed(ValueError("bad url"))
    assert "public song or playlist URL" in (invalid.description or "")

    generic = PlaybackCog._queue_failure_embed(RuntimeError("boom"))
    assert generic.title == "Could Not Queue Track"
    assert "/diagnostics" in (generic.description or "")

    bot, _player, guild, ch, user = await _make_env(db_manager)
    cog = PlaybackCog(bot)  # type: ignore[arg-type]
    cog._enqueue_from_source_with_state = AsyncMock(side_effect=RuntimeError("unexpected"))  # type: ignore[method-assign]
    inter = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await cog.play_cmd.callback(cog, inter, "song")  # type: ignore[arg-type]
    assert inter.response.deferred
    embed = inter.followup.sent[0]["embed"]
    assert embed.title == "Could Not Queue Track"
    assert "/diagnostics" in (embed.description or "")


def test_minimal_env_zero_setup_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    import os

    from szeckbot.config import BotConfig

    for key in list(os.environ):
        if key.startswith(("SZECKBOT_", "SPOTIFY_", "DISCORD_", "LAVALINK_", "YT_CIPHER_")):
            monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("DISCORD_TOKEN", "test-token-not-real-1234567890")
    cfg = BotConfig.from_env()
    assert cfg.audio_backend == "ffmpeg"
    assert cfg.message_content_intent is False
    assert cfg.default_search_source == "youtube"
    assert cfg.api_enabled is True
    assert cfg.spotify_redirect_uri == "http://127.0.0.1:3000/api/bot/auth/spotify/callback"
    assert cfg.disk_cache_dir is None


def test_check_emoji_pack_resolves_cwd_and_env_override_in_installed_layout(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import json

    import szeckbot.diagnostics as diagnostics

    def _write_pack(root):
        emoji_dir = root / "emojis"
        (emoji_dir / "png").mkdir(parents=True)
        (emoji_dir / "svg").mkdir(parents=True)
        (emoji_dir / "png" / "test_emoji.png").write_bytes(b"png")
        (emoji_dir / "svg" / "test_emoji.svg").write_text("<svg/>")
        (emoji_dir / "manifest.json").write_text(
            json.dumps(
                {
                    "emojis": {
                        "test_emoji": {"file": "png/test_emoji.png", "svg": "svg/test_emoji.svg"}
                    }
                }
            )
        )

    # Simulate an installed wheel in site-packages without adjacent assets/.
    site_pkg = tmp_path / "site" / "lib" / "python3.12" / "site-packages" / "szeckbot"
    site_pkg.mkdir(parents=True)
    monkeypatch.setattr(diagnostics, "__file__", str(site_pkg / "diagnostics.py"))
    monkeypatch.delenv("SZECKBOT_ASSETS_DIR", raising=False)

    # Docker-style layout: process cwd has assets/emojis (copied to /app/assets).
    _write_pack(tmp_path / "cwd" / "assets")
    monkeypatch.chdir(tmp_path / "cwd")
    status, detail = diagnostics.check_emoji_pack()
    assert status == "ok" and "1 bundled Application Emojis verified" in detail

    # Operator override takes precedence over cwd.
    override_root = tmp_path / "override"
    _write_pack(override_root)
    empty_cwd = tmp_path / "empty"
    empty_cwd.mkdir()
    monkeypatch.setenv("SZECKBOT_ASSETS_DIR", str(override_root))
    monkeypatch.chdir(empty_cwd)
    status2, detail2 = diagnostics.check_emoji_pack()
    assert status2 == "ok" and detail2 == detail
