"""Async SQLite connection manager with WAL mode, foreign keys, and canonical schema init."""

from __future__ import annotations

import asyncio
import logging
import time
from pathlib import Path

import aiosqlite

from szeckbot.db.migrations import apply_migrations
from szeckbot.db.schema import CANONICAL_SCHEMA_SQL

logger = logging.getLogger(__name__)


class DatabaseManager:
    """Manages an aiosqlite connection with WAL mode, foreign keys, and canonical schema."""

    def __init__(self, db_path: Path) -> None:
        self._db_path = db_path
        self._conn: aiosqlite.Connection | None = None
        self._lock = asyncio.Lock()

    @property
    def path(self) -> Path:
        return self._db_path

    @property
    def lock(self) -> asyncio.Lock:
        return self._lock

    @property
    def conn(self) -> aiosqlite.Connection:
        if self._conn is None:
            raise RuntimeError("Database connection is not initialized; call connect() first.")
        return self._conn

    async def connect(self) -> None:
        """Open SQLite connection, configure pragmas, and ensure canonical schema exists."""
        if str(self._db_path) != ":memory:":
            self._db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = await aiosqlite.connect(str(self._db_path))
        conn.row_factory = aiosqlite.Row
        await conn.execute("PRAGMA journal_mode=WAL;")
        await conn.execute("PRAGMA synchronous=NORMAL;")
        await conn.execute("PRAGMA temp_store=MEMORY;")
        await conn.execute("PRAGMA cache_size=-16000;")
        if str(self._db_path) != ":memory:":
            await conn.execute("PRAGMA mmap_size=67108864;")
        await conn.execute("PRAGMA foreign_keys=ON;")
        await conn.execute("PRAGMA busy_timeout=5000;")
        await conn.commit()
        self._conn = conn
        try:
            await self.initialize()
        except Exception:
            self._conn = None
            await conn.close()
            raise

    async def close(self) -> None:
        """Close the SQLite connection cleanly after flushing WAL checkpoints."""
        async with self._lock:
            if self._conn is not None:
                try:
                    await self._conn.execute("PRAGMA wal_checkpoint(PASSIVE);")
                    await self._conn.execute("PRAGMA optimize;")
                except Exception as exc:
                    logger.debug("SQLite shutdown optimization skipped: %s", exc)
                await self._conn.close()
                self._conn = None

    async def initialize(self) -> None:
        """Idempotently create all canonical SQLite tables and indexes atomically."""
        async with self._lock:
            try:
                await self.conn.executescript(CANONICAL_SCHEMA_SQL)
                await apply_migrations(self.conn)
                await self.conn.commit()
            except Exception:
                await self.conn.rollback()
                raise

    async def measure_latency_ms(self) -> float:
        """Measure round-trip SQLite query latency in milliseconds."""
        started = time.perf_counter()
        async with self._lock:
            cur = await self.conn.execute("SELECT 1")
            await cur.fetchone()
        return round((time.perf_counter() - started) * 1000.0, 2)

    async def health_stats(self) -> dict[str, int | str | bool]:
        """Return lightweight SQLite storage and journal health metrics."""
        async with self._lock:
            mode_cur = await self.conn.execute("PRAGMA journal_mode;")
            mode_row = await mode_cur.fetchone()
            pages_cur = await self.conn.execute("PRAGMA page_count;")
            pages_row = await pages_cur.fetchone()
            size_cur = await self.conn.execute("PRAGMA page_size;")
            size_row = await size_cur.fetchone()
            free_cur = await self.conn.execute("PRAGMA freelist_count;")
            free_row = await free_cur.fetchone()
            tbl_cur = await self.conn.execute(
                "SELECT COUNT(*) FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
            )
            tbl_row = await tbl_cur.fetchone()
        page_count = int(pages_row[0]) if pages_row else 0
        page_size = int(size_row[0]) if size_row else 0
        freelist = int(free_row[0]) if free_row else 0
        table_count = int(tbl_row[0]) if tbl_row else 0
        return {
            "journal_mode": str(mode_row[0]) if mode_row else "unknown",
            "schema_ready": table_count > 0,
            "table_count": table_count,
            "page_count": page_count,
            "page_size": page_size,
            "freelist_count": freelist,
            "size_bytes": page_count * page_size,
        }
