"""Extended behavior and coverage tests for playback commands and helpers."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock

import discord
import pytest

from helpers import FakeInteraction, FakeMember
from szeckbot.audio.queue import QueuedTrack
from szeckbot.audio.state import PlayerState
from szeckbot.cogs.playback import PlaybackCog
from szeckbot.db.database import DatabaseManager
from szeckbot.providers.models import (
    Chapter,
    PlaylistResolution,
    ProviderError,
    TrackMetadata,
)
from test_playback_cog import _make_env, _track


def _meta(idx: int = 1, title: str = "Song", duration: int = 120) -> TrackMetadata:
    return TrackMetadata(
        track_id=f"t{idx}",
        title=title,
        artist="Artist",
        webpage_url=f"https://example.com/{idx}",
        provider="youtube",
        duration=duration,
        thumbnail_url="https://example.com/t.jpg",
    )


async def _full_env(db_manager: DatabaseManager):
    bot, player, guild, ch, user = await _make_env(db_manager)
    await bot.settings_repo.update_settings(80)
    bot.media_resolver = SimpleNamespace(
        resolve_query=AsyncMock(return_value=_meta(1)),
    )
    bot.direct_provider = SimpleNamespace(
        from_attachment=AsyncMock(return_value=_meta(2, "Attachment", 60))
    )
    bot.send_now_playing_panel = AsyncMock()
    player.enqueue_and_play = AsyncMock(return_value=(False, [1]))  # type: ignore[method-assign]
    return bot, player, guild, ch, user


async def test_playback_autocomplete_helpers(db_manager: DatabaseManager) -> None:
    bot, player, guild, ch, user = await _full_env(db_manager)
    cog = PlaybackCog(bot)  # type: ignore[arg-type]
    bot.history_repo.get_guild_history = AsyncMock(
        return_value=[
            SimpleNamespace(url="https://example.com/h1", title="History Song", artist="A")
        ]
    )
    bot.favorites_repo.list_favorites = AsyncMock(
        return_value=[
            SimpleNamespace(url="https://example.com/f1", title="Favorite Song", artist="B")
        ]
    )
    inter = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    choices = await cog._play_query_autocomplete(inter, "history")  # type: ignore[arg-type]
    assert choices and choices[0].value == "https://example.com/h1"
    choices2 = await cog._play_query_autocomplete(inter, "fav")  # type: ignore[arg-type]
    assert choices2 and choices2[0].value == "https://example.com/f1"
    assert await cog._play_query_autocomplete(SimpleNamespace(guild=None), "") == []

    player.current = QueuedTrack(
        metadata=TrackMetadata(
            track_id="c1",
            title="Chaptered",
            artist="A",
            webpage_url="https://example.com/c",
            provider="youtube",
            chapters=[Chapter("Intro", 0.0, 10.0), Chapter("Chorus", 65.0, 100.0)],
        ),
        requester_id=1,
        requester_name="U",
        request_channel_id=1,
    )
    seek_ac = await cog._seek_autocomplete(inter, "chorus")  # type: ignore[arg-type]
    assert seek_ac and seek_ac[0].value == "65"
    assert await cog._seek_autocomplete(SimpleNamespace(guild=None), "") == []
    player.current = None
    assert await cog._seek_autocomplete(inter, "") == []  # type: ignore[arg-type]

    player.queue.add(_track(1, title="Queue Song"))
    qac = await cog._queue_int_autocomplete(inter, "queue")  # type: ignore[arg-type]
    assert qac and qac[0].value == 1
    assert await cog._queue_int_autocomplete(SimpleNamespace(guild=None), "") == []


async def test_enqueue_source_attachment_history_and_filter_paths(
    db_manager: DatabaseManager,
) -> None:
    bot, player, guild, ch, user = await _full_env(db_manager)
    cog = PlaybackCog(bot)  # type: ignore[arg-type]
    FakeInteraction(user=user, guild=guild, channel=ch, client=bot)

    # Channel whitelist, dj-only, blocked content guards.
    await bot.settings_repo.update_settings(80, allowed_text_channel_ids="999")
    embed, started = await cog._enqueue_from_source_with_state(
        guild=guild,
        member=user,
        voice_channel=ch,
        channel_id=ch.id,
        query="song",
        attachment=None,
    )
    assert "Channel" in embed.title
    assert started is False
    await bot.settings_repo.update_settings(80, allowed_text_channel_ids="", dj_only_queue=True)
    embed, _ = await cog._enqueue_from_source_with_state(
        guild=guild, member=user, voice_channel=ch, channel_id=ch.id, query="song", attachment=None
    )
    assert "DJ-Only" in embed.title
    await bot.settings_repo.update_settings(
        80, dj_only_queue=False, blocked_words_json='["banned"]'
    )
    with pytest.raises(ValueError):
        await cog._enqueue_from_source_with_state(
            guild=guild,
            member=user,
            voice_channel=ch,
            channel_id=ch.id,
            query="banned",
            attachment=None,
        )
    await bot.settings_repo.update_settings(80, blocked_words_json="[]")

    # Attachment success.
    att = SimpleNamespace(
        id=9, filename="clip.mp3", url="https://cdn.discordapp.com/a.mp3", content_type="audio/mpeg"
    )
    embed, started = await cog._enqueue_from_source_with_state(
        guild=guild, member=user, voice_channel=ch, channel_id=ch.id, query=None, attachment=att
    )
    assert started is False and "Added" in embed.description

    # Missing input.
    embed, _ = await cog._enqueue_from_source_with_state(
        guild=guild, member=user, voice_channel=ch, channel_id=ch.id, query=None, attachment=None
    )
    assert "Missing Input" in embed.title

    # History replay.
    rec = SimpleNamespace(
        track_key="k1",
        title="Old Song",
        artist="Artist",
        url="https://example.com/old",
        provider="youtube",
        duration=120,
    )
    bot.history_repo.get_by_ids = AsyncMock(return_value=[rec, rec])
    embed, _ = await cog._enqueue_from_source_with_state(
        guild=guild, member=user, voice_channel=ch, channel_id=ch.id, query="#1 #2", attachment=None
    )
    assert "Playlist Queued" in embed.title
    bot.history_repo.get_by_ids = AsyncMock(return_value=[])
    embed, _ = await cog._enqueue_from_source_with_state(
        guild=guild, member=user, voice_channel=ch, channel_id=ch.id, query="#1", attachment=None
    )
    assert "History Track Not Found" in embed.title
    bot.provider_registry = SimpleNamespace(is_source_allowed=lambda *a, **k: False)
    bot.history_repo.get_by_ids = AsyncMock(return_value=[rec])
    embed, _ = await cog._enqueue_from_source_with_state(
        guild=guild, member=user, voice_channel=ch, channel_id=ch.id, query="#1", attachment=None
    )
    assert "Source Disabled" in embed.title
    bot.provider_registry = None

    # Playlist filtering: blocked, too long, queue limit, user limit.
    await bot.settings_repo.update_settings(
        80,
        max_track_duration=600,
        max_queue_size=10,
        max_user_queue_items=5,
        blocked_words_json='["blocked"]',
    )
    bot.media_resolver.resolve_query = AsyncMock(
        return_value=PlaylistResolution(
            title="Big List",
            webpage_url="https://example.com/list",
            tracks=[
                _meta(1, "blocked song"),
                _meta(2, "too long", 700),
                _meta(3, "fine"),
            ],
            truncated=True,
        )
    )
    embed, _ = await cog._enqueue_from_source_with_state(
        guild=guild,
        member=user,
        voice_channel=ch,
        channel_id=ch.id,
        query="playlist",
        attachment=None,
    )
    assert "Playlist Queued" in embed.title and "blocked" in embed.description
    assert "exceeded max duration" in embed.description

    # All blocked / all too long / queue full / user limit errors.
    bot.media_resolver.resolve_query = AsyncMock(
        return_value=PlaylistResolution(
            title="AllBad",
            webpage_url="https://example.com/bad",
            tracks=[_meta(1, "blocked x")],
        )
    )
    with pytest.raises(ValueError, match="moderation"):
        await cog._enqueue_from_source_with_state(
            guild=guild,
            member=user,
            voice_channel=ch,
            channel_id=ch.id,
            query="song",
            attachment=None,
        )
    bot.media_resolver.resolve_query = AsyncMock(
        return_value=PlaylistResolution(
            title="Long", webpage_url="https://example.com/long", tracks=[_meta(1, "long", 700)]
        )
    )
    embed, _ = await cog._enqueue_from_source_with_state(
        guild=guild, member=user, voice_channel=ch, channel_id=ch.id, query="long", attachment=None
    )
    assert "Track Duration Limit" in embed.title
    await bot.settings_repo.update_settings(80, blocked_words_json="[]", max_track_duration=0)
    player.queue._items.clear()
    for i in range(10):
        player.queue.add(_track(i + 100, requester_id=999))
    embed, _ = await cog._enqueue_from_source_with_state(
        guild=guild, member=user, voice_channel=ch, channel_id=ch.id, query="song", attachment=None
    )
    assert "Queue Full" in embed.title
    player.queue._items.clear()
    await bot.settings_repo.update_settings(80, max_queue_size=10, max_user_queue_items=1)
    player.queue.add(_track(1, requester_id=user.id))
    embed, _ = await cog._enqueue_from_source_with_state(
        guild=guild, member=user, voice_channel=ch, channel_id=ch.id, query="song", attachment=None
    )
    assert "Personal Queue Limit" in embed.title

    # Single started-now success with DJ bypassing limits.
    await bot.settings_repo.update_settings(80, max_user_queue_items=0, max_queue_size=10)
    admin = FakeMember(999, "Admin", admin=True, guild_obj=guild, voice_channel=ch)
    ch.members.append(admin)
    player.enqueue_and_play = AsyncMock(return_value=(True, []))  # type: ignore[method-assign]
    bot.media_resolver.resolve_query = AsyncMock(return_value=_meta(5, "Now Playing"))
    embed, started = await cog._enqueue_from_source_with_state(
        guild=guild, member=admin, voice_channel=ch, channel_id=ch.id, query="song", attachment=None
    )
    assert started is True and "Playing" in embed.title
    # Play-next path.
    embed, _ = await cog._enqueue_from_source_with_state(
        guild=guild,
        member=admin,
        voice_channel=ch,
        channel_id=ch.id,
        query="song",
        attachment=None,
        play_next=True,
    )
    assert "Added" in embed.description


async def test_play_playnext_and_enqueue_reply_paths(db_manager: DatabaseManager) -> None:
    bot, player, guild, ch, user = await _full_env(db_manager)
    cog = PlaybackCog(bot)  # type: ignore[arg-type]
    cog._enqueue_from_source_with_state = AsyncMock(  # type: ignore[method-assign]
        return_value=(SimpleNamespace(title="Now Playing", description="x"), True)
    )
    cog._send_enqueue_reply = AsyncMock()  # type: ignore[method-assign]

    inter = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await cog.play_cmd.callback(cog, inter, "song")  # type: ignore[arg-type]
    assert inter.response.deferred
    cog._send_enqueue_reply.assert_awaited_once()

    bot.cooldowns = SimpleNamespace(
        check=lambda *a, **k: SimpleNamespace(allowed=False, retry_after=1.0)
    )
    cool = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await cog.play_cmd.callback(cog, cool, "song")  # type: ignore[arg-type]
    assert "Slow Down" in cool.response.sent[0]["embed"].title
    bot.cooldowns = SimpleNamespace(check=lambda *a, **k: SimpleNamespace(allowed=True))

    cog._enqueue_from_source_with_state = AsyncMock(side_effect=ProviderError("boom"))  # type: ignore[method-assign]
    fail = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await cog.play_cmd.callback(cog, fail, "song")  # type: ignore[arg-type]
    assert "Could Not Queue" in fail.followup.sent[0]["embed"].title

    cog._enqueue_from_source_with_state = AsyncMock(  # type: ignore[method-assign]
        return_value=(SimpleNamespace(title="Added", description="x"), False)
    )
    pn = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await cog.playnext_cmd.callback(cog, pn, "song")  # type: ignore[arg-type]
    assert pn.response.deferred and cog._send_enqueue_reply.await_count >= 2
    cog._enqueue_from_source_with_state = AsyncMock(side_effect=ValueError("bad"))  # type: ignore[method-assign]
    pn_bad = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await cog.playnext_cmd.callback(cog, pn_bad, "song")  # type: ignore[arg-type]
    assert "Could Not Queue" in pn_bad.followup.sent[0]["embed"].title

    # _send_enqueue_reply paths.
    reply_cog = PlaybackCog(bot)  # type: ignore[arg-type]
    bot.send_now_playing_panel = AsyncMock()
    await bot.settings_repo.get_settings(80)
    player.current = _track(1)
    reply_inter = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await reply_cog._send_enqueue_reply(
        reply_inter,
        guild=guild,
        voice_channel=ch,
        embed=discord.Embed(title="Playing Now"),
        started_now=True,
    )
    bot.send_now_playing_panel.assert_awaited()
    playlist_embed = discord.Embed(title="Playlist Queued")
    await reply_cog._send_enqueue_reply(
        reply_inter, guild=guild, voice_channel=ch, embed=playlist_embed, started_now=True
    )
    await reply_cog._send_enqueue_reply(
        reply_inter,
        guild=guild,
        voice_channel=ch,
        embed=discord.Embed(title="Added"),
        started_now=False,
    )
    # Pinned request-channel mode skips extra panel.
    await bot.settings_repo.update_settings(
        80, request_channel_id=ch.id, now_playing_channel_id=ch.id
    )
    await reply_cog._send_enqueue_reply(
        reply_inter,
        guild=guild,
        voice_channel=ch,
        embed=discord.Embed(title="Added"),
        started_now=True,
    )


async def test_transport_commands_success_and_permission_paths(db_manager: DatabaseManager) -> None:
    bot, player, guild, ch, _user = await _full_env(db_manager)
    cog = PlaybackCog(bot)  # type: ignore[arg-type]
    admin = FakeMember(900, "Admin", admin=True, guild_obj=guild, voice_channel=ch)
    ch.members = [admin]
    player.current = _track(1, "Current", requester_id=900)
    player.state = PlayerState.PLAYING
    player.pause = AsyncMock(return_value=True)  # type: ignore[method-assign]
    player.resume = AsyncMock(return_value=True)  # type: ignore[method-assign]
    player.skip = AsyncMock(return_value=_track(1, "Skipped"))  # type: ignore[method-assign]
    player.previous = AsyncMock(return_value=_track(2, "Prev"))  # type: ignore[method-assign]
    player.stop = AsyncMock()  # type: ignore[method-assign]
    player.set_volume = AsyncMock(return_value=70)  # type: ignore[method-assign]
    player.set_loop_mode = AsyncMock(side_effect=lambda m: m)  # type: ignore[method-assign]
    player.set_autoplay = AsyncMock(return_value=True)  # type: ignore[method-assign]
    player.seek = AsyncMock(return_value=45.0)  # type: ignore[method-assign]
    player.restart = AsyncMock(return_value=True)  # type: ignore[method-assign]
    player.set_sleep_timer = AsyncMock()  # type: ignore[method-assign]
    player.jump = AsyncMock(return_value=_track(3, "Jumped"))  # type: ignore[method-assign]

    async def call(cog_method, *args, expect_response=True):
        inter = FakeInteraction(user=admin, guild=guild, channel=ch, client=bot)
        await cog_method.callback(cog, inter, *args)
        if expect_response:
            assert inter.response.sent or inter.response.deferred or inter.followup.sent
        return inter

    await call(cog.pause_cmd)
    await call(cog.resume_cmd)
    await call(cog.skip_cmd)
    await call(cog.forceskip_cmd)
    await call(cog.previous_cmd)
    await call(cog.volume_cmd, 70)
    await call(cog.loop_cmd, SimpleNamespace(value="track", name="Track"))
    await call(cog.autoplay_cmd, None)
    await call(cog.autoplay_cmd, True)
    await call(cog.seek_cmd, "45")
    await call(cog.restart_cmd)
    await call(cog.replay_cmd)
    await call(cog.stop_cmd)
    await call(cog.leave_cmd)
    await call(cog.skipto_cmd, 1)
    await call(cog.nowplaying_cmd)
    await call(cog.session_cmd)
    await call(cog.chapters_cmd)
    await call(cog.sleeptimer_cmd, 30)
    await call(cog.sleeptimer_cmd, 0)
    await call(cog.sleeptimer_cmd, None, True)
    await call(cog.grab_cmd)

    # Failure/edge branches.
    player.pause = AsyncMock(return_value=False)  # type: ignore[method-assign]
    await call(cog.pause_cmd)
    player.resume = AsyncMock(return_value=False)  # type: ignore[method-assign]
    await call(cog.resume_cmd)
    player.previous = AsyncMock(return_value=None)  # type: ignore[method-assign]
    await call(cog.previous_cmd)
    player.restart = AsyncMock(return_value=False)  # type: ignore[method-assign]
    await call(cog.restart_cmd)
    player.seek = AsyncMock(side_effect=RuntimeError("seek failed"))  # type: ignore[method-assign]
    await call(cog.seek_cmd, "45")
    player.seek = AsyncMock(return_value=10.0)  # type: ignore[method-assign]
    await call(cog.seek_cmd, "Intro")  # chapter title match below
    player.current.metadata.chapters = [Chapter("Intro", 0, 10)]
    await call(cog.seek_cmd, "Intro")
    await call(cog.seek_cmd, "not-a-time")
    player.jump = AsyncMock(side_effect=IndexError("out"))  # type: ignore[method-assign]
    await call(cog.skipto_cmd, 9)
    player.current.metadata.chapters = []
    await call(cog.chapters_cmd)
    player.current = None
    for method, args in (
        (cog.skip_cmd, ()),
        (cog.forceskip_cmd, ()),
        (cog.grab_cmd, ()),
        (cog.seek_cmd, ("10",)),
        (cog.chapters_cmd, ()),
    ):
        await call(method, *args)

    # Permission denial for non-DJ non-requester.
    listener = FakeMember(901, "Listener", guild_obj=guild, voice_channel=ch)
    other = FakeMember(902, "Other", guild_obj=guild, voice_channel=ch)
    ch.members = [listener, other]
    player.current = _track(1, "Current", requester_id=900)
    for method, args in (
        (cog.pause_cmd, ()),
        (cog.forceskip_cmd, ()),
        (cog.stop_cmd, ()),
        (cog.leave_cmd, ()),
        (cog.volume_cmd, (10,)),
        (cog.loop_cmd, (SimpleNamespace(value="off", name="Off"),)),
        (cog.autoplay_cmd, (True,)),
        (cog.restart_cmd, ()),
        (cog.skipto_cmd, (1,)),
        (cog.sleeptimer_cmd, (10,)),
    ):
        inter = FakeInteraction(user=listener, guild=guild, channel=ch, client=bot)
        await method.callback(cog, inter, *args)
        assert inter.response.sent
        assert "Permission" in inter.response.sent[0]["embed"].title

    # Vote skip flow: threshold 2 with two listeners -> recorded, second triggers.
    player.vote_skips.clear()
    player.state = PlayerState.PLAYING
    ch.members = [listener, other]
    await bot.settings_repo.update_settings(80, vote_skip_ratio=1.0)
    vote1 = FakeInteraction(user=listener, guild=guild, channel=ch, client=bot)
    await cog.skip_cmd.callback(cog, vote1)  # type: ignore[arg-type]
    assert "Vote Skip Recorded" in vote1.response.sent[0]["embed"].title
    vote2 = FakeInteraction(user=other, guild=guild, channel=ch, client=bot)
    await cog.skip_cmd.callback(cog, vote2)  # type: ignore[arg-type]
    assert "Vote Skip Passed" in vote2.followup.sent[0]["embed"].title


async def test_join_grab_and_tts_paths(db_manager: DatabaseManager) -> None:
    bot, player, guild, ch, _user = await _full_env(db_manager)
    cog = PlaybackCog(bot)  # type: ignore[arg-type]
    admin = FakeMember(900, "Admin", admin=True, guild_obj=guild, voice_channel=ch)
    ch.members = [admin]
    player.current = TrackMetadata if False else _track(1, "Chapter Song")
    player.current.metadata.chapters = [Chapter("Intro", 0, 10)]
    player.state = PlayerState.PLAYING
    player.ensure_voice_connected = AsyncMock()  # type: ignore[method-assign]

    # join success and failure.
    bot.players.for_voice = lambda gid, cid: player  # type: ignore[attr-defined]
    join = FakeInteraction(user=admin, guild=guild, channel=ch, client=bot)
    await cog.join_cmd.callback(cog, join)  # type: ignore[arg-type]
    assert join.response.deferred and join.followup.sent
    player.ensure_voice_connected = AsyncMock(side_effect=RuntimeError("no connect"))  # type: ignore[method-assign]
    join_fail = FakeInteraction(user=admin, guild=guild, channel=ch, client=bot)
    await cog.join_cmd.callback(cog, join_fail)  # type: ignore[arg-type]
    assert "Join Failed" in join_fail.followup.sent[0]["embed"].title

    # grab renders chaptered track.
    grab = FakeInteraction(user=admin, guild=guild, channel=ch, client=bot)
    await cog.grab_cmd.callback(cog, grab)  # type: ignore[arg-type]
    assert "Chapter Song" in grab.response.sent[0]["embed"].description

    # TTS disabled, empty, too long, blocked, no engine.
    tts_disabled = FakeInteraction(user=admin, guild=guild, channel=ch, client=bot)
    await cog.tts_cmd.callback(cog, tts_disabled, "hello")  # type: ignore[arg-type]
    assert "TTS Disabled" in tts_disabled.response.sent[0]["embed"].title
    await bot.settings_repo.update_settings(80, tts_enabled=True, blocked_words_json='["bad"]')
    for text, title in (
        ("   ", "Empty Message"),
        ("x" * 201, "Message Too Long"),
        ("bad word", "Message Blocked"),
    ):
        inter = FakeInteraction(user=admin, guild=guild, channel=ch, client=bot)
        await cog.tts_cmd.callback(cog, inter, text)  # type: ignore[arg-type]
        assert title in inter.response.sent[0]["embed"].title
    await bot.settings_repo.update_settings(80, blocked_words_json="[]")
    # Engine missing path.
    import shutil

    orig_which = shutil.which
    shutil.which = lambda name: None  # type: ignore[assignment]
    try:
        no_engine = FakeInteraction(user=admin, guild=guild, channel=ch, client=bot)
        await cog.tts_cmd.callback(cog, no_engine, "hello")  # type: ignore[arg-type]
        assert "TTS Engine Missing" in no_engine.response.sent[0]["embed"].title
    finally:
        shutil.which = orig_which  # type: ignore[assignment]


async def test_tts_uses_disk_cache_and_avoids_resynthesis(
    db_manager: DatabaseManager, tmp_path, monkeypatch
) -> None:
    import asyncio
    import shutil
    from pathlib import Path

    from szeckbot.audio.disk_cache import DiskAudioCache

    bot, player, guild, ch, _user = await _full_env(db_manager)
    admin = FakeMember(901, "Admin", admin=True, guild_obj=guild, voice_channel=ch)
    ch.members = [admin]
    await bot.settings_repo.update_settings(80, tts_enabled=True, blocked_words_json="[]")
    bot.disk_cache = DiskAudioCache(tmp_path / "tts-cache", max_bytes=1024 * 1024)
    player.play_soundboard_clip = AsyncMock()  # type: ignore[method-assign]
    cog = PlaybackCog(bot)  # type: ignore[arg-type]

    monkeypatch.setattr(
        shutil,
        "which",
        lambda name: "/usr/bin/espeak-ng" if name == "espeak-ng" else None,
    )
    synth_calls: list[tuple[str, ...]] = []

    class _Proc:
        returncode = 0

        async def communicate(self):
            return b"", b""

        async def wait(self):
            return 0

    async def fake_exec(*cmd, **kwargs):
        synth_calls.append(tuple(cmd))
        out = Path(cmd[cmd.index("-w") + 1])
        await asyncio.to_thread(out.write_bytes, b"RIFF" + b"\x00" * 64)
        return _Proc()

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_exec)

    first = FakeInteraction(user=admin, guild=guild, channel=ch, client=bot)
    await cog.tts_cmd.callback(cog, first, "hello cache")  # type: ignore[arg-type]
    assert first.response.deferred
    assert "TTS Played" in first.followup.sent[0]["embed"].title
    assert len(synth_calls) == 1
    first_path = player.play_soundboard_clip.await_args.args[0]
    assert await asyncio.to_thread(Path(first_path).exists)
    assert Path(first_path).parent == bot.disk_cache.root

    # Second identical request replays the cached WAV without spawning a synthesizer.
    second = FakeInteraction(user=admin, guild=guild, channel=ch, client=bot)
    await cog.tts_cmd.callback(cog, second, "hello cache")  # type: ignore[arg-type]
    assert "TTS Played" in second.followup.sent[0]["embed"].title
    assert len(synth_calls) == 1
    second_path = player.play_soundboard_clip.await_args.args[0]
    assert second_path == first_path
    leftover = await asyncio.to_thread(lambda: list(Path(tmp_path).glob("szeckbot_tts_*")))
    assert leftover == []
