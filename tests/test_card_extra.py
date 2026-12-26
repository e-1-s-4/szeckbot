"""Behavior and coverage tests for Components V2 player card, modals, and helpers."""

from __future__ import annotations

import io
from unittest.mock import AsyncMock

import pytest

from helpers import FakeInteraction
from szeckbot.audio.filters import FILTER_PRESETS
from szeckbot.audio.state import PlayerState
from szeckbot.db.database import DatabaseManager
from szeckbot.providers.models import LyricLine, LyricsResult
from szeckbot.ui import player_card
from szeckbot.ui.player_card import (
    EffectsModal,
    EffectsPickerView,
    MoreMenuView,
    NowPlayingCardView,
    SeekModal,
    SessionRecapView,
    SleepTimerModal,
    VolumeModal,
    _format_requester,
    _format_title_link,
    _sanitize_text,
    cache_accent_color,
    dominant_accent_from_image_bytes,
    format_inline_lyrics_snippet,
    get_cached_accent_color,
    get_effect_presets_by_category,
    supports_components_v2,
    supports_modal_select,
)
from test_views_and_card import _env, _track


def test_card_helpers_and_accent_cache(tmp_path) -> None:
    assert _sanitize_text(" hi\n@everyone  ", max_len=50) == "hi @\u200beveryone"
    assert _sanitize_text("abcdef", max_len=4).endswith("…")
    assert _format_title_link("Song", "https://example.com") == "[Song](https://example.com)"
    assert _format_title_link("Song", "not-a-url") == "Song"
    assert _format_requester(0, "Auto-DJ") == "Auto-DJ"
    assert _format_requester(5, "X") == "<@5>"

    assert dominant_accent_from_image_bytes(b"") is None
    assert dominant_accent_from_image_bytes(b"not image") is None
    from PIL import Image

    img = Image.new("RGB", (64, 64), (220, 30, 40))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    color = dominant_accent_from_image_bytes(buf.getvalue())
    assert color is not None
    # All-grey image falls back to average luminance path.
    grey = Image.new("RGB", (8, 8), (128, 128, 128))
    gbuf = io.BytesIO()
    grey.save(gbuf, format="PNG")
    assert dominant_accent_from_image_bytes(gbuf.getvalue()) is not None
    # Transparent/black pixel returns default.
    black = Image.new("RGB", (4, 4), (0, 0, 0))
    bbuf = io.BytesIO()
    black.save(bbuf, format="PNG")
    assert dominant_accent_from_image_bytes(bbuf.getvalue()) == player_card.DEFAULT_ACCENT_COLOR

    for i in range(140):
        cache_accent_color(f"https://art/{i}", 0x100 + i)
    assert get_cached_accent_color("https://art/139") in range(0x100, 0x200)
    assert get_cached_accent_color(None) == player_card.DEFAULT_ACCENT_COLOR
    assert get_cached_accent_color("https://x", is_live=True) == player_card.LIVE_ACCENT_COLOR
    cache_accent_color("", 1)

    synced = LyricsResult(
        "Song",
        "Artist",
        "Album",
        200,
        "plain line",
        [LyricLine(0.0, "one"), LyricLine(5.0, "two"), LyricLine(9.0, "three")],
    )
    snippet = format_inline_lyrics_snippet(synced, 5.0)
    assert "**two**" in snippet
    paused = format_inline_lyrics_snippet(synced, 5.0, is_paused=True)
    assert "**two**" not in paused
    assert format_inline_lyrics_snippet(None, 0.0) is None
    plain = LyricsResult("Song", "Artist", None, 10, "a\nb", [])
    assert "a" in format_inline_lyrics_snippet(plain, 0.0)
    empty = LyricsResult("Song", "Artist", None, 10, "", [])
    assert format_inline_lyrics_snippet(empty, 0.0) is None
    assert supports_components_v2() in (True, False)
    assert supports_modal_select() in (True, False)
    for cat in list(player_card.EFFECT_CATEGORY_LABELS):
        assert get_effect_presets_by_category(cat)


