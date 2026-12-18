"""SQLite persistence, migration, repository, and analytics tests."""

from __future__ import annotations

from pathlib import Path

import pytest

from szeckbot.db import (
    DatabaseManager,
    FavoritesRepository,
    FilterPresetRepository,
    HistoryRepository,
    PlaylistRepository,
    SettingsRepository,
)
from szeckbot.db.repositories import TrackInput


async def test_migrations_idempotent_and_wal_enabled(db_manager: DatabaseManager) -> None:
    version = await db_manager.get_schema_version()
    assert version == 2
    second_run = await db_manager.migrate()
    assert second_run == []

    cur = await db_manager.conn.execute("PRAGMA journal_mode;")
    row = await cur.fetchone()
    assert row is not None and str(row[0]).lower() == "wal"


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
    )
    assert updated.default_volume == 65
    assert updated.fair_queue is True
    assert updated.sponsorblock is True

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
    await db2.close()


async def test_playlist_lifecycle_and_atomic_reorder(db_manager: DatabaseManager) -> None:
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

    # Shared visibility accessible to another user in same guild
    shared = await repo.get_accessible_playlist(1, 999, "Chill Mix")
    assert shared is not None and shared.id == pl.id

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

    presets = FilterPresetRepository(db_manager)
    saved = await presets.save_preset(
        user_id=77,
        name="MyBass",
        filter_key="custom",
        speed=1.1,
        pitch=1.0,
        bass=6.0,
        treble=2.0,
        loudnorm=True,
    )
    assert saved.bass == pytest.approx(6.0)
    assert len(await presets.list_presets(77)) == 1
    assert await presets.delete_preset(77, "MyBass") is True
