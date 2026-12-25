"""Extended behavior and coverage tests for discovery, radio, DJ, and filters."""

from __future__ import annotations

import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

from helpers import FakeInteraction, FakeMember
from szeckbot.audio.filters import FILTER_PRESETS
from szeckbot.audio.queue import QueuedTrack
from szeckbot.cogs.discovery import DiscoverRadioCog, DiscoveryCog, FilterCog
from szeckbot.db.database import DatabaseManager
from szeckbot.db.repositories import (
    FilterPresetRepository,
)
from szeckbot.providers.models import (
    LyricLine,
    LyricsResult,
    ProviderError,
    TrackMetadata,
)
from test_discovery_cog import _make_env


def _meta(idx: int = 1, title: str = "Song", provider: str = "youtube") -> TrackMetadata:
    return TrackMetadata(
        track_id=f"t{idx}",
        title=title,
        artist="Artist",
        webpage_url=f"https://example.com/{idx}",
        provider=provider,
        duration=120,
        thumbnail_url="https://example.com/thumb.jpg",
    )


def _lyrics(synced: bool = True) -> LyricsResult:
    return LyricsResult(
        track_name="Song",
        artist_name="Artist",
        album_name="Album",
        duration=120,
        plain_lyrics="line one\nline two",
        synced_lyrics=[LyricLine(0.0, "line one"), LyricLine(2.0, "line two")] if synced else [],
    )


async def test_search_success_errors_and_autocomplete(db_manager: DatabaseManager) -> None:
    bot, _player, guild, ch, user = await _make_env(db_manager)
    await bot.settings_repo.update_settings(60)
    cog = DiscoveryCog(bot)  # type: ignore[arg-type]

    # Cooldown rejection.
    bot.cooldowns = SimpleNamespace(
        check=lambda *a, **k: SimpleNamespace(allowed=False, retry_after=2.5)
    )
    inter = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await cog.search_cmd.callback(cog, inter, "song")  # type: ignore[arg-type]
    assert "Slow Down" in inter.response.sent[0]["embed"].title
    bot.cooldowns = SimpleNamespace(check=lambda *a, **k: SimpleNamespace(allowed=True))

    # Channel restriction and moderation filter.
    await bot.settings_repo.update_settings(60, allowed_text_channel_ids="999")
    restricted = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await cog.search_cmd.callback(cog, restricted, "song")  # type: ignore[arg-type]
    assert "Channel" in restricted.response.sent[0]["embed"].title
    await bot.settings_repo.update_settings(
        60, allowed_text_channel_ids="", blocked_words_json='["bad"]'
    )
    blocked = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await cog.search_cmd.callback(cog, blocked, "bad song")  # type: ignore[arg-type]
    assert "Moderation" in blocked.response.sent[0]["embed"].title
    await bot.settings_repo.update_settings(60, blocked_words_json="[]")

    # Provider failure.
    bot.media_resolver.search_tracks = AsyncMock(side_effect=ProviderError("search down"))  # type: ignore[attr-defined]
    fail = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await cog.search_cmd.callback(cog, fail, "song")  # type: ignore[arg-type]
    assert "Search Failed" in fail.followup.sent[0]["embed"].title

    # Success with source selection updates user preference and shows results.
    bot.media_resolver.search_tracks = AsyncMock(return_value=[_meta(1)])  # type: ignore[attr-defined]
    ok = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await cog.search_cmd.callback(cog, ok, "song", SimpleNamespace(value="soundcloud"))  # type: ignore[arg-type]
    assert ok.response.deferred and ok.followup.sent
    assert ok.followup.sent[0]["view"] is not None
    assert (await bot.user_prefs_repo.get_preferences(user.id)).preferred_source == "soundcloud"


