"""Idempotent SQLite schema migrations for existing Szeckbot databases."""

from __future__ import annotations

import logging
import re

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
        "guild_settings",
        "weekly_recap_channel_id",
        "INTEGER",
    ),
    (
        "guild_settings",
        "weekly_recap_last_week",
        "TEXT NOT NULL DEFAULT ''",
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
        "user_preferences",
        "listenbrainz_enabled",
        "INTEGER NOT NULL DEFAULT 1 CHECK (listenbrainz_enabled IN (0, 1))",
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


async def _migrate_guild_settings_locale_check(conn: aiosqlite.Connection) -> bool:
    """Rebuild legacy guild_settings tables whose CHECK only allowed the old 5 locales."""
    from szeckbot.db.schema import CANONICAL_SCHEMA_SQL

    cur = await conn.execute(
        "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'guild_settings'"
    )
    row = await cur.fetchone()
    if row is None or not row[0]:
        return False
    sql = str(row[0])
    match = re.search(r"CHECK\s*\(\s*locale\s+IN\s*\(([^)]*)\)", sql, re.IGNORECASE)
    if match is None:
        return False
    try:
        import ast

        allowed = {
            str(item) for item in ast.literal_eval(f"[{match.group(1)}]") if isinstance(item, str)
        }
    except Exception:
        return False
    if {"en", "de", "es", "fr", "pt-BR", "tr", "ja", "ru"} <= allowed:
        return False

    table_match = re.search(
        r"CREATE TABLE IF NOT EXISTS guild_settings \(.*?\n\);",
        CANONICAL_SCHEMA_SQL,
        re.DOTALL,
    )
    if table_match is None:
        return False
    new_table = "guild_settings__migrated"
    new_ddl = (
        table_match.group(0)
        .replace(
            "CREATE TABLE IF NOT EXISTS guild_settings",
            f"CREATE TABLE {new_table}",
            1,
        )
        .replace(f"CREATE TABLE IF NOT EXISTS {new_table}", f"CREATE TABLE {new_table}")
    )
    # Defensive: ensure the replacement actually targeted the new table name.
    new_ddl = new_ddl.replace("CREATE TABLE guild_settings__migrated", f"CREATE TABLE {new_table}")
    await conn.execute(f"DROP TABLE IF EXISTS {new_table}")
    await conn.execute(new_ddl)
    old_cols = await _table_columns(conn, "guild_settings")
    new_cols = await _table_columns(conn, new_table)
    common = [col for col in sorted(new_cols) if col in old_cols]
    quoted = ", ".join(f'"{col}"' for col in common)
    await conn.execute(
        f"INSERT INTO {new_table} ({quoted}) SELECT {quoted} FROM guild_settings"  # noqa: S608
    )
    await conn.execute("DROP TABLE guild_settings")
    await conn.execute(f"ALTER TABLE {new_table} RENAME TO guild_settings")
    logger.info("Applied SQLite migration: rebuilt guild_settings locale CHECK constraint")
    return True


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
    if await _migrate_guild_settings_locale_check(conn):
        applied.append("guild_settings.locale_check")
    return applied
