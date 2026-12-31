"""Behavior and coverage tests for Discord views, player card, modals, and helpers."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import discord

from helpers import (
    FakeChannel,
    FakeGuild,
    FakeInteraction,
    FakeMember,
    FakeResponseMessage,
    FakeVoiceClient,
)
from szeckbot.audio.filters import FILTER_PRESETS
from szeckbot.audio.player import GuildPlayer
from szeckbot.audio.queue import QueuedTrack
from szeckbot.audio.state import PlayerState
from szeckbot.db.database import DatabaseManager
from szeckbot.db.repositories import SettingsRepository
from szeckbot.providers.models import Chapter, LyricLine, LyricsResult, TrackMetadata
from szeckbot.ui.views import (
    DEFAULT_NP_CONTROLS,
    HelpView,
    LyricsView,
    NowPlayingView,
    QueuePaginationView,
    SearchSelectView,
    _QueueJumpModal,
    parse_np_controls,
)


def _track(idx: int = 1, title: str = "Song", requester_id: int = 501) -> QueuedTrack:
    return QueuedTrack(
        metadata=TrackMetadata(
            track_id=f"t{idx}",
            title=title,
            artist="Artist",
            webpage_url=f"https://example.com/{idx}",
            provider="youtube",
            duration=200,
            thumbnail_url="https://example.com/art.jpg",
            chapters=[Chapter("Intro", 0, 20), Chapter("Chorus", 60, 120)],
        ),
        requester_id=requester_id,
        requester_name="User",
        request_channel_id=1,
    )


async def _env(db_manager: DatabaseManager):
    settings_repo = SettingsRepository(db_manager)
    ch = FakeChannel(71, "Music", members=[])
    guild = FakeGuild(150, "Card Guild")
    guild.voice_client = FakeVoiceClient(ch)
    admin = FakeMember(501, "Admin", admin=True, guild_obj=guild, voice_channel=ch)
    other = FakeMember(502, "Other", guild_obj=guild, voice_channel=ch)
    ch.members = [admin, other]
    favorites = SimpleNamespace(
        is_favorite=AsyncMock(return_value=False),
        add_favorite=AsyncMock(return_value=True),
        remove_favorite=AsyncMock(return_value=True),
    )
    skip_repo = SimpleNamespace(
        record_dislike=AsyncMock(),
        remove_dislike=AsyncMock(return_value=True),
        list_dislikes=AsyncMock(return_value=[]),
    )
    bot = SimpleNamespace(
        settings_repo=settings_repo,
        favorites_repo=favorites,
        skip_signal_repo=skip_repo,
        user_prefs_repo=SimpleNamespace(
            get_preferences=AsyncMock(
                return_value=SimpleNamespace(preferred_lyrics_offset=0.0, locale="")
            )
        ),
        lyrics_client=SimpleNamespace(
            get_lyrics=AsyncMock(return_value=None),
            search_candidates=AsyncMock(return_value=[]),
        ),
        http_session=object(),
        config=SimpleNamespace(
            public_url="http://localhost:3000",
            discord_client_id="123",
            audio_backend="ffmpeg",
            sponsorblock_enabled=False,
        ),
        application_id=None,
        refresh_now_playing_panel=AsyncMock(),
        track_task=lambda coro, **kw: getattr(coro, "close", lambda: None)(),
        get_guild=lambda gid: guild if gid == guild.id else None,
        get_channel=lambda cid: ch if cid == ch.id else None,
    )
    player = GuildPlayer(bot, guild.id)  # type: ignore[arg-type]
    player.current = _track(1)
    player.state = PlayerState.PLAYING
    player.set_started_now = None
    player.queue.add_many([_track(2, "Next"), _track(3, "Third")])
    bot.players = SimpleNamespace(
        for_interaction=lambda interaction: player,
        for_voice=lambda gid, cid: player,
        get=lambda gid, **kw: player,
        get_existing=lambda gid, **kw: player,
        all_for_guild=lambda gid: [player],
    )
    return bot, player, guild, ch, admin, other


async def test_now_playing_view_sync_and_controls(db_manager: DatabaseManager) -> None:
    bot, player, guild, ch, admin, other = await _env(db_manager)
    view = NowPlayingView(bot)  # type: ignore[arg-type]

    # Parse controls covers aliases, invalid entries, empty default.
    assert parse_np_controls("") == list(DEFAULT_NP_CONTROLS)
    assert parse_np_controls("play,next,vol+,bogus") == ["pause_resume", "skip", "vol_up"]
    assert parse_np_controls("bogus") == list(DEFAULT_NP_CONTROLS)

    settings = await bot.settings_repo.get_settings(150)
    view.sync_for_player(player, settings, is_favorited=True)
    assert view.pause_resume_btn.label == "Pause"
    assert view.favorite_btn.style == discord.ButtonStyle.success
    player.state = PlayerState.PAUSED
    view.sync_for_player(player, settings)
    assert view.pause_resume_btn.label == "Resume"
    player.state = PlayerState.IDLE
    view.sync_for_player(player, settings)
    assert view.pause_resume_btn.disabled
    player.state = PlayerState.PLAYING
    player.loop_mode = player.loop_mode.next_mode()
    view.sync_for_player(player, settings)
    assert "Loop" in view.loop_btn.label
    player.loop_mode = player.loop_mode.next_mode()
    view.sync_for_player(player, settings)
    assert "Queue" in view.loop_btn.label
    player.autoplay = True
    player.filter_profile = FILTER_PRESETS["nightcore"]
    view.sync_for_player(player, settings)
    assert "On" in view.autoplay_btn.label
    assert "Nightcore" in (view.filter_select.placeholder or "")

    # Custom controls include filter select and stay within Discord row limits.
    all_controls = ",".join(DEFAULT_NP_CONTROLS)
    view.apply_custom_controls(all_controls)
    assert len(view.children) == len(DEFAULT_NP_CONTROLS)
    view.apply_custom_controls("prev,skip,filters,pause_resume")
    ids = [getattr(c, "custom_id", None) for c in view.children]
    assert "szeckbot:np:prev" in ids and "szeckbot:np:filter_select" in ids

    # Admin transport callbacks.
    player.previous = AsyncMock(return_value=_track(0, "Prev"))  # type: ignore[method-assign]
    inter = FakeInteraction(user=admin, guild=guild, channel=ch, client=bot)
    await view.previous_btn.callback(inter)  # type: ignore[arg-type]
    assert inter.followup.sent

    player.pause = AsyncMock(return_value=True)  # type: ignore[method-assign]
    inter2 = FakeInteraction(user=admin, guild=guild, channel=ch, client=bot)
    await view.pause_resume_btn.callback(inter2)  # type: ignore[arg-type]
    assert inter2.response.edited
    player.pause = AsyncMock(return_value=False)  # type: ignore[method-assign]
    inter3 = FakeInteraction(user=admin, guild=guild, channel=ch, client=bot)
    await view.pause_resume_btn.callback(inter3)  # type: ignore[arg-type]
    assert "Not Playing" in inter3.response.sent[0]["embed"].title
    player.state = PlayerState.PAUSED
    player.resume = AsyncMock(return_value=True)  # type: ignore[method-assign]
    inter4 = FakeInteraction(user=admin, guild=guild, channel=ch, client=bot)
    await view.pause_resume_btn.callback(inter4)  # type: ignore[arg-type]
    assert inter4.response.edited
    player.state = PlayerState.IDLE
    inter5 = FakeInteraction(user=admin, guild=guild, channel=ch, client=bot)
    await view.pause_resume_btn.callback(inter5)  # type: ignore[arg-type]
    assert "Idle" in inter5.response.sent[0]["embed"].title
    player.state = PlayerState.PLAYING

    player.set_loop_mode = AsyncMock(return_value=player.loop_mode.next_mode())  # type: ignore[method-assign]
    inter6 = FakeInteraction(user=admin, guild=guild, channel=ch, client=bot)
    await view.loop_btn.callback(inter6)  # type: ignore[arg-type]
    assert inter6.response.edited and inter6.followup.sent

    player.queue.shuffle = MagicMock()  # type: ignore[method-assign]
    inter7 = FakeInteraction(user=admin, guild=guild, channel=ch, client=bot)
    await view.shuffle_btn.callback(inter7)  # type: ignore[arg-type]
    assert inter7.response.edited

    player.set_volume = AsyncMock(side_effect=lambda v: v)  # type: ignore[method-assign]
    inter8 = FakeInteraction(user=admin, guild=guild, channel=ch, client=bot)
    await view.vol_up_btn.callback(inter8)  # type: ignore[arg-type]
    assert inter8.response.edited
    player.set_autoplay = AsyncMock(return_value=False)  # type: ignore[method-assign]
    inter9 = FakeInteraction(user=admin, guild=guild, channel=ch, client=bot)
    await view.autoplay_btn.callback(inter9)  # type: ignore[arg-type]
    assert inter9.response.edited

    player.seek = AsyncMock(return_value=10.0)  # type: ignore[method-assign]
    inter10 = FakeInteraction(user=admin, guild=guild, channel=ch, client=bot)
    await view.seek_fwd_btn.callback(inter10)  # type: ignore[arg-type]
    assert inter10.response.deferred
    live = _track(4, "Live")
    live.metadata.is_live = True
    player.current = live
    inter11 = FakeInteraction(user=admin, guild=guild, channel=ch, client=bot)
    await view.seek_back_btn.callback(inter11)  # type: ignore[arg-type]
    assert "Live Stream" in inter11.response.sent[0]["embed"].title
    player.current = _track(1)

    inter12 = FakeInteraction(user=admin, guild=guild, channel=ch, client=bot)
    await view.queue_btn.callback(inter12)  # type: ignore[arg-type]
    assert inter12.response.sent[0]["view"] is not None

    bot.favorites_repo.add_favorite = AsyncMock(return_value=True)
    inter13 = FakeInteraction(user=admin, guild=guild, channel=ch, client=bot)
    await view.favorite_btn.callback(inter13)  # type: ignore[arg-type]
    assert "Added" in inter13.response.sent[0]["embed"].title
    bot.favorites_repo.add_favorite = AsyncMock(return_value=False)
    inter14 = FakeInteraction(user=admin, guild=guild, channel=ch, client=bot)
    await view.favorite_btn.callback(inter14)  # type: ignore[arg-type]
    assert "Removed" in inter14.response.sent[0]["embed"].title

    # Lyrics button not found then found.
    bot.lyrics_client.get_lyrics = AsyncMock(return_value=None)  # type: ignore[attr-defined]
    inter15 = FakeInteraction(user=admin, guild=guild, channel=ch, client=bot)
    await view.lyrics_btn.callback(inter15)  # type: ignore[arg-type]
    assert "Lyrics Not Found" in inter15.followup.sent[0]["embed"].title
    lyrics = LyricsResult(
        track_name="Song",
        artist_name="Artist",
        album_name="Album",
        duration=200,
        plain_lyrics="plain",
        synced_lyrics=[LyricLine(0.0, "line")],
    )
    bot.lyrics_client.get_lyrics = AsyncMock(return_value=lyrics)  # type: ignore[attr-defined]
    bot.lyrics_client.search_candidates = AsyncMock(return_value=[lyrics])  # type: ignore[attr-defined]
    inter16 = FakeInteraction(user=admin, guild=guild, channel=ch, client=bot)
    await view.lyrics_btn.callback(inter16)  # type: ignore[arg-type]
    assert inter16.followup.sent[0]["view"] is not None

    # Filter select success and effects picker classic/cv2.
    view.filter_select._values = ["nightcore"]
    player.apply_filter = AsyncMock(return_value=FILTER_PRESETS["nightcore"])  # type: ignore[method-assign]
    inter17 = FakeInteraction(user=admin, guild=guild, channel=ch, client=bot)
    await view.filter_select.callback(inter17)  # type: ignore[arg-type]
    assert inter17.followup.sent
    inter18 = FakeInteraction(user=admin, guild=guild, channel=ch, client=bot)
    await view.all_effects_btn.callback(inter18)  # type: ignore[arg-type]
    assert inter18.response.sent
    # Permission denied for other listener.
    inter19 = FakeInteraction(user=other, guild=guild, channel=ch, client=bot)
    await view.shuffle_btn.callback(inter19)  # type: ignore[arg-type]
    assert "Permission" in inter19.response.sent[0]["embed"].title
    inter20 = FakeInteraction(user=other, guild=guild, channel=ch, client=bot)
    await view.pause_resume_btn.callback(inter20)  # type: ignore[arg-type]
    assert "Permission" in inter20.response.sent[0]["embed"].title

    # Vote-skip via button: recorded then passed (deferred before atomic vote_skip).
    player.current = _track(1, requester_id=999)
    player._advance_locked = AsyncMock()  # type: ignore[method-assign]
    await bot.settings_repo.update_settings(150, vote_skip_ratio=1.0)
    player.vote_skips.clear()
    vote = FakeInteraction(user=other, guild=guild, channel=ch, client=bot)
    await view.skip_btn.callback(vote)  # type: ignore[arg-type]
    assert "Vote Skip Recorded" in vote.followup.sent[0]["embed"].title
    player.vote_skips.add(admin.id)
    passed = FakeInteraction(user=other, guild=guild, channel=ch, client=bot)
    await view.skip_btn.callback(passed)  # type: ignore[arg-type]
    assert "Vote Skip Passed" in passed.followup.sent[0]["embed"].title
    player._advance_locked.assert_awaited_once()


async def test_queue_pagination_and_jump_modal(db_manager: DatabaseManager) -> None:
    bot, player, guild, ch, admin, other = await _env(db_manager)
    view = QueuePaginationView(bot, 150, page=1, total_pages=2)  # type: ignore[arg-type]
    assert view.prev_page.disabled and not view.next_page.disabled
    inter = FakeInteraction(user=admin, guild=guild, channel=ch, client=bot)
    await view.next_page.callback(inter)  # type: ignore[arg-type]
    assert inter.response.edited
    inter2 = FakeInteraction(user=admin, guild=guild, channel=ch, client=bot)
    await view.prev_page.callback(inter2)  # type: ignore[arg-type]
    assert inter2.response.edited
    inter3 = FakeInteraction(user=admin, guild=guild, channel=ch, client=bot)
    await view.refresh_btn.callback(inter3)  # type: ignore[arg-type]
    assert inter3.response.edited

    player.queue.shuffle = MagicMock()  # type: ignore[method-assign]
    sh = FakeInteraction(user=admin, guild=guild, channel=ch, client=bot)
    await view.shuffle_btn.callback(sh)  # type: ignore[arg-type]
    assert sh.response.edited
    rv = FakeInteraction(user=admin, guild=guild, channel=ch, client=bot)
    await view.reverse_btn.callback(rv)  # type: ignore[arg-type]
    assert rv.response.edited
    assert not view.jump_btn.disabled
    jm = FakeInteraction(user=admin, guild=guild, channel=ch, client=bot)
    await view.jump_btn.callback(jm)  # type: ignore[arg-type]
    modal = jm.response.modals[0]
    assert isinstance(modal, _QueueJumpModal)
    # Modal validation errors.
    modal.position_input._value = "abc"
    mi = FakeInteraction(user=admin, guild=guild, channel=ch, client=bot)
    await modal.on_submit(mi)  # type: ignore[arg-type]
    assert "Invalid Position" in mi.response.sent[0]["embed"].title
    modal.position_input._value = "1"
    modal.target_input._value = "bad"
    mi2 = FakeInteraction(user=admin, guild=guild, channel=ch, client=bot)
    await modal.on_submit(mi2)  # type: ignore[arg-type]
    assert "Invalid Destination" in mi2.response.sent[0]["embed"].title
    modal.target_input._value = "2"
    mi3 = FakeInteraction(user=admin, guild=guild, channel=ch, client=bot)
    await modal.on_submit(mi3)  # type: ignore[arg-type]
    assert "Track Moved" in mi3.response.sent[0]["embed"].title
    modal.position_input._value = "99"
    modal.target_input._value = ""
    mi4 = FakeInteraction(user=admin, guild=guild, channel=ch, client=bot)
    await modal.on_submit(mi4)  # type: ignore[arg-type]
    assert "Out of Range" in mi4.response.sent[0]["embed"].title
    player.jump = AsyncMock(return_value=_track(2, "Jumped"))  # type: ignore[method-assign]
    modal.position_input._value = "1"
    mi5 = FakeInteraction(user=admin, guild=guild, channel=ch, client=bot)
    await modal.on_submit(mi5)  # type: ignore[arg-type]
    assert mi5.response.deferred and mi5.followup.sent
    player.jump = AsyncMock(side_effect=IndexError("gone"))  # type: ignore[method-assign]
    mi6 = FakeInteraction(user=admin, guild=guild, channel=ch, client=bot)
    await modal.on_submit(mi6)  # type: ignore[arg-type]
    assert "Out of Range" in mi6.followup.sent[0]["embed"].title

    # Clear and undo buttons.
    cl = FakeInteraction(user=admin, guild=guild, channel=ch, client=bot)
    await view.clear_btn.callback(cl)  # type: ignore[arg-type]
    assert cl.response.edited and cl.followup.sent
    un = FakeInteraction(user=admin, guild=guild, channel=ch, client=bot)
    await view.undo_btn.callback(un)  # type: ignore[arg-type]
    assert un.response.edited and un.followup.sent
    player.queue._undo_stack.clear()
    un2 = FakeInteraction(user=admin, guild=guild, channel=ch, client=bot)
    await view.undo_btn.callback(un2)  # type: ignore[arg-type]
    assert "Nothing to Undo" in un2.response.sent[0]["embed"].title
    # Non-admin non-requester denied for destructive buttons.
    for btn in (view.shuffle_btn, view.reverse_btn, view.jump_btn, view.clear_btn, view.undo_btn):
        denied = FakeInteraction(user=other, guild=guild, channel=ch, client=bot)
        await btn.callback(denied)  # type: ignore[arg-type]
        assert denied.response.sent
    # Empty queue disabled states.
    player.queue._items.clear()
    view._sync_buttons()
    assert view.shuffle_btn.disabled and view.clear_btn.disabled


async def test_search_view_lyrics_view_and_help_view(db_manager: DatabaseManager) -> None:
    bot, player, guild, ch, admin, other = await _env(db_manager)
    await bot.settings_repo.update_settings(150)
    result = TrackMetadata(
        track_id="s1",
        title="Result",
        artist="Artist",
        webpage_url="https://example.com/s1",
        provider="youtube",
        duration=100,
    )
    view = SearchSelectView(
        bot,
        results=[result],
        user_id=admin.id,
        guild_id=150,
        channel_id=ch.id,  # type: ignore[arg-type]
    )
    wrong = FakeInteraction(user=other, guild=guild, channel=ch, client=bot)
    await view.handle_selection(wrong, ["0"])  # type: ignore[arg-type]
    assert "Not Your Search" in wrong.response.sent[0]["embed"].title
    cancel_wrong = FakeInteraction(user=other, guild=guild, channel=ch, client=bot)
    await view.cancel_btn.callback(cancel_wrong)  # type: ignore[arg-type]
    assert "Not Your Search" in cancel_wrong.response.sent[0]["embed"].title
    cancel_ok = FakeInteraction(user=admin, guild=guild, channel=ch, client=bot)
    await view.cancel_btn.callback(cancel_ok)  # type: ignore[arg-type]
    assert cancel_ok.response.edited

    player.enqueue_and_play = AsyncMock(return_value=(False, [1]))  # type: ignore[method-assign]
    ok = FakeInteraction(user=admin, guild=guild, channel=ch, client=bot)
    await view.handle_selection(ok, ["0"])  # type: ignore[arg-type]
    assert ok.edits and "Queued" in ok.edits[0]["embed"].title
    bad_values = FakeInteraction(user=admin, guild=guild, channel=ch, client=bot)
    await view.handle_selection(bad_values, ["99"])  # type: ignore[arg-type]
    assert "No Selection" in bad_values.followup.sent[0]["embed"].title
    await bot.settings_repo.update_settings(150, dj_only_queue=True)
    listener_view = SearchSelectView(
        bot,
        results=[result],
        user_id=other.id,
        guild_id=150,
        channel_id=ch.id,  # type: ignore[arg-type]
    )
    dj = FakeInteraction(user=other, guild=guild, channel=ch, client=bot)
    await listener_view.handle_selection(dj, ["0"])  # type: ignore[arg-type]
    assert "DJ Mode" in dj.edits[0]["embed"].title
    view.message = FakeResponseMessage(ch)
    await view.on_timeout()
    assert view.message.edits

    # LyricsView interactions.
    synced = LyricsResult(
        track_name="Song",
        artist_name="Artist",
        album_name="Album",
        duration=200,
        plain_lyrics="plain line one\nplain line two",
        synced_lyrics=[LyricLine(0.0, "line one"), LyricLine(50.0, "line two")],
    )
    lyrics_view = LyricsView(
        bot,  # type: ignore[arg-type]
        guild_id=150,
        track_id="t1",
        result=synced,
        total_pages=2,
        synced=True,
        candidates=[synced],
    )
    assert not lyrics_view.toggle_mode.disabled
    lv_next = FakeInteraction(user=admin, guild=guild, channel=ch, client=bot)
    await lyrics_view.toggle_mode.callback(lv_next)  # type: ignore[arg-type]
    assert lv_next.response.edited
    lv_prev = FakeInteraction(user=admin, guild=guild, channel=ch, client=bot)
    await lyrics_view.next_page.callback(lv_prev)  # type: ignore[arg-type]
    assert lv_prev.response.edited
    lv_prev2 = FakeInteraction(user=admin, guild=guild, channel=ch, client=bot)
    await lyrics_view.prev_page.callback(lv_prev2)  # type: ignore[arg-type]
    assert lv_prev2.response.edited
    lv_toggle = FakeInteraction(user=admin, guild=guild, channel=ch, client=bot)
    await lyrics_view.toggle_mode.callback(lv_toggle)  # type: ignore[arg-type]
    assert lv_toggle.response.edited
    lv_back = FakeInteraction(user=admin, guild=guild, channel=ch, client=bot)
    await lyrics_view.offset_back.callback(lv_back)  # type: ignore[arg-type]
    assert lyrics_view.offset_seconds == -1.0
    lv_fwd = FakeInteraction(user=admin, guild=guild, channel=ch, client=bot)
    await lyrics_view.offset_fwd.callback(lv_fwd)  # type: ignore[arg-type]
    lv_reset = FakeInteraction(user=admin, guild=guild, channel=ch, client=bot)
    await lyrics_view.offset_reset.callback(lv_reset)  # type: ignore[arg-type]
    assert lyrics_view.offset_seconds == 0.0
    lyrics_view.candidates = [synced, LyricsResult("Other", "B", None, 10, "plain", [])]
    lv_alt = FakeInteraction(user=admin, guild=guild, channel=ch, client=bot)
    await lyrics_view.alt_match_btn.callback(lv_alt)  # type: ignore[arg-type]
    assert lyrics_view.candidate_idx == 1
    await lyrics_view.on_timeout()

    # HelpView embed and select.
    help_view = HelpView()
    embed = help_view.build_embed("queue")
    assert "Queue Management" in embed.title
    assert help_view.build_embed("missing").title
    select = help_view.children[0]
    select._values = ["audio"]
    hi = FakeInteraction(user=admin, guild=guild, channel=ch, client=bot)
    await select.callback(hi)
    assert hi.response.edited