async def test_lyrics_command_paths(db_manager: DatabaseManager) -> None:
    bot, player, guild, ch, user = await _make_env(db_manager)
    cog = DiscoveryCog(bot)  # type: ignore[arg-type]

    no_track = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await cog.lyrics_cmd.callback(cog, no_track)  # type: ignore[arg-type]
    assert "No Track" in no_track.response.sent[0]["embed"].title

    player.current = QueuedTrack(
        metadata=_meta(1), requester_id=user.id, requester_name="U", request_channel_id=1
    )
    not_found = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await cog.lyrics_cmd.callback(cog, not_found)  # type: ignore[arg-type]
    assert "Lyrics Not Found" in not_found.followup.sent[0]["embed"].title

    # Fallback get_lyrics when search_candidates returns nothing.
    bot.lyrics_client.search_candidates = AsyncMock(return_value=[])  # type: ignore[attr-defined]
    bot.lyrics_client.get_lyrics = AsyncMock(return_value=_lyrics(False))  # type: ignore[attr-defined]
    plain = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await cog.lyrics_cmd.callback(cog, plain, offset=2.5)  # type: ignore[arg-type]
    assert plain.followup.sent[0]["view"] is not None
    assert (await bot.user_prefs_repo.get_preferences(user.id)).preferred_lyrics_offset == 2.5

    # Explicit query with candidates (synced only when active track mode).
    bot.lyrics_client.search_candidates = AsyncMock(return_value=[_lyrics(True)])  # type: ignore[attr-defined]
    explicit = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await cog.lyrics_cmd.callback(cog, explicit, query="Song", artist="Artist")  # type: ignore[arg-type]
    assert explicit.followup.sent[0]["view"] is not None

    # Active synced track -> synced view and sync loop scheduled.
    bot.lyrics_client.search_candidates = AsyncMock(return_value=[_lyrics(True), _lyrics(True)])  # type: ignore[attr-defined]
    synced_inter = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await cog.lyrics_cmd.callback(cog, synced_inter)  # type: ignore[arg-type]
    assert synced_inter.followup.sent[0]["view"].synced is True


async def test_live_radio_command_paths(db_manager: DatabaseManager) -> None:
    bot, player, guild, ch, user = await _make_env(db_manager)
    await bot.settings_repo.update_settings(60)
    cog = DiscoveryCog(bot)  # type: ignore[arg-type]
    ac = await cog._radio_station_autocomplete(
        FakeInteraction(user=user, guild=guild, channel=ch, client=bot),
        "jazz",  # type: ignore[arg-type]
    )
    assert ac

    bot.cooldowns = SimpleNamespace(check=lambda *a, **k: SimpleNamespace(allowed=True))
    bot.media_resolver.resolve_query = AsyncMock(return_value=_meta(1, "Station", "radio"))  # type: ignore[attr-defined]
    player.enqueue_and_play = AsyncMock(return_value=(True, []))  # type: ignore[method-assign]
    ok = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await cog.live_radio_cmd.callback(cog, ok, "lofi")  # type: ignore[arg-type]
    assert ok.response.deferred and ok.followup.sent

    await bot.settings_repo.update_settings(60, allowed_text_channel_ids="999")
    restricted = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await cog.live_radio_cmd.callback(cog, restricted, "lofi")  # type: ignore[arg-type]
    assert "Channel" in restricted.response.sent[0]["embed"].title
    await bot.settings_repo.update_settings(60, allowed_text_channel_ids="", dj_only_queue=True)
    dj = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await cog.live_radio_cmd.callback(cog, dj, "lofi")  # type: ignore[arg-type]
    assert "DJ-Only" in dj.response.sent[0]["embed"].title
    await bot.settings_repo.update_settings(60, dj_only_queue=False, max_queue_size=10)
    player.queue._items.clear()
    for i in range(10):
        player.queue.add(
            QueuedTrack(
                metadata=_meta(i + 10), requester_id=999, requester_name="X", request_channel_id=1
            )
        )
    full = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await cog.live_radio_cmd.callback(cog, full, "lofi")  # type: ignore[arg-type]
    assert "Queue Full" in full.response.sent[0]["embed"].title
    player.queue._items.clear()
    await bot.settings_repo.update_settings(60, max_user_queue_items=1)
    player.queue.add(
        QueuedTrack(
            metadata=_meta(99), requester_id=user.id, requester_name="U", request_channel_id=1
        )
    )
    user_full = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await cog.live_radio_cmd.callback(cog, user_full, "lofi")  # type: ignore[arg-type]
    assert "Queue Limit" in user_full.response.sent[0]["embed"].title
    await bot.settings_repo.update_settings(
        60, max_user_queue_items=0, blocked_words_json='["lofi"]'
    )
    blocked = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await cog.live_radio_cmd.callback(cog, blocked, "lofi")  # type: ignore[arg-type]
    assert "Moderation" in blocked.response.sent[0]["embed"].title
    await bot.settings_repo.update_settings(60, blocked_words_json="[]")
    bot.media_resolver.resolve_query = AsyncMock(side_effect=ProviderError("radio down"))  # type: ignore[attr-defined]
    fail = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await cog.live_radio_cmd.callback(cog, fail, "lofi")  # type: ignore[arg-type]
    assert "Radio Unavailable" in fail.followup.sent[0]["embed"].title


