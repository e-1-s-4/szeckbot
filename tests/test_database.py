"""SQLite persistence, migration, repository, and analytics tests."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from szeckbot.db import (
    DatabaseManager,
    FavoritesRepository,
    FilterPresetRepository,
    HistoryRepository,
    PlaylistRepository,
    QueueSnapshotRepository,
    SettingsRepository,
    UserPreferencesRepository,
)
from szeckbot.db.repositories import TrackInput


async def test_canonical_schema_idempotent_wal_and_constraints(db_manager: DatabaseManager) -> None:
    await db_manager.initialize()
    stats = await db_manager.health_stats()
    assert stats["schema_ready"] is True
    assert stats["journal_mode"] == "wal"
    assert int(stats["table_count"]) >= 13

    cur = await db_manager.conn.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' AND name = 'schema_migrations'"
    )
    assert await cur.fetchone() is None

    # Verify CHECK constraints reject invalid values
    import aiosqlite

    with pytest.raises(aiosqlite.IntegrityError):
        await db_manager.conn.execute(
            "INSERT INTO guild_settings (guild_id, default_volume) VALUES (99999, 500)"
        )
    with pytest.raises(aiosqlite.IntegrityError):
        await db_manager.conn.execute(
            "INSERT INTO guild_settings (guild_id, locale) VALUES (99998, 'zz')"
        )
    with pytest.raises(aiosqlite.IntegrityError):
        await db_manager.conn.execute(
            "INSERT INTO guild_settings (guild_id, duck_volume_pct) VALUES (99997, 150)"
        )

    latency = await db_manager.measure_latency_ms()
    assert latency >= 0.0


async def test_settings_persistence_and_validation(tmp_path: Path) -> None:
    db_file = tmp_path / "persist.db"
    db1 = DatabaseManager(db_file)
    await db1.connect()
    repo1 = SettingsRepository(db1)
    updated = await repo1.update_settings(
        999,
        default_volume=65,
        fair_queue=True,
        vote_skip_ratio=0.6,
        sponsorblock=True,
        autoplay_mode="discovery",
        crossfade_seconds=2.5,
        dj_only_queue=True,
        max_user_queue_items=10,
    )
    assert updated.default_volume == 65
    assert updated.fair_queue is True
    assert updated.sponsorblock is True
    assert updated.autoplay_mode == "discovery"
    assert updated.crossfade_seconds == pytest.approx(2.5)
    assert updated.dj_only_queue is True
    assert updated.max_user_queue_items == 10

    with pytest.raises(ValueError, match="Unsupported"):
        await repo1.update_settings(999, nonexistent_col=123)
    await db1.close()

    # Reopen across restart
    db2 = DatabaseManager(db_file)
    await db2.connect()
    repo2 = SettingsRepository(db2)
    reloaded = await repo2.get_settings(999)
    assert reloaded.default_volume == 65
    assert reloaded.fair_queue is True
    assert reloaded.vote_skip_ratio == pytest.approx(0.6)
    assert reloaded.autoplay_mode == "discovery"
    assert reloaded.crossfade_seconds == pytest.approx(2.5)
    assert reloaded.dj_only_queue is True
    assert reloaded.max_user_queue_items == 10
    await db2.close()


async def test_playlist_lifecycle_votes_export_and_atomic_reorder(
    db_manager: DatabaseManager,
) -> None:
    repo = PlaylistRepository(db_manager)
    pl = await repo.create_playlist(1, 10, "Chill Mix", visibility="shared")
    assert pl.visibility == "shared"

    with pytest.raises(ValueError, match="already exists"):
        await repo.create_playlist(1, 10, "chill mix")

    added = await repo.add_items(
        pl.id,
        10,
        [
            TrackInput(
                title="Track A", url="https://example.com/a", artist="Artist 1", duration=120
            ),
            TrackInput(
                title="Track B", url="https://example.com/b", artist="Artist 2", duration=180
            ),
            TrackInput(
                title="Track C", url="https://example.com/c", artist="Artist 3", duration=240
            ),
        ],
    )
    assert added == 3

    assert await repo.move_item(pl.id, 3, 1) is True
    items = await repo.get_items(pl.id)
    assert [i.title for i in items] == ["Track C", "Track A", "Track B"]
    assert [i.position for i in items] == [1, 2, 3]

    removed = await repo.remove_item(pl.id, 2)
    assert removed is not None and removed.title == "Track A"
    items_after = await repo.get_items(pl.id)
    assert [i.title for i in items_after] == ["Track C", "Track B"]
    assert [i.position for i in items_after] == [1, 2]

    # Playlist community voting & JSON export
    assert await repo.vote_playlist(pl.id, 100, 1) == 1
    assert await repo.vote_playlist(pl.id, 101, 1) == 2
    assert await repo.vote_playlist(pl.id, 100, 0) == 1
    exported = await repo.export_playlist_data(pl.id)
    assert exported is not None
    assert exported["vote_score"] == 1
    assert exported["item_count"] == 2
    assert len(exported["tracks"]) == 2

    # Shared visibility accessible to another user in same guild
    shared = await repo.get_accessible_playlist(1, 999, "Chill Mix")
    assert shared is not None and shared.id == pl.id and shared.vote_score == 1

    renamed = await repo.rename_playlist(1, 10, "Chill Mix", "Late Night")
    assert renamed.name == "Late Night"

    assert await repo.delete_playlist(1, 10, "Late Night") is True
    assert await repo.get_items(pl.id) == []


async def test_favorites_history_analytics_and_presets(db_manager: DatabaseManager) -> None:
    favs = FavoritesRepository(db_manager)
    track = TrackInput(
        title="Fav Song", url="https://example.com/fav", artist="Artist X", duration=200
    )
    assert await favs.add_favorite(77, track) is True
    assert await favs.add_favorite(77, track) is False
    assert await favs.is_favorite(77, track.url) is True
    listed = await favs.list_favorites(77)
    assert len(listed) == 1
    assert await favs.remove_favorite_by_index(77, 1) is not None
    assert await favs.is_favorite(77, track.url) is False

    history = HistoryRepository(db_manager)
    await history.record_play(
        guild_id=10,
        user_id=77,
        track_key="k1",
        title="Song 1",
        url="https://example.com/1",
        artist="Artist A",
        duration=180,
        provider="youtube",
    )
    await history.record_play(
        guild_id=10,
        user_id=77,
        track_key="k1",
        title="Song 1",
        url="https://example.com/1",
        artist="Artist A",
        duration=180,
        provider="youtube",
    )
    await history.record_play(
        guild_id=10,
        user_id=88,
        track_key="k2",
        title="Song 2",
        url="https://example.com/2",
        artist="Artist B",
        duration=240,
        provider="soundcloud",
    )

    stats = await history.get_guild_stats(10)
    assert stats.total_plays == 3
    assert stats.total_duration_seconds == 600
    assert stats.top_tracks[0].label == "Song 1"
    assert stats.top_tracks[0].count == 2
    assert stats.top_artists[0].label == "Artist A"

    user_stats = await history.get_user_stats(77, guild_id=10)
    assert user_stats.total_plays == 2
    assert await history.get_user_streak_days(77, guild_id=10) >= 1

    seeds = await history.get_discovery_seeds(guild_id=10, limit=5)
    assert [s.title for s in seeds][:2] == ["Song 1", "Song 2"]

    presets = FilterPresetRepository(db_manager)
    extra = json.dumps({"compressor": True, "eq_bands": [3.0, 2.0] + [0.0] * 8})
    saved = await presets.save_preset(
        user_id=77,
        name="MyBass",
        filter_key="custom",
        speed=1.1,
        pitch=1.0,
        bass=6.0,
        treble=2.0,
        loudnorm=True,
        extra_json=extra,
    )
    assert saved.bass == pytest.approx(6.0)
    assert json.loads(saved.extra_json)["compressor"] is True
    assert len(await presets.list_presets(77)) == 1
    assert await presets.delete_preset(77, "MyBass") is True


async def test_queue_snapshots_and_user_preferences(db_manager: DatabaseManager) -> None:
    snap_repo = QueueSnapshotRepository(db_manager)
    payload = json.dumps([{"title": "One", "url": "https://example.com/1"}])
    saved = await snap_repo.save_snapshot(
        guild_id=12,
        owner_id=44,
        name="Friday Set",
        tracks_json=payload,
        track_count=1,
    )
    assert saved.track_count == 1
    fetched = await snap_repo.get_snapshot(12, "friday set")
    assert fetched is not None and fetched.name == "Friday Set"
    assert len(await snap_repo.list_snapshots(12)) == 1
    assert await snap_repo.delete_snapshot(12, "Friday Set") is True

    prefs_repo = UserPreferencesRepository(db_manager)
    default_prefs = await prefs_repo.get_preferences(501)
    assert default_prefs.preferred_lyrics_offset == 0.0
    updated = await prefs_repo.update_preferences(
        501,
        preferred_lyrics_offset=-1.5,
        preferred_source="soundcloud",
        compact_mode=True,
    )
    assert updated.preferred_lyrics_offset == pytest.approx(-1.5)
    assert updated.preferred_source == "soundcloud"
    assert updated.compact_mode is True


async def test_session_position_and_filter_round_trip(db_manager: DatabaseManager) -> None:
    from szeckbot.db import SessionRepository

    repo = SessionRepository(db_manager)
    filter_payload = json.dumps({"key": "nightcore", "speed": 1.1, "bass": 3.0})
    await repo.save_session(
        guild_id=42,
        bot_index=0,
        voice_channel_id=100,
        text_channel_id=200,
        current_json=json.dumps({"title": "Test Track", "webpage_url": "https://example.com/t"}),
        queue_json="[]",
        volume=75,
        loop_mode="queue",
        autoplay=True,
        position_seconds=64.5,
        filter_json=filter_payload,
    )
    sessions = await repo.list_sessions()
    assert len(sessions) == 1
    restored = sessions[0]
    assert restored.guild_id == 42
    assert restored.position_seconds == pytest.approx(64.5)
    assert json.loads(restored.filter_json)["key"] == "nightcore"
    assert json.loads(restored.filter_json)["speed"] == pytest.approx(1.1)
