"""Behavior and coverage tests for social, privacy, quiz, and soundboard features."""

from __future__ import annotations

import io
import wave
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from helpers import (
    FakeChannel,
    FakeGuild,
    FakeInteraction,
    FakeMember,
    FakeVoiceClient,
)
from szeckbot.audio.player import GuildPlayer
from szeckbot.cogs.social import (
    PrivacyCog,
    PrivacyDeleteConfirmView,
    QuizRoundView,
    SocialCog,
    SoundboardCog,
    _QuizOptionButton,
    probe_audio_duration_sync,
    sanitize_clip_slug,
    save_and_probe_clip_sync,
    unlink_clip_sync,
    validate_soundboard_bytes,
    verify_clip_path_sync,
)
from szeckbot.db.database import DatabaseManager
from szeckbot.db.repositories import (
    HistoryRepository,
    QuizRepository,
    SettingsRepository,
    SoundboardRepository,
    UserPreferencesRepository,
)
from szeckbot.quiz import QuizAnswerResult, QuizGame, QuizQuestion


async def _env(db_manager: DatabaseManager):
    settings_repo = SettingsRepository(db_manager)
    prefs_repo = UserPreferencesRepository(db_manager)
    history_repo = HistoryRepository(db_manager)
    quiz_repo = QuizRepository(db_manager)
    soundboard_repo = SoundboardRepository(db_manager)
    ch = FakeChannel(61, "Music", members=[])
    guild = FakeGuild(140, "Social Guild")
    guild.voice_client = FakeVoiceClient(ch)
    user = FakeMember(901, "User", guild_obj=guild, voice_channel=ch)
    other = FakeMember(902, "Other", guild_obj=guild, voice_channel=ch)
    ch.members = [user, other]

    async def _run_cpu(fn, *args, **kwargs):
        return fn(*args, **kwargs)

    bot = SimpleNamespace(
        settings_repo=settings_repo,
        user_prefs_repo=prefs_repo,
        history_repo=history_repo,
        quiz_repo=quiz_repo,
        soundboard_repo=soundboard_repo,
        executors=SimpleNamespace(run_cpu=_run_cpu),
        cooldowns=SimpleNamespace(check=lambda *a, **k: SimpleNamespace(allowed=True)),
        track_task=lambda coro, **kw: getattr(coro, "close", lambda: None)(),
        config=SimpleNamespace(db_path=db_manager.path),
        get_guild=lambda gid: guild if gid == guild.id else None,
        get_channel=lambda cid: ch if cid == ch.id else None,
    )
    player = GuildPlayer(bot, guild.id)  # type: ignore[arg-type]
    player.play_soundboard_clip = AsyncMock()  # type: ignore[method-assign]
    bot.players = SimpleNamespace(
        for_interaction=lambda interaction: player,
        for_voice=lambda gid, cid: player,
        get=lambda gid, **kw: player,
        get_existing=lambda gid, **kw: player,
        all_for_guild=lambda gid: [player],
    )
    return bot, player, guild, ch, user, other


async def test_wrapped_and_leaderboard_commands(db_manager: DatabaseManager) -> None:
    bot, _player, guild, ch, user, _ = await _env(db_manager)
    cog = SocialCog(bot)  # type: ignore[arg-type]
    inter = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await cog.wrapped_cmd.callback(
        cog,
        inter,
        SimpleNamespace(name="Last 7 Days", value="week"),
        SimpleNamespace(name="My Stats", value="me"),
    )  # type: ignore[arg-type]
    assert inter.response.deferred and inter.followup.sent
    assert inter.followup.sent[0]["file"] is not None

    inter_server = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await cog.wrapped_cmd.callback(
        cog, inter_server, None, SimpleNamespace(name="Server", value="server")
    )  # type: ignore[arg-type]
    assert inter_server.followup.sent

    # Empty leaderboards.
    for kind_val in ("listeners", "quiz"):
        empty = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
        await cog.leaderboard_cmd.callback(cog, empty, SimpleNamespace(name="X", value=kind_val))  # type: ignore[arg-type]
        assert empty.response.sent

    await bot.quiz_repo.record_result(guild_id=140, user_id=901, points_delta=100, won=True)
    await bot.history_repo.record_play(
        guild_id=140,
        user_id=901,
        track_key="k1",
        title="Song",
        url="https://example.com/1",
        artist="Artist",
        duration=100,
        provider="youtube",
    )
    for kind_val in ("listeners", "quiz"):
        full = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
        await cog.leaderboard_cmd.callback(cog, full, SimpleNamespace(name="X", value=kind_val))  # type: ignore[arg-type]
        assert "<@901>" in full.response.sent[0]["embed"].description