async def test_smart_dj_command_paths(db_manager: DatabaseManager, monkeypatch) -> None:
    bot, player, guild, ch, user = await _make_env(db_manager)
    await bot.settings_repo.update_settings(60)
    cog = DiscoveryCog(bot)  # type: ignore[arg-type]

    plan = SimpleNamespace(
        search_queries=("q1", "q2"),
        suggested_filter="bassboost",
        mood_label="Hype",
        used_llm=False,
    )
    monkeypatch.setattr("szeckbot.cogs.discovery.plan_smart_dj", AsyncMock(return_value=plan))
    bot.media_resolver.search_tracks = AsyncMock(  # type: ignore[attr-defined]
        side_effect=[ProviderError("fail"), [_meta(1, "Hit")]]
    )
    player.enqueue_and_play = AsyncMock(return_value=(True, []))  # type: ignore[method-assign]
    player.apply_filter = AsyncMock()  # type: ignore[method-assign]
    ok = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await cog.smart_dj_cmd.callback(cog, ok, "gym hype", True)  # type: ignore[arg-type]
    assert ok.response.deferred and ok.followup.sent
    player.apply_filter.assert_awaited_once_with(FILTER_PRESETS["bassboost"])

    # Channel / DJ / moderation guards.
    await bot.settings_repo.update_settings(60, allowed_text_channel_ids="999")
    restricted = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await cog.smart_dj_cmd.callback(cog, restricted, "chill")  # type: ignore[arg-type]
    assert "Channel" in restricted.response.sent[0]["embed"].title
    await bot.settings_repo.update_settings(60, allowed_text_channel_ids="", dj_only_queue=True)
    dj_only = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await cog.smart_dj_cmd.callback(cog, dj_only, "chill")  # type: ignore[arg-type]
    assert "DJ-Only" in dj_only.response.sent[0]["embed"].title
    await bot.settings_repo.update_settings(60, dj_only_queue=False, blocked_words_json='["bad"]')
    blocked = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await cog.smart_dj_cmd.callback(cog, blocked, "bad prompt")  # type: ignore[arg-type]
    assert "Moderation" in blocked.response.sent[0]["embed"].title
    await bot.settings_repo.update_settings(60, blocked_words_json="")

    # Empty result path.
    bot.media_resolver.search_tracks = AsyncMock(return_value=[])  # type: ignore[attr-defined]
    empty = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await cog.smart_dj_cmd.callback(cog, empty, "quiet")  # type: ignore[arg-type]
    assert "Smart DJ Empty" in empty.followup.sent[0]["embed"].title


async def test_notforme_command_paths(db_manager: DatabaseManager) -> None:
    bot, player, guild, ch, user = await _make_env(db_manager)
    await bot.settings_repo.update_settings(60)
    cog = DiscoveryCog(bot)  # type: ignore[arg-type]

    idle = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await cog.notforme_cmd.callback(cog, idle)  # type: ignore[arg-type]
    assert "Idle" in idle.response.sent[0]["embed"].title

    player.current = QueuedTrack(
        metadata=_meta(1), requester_id=999, requester_name="TH", request_channel_id=1
    )
    unavailable = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await cog.notforme_cmd.callback(cog, unavailable)  # type: ignore[arg-type]
    assert "Unavailable" in unavailable.response.sent[0]["embed"].title

    bot.skip_signal_repo = SimpleNamespace(
        record_dislike=AsyncMock(),
        remove_dislike=AsyncMock(return_value=True),
    )
    ok = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await cog.notforme_cmd.callback(cog, ok)  # type: ignore[arg-type]
    assert "Not for Me" in ok.response.sent[0]["embed"].title

    undo = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await cog.notforme_cmd.callback(cog, undo, undo=True)  # type: ignore[arg-type]
    assert "Removed" in undo.response.sent[0]["embed"].description
    bot.skip_signal_repo.remove_dislike = AsyncMock(return_value=False)  # type: ignore[attr-defined]
    undo2 = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await cog.notforme_cmd.callback(cog, undo2, undo=True)  # type: ignore[arg-type]
    assert "not marked" in undo2.response.sent[0]["embed"].description

    # Skip without permission does not skip.
    player.skip = AsyncMock()  # type: ignore[method-assign]
    no_perm = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    ch.members = [user, FakeMember(2, "Other", guild_obj=guild, voice_channel=ch)]
    await cog.notforme_cmd.callback(cog, no_perm, skip=True)  # type: ignore[arg-type]
    player.skip.assert_not_awaited()
    # With admin permission it skips.
    admin = FakeMember(3, "Admin", admin=True, guild_obj=guild, voice_channel=ch)
    ch.members = [admin]
    skip_ok = FakeInteraction(user=admin, guild=guild, channel=ch, client=bot)
    await cog.notforme_cmd.callback(cog, skip_ok, skip=True)  # type: ignore[arg-type]
    assert skip_ok.response.deferred and skip_ok.followup.sent
    player.skip.assert_awaited_once()


