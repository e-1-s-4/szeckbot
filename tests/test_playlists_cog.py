"""Behavior and coverage tests for playlists, favorites, and history commands."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock

from helpers import (
    FakeChannel,
    FakeGuild,
    FakeInteraction,
    FakeMember,
    FakeVoiceClient,
)
from szeckbot.audio.player import GuildPlayer
from szeckbot.audio.queue import QueuedTrack
from szeckbot.cogs.playlists import (
    FavoritesCog,
    HistoryCog,
    HistoryReplayView,
    PlaylistCog,
    _HistoryReplaySelect,
)
from szeckbot.db.database import DatabaseManager
from szeckbot.db.repositories import (
    FavoritesRepository,
    HistoryRepository,
    PlaylistRepository,
    SettingsRepository,
    UserPreferencesRepository,
)
from szeckbot.providers.models import (
    PlaylistResolution,
    ProviderError,
    TrackMetadata,
)


def _meta(idx: int = 1, title: str = "Song") -> TrackMetadata:
    return TrackMetadata(
        track_id=f"t{idx}",
        title=title,
        artist="Artist",
        webpage_url=f"https://example.com/{idx}",
        provider="youtube",
        duration=120,
        thumbnail_url="https://example.com/thumb.jpg",
    )


def _qt(idx: int = 1, title: str = "Song", requester_id: int = 801) -> QueuedTrack:
    return QueuedTrack(
        metadata=_meta(idx, title),
        requester_id=requester_id,
        requester_name="User",
        request_channel_id=1,
    )


async def _env(db_manager: DatabaseManager):
    settings_repo = SettingsRepository(db_manager)
    prefs_repo = UserPreferencesRepository(db_manager)
    playlist_repo = PlaylistRepository(db_manager)
    favorites_repo = FavoritesRepository(db_manager)
    history_repo = HistoryRepository(db_manager)
    ch = FakeChannel(51, "Music", members=[])
    guild = FakeGuild(130, "Playlist Guild")
    guild.voice_client = FakeVoiceClient(ch)
    user = FakeMember(801, "User", guild_obj=guild, voice_channel=ch)
    other = FakeMember(802, "Other", guild_obj=guild, voice_channel=ch)
    ch.members = [user, other]
    bot = SimpleNamespace(
        settings_repo=settings_repo,
        user_prefs_repo=prefs_repo,
        playlist_repo=playlist_repo,
        favorites_repo=favorites_repo,
        history_repo=history_repo,
        cooldowns=SimpleNamespace(check=lambda *a, **k: SimpleNamespace(allowed=True)),
        media_resolver=SimpleNamespace(
            resolve_query=AsyncMock(return_value=_meta(1)),
        ),
        provider_registry=None,
        track_task=lambda coro, **kw: getattr(coro, "close", lambda: None)(),
        refresh_now_playing_panel=AsyncMock(),
        send_now_playing_panel=AsyncMock(),
        get_guild=lambda gid: guild if gid == guild.id else None,
        get_channel=lambda cid: None,
    )
    player = GuildPlayer(bot, guild.id)  # type: ignore[arg-type]
    player.enqueue_and_play = AsyncMock(return_value=(False, [2]))  # type: ignore[method-assign]
    bot.players = SimpleNamespace(
        for_interaction=lambda interaction: player,
        for_voice=lambda gid, cid: player,
        get=lambda gid, **kw: player,
        get_existing=lambda gid, **kw: player,
        all_for_guild=lambda gid: [player],
    )
    return bot, player, guild, ch, user, other


def _inter(user, guild, ch, bot) -> FakeInteraction:
    return FakeInteraction(user=user, guild=guild, channel=ch, client=bot)


async def test_playlist_crud_visibility_votes_share_join_export(
    db_manager: DatabaseManager,
) -> None:
    bot, _player, guild, ch, user, other = await _env(db_manager)
    cog = PlaylistCog(bot)  # type: ignore[arg-type]

    empty = _inter(user, guild, ch, bot)
    await cog.list_cmd.callback(cog, empty)  # type: ignore[arg-type]
    assert "No playlists" in empty.response.sent[0]["embed"].description

    created = _inter(user, guild, ch, bot)
    await cog.create_cmd.callback(cog, created, "Road Trip", SimpleNamespace(value="shared"))  # type: ignore[arg-type]
    assert "Playlist Created" in created.response.sent[0]["embed"].title
    dup = _inter(user, guild, ch, bot)
    await cog.create_cmd.callback(cog, dup, "road trip", None)  # type: ignore[arg-type]
    assert "Could Not Create" in dup.response.sent[0]["embed"].title

    ac = await cog._playlist_name_autocomplete(
        _inter(user, guild, ch, bot),
        "road",  # type: ignore[arg-type]
    )
    assert ac and ac[0].value == "Road Trip"
    assert await cog._playlist_name_autocomplete(SimpleNamespace(guild=None), "") == []

    listed = _inter(user, guild, ch, bot)
    await cog.list_cmd.callback(cog, listed)  # type: ignore[arg-type]
    assert "Road Trip" in listed.response.sent[0]["embed"].description

    missing = _inter(user, guild, ch, bot)
    await cog.view_cmd.callback(cog, missing, "Missing")  # type: ignore[arg-type]
    assert "Not Found" in missing.response.sent[0]["embed"].title
    empty_view = _inter(user, guild, ch, bot)
    await cog.view_cmd.callback(cog, empty_view, "Road Trip")  # type: ignore[arg-type]
    assert "empty" in empty_view.response.sent[0]["embed"].description.lower()

    # Add item via resolver.
    added = _inter(user, guild, ch, bot)
    await cog.add_cmd.callback(cog, added, "Road Trip", "some song")  # type: ignore[arg-type]
    assert added.response.deferred
    assert "Added" in added.followup.sent[0]["embed"].description

    # Two-item playlist view + move/remove + rename/visibility + vote/export/share/join.
    pl = await bot.playlist_repo.get_accessible_playlist(130, 801, "Road Trip")
    await bot.playlist_repo.add_items(
        pl.id,
        801,
        [
            __import__("szeckbot.db.repositories", fromlist=["TrackInput"]).TrackInput(
                title="Second", url="https://example.com/2", artist="A"
            )
        ],
    )
    view = _inter(user, guild, ch, bot)
    await cog.view_cmd.callback(cog, view, "Road Trip")  # type: ignore[arg-type]
    assert "Second" in view.response.sent[0]["embed"].description

    moved = _inter(user, guild, ch, bot)
    await cog.move_cmd.callback(cog, moved, "Road Trip", 1, 2)  # type: ignore[arg-type]
    assert "Track Moved" in moved.response.sent[0]["embed"].title
    bad_move = _inter(user, guild, ch, bot)
    await cog.move_cmd.callback(cog, bad_move, "Road Trip", 99, 1)  # type: ignore[arg-type]
    assert "Invalid Position" in bad_move.response.sent[0]["embed"].title

    renamed = _inter(user, guild, ch, bot)
    await cog.rename_cmd.callback(cog, renamed, "Road Trip", "New Trip")  # type: ignore[arg-type]
    assert "Playlist Renamed" in renamed.response.sent[0]["embed"].title
    await bot.playlist_repo.create_playlist(130, 801, "Taken")
    bad_rename = _inter(user, guild, ch, bot)
    await cog.rename_cmd.callback(cog, bad_rename, "New Trip", "Taken")  # type: ignore[arg-type]
    assert "Rename Failed" in bad_rename.response.sent[0]["embed"].title

    vis = _inter(user, guild, ch, bot)
    await cog.visibility_cmd.callback(cog, vis, "New Trip", SimpleNamespace(value="private"))  # type: ignore[arg-type]
    assert "Visibility Updated" in vis.response.sent[0]["embed"].title

    # Non-owner edit denied.
    denied = _inter(other, guild, ch, bot)
    await cog.add_cmd.callback(cog, denied, "New Trip", "song")  # type: ignore[arg-type]
    assert "Permission" in denied.response.sent[0]["embed"].title

    vote = _inter(user, guild, ch, bot)
    await cog.vote_cmd.callback(cog, vote, "New Trip", SimpleNamespace(value=-1))  # type: ignore[arg-type]
    assert "-1" in vote.response.sent[0]["embed"].description

    exported = _inter(user, guild, ch, bot)
    await cog.export_cmd.callback(cog, exported, "New Trip")  # type: ignore[arg-type]
    assert exported.response.sent[0]["file"] is not None

    shared = _inter(user, guild, ch, bot)
    await cog.share_cmd.callback(cog, shared, "New Trip")  # type: ignore[arg-type]
    code = await bot.playlist_repo.generate_share_code(130, 801, "New Trip")
    joined = _inter(other, guild, ch, bot)
    await cog.join_cmd.callback(cog, joined, code)  # type: ignore[arg-type]
    assert "Cloned" in joined.response.sent[0]["embed"].title
    bad_join = _inter(other, guild, ch, bot)
    await cog.join_cmd.callback(cog, bad_join, "SZK-BAD")  # type: ignore[arg-type]
    assert "Invalid Code" in bad_join.response.sent[0]["embed"].title

    removed = _inter(user, guild, ch, bot)
    await cog.remove_cmd.callback(cog, removed, "New Trip", 1)  # type: ignore[arg-type]
    assert "Removed Track" in removed.response.sent[0]["embed"].title
    not_found = _inter(user, guild, ch, bot)
    await cog.remove_cmd.callback(cog, not_found, "New Trip", 99)  # type: ignore[arg-type]
    assert "Not Found" in not_found.response.sent[0]["embed"].title

    deleted = _inter(user, guild, ch, bot)
    await cog.delete_cmd.callback(cog, deleted, "New Trip")  # type: ignore[arg-type]
    assert "Deleted" in deleted.response.sent[0]["embed"].title
    delete_missing = _inter(user, guild, ch, bot)
    await cog.delete_cmd.callback(cog, delete_missing, "New Trip")  # type: ignore[arg-type]
    assert "Not Found" in delete_missing.response.sent[0]["embed"].title


async def test_playlist_add_import_save_queue_and_play_filters(
    db_manager: DatabaseManager, monkeypatch
) -> None:
    bot, player, guild, ch, user, _other = await _env(db_manager)
    await bot.settings_repo.update_settings(130)
    cog = PlaylistCog(bot)  # type: ignore[arg-type]
    await bot.playlist_repo.create_playlist(130, 801, "Mine")
    await bot.playlist_repo.get_accessible_playlist(130, 801, "Mine")

    # Add errors: channel whitelist, blocked content, provider error, all blocked.
    await bot.settings_repo.update_settings(130, allowed_text_channel_ids="999")
    restricted = _inter(user, guild, ch, bot)
    await cog.add_cmd.callback(cog, restricted, "Mine", "song")  # type: ignore[arg-type]
    assert "restricted" in restricted.response.sent[0]["embed"].description.lower()
    await bot.settings_repo.update_settings(
        130, allowed_text_channel_ids="", blocked_words_json='["banned"]'
    )
    blocked = _inter(user, guild, ch, bot)
    await cog.add_cmd.callback(cog, blocked, "Mine", "banned song")  # type: ignore[arg-type]
    assert "Moderation" in blocked.response.sent[0]["embed"].title
    bot.media_resolver.resolve_query = AsyncMock(side_effect=ProviderError("nope"))
    failed = _inter(user, guild, ch, bot)
    await cog.add_cmd.callback(cog, failed, "Mine", "song")  # type: ignore[arg-type]
    assert "Could Not Add" in failed.followup.sent[0]["embed"].title

    # Playlist resolution with one blocked and one accepted track.
    bot.media_resolver.resolve_query = AsyncMock(
        return_value=PlaylistResolution(
            title="List",
            webpage_url="https://example.com/list",
            tracks=[_meta(1, "banned"), _meta(2, "fine")],
        )
    )
    partial = _inter(user, guild, ch, bot)
    await cog.add_cmd.callback(cog, partial, "Mine", "https://example.com/list")  # type: ignore[arg-type]
    assert "skipped 1 blocked" in partial.followup.sent[0]["embed"].description

    # All blocked playlist entries.
    bot.media_resolver.resolve_query = AsyncMock(
        return_value=PlaylistResolution(
            title="Bad", webpage_url="https://example.com/bad", tracks=[_meta(3, "banned")]
        )
    )
    all_blocked = _inter(user, guild, ch, bot)
    await cog.add_cmd.callback(cog, all_blocked, "Mine", "bad")  # type: ignore[arg-type]
    assert "No resolved" in all_blocked.followup.sent[0]["embed"].description

    # Import command paths.
    await bot.settings_repo.update_settings(130, allowed_text_channel_ids="999")
    imp_restricted = _inter(user, guild, ch, bot)
    await cog.import_cmd.callback(cog, imp_restricted, "Imp", "https://example.com/x")  # type: ignore[arg-type]
    assert "restricted" in imp_restricted.response.sent[0]["embed"].description.lower()
    await bot.settings_repo.update_settings(
        130, allowed_text_channel_ids="", blocked_words_json='["blockedurl"]'
    )
    blocked_url = _inter(user, guild, ch, bot)
    await cog.import_cmd.callback(cog, blocked_url, "Imp", "blockedurl")  # type: ignore[arg-type]
    assert "Moderation" in blocked_url.response.sent[0]["embed"].title
    await bot.settings_repo.update_settings(130, blocked_words_json="[]")
    bot.media_resolver.resolve_query = AsyncMock(side_effect=ProviderError("bad import"))
    imp_fail = _inter(user, guild, ch, bot)
    await cog.import_cmd.callback(cog, imp_fail, "Imp", "query")  # type: ignore[arg-type]
    assert "Import Failed" in imp_fail.followup.sent[0]["embed"].title
    bot.media_resolver.resolve_query = AsyncMock(
        return_value=PlaylistResolution(
            title="OK", webpage_url="https://example.com/ok", tracks=[_meta(1)]
        )
    )
    imp_ok = _inter(user, guild, ch, bot)
    await cog.import_cmd.callback(cog, imp_ok, "Imp", "query")  # type: ignore[arg-type]
    assert "Imported" in imp_ok.followup.sent[0]["embed"].title

    # save-queue empty and success.
    empty_save = _inter(user, guild, ch, bot)
    await cog.save_queue_cmd.callback(cog, empty_save, "Saved", None)  # type: ignore[arg-type]
    assert "Empty Queue" in empty_save.response.sent[0]["embed"].title
    player.current = _qt(1, "Current")
    player.queue.add(_qt(2, "Next"))
    saved = _inter(user, guild, ch, bot)
    await cog.save_queue_cmd.callback(cog, saved, "Saved", SimpleNamespace(value="shared"))  # type: ignore[arg-type]
    assert "Queue Saved" in saved.response.sent[0]["embed"].title

    # Play saved playlist success and error paths.
    player.queue._items.clear()
    player.enqueue_and_play = AsyncMock(return_value=(True, []))  # type: ignore[method-assign]
    play = _inter(user, guild, ch, bot)
    await cog.play_cmd.callback(cog, play, "Mine")  # type: ignore[arg-type]
    assert play.response.deferred and play.followup.sent
    shuffle = _inter(user, guild, ch, bot)
    await cog.shuffle_cmd.callback(cog, shuffle, "Mine")  # type: ignore[arg-type]
    assert shuffle.followup.sent

    missing = _inter(user, guild, ch, bot)
    await cog.play_cmd.callback(cog, missing, "Nope")  # type: ignore[arg-type]
    assert "Not Found" in missing.response.sent[0]["embed"].title
    empty_pl = await bot.playlist_repo.create_playlist(130, 801, "EmptyOne")
    empty_play = _inter(user, guild, ch, bot)
    await cog.play_cmd.callback(cog, empty_play, empty_pl.name)  # type: ignore[arg-type]
    assert "Empty Playlist" in empty_play.response.sent[0]["embed"].title

    await bot.settings_repo.update_settings(130, dj_only_queue=True)
    dj_denied = _inter(user, guild, ch, bot)
    await cog.play_cmd.callback(cog, dj_denied, "Mine")  # type: ignore[arg-type]
    assert "DJ-Only" in dj_denied.response.sent[0]["embed"].title
    await bot.settings_repo.update_settings(130, dj_only_queue=False)

    # Blocked/duration/source filters skip all tracks.
    await bot.settings_repo.update_settings(130, max_track_duration=10)
    duration_end = _inter(user, guild, ch, bot)
    await cog.play_cmd.callback(cog, duration_end, "Mine")  # type: ignore[arg-type]
    assert "Cannot Queue" in duration_end.response.sent[0]["embed"].title
    await bot.settings_repo.update_settings(
        130, max_track_duration=0, blocked_words_json='["artist"]'
    )
    blocked_end = _inter(user, guild, ch, bot)
    await cog.play_cmd.callback(cog, blocked_end, "Mine")  # type: ignore[arg-type]
    assert "Cannot Queue" in blocked_end.response.sent[0]["embed"].title
    await bot.settings_repo.update_settings(130, blocked_words_json="[]")
    bot.provider_registry = SimpleNamespace(is_source_allowed=lambda *a, **k: False)
    source_end = _inter(user, guild, ch, bot)
    await cog.play_cmd.callback(cog, source_end, "Mine")  # type: ignore[arg-type]
    assert "Cannot Queue" in source_end.response.sent[0]["embed"].title


async def test_favorites_commands_and_filters(db_manager: DatabaseManager) -> None:
    bot, player, guild, ch, user, _ = await _env(db_manager)
    await bot.settings_repo.update_settings(130)
    cog = FavoritesCog(bot)  # type: ignore[arg-type]

    no_track = _inter(user, guild, ch, bot)
    await cog.add_cmd.callback(cog, no_track, None)  # type: ignore[arg-type]
    assert "No Track" in no_track.response.sent[0]["embed"].title
    player.current = _qt(1, "Fav Song")
    saved = _inter(user, guild, ch, bot)
    await cog.add_cmd.callback(cog, saved, None)  # type: ignore[arg-type]
    assert "Added" in saved.response.sent[0]["embed"].description
    again = _inter(user, guild, ch, bot)
    await cog.add_cmd.callback(cog, again, None)  # type: ignore[arg-type]
    assert "already" in again.response.sent[0]["embed"].description

    await bot.settings_repo.update_settings(130, allowed_text_channel_ids="999")
    restricted = _inter(user, guild, ch, bot)
    await cog.add_cmd.callback(cog, restricted, "query")  # type: ignore[arg-type]
    assert "Channel" in restricted.response.sent[0]["embed"].title
    await bot.settings_repo.update_settings(130, allowed_text_channel_ids="")

    bot.media_resolver.resolve_query = AsyncMock(return_value=_meta(2, "Query Song"))
    added_q = _inter(user, guild, ch, bot)
    await cog.add_cmd.callback(cog, added_q, "query")  # type: ignore[arg-type]
    assert "Added" in added_q.followup.sent[0]["embed"].description
    bot.media_resolver.resolve_query = AsyncMock(return_value=_meta(2, "Query Song"))
    already_q = _inter(user, guild, ch, bot)
    await cog.add_cmd.callback(cog, already_q, "query")  # type: ignore[arg-type]
    assert "already" in already_q.followup.sent[0]["embed"].description
    bot.media_resolver.resolve_query = AsyncMock(side_effect=ProviderError("fail"))
    failed_q = _inter(user, guild, ch, bot)
    await cog.add_cmd.callback(cog, failed_q, "query")  # type: ignore[arg-type]
    assert "Failed" in failed_q.followup.sent[0]["embed"].title

    empty_list = _inter(user, guild, ch, bot)
    await FavoritesCog(bot).list_cmd.callback(cog, empty_list)  # type: ignore[arg-type]

    listed = _inter(user, guild, ch, bot)
    await cog.list_cmd.callback(cog, listed)  # type: ignore[arg-type]
    assert "Fav Song" in listed.response.sent[0]["embed"].description

    removed = _inter(user, guild, ch, bot)
    await cog.remove_cmd.callback(cog, removed, 1)  # type: ignore[arg-type]
    assert "Removed Favorite" in removed.response.sent[0]["embed"].title
    missing = _inter(user, guild, ch, bot)
    await cog.remove_cmd.callback(cog, missing, 99)  # type: ignore[arg-type]
    assert "Not Found" in missing.response.sent[0]["embed"].title
    # Clear remaining favorites before testing empty-list/empty-play paths.
    while await bot.favorites_repo.list_favorites(801, limit=50):
        await bot.favorites_repo.remove_favorite_by_index(801, 1)
    empty_play = _inter(user, guild, ch, bot)
    await cog.play_cmd.callback(cog, empty_play)  # type: ignore[arg-type]
    assert "Empty Favorites" in empty_play.response.sent[0]["embed"].title

    await bot.favorites_repo.add_favorite(
        801,
        __import__("szeckbot.db.repositories", fromlist=["TrackInput"]).TrackInput(
            title="F2", url="https://example.com/f2", artist="A", duration=100
        ),
    )
    player.enqueue_and_play = AsyncMock(return_value=(True, []))  # type: ignore[method-assign]
    play = _inter(user, guild, ch, bot)
    await cog.play_cmd.callback(cog, play)  # type: ignore[arg-type]
    assert play.response.deferred and play.followup.sent
    shuffle = _inter(user, guild, ch, bot)
    await cog.shuffle_cmd.callback(cog, shuffle)  # type: ignore[arg-type]
    assert shuffle.followup.sent

    await bot.settings_repo.update_settings(130, dj_only_queue=True)
    denied = _inter(user, guild, ch, bot)
    await cog.play_cmd.callback(cog, denied)  # type: ignore[arg-type]
    assert "DJ-Only" in denied.response.sent[0]["embed"].title
    await bot.settings_repo.update_settings(130, dj_only_queue=False, max_queue_size=10)
    player.queue._items.clear()
    for i in range(10):
        player.queue.add(_qt(100 + i, requester_id=802))
    full = _inter(user, guild, ch, bot)
    await cog.play_cmd.callback(cog, full)  # type: ignore[arg-type]
    assert "Cannot Queue" in full.response.sent[0]["embed"].title


async def test_history_command_and_replay_view(db_manager: DatabaseManager) -> None:
    bot, player, guild, ch, user, _ = await _env(db_manager)
    await bot.settings_repo.update_settings(130)
    cog = HistoryCog(bot)  # type: ignore[arg-type]

    empty = _inter(user, guild, ch, bot)
    await cog.history_cmd.callback(cog, empty, SimpleNamespace(value="server"), 1)  # type: ignore[arg-type]
    assert "History" in empty.response.sent[0]["embed"].title
    for i in range(4):
        await bot.history_repo.record_play(
            guild_id=130,
            user_id=801,
            track_key=f"k{i}",
            title=f"Track {i}",
            url=f"https://example.com/{i}",
            artist="Artist",
            duration=100,
            provider="youtube",
        )
    server = _inter(user, guild, ch, bot)
    await cog.history_cmd.callback(cog, server, None, 1)  # type: ignore[arg-type]
    assert "Server Playback History" in server.response.sent[0]["embed"].title
    me = _inter(user, guild, ch, bot)
    await cog.history_cmd.callback(cog, me, SimpleNamespace(value="me"), 1)  # type: ignore[arg-type]
    assert "Your Recent Plays" in me.response.sent[0]["embed"].title

    records, total = await bot.history_repo.get_guild_history_page(130, page=1, page_size=2)
    view = HistoryReplayView(
        bot,
        records=records,
        guild_id=130,
        channel_id=ch.id,
        scope="server",
        page=1,
        total=total,
        page_size=2,
        user_id=801,
    )
    next_btn = next(c for c in view.children if getattr(c, "label", None) == "Next")
    inter = _inter(user, guild, ch, bot)
    await next_btn.callback(inter)  # type: ignore[arg-type]
    assert inter.response.edited
    page2_btn = next(c for c in view.children if getattr(c, "label", None) == "Prev")
    inter_prev = _inter(user, guild, ch, bot)
    await page2_btn.callback(inter_prev)  # type: ignore[arg-type]
    assert inter_prev.response.edited

    select = _HistoryReplaySelect(records)
    select._view = view
    select._values = ["0"]
    player.queue._items.clear()
    player.enqueue_and_play = AsyncMock(return_value=(True, []))  # type: ignore[method-assign]
    sel_inter = _inter(user, guild, ch, bot)
    await select.callback(sel_inter)  # type: ignore[arg-type]
    assert sel_inter.response.deferred

    # Started now combines send_now_playing_panel path; not-started sends followup.
    player.enqueue_and_play = AsyncMock(return_value=(False, [1]))  # type: ignore[method-assign]
    sel_inter2 = _inter(user, guild, ch, bot)
    await select.callback(sel_inter2)  # type: ignore[arg-type]
    assert sel_inter2.followup.sent

    # Replay blocked by DJ-only, channel, duration, source, queue limit.
    await bot.settings_repo.update_settings(130, dj_only_queue=True)
    denied = _inter(user, guild, ch, bot)
    await select.callback(denied)  # type: ignore[arg-type]
    assert "DJ" in denied.response.sent[0]["embed"].title
    await bot.settings_repo.update_settings(
        130, dj_only_queue=False, allowed_text_channel_ids="999"
    )
    restricted = _inter(user, guild, ch, bot)
    await select.callback(restricted)  # type: ignore[arg-type]
    assert "Channel" in restricted.response.sent[0]["embed"].title
    await bot.settings_repo.update_settings(130, allowed_text_channel_ids="", max_track_duration=10)
    too_long = _inter(user, guild, ch, bot)
    await select.callback(too_long)  # type: ignore[arg-type]
    assert "Too Long" in too_long.response.sent[0]["embed"].title
    await bot.settings_repo.update_settings(130, max_track_duration=0)
    bot.provider_registry = SimpleNamespace(is_source_allowed=lambda *a, **k: False)
    disabled = _inter(user, guild, ch, bot)
    await select.callback(disabled)  # type: ignore[arg-type]
    assert "Source Disabled" in disabled.response.sent[0]["embed"].title
    bot.provider_registry = None
    await bot.settings_repo.update_settings(130, blocked_words_json='["Track"]')
    blocked = _inter(user, guild, ch, bot)
    await select.callback(blocked)  # type: ignore[arg-type]
    assert "Blocked" in blocked.response.sent[0]["embed"].title
    await bot.settings_repo.update_settings(130, blocked_words_json="[]", max_queue_size=10)
    player.queue._items.clear()
    for i in range(10):
        player.queue.add(_qt(200 + i, requester_id=802))
    full = _inter(user, guild, ch, bot)
    await select.callback(full)  # type: ignore[arg-type]
    assert "Queue Full" in full.response.sent[0]["embed"].title
    player.queue._items.clear()
    await bot.settings_repo.update_settings(130, max_user_queue_items=1)
    player.queue.add(_qt(300, requester_id=801))
    user_full = _inter(user, guild, ch, bot)
    await select.callback(user_full)  # type: ignore[arg-type]
    assert "Queue Limit" in user_full.response.sent[0]["embed"].title