async def test_quiz_command_and_round_views(db_manager: DatabaseManager, monkeypatch) -> None:
    bot, _player, guild, ch, user, other = await _env(db_manager)
    cog = SocialCog(bot)  # type: ignore[arg-type]
    monkeypatch.setattr("szeckbot.cogs.social.asyncio.sleep", AsyncMock())
    question = QuizQuestion(
        prompt="Who made Song?",
        correct_answer="Artist",
        options=["Artist", "Wrong A", "Wrong B", "Wrong C"],
        correct_index=0,
    )
    game = QuizGame(guild_id=140, questions=[question])
    session = SimpleNamespace(game=game)
    bot.quiz_manager = SimpleNamespace(
        is_active=lambda gid: False,
        create_session=AsyncMock(return_value=session),
        begin_round=AsyncMock(),
        reveal_round=AsyncMock(return_value=(question, 902)),
        finish_session=AsyncMock(return_value=[(902, 100)]),
        cleanup_session=MagicMock(),
        submit_answer=AsyncMock(),
    )
    inter = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await cog.quiz_cmd.callback(cog, inter, 1)  # type: ignore[arg-type]
    assert inter.response.deferred
    assert inter.followup.sent
    assert ch.sent and "Music Trivia" in ch.sent[0]["embed"].title
    bot.quiz_manager.cleanup_session.assert_called_once_with(140)

    # Channel restricted / active quiz errors.
    await bot.settings_repo.update_settings(140, allowed_text_channel_ids="999")
    restricted = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await cog.quiz_cmd.callback(cog, restricted, 1)  # type: ignore[arg-type]
    assert "Channel" in restricted.response.sent[0]["embed"].title
    await bot.settings_repo.update_settings(140, allowed_text_channel_ids="")
    bot.quiz_manager.is_active = lambda gid: True
    active = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await cog.quiz_cmd.callback(cog, active, 1)  # type: ignore[arg-type]
    assert "Quiz Active" in active.response.sent[0]["embed"].title
    bot.quiz_manager.is_active = lambda gid: False
    bot.quiz_manager.create_session = AsyncMock(side_effect=RuntimeError("already active"))
    race = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await cog.quiz_cmd.callback(cog, race, 1)  # type: ignore[arg-type]
    assert "Quiz Active" in race.followup.sent[0]["embed"].title

    # Fallback button click flow without quiz_manager.
    fallback_view = QuizRoundView(question, game)
    button = next(c for c in fallback_view.children if isinstance(c, _QuizOptionButton))
    first = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await button.callback(first)
    assert "Correct" in first.response.sent[0]["embed"].title
    second = FakeInteraction(user=other, guild=guild, channel=ch, client=bot)
    wrong_button = next(
        c
        for c in fallback_view.children
        if isinstance(c, _QuizOptionButton) and c._idx != question.correct_index
    )
    await wrong_button.callback(second)
    assert "Incorrect" in second.response.sent[0]["embed"].title
    dup = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await button.callback(dup)
    assert "Already Answered" in dup.response.sent[0]["embed"].title

    # Manager-backed button error/correct/incorrect paths.
    manager_view = QuizRoundView(question, game, quiz_manager=bot.quiz_manager)
    mbutton = next(c for c in manager_view.children if isinstance(c, _QuizOptionButton))
    bot.quiz_manager.submit_answer = AsyncMock(
        return_value=QuizAnswerResult(
            correct=True,
            points_awarded=100,
            total_points=100,
            correct_answer="Artist",
            is_fastest=True,
        )
    )
    ok = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await mbutton.callback(ok)
    assert "Correct" in ok.response.sent[0]["embed"].title
    bot.quiz_manager.submit_answer = AsyncMock(
        return_value=QuizAnswerResult(
            correct=False,
            points_awarded=0,
            total_points=0,
            correct_answer="Artist",
            is_fastest=False,
        )
    )
    bad = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await mbutton.callback(bad)
    assert "Incorrect" in bad.response.sent[0]["embed"].title
    bot.quiz_manager.submit_answer = AsyncMock(side_effect=LookupError("closed"))
    closed = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await mbutton.callback(closed)
    assert "Round Closed" in closed.response.sent[0]["embed"].title
    bot.quiz_manager.submit_answer = AsyncMock(side_effect=ValueError("dup"))
    answered = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await mbutton.callback(answered)
    assert "Already Answered" in answered.response.sent[0]["embed"].title