async def test_discover_recommendations_and_radio_paths(db_manager: DatabaseManager) -> None:
    bot, player, guild, ch, user = await _make_env(db_manager)
    await bot.settings_repo.update_settings(60)
    cog = DiscoverRadioCog(bot)  # type: ignore[arg-type]
    player.enqueue_and_play = AsyncMock(return_value=(True, []))  # type: ignore[method-assign]

    # No history/current guide.
    no_seed = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await cog.recommendations_cmd.callback(cog, no_seed)  # type: ignore[arg-type]
    assert "Not Enough History" in no_seed.followup.sent[0]["embed"].title

    seed = SimpleNamespace(
        url="https://example.com/seed",
        title="Seed",
        artist="Artist",
        provider="youtube",
        duration=100,
    )
    bot.history_repo.get_discovery_seeds = AsyncMock(return_value=[seed])  # type: ignore[attr-defined]
    bot.history_repo.get_recent_track_urls = AsyncMock(return_value=set())  # type: ignore[attr-defined]
    bot.media_resolver.get_related_tracks = AsyncMock(return_value=[_meta(1)])  # type: ignore[attr-defined]
    ok = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await cog.recommendations_cmd.callback(cog, ok)  # type: ignore[arg-type]
    assert ok.followup.sent[0]["view"] is not None

    bot.media_resolver.get_related_tracks = AsyncMock(return_value=[])  # type: ignore[attr-defined]
    no_candidates = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await cog.recommendations_cmd.callback(cog, no_candidates)  # type: ignore[arg-type]
    assert "No Recommendations" in no_candidates.followup.sent[0]["embed"].title

    await bot.settings_repo.update_settings(60, allowed_text_channel_ids="999")
    restricted = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await cog.recommendations_cmd.callback(cog, restricted)  # type: ignore[arg-type]
    assert "Channel" in restricted.response.sent[0]["embed"].title
    await bot.settings_repo.update_settings(60, allowed_text_channel_ids="", dj_only_queue=True)
    dj_denied = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await cog.recommendations_cmd.callback(cog, dj_denied)  # type: ignore[arg-type]
    assert "DJ" in dj_denied.response.sent[0]["embed"].title
    await bot.settings_repo.update_settings(60, dj_only_queue=False)

    # Radio command paths.
    bot.media_resolver.resolve_query = AsyncMock(return_value=_meta(1, "Seed Track"))  # type: ignore[attr-defined]
    bot.media_resolver.get_related_tracks = AsyncMock(return_value=[_meta(2, "Related")])  # type: ignore[attr-defined]
    radio_ok = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await cog.radio_cmd.callback(cog, radio_ok, "seed")  # type: ignore[arg-type]
    assert radio_ok.followup.sent
    assert player.autoplay is True

    bot.media_resolver.resolve_query = AsyncMock(side_effect=ProviderError("bad seed"))  # type: ignore[attr-defined]
    bad_seed = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await cog.radio_cmd.callback(cog, bad_seed, "seed")  # type: ignore[arg-type]
    assert "Radio Seed Failed" in bad_seed.followup.sent[0]["embed"].title

    player.current = None
    bot.history_repo.get_discovery_seeds = AsyncMock(return_value=[])  # type: ignore[attr-defined]
    no_radio_seed = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await cog.radio_cmd.callback(cog, no_radio_seed)  # type: ignore[arg-type]
    assert "Radio Seed Needed" in no_radio_seed.followup.sent[0]["embed"].title

    bot.media_resolver.resolve_query = AsyncMock(return_value=_meta(1))  # type: ignore[attr-defined]
    bot.media_resolver.get_related_tracks = AsyncMock(return_value=[])  # type: ignore[attr-defined]
    player.current = QueuedTrack(
        metadata=_meta(9), requester_id=999, requester_name="T", request_channel_id=1
    )
    empty_related = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await cog.radio_cmd.callback(cog, empty_related)  # type: ignore[arg-type]
    assert "Radio Unavailable" in empty_related.followup.sent[0]["embed"].title


