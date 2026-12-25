"""Forward-migration safety tests against legacy database copies."""

from __future__ import annotations

import re
import sqlite3
from pathlib import Path

from szeckbot.db.database import DatabaseManager
from szeckbot.db.repositories import LastFmRepository, UserPreferencesRepository
from szeckbot.db.schema import CANONICAL_SCHEMA_SQL


async def test_old_database_gets_lastfm_table_and_preserves_existing_rows(tmp_path: Path) -> None:
    # Simulate a database created before the Last.fm feature (canonical schema minus
    # lastfm_accounts), with existing user data that must survive migration.
    legacy_schema = re.sub(
        r"CREATE TABLE IF NOT EXISTS lastfm_accounts \(.*?\);",
        "",
        CANONICAL_SCHEMA_SQL,
        flags=re.S,
    )
    assert "lastfm_accounts" not in legacy_schema
    db_path = tmp_path / "legacy.db"
    conn = sqlite3.connect(db_path)
    conn.executescript(legacy_schema)
    conn.execute("INSERT INTO guild_settings (guild_id, default_volume) VALUES (7, 55)")
    conn.execute("INSERT INTO playlists (guild_id, owner_id, name) VALUES (7, 42, 'Legacy Mix')")
    conn.commit()
    conn.close()

    db = DatabaseManager(db_path)
    await db.connect()
    try:
        cur = await db.conn.execute("SELECT default_volume FROM guild_settings WHERE guild_id = 7")
        row = await cur.fetchone()
        assert row is not None and int(row[0]) == 55
        cur = await db.conn.execute("SELECT name FROM playlists WHERE owner_id = 42")
        row = await cur.fetchone()
        assert row is not None and row[0] == "Legacy Mix"
        cur = await db.conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='lastfm_accounts'"
        )
        assert await cur.fetchone() is not None

        repo = LastFmRepository(db, encryption_secret="migration-secret")
        await repo.link_account(42, "listener", "session-key")
        account = await repo.get_account(42)
        assert account is not None and account.username == "listener"
    finally:
        await db.close()


async def test_privacy_export_and_delete_handle_lastfm_account(tmp_path: Path) -> None:
    db = DatabaseManager(tmp_path / "privacy.db")
    await db.connect()
    try:
        lastfm = LastFmRepository(db, encryption_secret="privacy-secret")
        prefs = UserPreferencesRepository(db)
        await lastfm.link_account(42, "listener", "super-secret-session-key")
        exported = await prefs.export_user_data(42)
        assert exported["lastfm_username"] == "listener"
        assert "super-secret-session-key" not in str(exported)
        counts = await prefs.delete_user_data(42)
        assert counts["lastfm_accounts"] == 1
        assert await lastfm.get_account(42) is None
    finally:
        await db.close()
