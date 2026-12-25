"""Behavior and coverage tests for search, discovery, radio, and filter cogs."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from szeckbot.audio.player import GuildPlayer
from szeckbot.audio.queue import QueuedTrack
from szeckbot.audio.state import PlayerState
from szeckbot.cogs.discovery import DiscoveryCog, DiscoverRadioCog, FilterCog
from szeckbot.db.database import DatabaseManager
from szeckbot.db.repositories import SettingsRepository, UserPreferencesRepository
from szeckbot.providers.models import LyricsResult, ProviderError, TrackMetadata
from szeckbot.ui.views import SearchSelectView
from helpers import (
    FakeChannel,
    FakeGuild,
    FakeInteraction,
    FakeMember,
    FakeVoiceClient,
)


async def _make_env(
    db_manager: DatabaseManager,
) -> tuple[SimpleNamespace, GuildPlayer, FakeGuild, FakeChannel, FakeMember]:
    settings_repo = SettingsRepository(db_manager)
    prefs_repo = UserPreferencesRepository(db_manager)
    ch = FakeChannel(11, "Music", members=[])
    guild = FakeGuild(60, "Discovery Guild")
    guild.voice_client = FakeVoiceClient(ch)
    user = FakeMember(301, "Listener", guild_obj=guild, voice_channel=ch)
    ch.members = [user]
    bot = SimpleNamespace(
        settings_repo=settings_repo,
        user_prefs_repo=prefs_repo,
        history_repo=SimpleNamespace(
            get_discovery_seeds=AsyncMock(return_value=[]),
            get_recent_track_urls=AsyncMock(return_value=set()),
            get_guild_history=AsyncMock(return_value=[]),
            get_by_ids=AsyncMock(return_value=[]),
        ),
        favorites_repo=SimpleNamespace(list_favorites=AsyncMock(return_value=[])),
        filter_repo=SimpleNamespace(
            list_presets=AsyncMock(return_value=[]),
            get_preset=AsyncMock(return_value=None),
            save_preset=AsyncMock(),
            delete_preset=AsyncMock(return_value=False),
        ),
        media_resolver=SimpleNamespace(
            search_tracks=AsyncMock(return_value=[]),
            resolve_query=AsyncMock(),
            get_related_tracks=AsyncMock(return_value=[]),
            preview_metadata_link=AsyncMock(),
        ),
        lyrics_client=SimpleNamespace(
            search_candidates=AsyncMock(return_value=[]),
            get_lyrics=AsyncMock(return_value=None),
        ),
        http_session=object(),
        cooldowns=SimpleNamespace(check=lambda *a, **k: SimpleNamespace(allowed=True)),
        provider_registry=None,
        config=SimpleNamespace(
            default_search_source="youtube",
            disable_youtube=False,
            dj_llm_endpoint="",
            dj_llm_api_key="",
            dj_llm_model="",
        ),
        track_task=lambda coro, **kwargs: getattr(coro, "close", lambda: None)(),
        refresh_now_playing_panel=AsyncMock(),
        get_guild=lambda gid: guild if gid == guild.id else None,
        get_channel=lambda cid: None,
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


async def test_search_mood_and_decade_handle_empty_results_without_empty_select(
    db_manager: DatabaseManager,
) -> None:
    bot, player, guild, ch, user = await _make_env(db_manager)
    bot.media_resolver.search_tracks = AsyncMock(return_value=[])  # type: ignore[attr-defined]
    cog = DiscoveryCog(bot)  # type: ignore[arg-type]
    radio_cog = DiscoverRadioCog(bot)  # type: ignore[arg-type]

    inter = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await cog.search_cmd.callback(cog, inter, "nothing here")  # type: ignore[arg-type]
    assert inter.response.deferred
    assert inter.followup.sent
    assert inter.followup.sent[0].get("view") is None

    mood = SimpleNamespace(name="Lo-Fi", value="lofi")
    inter2 = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await radio_cog.mood_cmd.callback(radio_cog, inter2, mood)  # type: ignore[arg-type]
    assert inter2.response.deferred
    assert inter2.followup.sent
    assert inter2.followup.sent[0].get("view") is None

    decade = SimpleNamespace(name="1990s", value="1990s")
    inter3 = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await radio_cog.decade_cmd.callback(radio_cog, inter3, decade)  # type: ignore[arg-type]
    assert inter3.response.deferred
    assert inter3.followup.sent
    assert inter3.followup.sent[0].get("view") is None


async def test_search_select_enforces_channel_whitelist_before_queueing(
    db_manager: DatabaseManager,
) -> None:
    bot, player, guild, ch, user = await _make_env(db_manager)
    await bot.settings_repo.update_settings(60, allowed_text_channel_ids="999")
    result = TrackMetadata(
        track_id="t1",
        title="Allowed Song",
        artist="Artist",
        webpage_url="https://example.com/1",
        provider="youtube",
        duration=100,
    )
    player.enqueue_and_play = AsyncMock()  # type: ignore[method-assign]
    view = SearchSelectView(
        bot,  # type: ignore[arg-type]
        results=[result],
        user_id=user.id,
        guild_id=guild.id,
        channel_id=ch.id,
        bot_index=0,
    )
    inter = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await view.handle_selection(inter, ["0"])  # type: ignore[arg-type]
    assert inter.edits, "Expected a channel-restriction response"
    embed = inter.edits[-1]["embed"]
    assert "Channel" in embed.title or "restricted" in embed.description.lower()
    player.enqueue_and_play.assert_not_awaited()
