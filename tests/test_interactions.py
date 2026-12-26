"""Behavior tests for Discord interaction guards, responses, and permissions."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from helpers import (
    FakeChannel,
    FakeGuild,
    FakeInteraction,
    FakeMember,
    FakeVoiceClient,
)
from szeckbot.audio.player import GuildPlayer
from szeckbot.audio.queue import QueuedTrack
from szeckbot.audio.state import PlayerState
from szeckbot.db.database import DatabaseManager
from szeckbot.db.repositories import SettingsRepository
from szeckbot.providers.models import TrackMetadata
from szeckbot.ui.player_card import MoreMenuView, NowPlayingCardView, supports_components_v2
from szeckbot.ui.views import NowPlayingView


def _track(title: str = "Song", requester_id: int = 501) -> QueuedTrack:
    return QueuedTrack(
        metadata=TrackMetadata(
            track_id=f"t-{title}",
            title=title,
            artist="Artist",
            webpage_url=f"https://example.com/{title}",
            provider="youtube",
            duration=180,
        ),
        requester_id=requester_id,
        requester_name="User",
        request_channel_id=1,
    )


async def _make_env(db_manager: DatabaseManager):
    settings_repo = SettingsRepository(db_manager)
    ch = FakeChannel(41, "Music", members=[])
    guild = FakeGuild(90, "Interaction Guild")
    guild.voice_client = FakeVoiceClient(ch)
    user = FakeMember(501, "Admin", admin=True, guild_obj=guild, voice_channel=ch)
    ch.members = [user]
    bot = SimpleNamespace(
        settings_repo=settings_repo,
        favorites_repo=SimpleNamespace(
            is_favorite=AsyncMock(return_value=False),
            add_favorite=AsyncMock(return_value=True),
            remove_favorite=AsyncMock(),
        ),
        skip_signal_repo=SimpleNamespace(
            record_dislike=AsyncMock(),
            remove_dislike=AsyncMock(return_value=True),
        ),
        user_prefs_repo=SimpleNamespace(
            get_preferences=AsyncMock(
                return_value=SimpleNamespace(preferred_lyrics_offset=0.0, locale="")
            )
        ),
        lyrics_client=SimpleNamespace(get_lyrics=AsyncMock(return_value=None)),
        http_session=object(),
        config=SimpleNamespace(public_url="http://localhost:3000", discord_client_id=""),
        refresh_now_playing_panel=AsyncMock(),
        track_task=lambda coro, **kw: getattr(coro, "close", lambda: None)(),
        get_guild=lambda gid: guild if gid == guild.id else None,
        get_channel=lambda cid: None,
    )
    player = GuildPlayer(bot, guild.id)  # type: ignore[arg-type]
    player.current = _track()
    player.state = PlayerState.PLAYING
    bot.players = SimpleNamespace(
        for_interaction=lambda interaction: player,
        for_voice=lambda gid, cid: player,
        get=lambda gid, **kw: player,
        get_existing=lambda gid, **kw: player,
        all_for_guild=lambda gid: [player],
    )
    return bot, player, guild, ch, user


async def test_now_playing_skip_previous_and_dislike_complete_interactions(
    db_manager: DatabaseManager,
) -> None:
    bot, player, guild, ch, user = await _make_env(db_manager)
    view = NowPlayingView(bot)  # type: ignore[arg-type]

    inter = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    skipped_order: list[bool] = []

    async def _skip() -> QueuedTrack:
        skipped_order.append(inter.response.is_done())
        return _track("Skipped")

    player.skip = _skip  # type: ignore[method-assign]
    await view.skip_btn.callback(inter)  # type: ignore[arg-type]
    assert skipped_order == [True]
    assert inter.response.deferred
    assert inter.followup.sent, "skip interaction must send a followup after defer"

    inter_prev = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    player.previous = AsyncMock(return_value=_track("Previous"))  # type: ignore[method-assign]
    await view.previous_btn.callback(inter_prev)  # type: ignore[arg-type]
    assert inter_prev.response.deferred
    assert inter_prev.followup.sent

    inter_dislike = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    player.skip = AsyncMock(return_value=_track("Disliked"))  # type: ignore[method-assign]
    await view.dislike_btn.callback(inter_dislike)  # type: ignore[arg-type]
    assert inter_dislike.response.deferred
    assert inter_dislike.followup.sent
    bot.skip_signal_repo.record_dislike.assert_awaited_once()
    player.skip.assert_awaited_once()


@pytest.mark.skipif(not supports_components_v2(), reason="Components V2 unavailable")
async def test_card_skip_and_previous_send_followup(
    db_manager: DatabaseManager,
) -> None:
    bot, player, guild, ch, user = await _make_env(db_manager)
    card = NowPlayingCardView(bot, player, await bot.settings_repo.get_settings(90))  # type: ignore[arg-type]

    inter = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    player.skip = AsyncMock(return_value=_track("Next"))  # type: ignore[method-assign]
    await card._on_skip(inter)  # type: ignore[arg-type]
    assert inter.response.deferred
    assert inter.followup.sent

    inter_prev = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    player.previous = AsyncMock(return_value=_track("Prev"))  # type: ignore[method-assign]
    await card._on_prev(inter_prev)  # type: ignore[arg-type]
    assert inter_prev.response.deferred
    assert inter_prev.followup.sent


@pytest.mark.skipif(not supports_components_v2(), reason="Components V2 unavailable")
async def test_automix_button_requires_manage_server_permission(
    db_manager: DatabaseManager,
) -> None:
    bot, _player, guild, ch, _ = await _make_env(db_manager)
    await bot.settings_repo.update_settings(90, dj_role_id=777)
    dj = FakeMember(601, "DJ", dj_role_id=777, guild_obj=guild, voice_channel=ch)
    ch.members = [dj]
    settings = await bot.settings_repo.get_settings(90)
    bot.settings_repo.update_settings = AsyncMock()  # type: ignore[method-assign]
    menu = MoreMenuView(bot, guild.id, settings=settings)  # type: ignore[arg-type]
    inter = FakeInteraction(user=dj, guild=guild, channel=ch, client=bot)
    await menu._on_toggle_automix(inter)  # type: ignore[arg-type]
    assert inter.response.sent
    embed = inter.response.sent[0]["embed"]
    assert "Permission" in embed.title or "Manage Server" in embed.description
    bot.settings_repo.update_settings.assert_not_awaited()