async def test_privacy_commands_and_delete_confirm_view(db_manager: DatabaseManager) -> None:
    bot, _player, guild, ch, user, other = await _env(db_manager)
    cog = PrivacyCog(bot)  # type: ignore[arg-type]
    opt = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await cog.optout_cmd.callback(cog, opt, True)  # type: ignore[arg-type]
    assert (await bot.user_prefs_repo.get_preferences(user.id)).analytics_opt_out is True
    exp = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await cog.export_cmd.callback(cog, exp)  # type: ignore[arg-type]
    assert exp.response.deferred and exp.followup.sent
    delete = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await cog.delete_cmd.callback(cog, delete)  # type: ignore[arg-type]
    view = delete.response.sent[0]["view"]
    assert isinstance(view, PrivacyDeleteConfirmView)

    # Other user cannot confirm or cancel.
    wrong = FakeInteraction(user=other, guild=guild, channel=ch, client=bot)
    await view.confirm_btn.callback(wrong)  # type: ignore[arg-type]
    assert "Only the requester" in wrong.response.sent[0]["content"]
    wrong_cancel = FakeInteraction(user=other, guild=guild, channel=ch, client=bot)
    await view.cancel_btn.callback(wrong_cancel)  # type: ignore[arg-type]
    assert "Only the requesting" in wrong_cancel.response.sent[0]["embed"].description

    cancel = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await view.cancel_btn.callback(cancel)  # type: ignore[arg-type]
    assert cancel.response.edited
    # Create a fresh view for confirm.
    view2 = PrivacyDeleteConfirmView(bot, user.id)
    confirm = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await view2.confirm_btn.callback(confirm)  # type: ignore[arg-type]
    assert "Deleted" in confirm.response.edited[0]["embed"].title


def test_soundboard_helpers_and_ffprobe(tmp_path: Path) -> None:
    assert sanitize_clip_slug("My Clip!!") == "my-clip"
    assert sanitize_clip_slug("   ") == "clip"
    assert validate_soundboard_bytes("clip.mp3", 100) == ".mp3"
    with pytest.raises(ValueError):
        validate_soundboard_bytes("clip.exe", 100)
    with pytest.raises(ValueError):
        validate_soundboard_bytes("clip.mp3", 0)
    with pytest.raises(ValueError):
        validate_soundboard_bytes("clip.mp3", 10**7)

    # Generate a tiny valid WAV clip.
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(8000)
        wav.writeframes(b"\x00\x00" * 800)
    raw = buf.getvalue()
    sb_dir = tmp_path / "soundboard"
    path, dur = save_and_probe_clip_sync(sb_dir, 140, "beep", ".wav", raw)
    assert path.exists() and 0.05 < dur < 1.0
    assert probe_audio_duration_sync(path) == pytest.approx(dur, abs=0.05)
    assert verify_clip_path_sync(sb_dir, str(path)) == path.resolve()
    assert verify_clip_path_sync(sb_dir, str(tmp_path / "other.wav")) is None
    unlink_clip_sync(str(path))
    assert not path.exists()
    with pytest.raises(ValueError):
        probe_audio_duration_sync(tmp_path / "missing.wav")