async def test_modals_success_and_validation(db_manager: DatabaseManager, monkeypatch) -> None:
    bot, player, guild, ch, admin, other = await _env(db_manager)
    player.apply_filter = AsyncMock(return_value=FILTER_PRESETS["bassboost"])  # type: ignore[method-assign]
    player.set_volume = AsyncMock(return_value=55)  # type: ignore[method-assign]
    player.seek = AsyncMock(return_value=30.0)  # type: ignore[method-assign]
    player.set_sleep_timer = AsyncMock()  # type: ignore[method-assign]

    # EffectsModal (Label+Select path)
    em = EffectsModal(bot, 150)  # type: ignore[arg-type]
    em._select._values = ["bassboost"]
    inter = FakeInteraction(user=admin, guild=guild, channel=ch, client=bot)
    await em.on_submit(inter)  # type: ignore[arg-type]
    assert inter.response.deferred and inter.followup.sent
    em._select._values = ["unknown_effect"]
    bad = FakeInteraction(user=admin, guild=guild, channel=ch, client=bot)
    await em.on_submit(bad)  # type: ignore[arg-type]
    assert "Unknown Effect" in bad.response.sent[0]["embed"].title
    denied = FakeInteraction(user=other, guild=guild, channel=ch, client=bot)
    await em.on_submit(denied)  # type: ignore[arg-type]
    assert "Permission" in denied.response.sent[0]["embed"].title

    # VolumeModal valid/invalid/denied.
    vm = VolumeModal(bot, 150)  # type: ignore[arg-type]
    vok = FakeInteraction(user=admin, guild=guild, channel=ch, client=bot)
    await vm.on_submit(vok)  # type: ignore[arg-type]
    assert vok.response.sent
    vm.volume_input._value = "abc"
    vbad = FakeInteraction(user=admin, guild=guild, channel=ch, client=bot)
    await vm.on_submit(vbad)  # type: ignore[arg-type]
    assert "Invalid Volume" in vbad.response.sent[0]["embed"].title
    vm.volume_input._value = "500"
    vclamp = FakeInteraction(user=admin, guild=guild, channel=ch, client=bot)
    await vm.on_submit(vclamp)  # type: ignore[arg-type]
    assert "200" in vclamp.response.sent[0]["embed"].description

    # SeekModal: idle/live/invalid/success.
    sm = SeekModal(bot, 150)  # type: ignore[arg-type]
    player.current = None
    idle = FakeInteraction(user=admin, guild=guild, channel=ch, client=bot)
    await sm.on_submit(idle)  # type: ignore[arg-type]
    assert "Cannot Seek" in idle.response.sent[0]["embed"].title
    player.current = _track(1)
    player.current.metadata.is_live = True
    live = FakeInteraction(user=admin, guild=guild, channel=ch, client=bot)
    await sm.on_submit(live)  # type: ignore[arg-type]
    assert "Cannot Seek" in live.response.sent[0]["embed"].title
    player.current.metadata.is_live = False
    sm.timestamp_input._value = "bogus"
    sinv = FakeInteraction(user=admin, guild=guild, channel=ch, client=bot)
    await sm.on_submit(sinv)  # type: ignore[arg-type]
    assert "Invalid Timestamp" in sinv.response.sent[0]["embed"].title
    sm.timestamp_input._value = "30"
    sok = FakeInteraction(user=admin, guild=guild, channel=ch, client=bot)
    await sm.on_submit(sok)  # type: ignore[arg-type]
    assert sok.response.deferred and sok.followup.sent

    # SleepTimerModal choices.
    stm = SleepTimerModal(bot, 150)  # type: ignore[arg-type]
    for choice, needle in (
        ("off", "disabled"),
        ("track", "after"),
        ("30", "30 minutes"),
        ("bogus", "invalid timer"),
    ):
        stm._select._values = [choice]
        i = FakeInteraction(user=admin, guild=guild, channel=ch, client=bot)
        await stm.on_submit(i)  # type: ignore[arg-type]
        assert i.response.sent
        emb = i.response.sent[0]["embed"]
        combined = (emb.title + " " + (emb.description or "")).lower()
        assert needle in combined

    # Fallback modal paths (no modal Select support).
    monkeypatch.setattr(player_card, "supports_modal_select", lambda: False)
    em_fb = EffectsModal(bot, 150)  # type: ignore[arg-type]
    em_fb._fallback_input._value = "nightcore"
    fbi = FakeInteraction(user=admin, guild=guild, channel=ch, client=bot)
    await em_fb.on_submit(fbi)  # type: ignore[arg-type]
    assert fbi.followup.sent
    stm_fb = SleepTimerModal(bot, 150)  # type: ignore[arg-type]
    stm_fb._fallback_input._value = "15"
    fbs = FakeInteraction(user=admin, guild=guild, channel=ch, client=bot)
    await stm_fb.on_submit(fbs)  # type: ignore[arg-type]
    assert fbs.response.sent