async def test_filter_commands_and_corrupt_preset(db_manager: DatabaseManager) -> None:
    bot, player, guild, ch, user = await _make_env(db_manager)
    await bot.settings_repo.update_settings(60)
    bot.filter_repo = FilterPresetRepository(db_manager)
    cog = FilterCog(bot)  # type: ignore[arg-type]
    player.apply_filter = AsyncMock()  # type: ignore[method-assign]
    player.filter_profile = FILTER_PRESETS["off"]

    presets = await cog._preset_name_autocomplete(
        FakeInteraction(user=user, guild=guild, channel=ch, client=bot),
        "bass",  # type: ignore[arg-type]
    )
    assert presets
    assert (
        await cog._saved_preset_autocomplete(
            FakeInteraction(user=user, guild=guild, channel=ch, client=bot),
            "",  # type: ignore[arg-type]
        )
        == []
    )

    unknown = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await cog.preset_cmd.callback(cog, unknown, "nope")  # type: ignore[arg-type]
    assert "Unknown Preset" in unknown.response.sent[0]["embed"].title
    preset_ok = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await cog.preset_cmd.callback(cog, preset_ok, "nightcore")  # type: ignore[arg-type]
    assert preset_ok.response.deferred and preset_ok.followup.sent
    player.apply_filter.assert_awaited()

    eq = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await cog.eq_cmd.callback(cog, eq, 3.0, 2.0, 0, 0, 0, 0, 0, 0, 0, 0)  # type: ignore[arg-type]
    assert "10-Band EQ" in eq.followup.sent[0]["embed"].title
    custom = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await cog.custom_cmd.callback(cog, custom, speed=1.2, bass=3.0)  # type: ignore[arg-type]
    assert "Custom Filter" in custom.followup.sent[0]["embed"].title

    saved = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await cog.save_cmd.callback(cog, saved, "MyPreset", bass=4.0)  # type: ignore[arg-type]
    assert "Saved" in saved.response.sent[0]["embed"].title
    bad_save = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await cog.save_cmd.callback(cog, bad_save, "  ")  # type: ignore[arg-type]
    assert "Save Failed" in bad_save.response.sent[0]["embed"].title

    listed = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await cog.list_cmd.callback(cog, listed)  # type: ignore[arg-type]
    assert "MyPreset" in listed.response.sent[0]["embed"].description
    ac = await cog._saved_preset_autocomplete(
        FakeInteraction(user=user, guild=guild, channel=ch, client=bot),
        "my",  # type: ignore[arg-type]
    )
    assert ac and ac[0].value == "MyPreset"

    loaded = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await cog.load_cmd.callback(cog, loaded, "MyPreset")  # type: ignore[arg-type]
    assert loaded.followup.sent[0]["embed"].title == "Loaded Filter Preset"
    missing = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await cog.load_cmd.callback(cog, missing, "Nope")  # type: ignore[arg-type]
    assert "Not Found" in missing.response.sent[0]["embed"].title

    # Corrupt stored extra JSON numbers must not crash load.
    await bot.filter_repo.save_preset(
        user_id=user.id,
        name="Broken",
        filter_key="custom",
        speed=1.0,
        pitch=1.0,
        bass=0.0,
        treble=0.0,
        loudnorm=False,
        extra_json=json.dumps({"stereo_width": "bad", "reverb": None, "eq_bands": ["x"]}),
    )
    corrupt = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await cog.load_cmd.callback(cog, corrupt, "Broken")  # type: ignore[arg-type]
    assert corrupt.followup.sent

    deleted = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await cog.delete_cmd.callback(cog, deleted, "MyPreset")  # type: ignore[arg-type]
    assert "Deleted" in deleted.response.sent[0]["embed"].title
    deleted_missing = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await cog.delete_cmd.callback(cog, deleted_missing, "MyPreset")  # type: ignore[arg-type]
    assert "Not Found" in deleted_missing.response.sent[0]["embed"].title

    empty_list = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await bot.filter_repo.delete_preset(user.id, "Broken")
    await cog.list_cmd.callback(cog, empty_list)  # type: ignore[arg-type]
    assert "No saved" in empty_list.response.sent[0]["embed"].description