async def test_soundboard_commands_end_to_end(db_manager: DatabaseManager) -> None:
    bot, _player, guild, ch, user, other = await _env(db_manager)
    await bot.settings_repo.update_settings(140, soundboard_enabled=False)
    cog = SoundboardCog(bot)  # type: ignore[arg-type]

    # Build tiny WAV upload.
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(8000)
        wav.writeframes(b"\x00\x00" * 800)
    raw = buf.getvalue()

    class _Att:
        def __init__(self, filename: str, data: bytes, size: int | None = None) -> None:
            self.filename = filename
            self.size = size if size is not None else len(data)
            self._data = data

        async def read(self) -> bytes:
            return self._data

    disabled = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await cog.add_cmd.callback(cog, disabled, "Beep", _Att("beep.wav", raw))  # type: ignore[arg-type]
    assert "Soundboard Disabled" in disabled.response.sent[0]["embed"].title

    await bot.settings_repo.update_settings(140, soundboard_enabled=True)
    bad = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await cog.add_cmd.callback(cog, bad, "Bad", _Att("bad.exe", raw))  # type: ignore[arg-type]
    assert "Upload Rejected" in bad.followup.sent[0]["embed"].title

    added = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await cog.add_cmd.callback(cog, added, "Beep", _Att("beep.wav", raw))  # type: ignore[arg-type]
    assert added.response.deferred
    assert "Soundboard Clip Added" in added.followup.sent[0]["embed"].title

    listed = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await cog.list_cmd.callback(cog, listed)  # type: ignore[arg-type]
    assert "beep" in listed.response.sent[0]["embed"].description
    ac = await cog._soundboard_clip_autocomplete(
        FakeInteraction(user=user, guild=guild, channel=ch, client=bot),
        "be",  # type: ignore[arg-type]
    )
    assert ac and ac[0].value == "beep"
    assert await cog._soundboard_clip_autocomplete(SimpleNamespace(guild=None), "") == []

    # Play success and errors.
    play = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await cog.play_cmd.callback(cog, play, "beep")  # type: ignore[arg-type]
    assert "Playing" in play.response.sent[0]["embed"].description
    missing = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await cog.play_cmd.callback(cog, missing, "nope")  # type: ignore[arg-type]
    assert "Not Found" in missing.response.sent[0]["embed"].title
    # Remove DB row but keep clip path check blank.
    clip = await bot.soundboard_repo.get_clip(140, "beep")
    assert clip is not None
    import os

    os.remove(clip.file_path)
    missing_file = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await cog.play_cmd.callback(cog, missing_file, "beep")  # type: ignore[arg-type]
    assert "Missing" in missing_file.response.sent[0]["embed"].title

    # Remove denied for other user, allowed for uploader, then missing.
    await bot.soundboard_repo.add_clip(
        guild_id=140,
        name="beep",
        file_path=str(bot.config.db_path.parent / "soundboard" / "x.wav"),
        duration_seconds=0.5,
        size_bytes=100,
        added_by=901,
    )
    denied = FakeInteraction(user=other, guild=guild, channel=ch, client=bot)
    await cog.remove_cmd.callback(cog, denied, "beep")  # type: ignore[arg-type]
    assert "Permission" in denied.response.sent[0]["embed"].title
    removed = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await cog.remove_cmd.callback(cog, removed, "beep")  # type: ignore[arg-type]
    assert "Clip Removed" in removed.response.sent[0]["embed"].title
    not_found = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await cog.remove_cmd.callback(cog, not_found, "beep")  # type: ignore[arg-type]
    assert "Not Found" in not_found.response.sent[0]["embed"].title

    empty_list = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await cog.list_cmd.callback(cog, empty_list)  # type: ignore[arg-type]
    assert "No soundboard" in empty_list.response.sent[0]["embed"].description
