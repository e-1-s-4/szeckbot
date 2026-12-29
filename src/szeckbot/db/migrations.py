"""Idempotent SQLite schema migrations for existing Szeckbot databases."""

from __future__ import annotations

import logging

import aiosqlite

logger = logging.getLogger(__name__)

# (table_name, column_name, column_ddl)
_COLUMN_MIGRATIONS: tuple[tuple[str, str, str], ...] = (
    (
        "guild_settings",
        "idle_fallback_type",
        "TEXT NOT NULL DEFAULT 'none' CHECK (idle_fallback_type IN ('none', 'playlist', 'radio'))",
    ),
    (
        "guild_settings",
        "idle_fallback_value",
        "TEXT NOT NULL DEFAULT ''",
    ),
    (
        "guild_settings",
        "np_controls",
        "TEXT NOT NULL DEFAULT ''",
    ),
    (
        "guild_settings",
        "tts_enabled",
        "INTEGER NOT NULL DEFAULT 0 CHECK (tts_enabled IN (0, 1))",
    ),
    (
        "skip_signals",
        "signal_type",
        "TEXT NOT NULL DEFAULT 'skip' CHECK (signal_type IN ('skip', 'dislike'))",
    ),
    (
        "user_preferences",
        "scrobble_enabled",
        "INTEGER NOT NULL DEFAULT 1 CHECK (scrobble_enabled IN (0, 1))",
    ),
    (
        "lastfm_accounts",
        "needs_relink",
        "INTEGER NOT NULL DEFAULT 0 CHECK (needs_relink IN (0, 1))",
    ),
    (
        "spotify_accounts",
        "needs_relink",
        "INTEGER NOT NULL DEFAULT 0 CHECK (needs_relink IN (0, 1))",
    ),
    (
        "guild_sessions",
        "stay_24_7",
        "INTEGER NOT NULL DEFAULT 0 CHECK (stay_24_7 IN (0, 1))",
    ),
    (
        "guild_sessions",
        "was_kicked",
        "INTEGER NOT NULL DEFAULT 0 CHECK (was_kicked IN (0, 1))",
    ),
    (
        "guild_sessions",
        "destroyed",
        "INTEGER NOT NULL DEFAULT 0 CHECK (destroyed IN (0, 1))",
    ),
)


async def _table_columns(conn: aiosqlite.Connection, table_name: str) -> set[str]:
    cur = await conn.execute(f"PRAGMA table_info({table_name})")
    rows = await cur.fetchall()
    return {str(row[1]) for row in rows}


async def apply_migrations(conn: aiosqlite.Connection) -> list[str]:
    """Safely add newly introduced columns to legacy databases without data loss."""
    applied: list[str] = []
    cached_columns: dict[str, set[str]] = {}
    for table_name, column_name, column_ddl in _COLUMN_MIGRATIONS:
        cols = cached_columns.get(table_name)
        if cols is None:
            cols = await _table_columns(conn, table_name)
            cached_columns[table_name] = cols
        if not cols or column_name in cols:
            continue
        await conn.execute(f"ALTER TABLE {table_name} ADD COLUMN {column_name} {column_ddl}")
        cols.add(column_name)
        applied.append(f"{table_name}.{column_name}")
        logger.info("Applied SQLite migration: added %s.%s", table_name, column_name)
    return applied