@pytest.mark.skipif(not supports_components_v2(), reason="Components V2 unavailable")
async def test_card_layout_and_more_menu_handlers(db_manager: DatabaseManager) -> None:
    bot, player, guild, ch, admin, other = await _env(db_manager)
    settings = await bot.settings_repo.get_settings(150)
    # Build with no track / lyrics / thumbnail variants.
    player.current = None
    empty_card = NowPlayingCardView(bot, player, settings)  # type: ignore[arg-type]
    assert empty_card.children
    player.current = _track(1)
    player.current.metadata.thumbnail_url = None
    player.inline_lyrics_enabled = True
    player.inline_lyrics_result = LyricsResult("S", "A", None, 10, "plain", [])
    card = NowPlayingCardView(bot, player, settings, is_favorited=True)  # type: ignore[arg-type]
    assert card.children

    # Card handler paths.
    player.queue.shuffle = lambda: None  # type: ignore[method-assign]
    sh = FakeInteraction(user=admin, guild=guild, channel=ch, client=bot)
    await card._on_shuffle(sh)  # type: ignore[arg-type]
    assert sh.response.sent
    player.pause = AsyncMock(return_value=True)  # type: ignore[method-assign]
    inter = FakeInteraction(user=admin, guild=guild, channel=ch, client=bot)
    await card._on_pause_resume(inter)  # type: ignore[arg-type]
    assert inter.response.edited
    player.state = PlayerState.PAUSED
    player.resume = AsyncMock(return_value=True)  # type: ignore[method-assign]
    inter2 = FakeInteraction(user=admin, guild=guild, channel=ch, client=bot)
    await card._on_pause_resume(inter2)  # type: ignore[arg-type]
    assert inter2.response.edited
    player.state = PlayerState.IDLE
    inter3 = FakeInteraction(user=admin, guild=guild, channel=ch, client=bot)
    await card._on_pause_resume(inter3)  # type: ignore[arg-type]
    assert "Idle" in inter3.response.sent[0]["embed"].title
    player.state = PlayerState.PLAYING
    more = FakeInteraction(user=admin, guild=guild, channel=ch, client=bot)
    await card._on_more(more)  # type: ignore[arg-type]
    assert more.response.sent[0]["view"] is not None

    menu = MoreMenuView(bot, 150, settings=settings)  # type: ignore[arg-type]
    # Quick seek success + live blocked + permission denied.
    player.seek = AsyncMock(return_value=20.0)  # type: ignore[method-assign]
    qs = FakeInteraction(user=admin, guild=guild, channel=ch, client=bot)
    await menu._on_rewind_10(qs)  # type: ignore[arg-type]
    assert qs.response.deferred and qs.followup.sent
    qf = FakeInteraction(user=admin, guild=guild, channel=ch, client=bot)
    await menu._on_forward_10(qf)  # type: ignore[arg-type]
    assert qf.followup.sent
    qdeny = FakeInteraction(user=other, guild=guild, channel=ch, client=bot)
    await menu._quick_seek(qdeny, 10.0)  # type: ignore[arg-type]
    assert "Permission" in qdeny.response.sent[0]["embed"].title
    player.current.metadata.is_live = True
    qlive = FakeInteraction(user=admin, guild=guild, channel=ch, client=bot)
    await menu._quick_seek(qlive, 10.0)  # type: ignore[arg-type]
    assert "Cannot Seek" in qlive.response.sent[0]["embed"].title
    player.current.metadata.is_live = False
    player.current.metadata.duration = 5
    player.seek = AsyncMock(return_value=4.0)  # type: ignore[method-assign]
    qclamp = FakeInteraction(user=admin, guild=guild, channel=ch, client=bot)
    await menu._quick_seek(qclamp, 100.0)  # type: ignore[arg-type]
    assert qclamp.followup.sent
    player.current.metadata.duration = 200

    # Modal-opening handlers.
    for handler in (menu._on_seek, menu._on_sleep, menu._on_volume):
        mi = FakeInteraction(user=admin, guild=guild, channel=ch, client=bot)
        await handler(mi)  # type: ignore[arg-type]
        assert mi.response.modals

    q = FakeInteraction(user=admin, guild=guild, channel=ch, client=bot)
    await menu._on_queue(q)  # type: ignore[arg-type]
    assert q.response.sent[0]["view"] is not None

    # Toggle lyrics cached vs fetch path.
    player.inline_lyrics_enabled = False
    player.inline_lyrics_result = LyricsResult("S", "A", None, 10, "plain", [])
    player.inline_lyrics_track_id = player.current.metadata.track_id
    l1 = FakeInteraction(user=admin, guild=guild, channel=ch, client=bot)
    await menu._on_toggle_lyrics(l1)  # type: ignore[arg-type]
    assert l1.response.edited
    player.inline_lyrics_enabled = False
    player.inline_lyrics_track_id = "stale"
    l2 = FakeInteraction(user=admin, guild=guild, channel=ch, client=bot)
    await menu._on_toggle_lyrics(l2)  # type: ignore[arg-type]
    assert l2.response.deferred and l2.edits

    # Repeat / automix / autodj / notforme / effects / favorite / activity / stop.
    player.set_loop_mode = AsyncMock(return_value=player.loop_mode.next_mode())  # type: ignore[method-assign]
    rep = FakeInteraction(user=admin, guild=guild, channel=ch, client=bot)
    await menu._on_repeat(rep)  # type: ignore[arg-type]
    assert rep.response.edited
    auto = FakeInteraction(user=admin, guild=guild, channel=ch, client=bot)
    await menu._on_toggle_automix(auto)  # type: ignore[arg-type]
    assert auto.response.edited
    player.set_autoplay = AsyncMock(return_value=True)  # type: ignore[method-assign]
    adj = FakeInteraction(user=admin, guild=guild, channel=ch, client=bot)
    await menu._on_toggle_autodj(adj)  # type: ignore[arg-type]
    assert adj.response.edited
    nfm = FakeInteraction(user=admin, guild=guild, channel=ch, client=bot)
    await menu._on_not_for_me(nfm)  # type: ignore[arg-type]
    assert "Not for Me" in nfm.response.sent[0]["embed"].title
    eff = FakeInteraction(user=admin, guild=guild, channel=ch, client=bot)
    await menu._on_effects(eff)  # type: ignore[arg-type]
    assert eff.response.sent[0]["view"] is not None
    fav = FakeInteraction(user=admin, guild=guild, channel=ch, client=bot)
    await menu._on_favorite(fav)  # type: ignore[arg-type]
    assert fav.response.edited and fav.followup.sent
    bot.favorites_repo.add_favorite = AsyncMock(return_value=False)
    fav2 = FakeInteraction(user=admin, guild=guild, channel=ch, client=bot)
    await menu._on_favorite(fav2)  # type: ignore[arg-type]
    assert fav2.followup.sent

    async def _fail_after_ack() -> None:
        act_ack.response._done = True
        raise RuntimeError("no activity")

    act_ack = FakeInteraction(user=admin, guild=guild, channel=ch, client=bot)
    act_ack.response.launch_activity = _fail_after_ack  # type: ignore[method-assign]
    await menu._on_activity(act_ack)  # type: ignore[arg-type]
    assert act_ack.response.sent == []
    act_fb = FakeInteraction(user=admin, guild=guild, channel=ch, client=bot)
    await menu._on_activity(act_fb)  # type: ignore[arg-type]
    assert act_fb.response.launch_calls == 1

    player.stop = AsyncMock()  # type: ignore[method-assign]
    stop = FakeInteraction(user=admin, guild=guild, channel=ch, client=bot)
    await menu._on_stop(stop)  # type: ignore[arg-type]
    assert stop.response.deferred and stop.followup.sent

    # Effects picker tabs/reset/select/apply.
    picker = EffectsPickerView(bot, 150)  # type: ignore[arg-type]
    tab = picker._make_tab_handler("eq")
    ti = FakeInteraction(user=admin, guild=guild, channel=ch, client=bot)
    await tab(ti)  # type: ignore[arg-type]
    assert ti.response.edited and picker.category == "eq"
    player.apply_filter = AsyncMock(return_value=FILTER_PRESETS["off"])  # type: ignore[method-assign]
    ri = FakeInteraction(user=admin, guild=guild, channel=ch, client=bot)
    await picker._on_reset(ri)  # type: ignore[arg-type]
    assert ri.response.deferred
    si = FakeInteraction(user=admin, guild=guild, channel=ch, client=bot)
    await picker._on_select_preset(si, ["bassboost"])  # type: ignore[arg-type]
    assert si.response.deferred
    unknown = FakeInteraction(user=admin, guild=guild, channel=ch, client=bot)
    await picker._apply_key(unknown, "bogus")  # type: ignore[arg-type]
    assert "Unknown Effect" in unknown.response.sent[0]["embed"].title
    denied = FakeInteraction(user=other, guild=guild, channel=ch, client=bot)
    await picker._apply_key(denied, "off")  # type: ignore[arg-type]
    assert denied.response.sent

    # Session recap variants.
    recap = SessionRecapView(
        bot,  # type: ignore[arg-type]
        tracks_played=2,
        last_title="Song",
        reason="Playback ended",
        entries=[
            {"title": "A", "duration": 120, "status": "played"},
            {"title": "B", "duration": 90, "status": "skipped"},
        ],
        skipped_count=1,
        listener_count=2,
        duration_seconds=210,
    )
    assert recap.children
    recap2 = SessionRecapView(bot, last_title="Only Title")  # type: ignore[arg-type]
    assert recap2.children
    recap3 = SessionRecapView(bot)  # type: ignore[arg-type]
    assert recap3.children
