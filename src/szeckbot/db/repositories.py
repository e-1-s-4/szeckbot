"""Parameterized SQLite repositories for Szeckbot."""

from __future__ import annotations

import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from szeckbot.db.database import DatabaseManager
from szeckbot.db.models import (
    AnalyticsSummary,
    FavoriteRecord,
    FilterPresetRecord,
    GuildSessionRecord,
    GuildSettings,
    HistoryRecord,
    LastFmAccount,
    ListenBrainzAccount,
    MediaLibraryAccount,
    PlaylistItemRecord,
    PlaylistRecord,
    PodcastProgressRecord,
    QueueSnapshotRecord,
    QuizScoreRecord,
    RankedEntry,
    ScheduledPlayback,
    SoundboardClipRecord,
    SpotifyAccount,
    UserPreferences,
)
from szeckbot.security.secretbox import decrypt_secret, derive_encryption_key, encrypt_secret

MAX_PLAYLISTS_PER_USER = 10
MAX_ITEMS_PER_PLAYLIST = 100
MAX_FAVORITES_PER_USER = 500
MAX_FILTER_PRESETS_PER_USER = 25
MAX_SNAPSHOTS_PER_GUILD = 25
MAX_PLAYLIST_NAME_LEN = 64
MAX_PRESET_NAME_LEN = 32
MAX_TEXT_LEN = 300
MAX_URL_LEN = 2048

_SETTINGS_COLUMNS = frozenset(
    {
        "dj_role_id",
        "request_channel_id",
        "now_playing_channel_id",
        "now_playing_message_id",
        "default_volume",
        "max_queue_size",
        "max_track_duration",
        "inactivity_timeout",
        "autoplay_default",
        "vote_skip_ratio",
        "fair_queue",
        "stay_24_7",
        "announce_tracks",
        "loudnorm",
        "sponsorblock",
        "sponsorblock_categories",
        "autoplay_mode",
        "crossfade_seconds",
        "dj_only_queue",
        "max_user_queue_items",
        "enabled_sources",
        "disabled_sources",
        "allowed_text_channel_ids",
        "blocked_words_json",
        "audit_channel_id",
        "soundboard_enabled",
        "locale",
        "player_style",
        "voice_channel_status",
        "voice_ducking",
        "duck_volume_pct",
        "message_pruning",
        "idle_fallback_type",
        "idle_fallback_value",
        "np_controls",
        "tts_enabled",
        "weekly_recap_channel_id",
    }
)

_BOOL_SETTINGS = frozenset(
    {
        "autoplay_default",
        "fair_queue",
        "stay_24_7",
        "announce_tracks",
        "loudnorm",
        "sponsorblock",
        "dj_only_queue",
        "soundboard_enabled",
        "voice_channel_status",
        "voice_ducking",
        "message_pruning",
        "tts_enabled",
    }
)


@dataclass(frozen=True, slots=True)
class TrackInput:
    title: str
    url: str
    artist: str = "Unknown"
    duration: int | None = None
    thumbnail_url: str | None = None
    provider: str = "youtube"


def _clip(value: str, max_len: int) -> str:
    cleaned = value.strip()
    return cleaned[:max_len] if len(cleaned) > max_len else cleaned


class PodcastRepository:
    """Per-user podcast episode resume positions."""

    def __init__(self, db: DatabaseManager) -> None:
        self._db = db

    async def get_progress(self, user_id: int, episode_key: str) -> PodcastProgressRecord | None:
        async with self._db.lock:
            cur = await self._db.conn.execute(
                "SELECT * FROM podcast_progress WHERE user_id = ? AND episode_key = ?",
                (int(user_id), episode_key),
            )
            row = await cur.fetchone()
        return self._row_to_record(row) if row is not None else None

    async def list_progress(self, user_id: int, *, limit: int = 50) -> list[PodcastProgressRecord]:
        bounded = max(1, min(int(limit), 100))
        async with self._db.lock:
            cur = await self._db.conn.execute(
                "SELECT * FROM podcast_progress WHERE user_id = ? "
                "ORDER BY updated_at DESC, episode_key ASC LIMIT ?",
                (int(user_id), bounded),
            )
            rows = await cur.fetchall()
        return [self._row_to_record(row) for row in rows]

    async def save_progress(
        self,
        *,
        user_id: int,
        feed_url: str,
        episode_key: str,
        title: str,
        position_seconds: float,
        duration: int | None = None,
    ) -> None:
        feed = _clip(feed_url or "", MAX_URL_LEN)
        key = _clip(episode_key or "", MAX_TEXT_LEN)
        if not feed or not key or int(user_id) <= 0:
            return
        pos = max(0.0, float(position_seconds or 0.0))
        dur = int(duration) if isinstance(duration, int) and duration > 0 else None
        if dur is not None and pos >= max(0.0, dur - 10.0):
            await self.clear_progress(user_id=int(user_id), episode_key=key)
            return
        if pos < 1.0:
            await self.clear_progress(user_id=int(user_id), episode_key=key)
            return
        clean_title = _clip(title or "", 200)
        async with self._db.lock:
            await self._db.conn.execute(
                """
                INSERT INTO podcast_progress (
                    user_id, feed_url, episode_key, episode_title, position_seconds, duration
                ) VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(user_id, episode_key) DO UPDATE SET
                    feed_url = excluded.feed_url,
                    episode_title = excluded.episode_title,
                    position_seconds = excluded.position_seconds,
                    duration = excluded.duration,
                    updated_at = CURRENT_TIMESTAMP
                """,
                (int(user_id), feed, key, clean_title, pos, dur),
            )
            await self._db.conn.commit()

    async def clear_progress(
        self,
        *,
        user_id: int,
        feed_url: str | None = None,
        episode_key: str | None = None,
    ) -> int:
        clauses = ["user_id = ?"]
        params: list[Any] = [int(user_id)]
        if feed_url:
            clauses.append("feed_url = ?")
            params.append(_clip(feed_url, MAX_URL_LEN))
        if episode_key:
            clauses.append("episode_key = ?")
            params.append(_clip(episode_key, MAX_TEXT_LEN))
        async with self._db.lock:
            cur = await self._db.conn.execute(
                f"DELETE FROM podcast_progress WHERE {' AND '.join(clauses)}",  # noqa: S608
                tuple(params),
            )
            await self._db.conn.commit()
            return int(cur.rowcount or 0)

    @staticmethod
    def _row_to_record(row: Any) -> PodcastProgressRecord:
        raw_duration = row["duration"]
        return PodcastProgressRecord(
            user_id=int(row["user_id"]),
            feed_url=str(row["feed_url"]),
            episode_key=str(row["episode_key"]),
            episode_title=str(row["episode_title"] or ""),
            position_seconds=max(0.0, float(row["position_seconds"] or 0.0)),
            duration=int(raw_duration) if raw_duration is not None else None,
            updated_at=str(row["updated_at"] or ""),
        )


class SettingsRepository:
    """Per-guild settings repository with bounded write-through memory cache."""

    def __init__(self, db: DatabaseManager) -> None:
        self._db = db
        self._cache: dict[int, GuildSettings] = {}

    def _cache_put(self, guild_id: int, settings: GuildSettings) -> GuildSettings:
        if guild_id not in self._cache and len(self._cache) >= 5000:
            self._cache.pop(next(iter(self._cache)))
        self._cache[guild_id] = settings
        return settings

    async def get_settings(self, guild_id: int) -> GuildSettings:
        cached = self._cache.get(guild_id)
        if cached is not None:
            return cached

        async with self._db.lock:
            cached = self._cache.get(guild_id)
            if cached is not None:
                return cached

            cursor = await self._db.conn.execute(
                "SELECT * FROM guild_settings WHERE guild_id = ?",
                (guild_id,),
            )
            row = await cursor.fetchone()
            if row is None:
                await self._db.conn.execute(
                    "INSERT OR IGNORE INTO guild_settings (guild_id) VALUES (?)",
                    (guild_id,),
                )
                await self._db.conn.commit()
                return self._cache_put(guild_id, GuildSettings(guild_id=guild_id))

            keys = set(row.keys())
            defaults = GuildSettings(guild_id=guild_id)

            def _raw(key: str) -> Any:
                return row[key] if key in keys else None

            def _as_int(
                key: str, default: int, *, lo: int | None = None, hi: int | None = None
            ) -> int:
                raw_val = _raw(key)
                try:
                    parsed = int(raw_val)
                except (TypeError, ValueError):
                    parsed = default
                if lo is not None:
                    parsed = max(lo, parsed)
                if hi is not None:
                    parsed = min(hi, parsed)
                return parsed

            def _as_optional_int(key: str) -> int | None:
                raw_val = _raw(key)
                if raw_val is None:
                    return None
                try:
                    return int(raw_val)
                except (TypeError, ValueError):
                    return None

            def _as_float(
                key: str, default: float, *, lo: float | None = None, hi: float | None = None
            ) -> float:
                raw_val = _raw(key)
                try:
                    parsed = float(raw_val)
                except (TypeError, ValueError):
                    parsed = default
                if parsed != parsed or parsed in {float("inf"), float("-inf")}:
                    parsed = default
                if lo is not None:
                    parsed = max(lo, parsed)
                if hi is not None:
                    parsed = min(hi, parsed)
                return parsed

            def _as_bool(key: str, default: bool) -> bool:
                raw_val = _raw(key)
                if raw_val is None:
                    return default
                if isinstance(raw_val, str):
                    low = raw_val.strip().lower()
                    if low in {"1", "true", "yes", "on"}:
                        return True
                    if low in {"0", "false", "no", "off", ""}:
                        return False
                    return default
                try:
                    return bool(int(raw_val))
                except (TypeError, ValueError):
                    return default

            def _as_str(key: str, default: str) -> str:
                raw_val = _raw(key)
                return default if raw_val is None else str(raw_val)

            locale = _as_str("locale", defaults.locale)
            if locale not in {"en", "de", "es", "fr", "pt-BR", "tr", "ja", "ru"}:
                locale = "en"
            player_style = _as_str("player_style", defaults.player_style)
            if player_style not in {"modern", "classic"}:
                player_style = "modern"
            autoplay_mode = _as_str("autoplay_mode", defaults.autoplay_mode)
            if autoplay_mode not in {"balanced", "discovery", "artist", "chill"}:
                autoplay_mode = "balanced"
            idle_fallback_type = _as_str("idle_fallback_type", defaults.idle_fallback_type)
            if idle_fallback_type not in {"none", "playlist", "radio"}:
                idle_fallback_type = "none"

            settings = GuildSettings(
                guild_id=guild_id,
                dj_role_id=_as_optional_int("dj_role_id"),
                request_channel_id=_as_optional_int("request_channel_id"),
                now_playing_channel_id=_as_optional_int("now_playing_channel_id"),
                now_playing_message_id=_as_optional_int("now_playing_message_id"),
                default_volume=_as_int("default_volume", defaults.default_volume, lo=0, hi=200),
                max_queue_size=_as_int("max_queue_size", defaults.max_queue_size, lo=1),
                max_track_duration=_as_int("max_track_duration", defaults.max_track_duration, lo=0),
                inactivity_timeout=_as_int("inactivity_timeout", defaults.inactivity_timeout, lo=0),
                autoplay_default=_as_bool("autoplay_default", defaults.autoplay_default),
                vote_skip_ratio=_as_float(
                    "vote_skip_ratio", defaults.vote_skip_ratio, lo=0.1, hi=1.0
                ),
                fair_queue=_as_bool("fair_queue", defaults.fair_queue),
                stay_24_7=_as_bool("stay_24_7", defaults.stay_24_7),
                announce_tracks=_as_bool("announce_tracks", defaults.announce_tracks),
                loudnorm=_as_bool("loudnorm", defaults.loudnorm),
                sponsorblock=_as_bool("sponsorblock", defaults.sponsorblock),
                sponsorblock_categories=_as_str(
                    "sponsorblock_categories", defaults.sponsorblock_categories
                ),
                autoplay_mode=autoplay_mode,
                crossfade_seconds=_as_float(
                    "crossfade_seconds", defaults.crossfade_seconds, lo=0.0, hi=10.0
                ),
                dj_only_queue=_as_bool("dj_only_queue", defaults.dj_only_queue),
                max_user_queue_items=_as_int(
                    "max_user_queue_items", defaults.max_user_queue_items, lo=0
                ),
                enabled_sources=_as_str("enabled_sources", defaults.enabled_sources),
                disabled_sources=_as_str("disabled_sources", defaults.disabled_sources),
                allowed_text_channel_ids=_as_str(
                    "allowed_text_channel_ids", defaults.allowed_text_channel_ids
                ),
                blocked_words_json=_as_str("blocked_words_json", defaults.blocked_words_json),
                audit_channel_id=_as_optional_int("audit_channel_id"),
                soundboard_enabled=_as_bool("soundboard_enabled", defaults.soundboard_enabled),
                locale=locale,
                player_style=player_style,
                voice_channel_status=_as_bool(
                    "voice_channel_status", defaults.voice_channel_status
                ),
                voice_ducking=_as_bool("voice_ducking", defaults.voice_ducking),
                duck_volume_pct=_as_int("duck_volume_pct", defaults.duck_volume_pct, lo=0, hi=100),
                message_pruning=_as_bool("message_pruning", defaults.message_pruning),
                idle_fallback_type=idle_fallback_type,
                idle_fallback_value=_as_str("idle_fallback_value", defaults.idle_fallback_value),
                np_controls=_as_str("np_controls", defaults.np_controls),
                tts_enabled=_as_bool("tts_enabled", defaults.tts_enabled),
                weekly_recap_channel_id=_as_optional_int("weekly_recap_channel_id"),
            )
            return self._cache_put(guild_id, settings)

    async def update_settings(self, guild_id: int, **updates: Any) -> GuildSettings:
        invalid = set(updates.keys()) - _SETTINGS_COLUMNS
        if invalid:
            raise ValueError(f"Unsupported guild setting(s): {', '.join(sorted(invalid))}")
        if not updates:
            return await self.get_settings(guild_id)

        await self.get_settings(guild_id)
        columns: list[str] = []
        values: list[Any] = []
        for key, val in updates.items():
            columns.append(f"{key} = ?")
            if key in _BOOL_SETTINGS:
                values.append(1 if val else 0)
            else:
                values.append(val)
        values.append(guild_id)

        sql = (
            f"UPDATE guild_settings SET {', '.join(columns)}, "  # noqa: S608
            "updated_at = CURRENT_TIMESTAMP WHERE guild_id = ?"
        )
        async with self._db.lock:
            await self._db.conn.execute(sql, tuple(values))
            await self._db.conn.commit()
            self._cache.pop(guild_id, None)
        return await self.get_settings(guild_id)

    async def set_now_playing_message(
        self, guild_id: int, channel_id: int | None, message_id: int | None
    ) -> None:
        await self.update_settings(
            guild_id,
            now_playing_channel_id=channel_id,
            now_playing_message_id=message_id,
        )

    async def list_weekly_recap_guilds(self) -> list[tuple[int, int, str]]:
        """Return (guild_id, channel_id, last_sent_week_key) for opted-in weekly recaps."""
        async with self._db.lock:
            cur = await self._db.conn.execute(
                "SELECT guild_id, weekly_recap_channel_id, weekly_recap_last_week "
                "FROM guild_settings WHERE weekly_recap_channel_id IS NOT NULL"
            )
            rows = await cur.fetchall()
        return [
            (
                int(row["guild_id"]),
                int(row["weekly_recap_channel_id"]),
                str(row["weekly_recap_last_week"] or ""),
            )
            for row in rows
            if row["weekly_recap_channel_id"] is not None
        ]

    async def mark_weekly_recap_sent(self, guild_id: int, week_key: str) -> None:
        """Record the ISO-week start already delivered/skipped for a guild."""
        async with self._db.lock:
            await self._db.conn.execute(
                "UPDATE guild_settings SET weekly_recap_last_week = ? WHERE guild_id = ?",
                (str(week_key)[:16], int(guild_id)),
            )
            await self._db.conn.commit()

    async def list_request_channel_guilds(self) -> list[int]:
        """Return guild IDs with a dedicated request channel configured."""
        async with self._db.lock:
            cur = await self._db.conn.execute(
                "SELECT guild_id FROM guild_settings WHERE request_channel_id IS NOT NULL"
            )
            rows = await cur.fetchall()
        return [int(row["guild_id"]) for row in rows]


class PlaylistRepository:
    """Persistent personal and guild-shared playlists."""

    def __init__(
        self,
        db: DatabaseManager,
        *,
        max_playlists_per_user: int = MAX_PLAYLISTS_PER_USER,
        max_items_per_playlist: int = MAX_ITEMS_PER_PLAYLIST,
    ) -> None:
        self._db = db
        self.max_playlists_per_user = max(1, int(max_playlists_per_user))
        self.max_items_per_playlist = max(1, int(max_items_per_playlist))

    async def create_playlist(
        self,
        guild_id: int,
        owner_id: int,
        name: str,
        *,
        visibility: str = "private",
    ) -> PlaylistRecord:
        clean_name = _clip(name, MAX_PLAYLIST_NAME_LEN)
        if not clean_name:
            raise ValueError("Playlist name cannot be empty.")
        if visibility not in {"private", "shared"}:
            raise ValueError("Visibility must be 'private' or 'shared'.")

        async with self._db.lock:
            count_cur = await self._db.conn.execute(
                "SELECT COUNT(*) AS cnt FROM playlists WHERE guild_id = ? AND owner_id = ?",
                (guild_id, owner_id),
            )
            cnt_row = await count_cur.fetchone()
            if cnt_row and int(cnt_row["cnt"]) >= self.max_playlists_per_user:
                raise ValueError(
                    f"Maximum playlists limit ({self.max_playlists_per_user}) reached."
                )

            existing_cur = await self._db.conn.execute(
                """
                SELECT id FROM playlists
                WHERE guild_id = ? AND owner_id = ? AND LOWER(name) = LOWER(?)
                """,
                (guild_id, owner_id, clean_name),
            )
            if await existing_cur.fetchone() is not None:
                raise ValueError(f"Playlist '{clean_name}' already exists.")

            cur = await self._db.conn.execute(
                """
                INSERT INTO playlists (guild_id, owner_id, name, visibility)
                VALUES (?, ?, ?, ?)
                """,
                (guild_id, owner_id, clean_name, visibility),
            )
            await self._db.conn.commit()
            playlist_id = int(cur.lastrowid or 0)

        record = await self.get_playlist_by_id(playlist_id)
        if record is None:
            raise RuntimeError("Failed to read created playlist.")
        return record

    async def get_playlist_by_id(self, playlist_id: int) -> PlaylistRecord | None:
        async with self._db.lock:
            cur = await self._db.conn.execute(
                """
                SELECT p.*,
                       COUNT(pi.id) AS item_count,
                       COALESCE((SELECT SUM(pv.vote) FROM playlist_votes pv WHERE pv.playlist_id = p.id), 0) AS vote_score
                FROM playlists p
                LEFT JOIN playlist_items pi ON pi.playlist_id = p.id
                WHERE p.id = ?
                GROUP BY p.id
                """,
                (playlist_id,),
            )
            row = await cur.fetchone()
            return _row_to_playlist(row) if row else None

    async def get_accessible_playlist(
        self, guild_id: int, user_id: int, name: str
    ) -> PlaylistRecord | None:
        clean_name = _clip(name, MAX_PLAYLIST_NAME_LEN)
        async with self._db.lock:
            cur = await self._db.conn.execute(
                """
                SELECT p.*,
                       COUNT(pi.id) AS item_count,
                       COALESCE((SELECT SUM(pv.vote) FROM playlist_votes pv WHERE pv.playlist_id = p.id), 0) AS vote_score
                FROM playlists p
                LEFT JOIN playlist_items pi ON pi.playlist_id = p.id
                WHERE p.guild_id = ?
                  AND LOWER(p.name) = LOWER(?)
                  AND (p.owner_id = ? OR p.visibility = 'shared')
                GROUP BY p.id
                ORDER BY CASE WHEN p.owner_id = ? THEN 0 ELSE 1 END
                LIMIT 1
                """,
                (guild_id, clean_name, user_id, user_id),
            )
            row = await cur.fetchone()
            return _row_to_playlist(row) if row else None

    async def list_accessible_playlists(self, guild_id: int, user_id: int) -> list[PlaylistRecord]:
        async with self._db.lock:
            cur = await self._db.conn.execute(
                """
                SELECT p.*,
                       COUNT(pi.id) AS item_count,
                       COALESCE((SELECT SUM(pv.vote) FROM playlist_votes pv WHERE pv.playlist_id = p.id), 0) AS vote_score
                FROM playlists p
                LEFT JOIN playlist_items pi ON pi.playlist_id = p.id
                WHERE p.guild_id = ? AND (p.owner_id = ? OR p.visibility = 'shared')
                GROUP BY p.id
                ORDER BY vote_score DESC, p.updated_at DESC, p.name ASC
                """,
                (guild_id, user_id),
            )
            rows = await cur.fetchall()
            return [_row_to_playlist(r) for r in rows]

    async def delete_playlist(self, guild_id: int, owner_id: int, name: str) -> bool:
        clean_name = _clip(name, MAX_PLAYLIST_NAME_LEN)
        async with self._db.lock:
            cur = await self._db.conn.execute(
                """
                DELETE FROM playlists
                WHERE guild_id = ? AND owner_id = ? AND LOWER(name) = LOWER(?)
                """,
                (guild_id, owner_id, clean_name),
            )
            await self._db.conn.commit()
            return cur.rowcount > 0

    async def rename_playlist(
        self, guild_id: int, owner_id: int, old_name: str, new_name: str
    ) -> PlaylistRecord:
        clean_old = _clip(old_name, MAX_PLAYLIST_NAME_LEN)
        clean_new = _clip(new_name, MAX_PLAYLIST_NAME_LEN)
        if not clean_new:
            raise ValueError("New playlist name cannot be empty.")

        async with self._db.lock:
            cur = await self._db.conn.execute(
                """
                SELECT id FROM playlists
                WHERE guild_id = ? AND owner_id = ? AND LOWER(name) = LOWER(?)
                """,
                (guild_id, owner_id, clean_old),
            )
            row = await cur.fetchone()
            if row is None:
                raise ValueError(f"Playlist '{clean_old}' not found.")
            playlist_id = int(row["id"])

            dup_cur = await self._db.conn.execute(
                """
                SELECT id FROM playlists
                WHERE guild_id = ? AND owner_id = ? AND LOWER(name) = LOWER(?) AND id != ?
                """,
                (guild_id, owner_id, clean_new, playlist_id),
            )
            if await dup_cur.fetchone() is not None:
                raise ValueError(f"Playlist '{clean_new}' already exists.")

            await self._db.conn.execute(
                """
                UPDATE playlists
                SET name = ?, updated_at = CURRENT_TIMESTAMP
                WHERE id = ?
                """,
                (clean_new, playlist_id),
            )
            await self._db.conn.commit()

        updated = await self.get_playlist_by_id(playlist_id)
        if updated is None:
            raise RuntimeError("Renamed playlist missing.")
        return updated

    async def set_visibility(
        self, guild_id: int, owner_id: int, name: str, visibility: str
    ) -> PlaylistRecord:
        if visibility not in {"private", "shared"}:
            raise ValueError("Visibility must be 'private' or 'shared'.")
        clean_name = _clip(name, MAX_PLAYLIST_NAME_LEN)
        async with self._db.lock:
            cur = await self._db.conn.execute(
                """
                SELECT id FROM playlists
                WHERE guild_id = ? AND owner_id = ? AND LOWER(name) = LOWER(?)
                """,
                (guild_id, owner_id, clean_name),
            )
            row = await cur.fetchone()
            if row is None:
                raise ValueError(f"Playlist '{clean_name}' not found.")
            playlist_id = int(row["id"])

            await self._db.conn.execute(
                """
                UPDATE playlists
                SET visibility = ?, updated_at = CURRENT_TIMESTAMP
                WHERE id = ?
                """,
                (visibility, playlist_id),
            )
            await self._db.conn.commit()

        updated = await self.get_playlist_by_id(playlist_id)
        if updated is None:
            raise RuntimeError("Updated playlist missing.")
        return updated

    async def get_items(self, playlist_id: int) -> list[PlaylistItemRecord]:
        async with self._db.lock:
            cur = await self._db.conn.execute(
                """
                SELECT * FROM playlist_items
                WHERE playlist_id = ?
                ORDER BY position ASC, id ASC
                """,
                (playlist_id,),
            )
            rows = await cur.fetchall()
            return [_row_to_playlist_item(r) for r in rows]

    async def add_items(self, playlist_id: int, added_by: int, tracks: list[TrackInput]) -> int:
        if not tracks:
            return 0
        async with self._db.lock:
            cur = await self._db.conn.execute(
                "SELECT COUNT(*) AS cnt FROM playlist_items WHERE playlist_id = ?",
                (playlist_id,),
            )
            row = await cur.fetchone()
            current_count = int(row["cnt"]) if row else 0
            available = self.max_items_per_playlist - current_count
            if available <= 0:
                raise ValueError(
                    f"Playlist has reached the {self.max_items_per_playlist}-track limit."
                )

            to_add = tracks[:available]
            try:
                await self._db.conn.execute("BEGIN")
                for offset, track in enumerate(to_add, start=1):
                    await self._db.conn.execute(
                        """
                        INSERT INTO playlist_items (
                            playlist_id, position, title, url, artist,
                            duration, thumbnail_url, provider, added_by
                        )
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            playlist_id,
                            current_count + offset,
                            _clip(track.title, MAX_TEXT_LEN) or "Unknown Title",
                            _clip(track.url, MAX_URL_LEN),
                            _clip(track.artist, MAX_TEXT_LEN) or "Unknown",
                            track.duration,
                            _clip(track.thumbnail_url, MAX_URL_LEN)
                            if track.thumbnail_url
                            else None,
                            _clip(track.provider, 64) or "youtube",
                            added_by,
                        ),
                    )
                await self._db.conn.execute(
                    "UPDATE playlists SET updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                    (playlist_id,),
                )
                await self._db.conn.commit()
            except Exception:
                await self._db.conn.rollback()
                raise
            return len(to_add)

    async def remove_item(self, playlist_id: int, position: int) -> PlaylistItemRecord | None:
        async with self._db.lock:
            cur = await self._db.conn.execute(
                "SELECT * FROM playlist_items WHERE playlist_id = ? AND position = ?",
                (playlist_id, position),
            )
            row = await cur.fetchone()
            if row is None:
                return None
            removed = _row_to_playlist_item(row)
            try:
                await self._db.conn.execute("BEGIN")
                await self._db.conn.execute(
                    "DELETE FROM playlist_items WHERE id = ?",
                    (removed.id,),
                )
                await self._db.conn.execute(
                    """
                    UPDATE playlist_items
                    SET position = position - 1
                    WHERE playlist_id = ? AND position > ?
                    """,
                    (playlist_id, position),
                )
                await self._db.conn.execute(
                    "UPDATE playlists SET updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                    (playlist_id,),
                )
                await self._db.conn.commit()
            except Exception:
                await self._db.conn.rollback()
                raise
            return removed

    async def move_item(self, playlist_id: int, from_pos: int, to_pos: int) -> bool:
        if from_pos == to_pos:
            return True
        async with self._db.lock:
            cur = await self._db.conn.execute(
                "SELECT id FROM playlist_items WHERE playlist_id = ? ORDER BY position ASC",
                (playlist_id,),
            )
            rows = await cur.fetchall()
            ids = [int(r["id"]) for r in rows]
            if not (1 <= from_pos <= len(ids) and 1 <= to_pos <= len(ids)):
                return False

            moved_id = ids.pop(from_pos - 1)
            ids.insert(to_pos - 1, moved_id)
            try:
                await self._db.conn.execute("BEGIN")
                for idx, item_id in enumerate(ids, start=1):
                    await self._db.conn.execute(
                        "UPDATE playlist_items SET position = ? WHERE id = ?",
                        (idx, item_id),
                    )
                await self._db.conn.execute(
                    "UPDATE playlists SET updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                    (playlist_id,),
                )
                await self._db.conn.commit()
            except Exception:
                await self._db.conn.rollback()
                raise
            return True

    async def vote_playlist(self, playlist_id: int, user_id: int, vote: int = 1) -> int:
        """Cast or clear a user vote (+1, -1, or 0 to remove) and return net score."""
        if vote not in {-1, 0, 1}:
            raise ValueError("Vote must be -1, 0, or 1.")
        async with self._db.lock:
            if vote == 0:
                await self._db.conn.execute(
                    "DELETE FROM playlist_votes WHERE playlist_id = ? AND user_id = ?",
                    (playlist_id, user_id),
                )
            else:
                await self._db.conn.execute(
                    """
                    INSERT INTO playlist_votes (playlist_id, user_id, vote)
                    VALUES (?, ?, ?)
                    ON CONFLICT(playlist_id, user_id) DO UPDATE SET
                        vote = excluded.vote,
                        created_at = CURRENT_TIMESTAMP
                    """,
                    (playlist_id, user_id, vote),
                )
            await self._db.conn.commit()
            cur = await self._db.conn.execute(
                "SELECT COALESCE(SUM(vote), 0) AS score FROM playlist_votes WHERE playlist_id = ?",
                (playlist_id,),
            )
            row = await cur.fetchone()
            return int(row["score"]) if row else 0

    async def export_playlist_data(self, playlist_id: int) -> dict[str, Any] | None:
        """Return a JSON-serializable snapshot of a playlist and its items."""
        pl = await self.get_playlist_by_id(playlist_id)
        if pl is None:
            return None
        items = await self.get_items(playlist_id)
        return {
            "name": pl.name,
            "visibility": pl.visibility,
            "vote_score": pl.vote_score,
            "share_code": pl.share_code,
            "item_count": len(items),
            "tracks": [
                {
                    "position": item.position,
                    "title": item.title,
                    "artist": item.artist,
                    "url": item.url,
                    "duration": item.duration,
                    "provider": item.provider,
                }
                for item in items
            ],
        }

    async def export_playlist_text(self, playlist_id: int) -> str | None:
        """Return a plain-text newline-separated URL list for a playlist."""
        pl = await self.get_playlist_by_id(playlist_id)
        if pl is None:
            return None
        items = await self.get_items(playlist_id)
        return "\n".join(item.url for item in items if item.url) + ("\n" if items else "")

    async def generate_share_code(self, guild_id: int, owner_id: int, name: str) -> str:
        """Create or return a short collaborative share code for a playlist."""
        clean_name = _clip(name, MAX_PLAYLIST_NAME_LEN)
        async with self._db.lock:
            cur = await self._db.conn.execute(
                """
                SELECT id, share_code FROM playlists
                WHERE guild_id = ? AND owner_id = ? AND LOWER(name) = LOWER(?)
                """,
                (guild_id, owner_id, clean_name),
            )
            row = await cur.fetchone()
            if row is None:
                raise ValueError(f"Playlist '{clean_name}' not found.")
            existing_code = row["share_code"]
            if existing_code:
                return str(existing_code)
            code = f"SZK-{secrets.token_hex(3).upper()}"
            await self._db.conn.execute(
                "UPDATE playlists SET share_code = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                (code, int(row["id"])),
            )
            await self._db.conn.commit()
            return code

    async def clone_by_share_code(
        self, share_code: str, *, target_guild_id: int, new_owner_id: int
    ) -> PlaylistRecord:
        """Clone a shared playlist by code into the user's library."""
        clean_code = share_code.strip().upper()[:24]
        async with self._db.lock:
            cur = await self._db.conn.execute(
                "SELECT * FROM playlists WHERE UPPER(share_code) = ?",
                (clean_code,),
            )
            row = await cur.fetchone()
            if row is None:
                raise ValueError("Invalid or unknown playlist share code.")
            source_id = int(row["id"])
            base_name = str(row["name"])[:50]

            cnt_cur = await self._db.conn.execute(
                "SELECT COUNT(*) AS cnt FROM playlists WHERE guild_id = ? AND owner_id = ?",
                (target_guild_id, new_owner_id),
            )
            cnt_row = await cnt_cur.fetchone()
            if cnt_row and int(cnt_row["cnt"]) >= self.max_playlists_per_user:
                raise ValueError(
                    f"Maximum playlists limit ({self.max_playlists_per_user}) reached."
                )

            candidate_name = base_name
            suffix = 1
            while True:
                dup = await self._db.conn.execute(
                    """
                    SELECT id FROM playlists
                    WHERE guild_id = ? AND owner_id = ? AND LOWER(name) = LOWER(?)
                    """,
                    (target_guild_id, new_owner_id, candidate_name),
                )
                if await dup.fetchone() is None:
                    break
                suffix += 1
                candidate_name = f"{base_name[:45]} ({suffix})"

            items_cur = await self._db.conn.execute(
                "SELECT * FROM playlist_items WHERE playlist_id = ? ORDER BY position ASC",
                (source_id,),
            )
            source_items = await items_cur.fetchall()

            ins = await self._db.conn.execute(
                """
                INSERT INTO playlists (guild_id, owner_id, name, visibility)
                VALUES (?, ?, ?, 'private')
                """,
                (target_guild_id, new_owner_id, candidate_name),
            )
            new_id = int(ins.lastrowid or 0)
            for item in source_items:
                await self._db.conn.execute(
                    """
                    INSERT INTO playlist_items (
                        playlist_id, position, title, url, artist,
                        duration, thumbnail_url, provider, added_by
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        new_id,
                        int(item["position"]),
                        str(item["title"]),
                        str(item["url"]),
                        str(item["artist"]),
                        item["duration"],
                        item["thumbnail_url"],
                        str(item["provider"]),
                        new_owner_id,
                    ),
                )
            await self._db.conn.commit()
        cloned = await self.get_playlist_by_id(new_id)
        if cloned is None:
            raise RuntimeError("Failed to read cloned playlist.")
        return cloned


class FavoritesRepository:
    """User favorite tracks repository."""

    def __init__(self, db: DatabaseManager) -> None:
        self._db = db

    async def add_favorite(self, user_id: int, track: TrackInput) -> bool:
        clean_url = _clip(track.url, MAX_URL_LEN)
        async with self._db.lock:
            exists_cur = await self._db.conn.execute(
                "SELECT id FROM favorites WHERE user_id = ? AND url = ?",
                (user_id, clean_url),
            )
            if await exists_cur.fetchone() is not None:
                return False

            cnt_cur = await self._db.conn.execute(
                "SELECT COUNT(*) AS cnt FROM favorites WHERE user_id = ?",
                (user_id,),
            )
            cnt_row = await cnt_cur.fetchone()
            if cnt_row and int(cnt_row["cnt"]) >= MAX_FAVORITES_PER_USER:
                raise ValueError(f"Maximum favorites limit ({MAX_FAVORITES_PER_USER}) reached.")

            await self._db.conn.execute(
                """
                INSERT INTO favorites (user_id, title, url, artist, duration, thumbnail_url, provider)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    user_id,
                    _clip(track.title, MAX_TEXT_LEN) or "Unknown Title",
                    clean_url,
                    _clip(track.artist, MAX_TEXT_LEN) or "Unknown",
                    track.duration,
                    _clip(track.thumbnail_url, MAX_URL_LEN) if track.thumbnail_url else None,
                    _clip(track.provider, 64) or "youtube",
                ),
            )
            await self._db.conn.commit()
            return True

    async def remove_favorite(self, user_id: int, url: str) -> bool:
        clean_url = _clip(url, MAX_URL_LEN)
        async with self._db.lock:
            cur = await self._db.conn.execute(
                "DELETE FROM favorites WHERE user_id = ? AND url = ?",
                (user_id, clean_url),
            )
            await self._db.conn.commit()
            return cur.rowcount > 0

    async def toggle_favorite(self, user_id: int, track: TrackInput) -> bool:
        """Atomically toggle a track in user's favorites. Returns True if now favorited."""
        clean_url = _clip(track.url, MAX_URL_LEN)
        async with self._db.lock:
            exists_cur = await self._db.conn.execute(
                "SELECT id FROM favorites WHERE user_id = ? AND url = ?",
                (user_id, clean_url),
            )
            existing = await exists_cur.fetchone()
            if existing is not None:
                await self._db.conn.execute(
                    "DELETE FROM favorites WHERE id = ?",
                    (int(existing["id"]),),
                )
                await self._db.conn.commit()
                return False

            cnt_cur = await self._db.conn.execute(
                "SELECT COUNT(*) AS cnt FROM favorites WHERE user_id = ?",
                (user_id,),
            )
            cnt_row = await cnt_cur.fetchone()
            if cnt_row and int(cnt_row["cnt"]) >= MAX_FAVORITES_PER_USER:
                raise ValueError(f"Maximum favorites limit ({MAX_FAVORITES_PER_USER}) reached.")

            await self._db.conn.execute(
                """
                INSERT INTO favorites (user_id, title, url, artist, duration, thumbnail_url, provider)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    user_id,
                    _clip(track.title, MAX_TEXT_LEN) or "Unknown Title",
                    clean_url,
                    _clip(track.artist, MAX_TEXT_LEN) or "Unknown",
                    track.duration,
                    _clip(track.thumbnail_url, MAX_URL_LEN) if track.thumbnail_url else None,
                    _clip(track.provider, 64) or "youtube",
                ),
            )
            await self._db.conn.commit()
            return True

    async def remove_favorite_by_index(self, user_id: int, index: int) -> FavoriteRecord | None:
        favorites = await self.list_favorites(user_id, limit=MAX_FAVORITES_PER_USER)
        if not (1 <= index <= len(favorites)):
            return None
        target = favorites[index - 1]
        async with self._db.lock:
            await self._db.conn.execute("DELETE FROM favorites WHERE id = ?", (target.id,))
            await self._db.conn.commit()
        return target

    async def is_favorite(self, user_id: int, url: str) -> bool:
        clean_url = _clip(url, MAX_URL_LEN)
        async with self._db.lock:
            cur = await self._db.conn.execute(
                "SELECT 1 FROM favorites WHERE user_id = ? AND url = ? LIMIT 1",
                (user_id, clean_url),
            )
            return await cur.fetchone() is not None

    async def list_favorites(self, user_id: int, *, limit: int = 50) -> list[FavoriteRecord]:
        async with self._db.lock:
            cur = await self._db.conn.execute(
                """
                SELECT * FROM favorites
                WHERE user_id = ?
                ORDER BY id DESC
                LIMIT ?
                """,
                (user_id, limit),
            )
            rows = await cur.fetchall()
            return [_row_to_favorite(r) for r in rows]


class HistoryRepository:
    """Playback history and listening analytics repository."""

    def __init__(self, db: DatabaseManager) -> None:
        self._db = db

    async def record_play(
        self,
        *,
        guild_id: int,
        user_id: int,
        track_key: str,
        title: str,
        url: str,
        artist: str,
        duration: int | None,
        provider: str,
        status: str = "played",
    ) -> int:
        safe_status = status if status in {"played", "skipped"} else "played"
        async with self._db.lock:
            cur = await self._db.conn.execute(
                """
                INSERT INTO play_history (
                    guild_id, user_id, track_key, title, url, artist, duration, provider, status
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    guild_id,
                    user_id,
                    _clip(track_key, MAX_URL_LEN),
                    _clip(title, MAX_TEXT_LEN) or "Unknown Title",
                    _clip(url, MAX_URL_LEN),
                    _clip(artist, MAX_TEXT_LEN) or "Unknown",
                    duration,
                    _clip(provider, 64) or "youtube",
                    safe_status,
                ),
            )
            await self._db.conn.commit()
            return int(cur.lastrowid or 0)

    async def mark_status(self, history_id: int, status: str) -> None:
        if history_id <= 0 or status not in {"played", "skipped"}:
            return
        async with self._db.lock:
            await self._db.conn.execute(
                "UPDATE play_history SET status = ? WHERE id = ?",
                (status, history_id),
            )
            await self._db.conn.commit()

    async def get_guild_history_page(
        self, guild_id: int, *, page: int = 1, page_size: int = 15
    ) -> tuple[list[HistoryRecord], int]:
        safe_size = max(1, min(50, page_size))
        safe_page = max(1, page)
        offset = (safe_page - 1) * safe_size
        async with self._db.lock:
            cnt_cur = await self._db.conn.execute(
                "SELECT COUNT(*) AS cnt FROM play_history WHERE guild_id = ?",
                (guild_id,),
            )
            cnt_row = await cnt_cur.fetchone()
            total = int(cnt_row["cnt"]) if cnt_row else 0
            cur = await self._db.conn.execute(
                """
                SELECT * FROM play_history
                WHERE guild_id = ?
                ORDER BY id DESC
                LIMIT ? OFFSET ?
                """,
                (guild_id, safe_size, offset),
            )
            rows = await cur.fetchall()
            return [_row_to_history(r) for r in rows], total

    async def get_user_history_page(
        self,
        user_id: int,
        *,
        guild_id: int | None = None,
        page: int = 1,
        page_size: int = 15,
    ) -> tuple[list[HistoryRecord], int]:
        safe_size = max(1, min(50, page_size))
        safe_page = max(1, page)
        offset = (safe_page - 1) * safe_size
        async with self._db.lock:
            if guild_id is not None:
                cnt_cur = await self._db.conn.execute(
                    "SELECT COUNT(*) AS cnt FROM play_history WHERE user_id = ? AND guild_id = ?",
                    (user_id, guild_id),
                )
                cnt_row = await cnt_cur.fetchone()
                total = int(cnt_row["cnt"]) if cnt_row else 0
                cur = await self._db.conn.execute(
                    """
                    SELECT * FROM play_history
                    WHERE user_id = ? AND guild_id = ?
                    ORDER BY id DESC
                    LIMIT ? OFFSET ?
                    """,
                    (user_id, guild_id, safe_size, offset),
                )
            else:
                cnt_cur = await self._db.conn.execute(
                    "SELECT COUNT(*) AS cnt FROM play_history WHERE user_id = ?",
                    (user_id,),
                )
                cnt_row = await cnt_cur.fetchone()
                total = int(cnt_row["cnt"]) if cnt_row else 0
                cur = await self._db.conn.execute(
                    """
                    SELECT * FROM play_history
                    WHERE user_id = ?
                    ORDER BY id DESC
                    LIMIT ? OFFSET ?
                    """,
                    (user_id, safe_size, offset),
                )
            rows = await cur.fetchall()
            return [_row_to_history(r) for r in rows], total

    async def get_by_ids(self, guild_id: int, history_ids: list[int]) -> list[HistoryRecord]:
        clean_ids = [int(i) for i in history_ids if isinstance(i, int) and i > 0][:25]
        if not clean_ids:
            return []
        placeholders = ",".join("?" for _ in clean_ids)
        async with self._db.lock:
            cur = await self._db.conn.execute(
                f"SELECT * FROM play_history WHERE guild_id = ? AND id IN ({placeholders})",  # noqa: S608
                (guild_id, *clean_ids),
            )
            rows = await cur.fetchall()
            by_id = {int(r["id"]): _row_to_history(r) for r in rows}
            # Preserve the exact order requested by the user (e.g. /play 45 16 15)
            return [by_id[i] for i in clean_ids if i in by_id]

    async def get_guild_history(self, guild_id: int, *, limit: int = 25) -> list[HistoryRecord]:
        async with self._db.lock:
            cur = await self._db.conn.execute(
                """
                SELECT * FROM play_history
                WHERE guild_id = ?
                ORDER BY id DESC
                LIMIT ?
                """,
                (guild_id, limit),
            )
            rows = await cur.fetchall()
            return [_row_to_history(r) for r in rows]

    async def get_user_history(
        self, user_id: int, *, guild_id: int | None = None, limit: int = 25
    ) -> list[HistoryRecord]:
        async with self._db.lock:
            if guild_id is not None:
                cur = await self._db.conn.execute(
                    """
                    SELECT * FROM play_history
                    WHERE user_id = ? AND guild_id = ?
                    ORDER BY id DESC
                    LIMIT ?
                    """,
                    (user_id, guild_id, limit),
                )
            else:
                cur = await self._db.conn.execute(
                    """
                    SELECT * FROM play_history
                    WHERE user_id = ?
                    ORDER BY id DESC
                    LIMIT ?
                    """,
                    (user_id, limit),
                )
            rows = await cur.fetchall()
            return [_row_to_history(r) for r in rows]

    async def get_recent_track_urls(self, guild_id: int, *, limit: int = 25) -> set[str]:
        async with self._db.lock:
            cur = await self._db.conn.execute(
                """
                SELECT url FROM play_history
                WHERE guild_id = ?
                ORDER BY id DESC
                LIMIT ?
                """,
                (guild_id, limit),
            )
            rows = await cur.fetchall()
            return {str(r["url"]) for r in rows}

    async def get_guild_stats(self, guild_id: int, *, top_n: int = 5) -> AnalyticsSummary:
        return await self._get_stats("guild_id = ?", (guild_id,), top_n=top_n)

    async def get_user_stats(
        self, user_id: int, *, guild_id: int | None = None, top_n: int = 5
    ) -> AnalyticsSummary:
        if guild_id is not None:
            return await self._get_stats(
                "user_id = ? AND guild_id = ?", (user_id, guild_id), top_n=top_n
            )
        return await self._get_stats("user_id = ?", (user_id,), top_n=top_n)

    async def _get_stats(
        self, where_clause: str, params: tuple[Any, ...], *, top_n: int
    ) -> AnalyticsSummary:
        async with self._db.lock:
            totals_cur = await self._db.conn.execute(
                f"""
                SELECT COUNT(*) AS total_plays,
                       COALESCE(SUM(COALESCE(duration, 0)), 0) AS total_duration
                FROM play_history
                WHERE {where_clause}
                """,  # noqa: S608
                params,
            )
            totals = await totals_cur.fetchone()

            tracks_cur = await self._db.conn.execute(
                f"""
                SELECT title, COUNT(*) AS cnt
                FROM play_history
                WHERE {where_clause}
                GROUP BY track_key
                ORDER BY cnt DESC, MAX(id) DESC
                LIMIT ?
                """,  # noqa: S608
                (*params, top_n),
            )
            track_rows = await tracks_cur.fetchall()

            artists_cur = await self._db.conn.execute(
                f"""
                SELECT artist, COUNT(*) AS cnt
                FROM play_history
                WHERE {where_clause} AND artist != '' AND artist != 'Unknown'
                GROUP BY LOWER(artist)
                ORDER BY cnt DESC, MAX(id) DESC
                LIMIT ?
                """,  # noqa: S608
                (*params, top_n),
            )
            artist_rows = await artists_cur.fetchall()

        return AnalyticsSummary(
            total_plays=int(totals["total_plays"]) if totals else 0,
            total_duration_seconds=int(totals["total_duration"]) if totals else 0,
            top_tracks=[
                RankedEntry(label=str(r["title"]), count=int(r["cnt"])) for r in track_rows
            ],
            top_artists=[
                RankedEntry(label=str(r["artist"]), count=int(r["cnt"])) for r in artist_rows
            ],
        )

    async def get_discovery_seeds(
        self, *, guild_id: int, user_id: int | None = None, limit: int = 8
    ) -> list[HistoryRecord]:
        """Return distinct high-affinity or recent history tracks for discovery/radio."""
        async with self._db.lock:
            if user_id is not None:
                cur = await self._db.conn.execute(
                    """
                    SELECT *, COUNT(*) AS play_cnt
                    FROM play_history
                    WHERE guild_id = ? AND user_id = ?
                    GROUP BY track_key
                    ORDER BY play_cnt DESC, MAX(id) DESC
                    LIMIT ?
                    """,
                    (guild_id, user_id, limit),
                )
            else:
                cur = await self._db.conn.execute(
                    """
                    SELECT *, COUNT(*) AS play_cnt
                    FROM play_history
                    WHERE guild_id = ?
                    GROUP BY track_key
                    ORDER BY play_cnt DESC, MAX(id) DESC
                    LIMIT ?
                    """,
                    (guild_id, limit),
                )
            rows = await cur.fetchall()
            return [_row_to_history(r) for r in rows]

    async def get_user_streak_days(self, user_id: int, *, guild_id: int | None = None) -> int:
        """Compute consecutive UTC days of listening activity ending today or yesterday."""
        async with self._db.lock:
            if guild_id is not None:
                cur = await self._db.conn.execute(
                    """
                    SELECT DISTINCT DATE(played_at) AS play_day
                    FROM play_history
                    WHERE user_id = ? AND guild_id = ?
                    ORDER BY play_day DESC
                    LIMIT 90
                    """,
                    (user_id, guild_id),
                )
            else:
                cur = await self._db.conn.execute(
                    """
                    SELECT DISTINCT DATE(played_at) AS play_day
                    FROM play_history
                    WHERE user_id = ?
                    ORDER BY play_day DESC
                    LIMIT 90
                    """,
                    (user_id,),
                )
            rows = await cur.fetchall()

        days = {
            datetime.strptime(str(r["play_day"]), "%Y-%m-%d").date() for r in rows if r["play_day"]
        }
        if not days:
            return 0
        today = datetime.now(UTC).date()
        cursor_day = today if today in days else today - timedelta(days=1)
        if cursor_day not in days:
            return 0
        streak = 0
        while cursor_day in days:
            streak += 1
            cursor_day -= timedelta(days=1)
        return streak

    async def get_wrapped_summary(
        self,
        *,
        guild_id: int | None = None,
        user_id: int | None = None,
        days: int | None = None,
        since: datetime | None = None,
        until: datetime | None = None,
        top_n: int = 5,
    ) -> tuple[AnalyticsSummary, str]:
        """Return Wrapped stats + top provider label filtered optionally by guild, user, and window."""
        clauses: list[str] = []
        params: list[Any] = []
        if guild_id is not None:
            clauses.append("guild_id = ?")
            params.append(guild_id)
        if user_id is not None:
            clauses.append("user_id = ?")
            params.append(user_id)
        if days is not None and days > 0:
            cutoff = (datetime.now(UTC) - timedelta(days=days)).strftime("%Y-%m-%d %H:%M:%S")
            clauses.append("played_at >= ?")
            params.append(cutoff)
        if since is not None:
            since_utc = since.astimezone(UTC) if since.tzinfo else since.replace(tzinfo=UTC)
            clauses.append("played_at >= ?")
            params.append(since_utc.strftime("%Y-%m-%d %H:%M:%S"))
        if until is not None:
            until_utc = until.astimezone(UTC) if until.tzinfo else until.replace(tzinfo=UTC)
            clauses.append("played_at < ?")
            params.append(until_utc.strftime("%Y-%m-%d %H:%M:%S"))
        where = " AND ".join(clauses) if clauses else "1=1"
        summary = await self._get_stats(where, tuple(params), top_n=top_n)

        async with self._db.lock:
            prov_cur = await self._db.conn.execute(
                f"""
                SELECT provider, COUNT(*) AS cnt
                FROM play_history
                WHERE {where}
                GROUP BY provider
                ORDER BY cnt DESC
                LIMIT 1
                """,  # noqa: S608
                tuple(params),
            )
            prov_row = await prov_cur.fetchone()
        top_provider = str(prov_row["provider"]) if prov_row else "youtube"
        return summary, top_provider

    async def get_guild_leaderboard(
        self, guild_id: int, *, limit: int = 10
    ) -> list[tuple[int, int, int]]:
        """Return [(user_id, play_count, total_duration_seconds)] excluding opted-out users."""
        async with self._db.lock:
            cur = await self._db.conn.execute(
                """
                SELECT ph.user_id,
                       COUNT(*) AS plays,
                       COALESCE(SUM(COALESCE(ph.duration, 0)), 0) AS dur
                FROM play_history ph
                LEFT JOIN user_preferences up ON up.user_id = ph.user_id
                WHERE ph.guild_id = ?
                  AND COALESCE(up.analytics_opt_out, 0) = 0
                GROUP BY ph.user_id
                ORDER BY plays DESC, dur DESC
                LIMIT ?
                """,
                (guild_id, limit),
            )
            rows = await cur.fetchall()
            return [(int(r["user_id"]), int(r["plays"]), int(r["dur"])) for r in rows]


class FilterPresetRepository:
    """User-saved custom FFmpeg filter presets."""

    def __init__(self, db: DatabaseManager) -> None:
        self._db = db

    async def save_preset(
        self,
        *,
        user_id: int,
        name: str,
        filter_key: str,
        speed: float,
        pitch: float,
        bass: float,
        treble: float,
        loudnorm: bool,
        extra_json: str = "{}",
    ) -> FilterPresetRecord:
        clean_name = _clip(name, MAX_PRESET_NAME_LEN)
        if not clean_name:
            raise ValueError("Preset name cannot be empty.")

        async with self._db.lock:
            existing_cur = await self._db.conn.execute(
                "SELECT id FROM filter_presets WHERE user_id = ? AND LOWER(name) = LOWER(?)",
                (user_id, clean_name),
            )
            existing = await existing_cur.fetchone()
            if existing is None:
                cnt_cur = await self._db.conn.execute(
                    "SELECT COUNT(*) AS cnt FROM filter_presets WHERE user_id = ?",
                    (user_id,),
                )
                cnt_row = await cnt_cur.fetchone()
                if cnt_row and int(cnt_row["cnt"]) >= MAX_FILTER_PRESETS_PER_USER:
                    raise ValueError(
                        f"Maximum filter presets limit ({MAX_FILTER_PRESETS_PER_USER}) reached."
                    )
                await self._db.conn.execute(
                    """
                    INSERT INTO filter_presets (
                        user_id, name, filter_key, speed, pitch, bass, treble, loudnorm, extra_json
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        user_id,
                        clean_name,
                        filter_key,
                        speed,
                        pitch,
                        bass,
                        treble,
                        1 if loudnorm else 0,
                        extra_json or "{}",
                    ),
                )
            else:
                await self._db.conn.execute(
                    """
                    UPDATE filter_presets
                    SET filter_key = ?, speed = ?, pitch = ?, bass = ?, treble = ?,
                        loudnorm = ?, extra_json = ?
                    WHERE id = ?
                    """,
                    (
                        filter_key,
                        speed,
                        pitch,
                        bass,
                        treble,
                        1 if loudnorm else 0,
                        extra_json or "{}",
                        int(existing["id"]),
                    ),
                )
            await self._db.conn.commit()

        saved = await self.get_preset(user_id, clean_name)
        if saved is None:
            raise RuntimeError("Saved filter preset missing.")
        return saved

    async def get_preset(self, user_id: int, name: str) -> FilterPresetRecord | None:
        clean_name = _clip(name, MAX_PRESET_NAME_LEN)
        async with self._db.lock:
            cur = await self._db.conn.execute(
                """
                SELECT * FROM filter_presets
                WHERE user_id = ? AND LOWER(name) = LOWER(?)
                LIMIT 1
                """,
                (user_id, clean_name),
            )
            row = await cur.fetchone()
            return _row_to_filter_preset(row) if row else None

    async def list_presets(self, user_id: int) -> list[FilterPresetRecord]:
        async with self._db.lock:
            cur = await self._db.conn.execute(
                "SELECT * FROM filter_presets WHERE user_id = ? ORDER BY name ASC",
                (user_id,),
            )
            rows = await cur.fetchall()
            return [_row_to_filter_preset(r) for r in rows]

    async def delete_preset(self, user_id: int, name: str) -> bool:
        clean_name = _clip(name, MAX_PRESET_NAME_LEN)
        async with self._db.lock:
            cur = await self._db.conn.execute(
                "DELETE FROM filter_presets WHERE user_id = ? AND LOWER(name) = LOWER(?)",
                (user_id, clean_name),
            )
            await self._db.conn.commit()
            return cur.rowcount > 0


class QueueSnapshotRepository:
    """Persistent guild queue snapshots for instant session save/restore."""

    def __init__(self, db: DatabaseManager) -> None:
        self._db = db

    async def save_snapshot(
        self,
        *,
        guild_id: int,
        owner_id: int,
        name: str,
        tracks_json: str,
        track_count: int,
    ) -> QueueSnapshotRecord:
        clean_name = _clip(name, MAX_PLAYLIST_NAME_LEN)
        if not clean_name:
            raise ValueError("Snapshot name cannot be empty.")

        async with self._db.lock:
            existing_cur = await self._db.conn.execute(
                "SELECT id FROM queue_snapshots WHERE guild_id = ? AND LOWER(name) = LOWER(?)",
                (guild_id, clean_name),
            )
            existing = await existing_cur.fetchone()
            if existing is None:
                cnt_cur = await self._db.conn.execute(
                    "SELECT COUNT(*) AS cnt FROM queue_snapshots WHERE guild_id = ?",
                    (guild_id,),
                )
                cnt_row = await cnt_cur.fetchone()
                if cnt_row and int(cnt_row["cnt"]) >= MAX_SNAPSHOTS_PER_GUILD:
                    raise ValueError(
                        f"Maximum queue snapshots limit ({MAX_SNAPSHOTS_PER_GUILD}) reached."
                    )
                await self._db.conn.execute(
                    """
                    INSERT INTO queue_snapshots (guild_id, owner_id, name, tracks_json, track_count)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (guild_id, owner_id, clean_name, tracks_json, track_count),
                )
            else:
                await self._db.conn.execute(
                    """
                    UPDATE queue_snapshots
                    SET owner_id = ?, tracks_json = ?, track_count = ?, updated_at = CURRENT_TIMESTAMP
                    WHERE id = ?
                    """,
                    (owner_id, tracks_json, track_count, int(existing["id"])),
                )
            await self._db.conn.commit()

        saved = await self.get_snapshot(guild_id, clean_name)
        if saved is None:
            raise RuntimeError("Saved queue snapshot missing.")
        return saved

    async def get_snapshot(self, guild_id: int, name: str) -> QueueSnapshotRecord | None:
        clean_name = _clip(name, MAX_PLAYLIST_NAME_LEN)
        async with self._db.lock:
            cur = await self._db.conn.execute(
                """
                SELECT * FROM queue_snapshots
                WHERE guild_id = ? AND LOWER(name) = LOWER(?)
                LIMIT 1
                """,
                (guild_id, clean_name),
            )
            row = await cur.fetchone()
            return _row_to_snapshot(row) if row else None

    async def list_snapshots(self, guild_id: int) -> list[QueueSnapshotRecord]:
        async with self._db.lock:
            cur = await self._db.conn.execute(
                "SELECT * FROM queue_snapshots WHERE guild_id = ? ORDER BY updated_at DESC",
                (guild_id,),
            )
            rows = await cur.fetchall()
            return [_row_to_snapshot(r) for r in rows]

    async def delete_snapshot(self, guild_id: int, name: str) -> bool:
        clean_name = _clip(name, MAX_PLAYLIST_NAME_LEN)
        async with self._db.lock:
            cur = await self._db.conn.execute(
                "DELETE FROM queue_snapshots WHERE guild_id = ? AND LOWER(name) = LOWER(?)",
                (guild_id, clean_name),
            )
            await self._db.conn.commit()
            return cur.rowcount > 0


class LastFmRepository:
    """Stores per-user Last.fm session keys encrypted at rest."""

    def __init__(
        self,
        db: DatabaseManager,
        *,
        encryption_secret: str,
        legacy_secret: str = "",
    ) -> None:
        self._db = db
        primary = (encryption_secret or "").strip()
        legacy = (legacy_secret or "").strip()
        self._key = (
            derive_encryption_key(primary, context="szeckbot-lastfm-v1") if primary else None
        )
        self._legacy_key = (
            derive_encryption_key(legacy, context="szeckbot-lastfm-v1")
            if legacy and legacy != primary
            else None
        )

    @property
    def can_store(self) -> bool:
        return self._key is not None

    async def link_account(self, user_id: int, username: str, session_key: str) -> bool:
        if self._key is None:
            raise ValueError(
                "Last.fm session-key encryption is not configured; set SZECKBOT_SESSION_SECRET."
            )
        clean_username = _clip(username, 64)
        clean_key = (session_key or "").strip()
        if not clean_username or not clean_key:
            raise ValueError("Last.fm username and session key are required.")
        encrypted = encrypt_secret(self._key, clean_key)
        async with self._db.lock:
            await self._db.conn.execute(
                """
                INSERT INTO lastfm_accounts (
                    user_id, username, session_key_encrypted, needs_relink, linked_at
                )
                VALUES (?, ?, ?, 0, CURRENT_TIMESTAMP)
                ON CONFLICT(user_id) DO UPDATE SET
                    username = excluded.username,
                    session_key_encrypted = excluded.session_key_encrypted,
                    needs_relink = 0,
                    linked_at = CURRENT_TIMESTAMP
                """,
                (user_id, clean_username, encrypted),
            )
            await self._db.conn.commit()
        return True

    async def get_account(self, user_id: int) -> LastFmAccount | None:
        if self._key is None:
            return None
        async with self._db.lock:
            cur = await self._db.conn.execute(
                "SELECT user_id, username, session_key_encrypted, needs_relink, linked_at "
                "FROM lastfm_accounts WHERE user_id = ?",
                (user_id,),
            )
            row = await cur.fetchone()
        if row is None:
            return None
        enc = str(row["session_key_encrypted"])
        decrypted = decrypt_secret(self._key, enc)
        if decrypted is None and self._legacy_key is not None:
            legacy_plain = decrypt_secret(self._legacy_key, enc)
            if legacy_plain is not None:
                re_enc = encrypt_secret(self._key, legacy_plain)
                async with self._db.lock:
                    await self._db.conn.execute(
                        "UPDATE lastfm_accounts SET session_key_encrypted = ?, needs_relink = 0 "
                        "WHERE user_id = ?",
                        (re_enc, user_id),
                    )
                    await self._db.conn.commit()
                decrypted = legacy_plain
        if decrypted is None:
            async with self._db.lock:
                await self._db.conn.execute(
                    "UPDATE lastfm_accounts SET needs_relink = 1 WHERE user_id = ?",
                    (user_id,),
                )
                await self._db.conn.commit()
            return None
        return LastFmAccount(
            user_id=int(row["user_id"]),
            username=str(row["username"]),
            session_key=decrypted,
            linked_at=str(row["linked_at"]),
            needs_relink=bool(row["needs_relink"]),
        )

    async def migrate_legacy_accounts(self) -> tuple[int, int]:
        """Migrate rows encrypted with the legacy DISCORD_TOKEN-derived key.

        Returns ``(migrated_count, needs_relink_count)``.
        """
        if self._key is None:
            return 0, 0
        migrated = 0
        unreadable = 0
        async with self._db.lock:
            cur = await self._db.conn.execute(
                "SELECT user_id, session_key_encrypted FROM lastfm_accounts"
            )
            rows = await cur.fetchall()
            for row in rows:
                uid = int(row["user_id"])
                enc = str(row["session_key_encrypted"])
                if decrypt_secret(self._key, enc) is not None:
                    continue
                if self._legacy_key is not None:
                    legacy_plain = decrypt_secret(self._legacy_key, enc)
                    if legacy_plain is not None:
                        re_enc = encrypt_secret(self._key, legacy_plain)
                        await self._db.conn.execute(
                            "UPDATE lastfm_accounts SET session_key_encrypted = ?, needs_relink = 0 "
                            "WHERE user_id = ?",
                            (re_enc, uid),
                        )
                        migrated += 1
                        continue
                await self._db.conn.execute(
                    "UPDATE lastfm_accounts SET needs_relink = 1 WHERE user_id = ?",
                    (uid,),
                )
                unreadable += 1
            if migrated or unreadable:
                await self._db.conn.commit()
        return migrated, unreadable

    async def needs_relink(self, user_id: int) -> bool:
        async with self._db.lock:
            cur = await self._db.conn.execute(
                "SELECT needs_relink FROM lastfm_accounts WHERE user_id = ?",
                (user_id,),
            )
            row = await cur.fetchone()
        return bool(row["needs_relink"]) if row is not None else False

    async def get_username(self, user_id: int) -> str | None:
        async with self._db.lock:
            cur = await self._db.conn.execute(
                "SELECT username FROM lastfm_accounts WHERE user_id = ?",
                (user_id,),
            )
            row = await cur.fetchone()
        return str(row["username"]) if row is not None else None

    async def unlink_account(self, user_id: int) -> bool:
        async with self._db.lock:
            cur = await self._db.conn.execute(
                "DELETE FROM lastfm_accounts WHERE user_id = ?",
                (user_id,),
            )
            await self._db.conn.commit()
            return cur.rowcount > 0


class ListenBrainzRepository:
    """Stores per-user ListenBrainz user tokens encrypted at rest."""

    def __init__(self, db: DatabaseManager, *, encryption_secret: str) -> None:
        self._db = db
        primary = (encryption_secret or "").strip()
        self._key = (
            derive_encryption_key(primary, context="szeckbot-listenbrainz-v1") if primary else None
        )

    @property
    def can_store(self) -> bool:
        return self._key is not None

    async def link_account(self, user_id: int, username: str, token: str) -> bool:
        if self._key is None:
            raise ValueError(
                "ListenBrainz token encryption is not configured; set SZECKBOT_SESSION_SECRET."
            )
        clean_username = _clip(username, 100)
        clean_token = (token or "").strip()
        if not clean_username or not clean_token:
            raise ValueError("ListenBrainz username and user token are required.")
        encrypted = encrypt_secret(self._key, clean_token)
        async with self._db.lock:
            await self._db.conn.execute(
                """
                INSERT INTO listenbrainz_accounts (
                    user_id, username, token_encrypted, needs_relink, linked_at
                )
                VALUES (?, ?, ?, 0, CURRENT_TIMESTAMP)
                ON CONFLICT(user_id) DO UPDATE SET
                    username = excluded.username,
                    token_encrypted = excluded.token_encrypted,
                    needs_relink = 0,
                    linked_at = CURRENT_TIMESTAMP
                """,
                (user_id, clean_username, encrypted),
            )
            await self._db.conn.commit()
        return True

    async def get_account(self, user_id: int) -> ListenBrainzAccount | None:
        if self._key is None:
            return None
        async with self._db.lock:
            cur = await self._db.conn.execute(
                "SELECT user_id, username, token_encrypted, needs_relink, linked_at "
                "FROM listenbrainz_accounts WHERE user_id = ?",
                (user_id,),
            )
            row = await cur.fetchone()
        if row is None:
            return None
        decrypted = decrypt_secret(self._key, str(row["token_encrypted"]))
        if decrypted is None:
            async with self._db.lock:
                await self._db.conn.execute(
                    "UPDATE listenbrainz_accounts SET needs_relink = 1 WHERE user_id = ?",
                    (user_id,),
                )
                await self._db.conn.commit()
            return None
        return ListenBrainzAccount(
            user_id=int(row["user_id"]),
            username=str(row["username"]),
            token=decrypted,
            linked_at=str(row["linked_at"]),
            needs_relink=bool(row["needs_relink"]),
        )

    async def needs_relink(self, user_id: int) -> bool:
        async with self._db.lock:
            cur = await self._db.conn.execute(
                "SELECT needs_relink FROM listenbrainz_accounts WHERE user_id = ?",
                (user_id,),
            )
            row = await cur.fetchone()
        return bool(row["needs_relink"]) if row is not None else False

    async def get_username(self, user_id: int) -> str | None:
        async with self._db.lock:
            cur = await self._db.conn.execute(
                "SELECT username FROM listenbrainz_accounts WHERE user_id = ?",
                (user_id,),
            )
            row = await cur.fetchone()
        return str(row["username"]) if row is not None else None

    async def unlink_account(self, user_id: int) -> bool:
        async with self._db.lock:
            cur = await self._db.conn.execute(
                "DELETE FROM listenbrainz_accounts WHERE user_id = ?",
                (user_id,),
            )
            await self._db.conn.commit()
            return cur.rowcount > 0


class SpotifyRepository:
    """Stores per-user Spotify OAuth tokens encrypted at rest."""

    def __init__(
        self,
        db: DatabaseManager,
        *,
        encryption_secret: str,
        legacy_secret: str = "",
    ) -> None:
        self._db = db
        primary = (encryption_secret or "").strip()
        legacy = (legacy_secret or "").strip()
        self._key = (
            derive_encryption_key(primary, context="szeckbot-spotify-v1") if primary else None
        )
        self._legacy_key = (
            derive_encryption_key(legacy, context="szeckbot-spotify-v1")
            if legacy and legacy != primary
            else None
        )

    @property
    def can_store(self) -> bool:
        return self._key is not None

    async def link_account(
        self,
        user_id: int,
        *,
        spotify_user_id: str,
        display_name: str,
        access_token: str,
        refresh_token: str,
        expires_at: float,
        scope: str = "",
    ) -> bool:
        if self._key is None:
            raise ValueError(
                "Spotify token encryption is not configured; set SZECKBOT_SESSION_SECRET."
            )
        clean_uid = _clip(spotify_user_id, 128)
        clean_access = (access_token or "").strip()
        clean_refresh = (refresh_token or "").strip()
        clean_name = _clip(display_name, 128) or "Spotify User"
        if not clean_uid or not clean_access or not clean_refresh:
            raise ValueError("Spotify account id, access token, and refresh token are required.")
        enc_access = encrypt_secret(self._key, clean_access)
        enc_refresh = encrypt_secret(self._key, clean_refresh)
        async with self._db.lock:
            await self._db.conn.execute(
                """
                INSERT INTO spotify_accounts (
                    user_id, spotify_user_id, display_name, access_token_encrypted,
                    refresh_token_encrypted, expires_at, scope, needs_relink,
                    linked_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, 0, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)
                ON CONFLICT(user_id) DO UPDATE SET
                    spotify_user_id = excluded.spotify_user_id,
                    display_name = excluded.display_name,
                    access_token_encrypted = excluded.access_token_encrypted,
                    refresh_token_encrypted = excluded.refresh_token_encrypted,
                    expires_at = excluded.expires_at,
                    scope = excluded.scope,
                    needs_relink = 0,
                    linked_at = CURRENT_TIMESTAMP,
                    updated_at = CURRENT_TIMESTAMP
                """,
                (
                    user_id,
                    clean_uid,
                    clean_name,
                    enc_access,
                    enc_refresh,
                    float(expires_at),
                    _clip(scope, 512),
                ),
            )
            await self._db.conn.commit()
        return True

    async def update_tokens(
        self,
        user_id: int,
        *,
        access_token: str,
        expires_at: float,
        refresh_token: str | None = None,
    ) -> bool:
        if self._key is None:
            return False
        enc_access = encrypt_secret(self._key, (access_token or "").strip())
        async with self._db.lock:
            if refresh_token:
                enc_refresh = encrypt_secret(self._key, refresh_token.strip())
                cur = await self._db.conn.execute(
                    """
                    UPDATE spotify_accounts
                    SET access_token_encrypted = ?, refresh_token_encrypted = ?,
                        expires_at = ?, needs_relink = 0, updated_at = CURRENT_TIMESTAMP
                    WHERE user_id = ?
                    """,
                    (enc_access, enc_refresh, float(expires_at), user_id),
                )
            else:
                cur = await self._db.conn.execute(
                    """
                    UPDATE spotify_accounts
                    SET access_token_encrypted = ?, expires_at = ?,
                        needs_relink = 0, updated_at = CURRENT_TIMESTAMP
                    WHERE user_id = ?
                    """,
                    (enc_access, float(expires_at), user_id),
                )
            await self._db.conn.commit()
            return cur.rowcount > 0

    async def get_account(self, user_id: int) -> SpotifyAccount | None:
        if self._key is None:
            return None
        async with self._db.lock:
            cur = await self._db.conn.execute(
                "SELECT * FROM spotify_accounts WHERE user_id = ?", (user_id,)
            )
            row = await cur.fetchone()
        if row is None:
            return None
        enc_access = str(row["access_token_encrypted"])
        enc_refresh = str(row["refresh_token_encrypted"])
        access = decrypt_secret(self._key, enc_access)
        refresh = decrypt_secret(self._key, enc_refresh)
        if (access is None or refresh is None) and self._legacy_key is not None:
            leg_access = decrypt_secret(self._legacy_key, enc_access)
            leg_refresh = decrypt_secret(self._legacy_key, enc_refresh)
            if leg_access is not None and leg_refresh is not None:
                async with self._db.lock:
                    await self._db.conn.execute(
                        "UPDATE spotify_accounts "
                        "SET access_token_encrypted = ?, refresh_token_encrypted = ?, "
                        "needs_relink = 0, updated_at = CURRENT_TIMESTAMP WHERE user_id = ?",
                        (
                            encrypt_secret(self._key, leg_access),
                            encrypt_secret(self._key, leg_refresh),
                            user_id,
                        ),
                    )
                    await self._db.conn.commit()
                access, refresh = leg_access, leg_refresh
        if access is None or refresh is None:
            async with self._db.lock:
                await self._db.conn.execute(
                    "UPDATE spotify_accounts SET needs_relink = 1 WHERE user_id = ?",
                    (user_id,),
                )
                await self._db.conn.commit()
            return None
        return SpotifyAccount(
            user_id=int(row["user_id"]),
            spotify_user_id=str(row["spotify_user_id"]),
            display_name=str(row["display_name"]),
            access_token=access,
            refresh_token=refresh,
            expires_at=float(row["expires_at"]),
            scope=str(row["scope"]),
            linked_at=str(row["linked_at"]),
            needs_relink=bool(row["needs_relink"])
            if "needs_relink" in row.keys()  # noqa: SIM118
            else False,
        )

    async def migrate_legacy_accounts(self) -> tuple[int, int]:
        """Migrate Spotify rows encrypted with the legacy DISCORD_TOKEN-derived key."""
        if self._key is None:
            return 0, 0
        migrated = 0
        unreadable = 0
        async with self._db.lock:
            cur = await self._db.conn.execute(
                "SELECT user_id, access_token_encrypted, refresh_token_encrypted "
                "FROM spotify_accounts"
            )
            rows = await cur.fetchall()
            for row in rows:
                uid = int(row["user_id"])
                enc_access = str(row["access_token_encrypted"])
                enc_refresh = str(row["refresh_token_encrypted"])
                if (
                    decrypt_secret(self._key, enc_access) is not None
                    and decrypt_secret(self._key, enc_refresh) is not None
                ):
                    continue
                if self._legacy_key is not None:
                    leg_access = decrypt_secret(self._legacy_key, enc_access)
                    leg_refresh = decrypt_secret(self._legacy_key, enc_refresh)
                    if leg_access is not None and leg_refresh is not None:
                        await self._db.conn.execute(
                            "UPDATE spotify_accounts "
                            "SET access_token_encrypted = ?, refresh_token_encrypted = ?, "
                            "needs_relink = 0, updated_at = CURRENT_TIMESTAMP WHERE user_id = ?",
                            (
                                encrypt_secret(self._key, leg_access),
                                encrypt_secret(self._key, leg_refresh),
                                uid,
                            ),
                        )
                        migrated += 1
                        continue
                await self._db.conn.execute(
                    "UPDATE spotify_accounts SET needs_relink = 1 WHERE user_id = ?",
                    (uid,),
                )
                unreadable += 1
            if migrated or unreadable:
                await self._db.conn.commit()
        return migrated, unreadable

    async def needs_relink(self, user_id: int) -> bool:
        async with self._db.lock:
            cur = await self._db.conn.execute(
                "SELECT needs_relink FROM spotify_accounts WHERE user_id = ?",
                (user_id,),
            )
            row = await cur.fetchone()
        return bool(row["needs_relink"]) if row is not None else False

    async def get_display_name(self, user_id: int) -> str | None:
        async with self._db.lock:
            cur = await self._db.conn.execute(
                "SELECT display_name FROM spotify_accounts WHERE user_id = ?", (user_id,)
            )
            row = await cur.fetchone()
        return str(row["display_name"]) if row is not None else None

    async def unlink_account(self, user_id: int) -> bool:
        async with self._db.lock:
            cur = await self._db.conn.execute(
                "DELETE FROM spotify_accounts WHERE user_id = ?", (user_id,)
            )
            await self._db.conn.commit()
            return cur.rowcount > 0


class UserPreferencesRepository:
    """Per-user playback/UX preferences and privacy controls."""

    def __init__(self, db: DatabaseManager) -> None:
        self._db = db

    async def get_preferences(self, user_id: int) -> UserPreferences:
        async with self._db.lock:
            cur = await self._db.conn.execute(
                "SELECT * FROM user_preferences WHERE user_id = ?",
                (user_id,),
            )
            row = await cur.fetchone()
            if row is None:
                return UserPreferences(user_id=user_id)
            keys = row.keys()

            def _safe_float(key: str, default: float) -> float:
                try:
                    val = float(row[key])
                except (KeyError, IndexError, TypeError, ValueError):
                    return default
                return val if val == val and abs(val) != float("inf") else default

            try:
                uid = int(row["user_id"])
            except (KeyError, IndexError, TypeError, ValueError):
                uid = user_id
            return UserPreferences(
                user_id=uid,
                preferred_lyrics_offset=max(
                    -30.0, min(30.0, _safe_float("preferred_lyrics_offset", 0.0))
                ),
                preferred_source=str(row["preferred_source"])
                if "preferred_source" in keys and row["preferred_source"] is not None
                else "youtube",
                compact_mode=bool(row["compact_mode"]) if "compact_mode" in keys else False,
                analytics_opt_out=bool(row["analytics_opt_out"])
                if "analytics_opt_out" in keys
                else False,
                locale=str(row["locale"]) if "locale" in keys and row["locale"] else "",
                scrobble_enabled=bool(row["scrobble_enabled"])
                if "scrobble_enabled" in keys
                else True,
                listenbrainz_enabled=bool(row["listenbrainz_enabled"])
                if "listenbrainz_enabled" in keys
                else True,
            )

    async def update_preferences(
        self,
        user_id: int,
        *,
        preferred_lyrics_offset: float | None = None,
        preferred_source: str | None = None,
        compact_mode: bool | None = None,
        analytics_opt_out: bool | None = None,
        locale: str | None = None,
        scrobble_enabled: bool | None = None,
        listenbrainz_enabled: bool | None = None,
    ) -> UserPreferences:
        current = await self.get_preferences(user_id)
        offset = (
            max(-30.0, min(30.0, round(float(preferred_lyrics_offset), 2)))
            if preferred_lyrics_offset is not None
            else current.preferred_lyrics_offset
        )
        source = (
            _clip(preferred_source, 32) or "youtube"
            if preferred_source is not None
            else current.preferred_source
        )
        compact = compact_mode if compact_mode is not None else current.compact_mode
        opt_out = analytics_opt_out if analytics_opt_out is not None else current.analytics_opt_out
        loc = _clip(locale, 12) if locale is not None else current.locale
        scrobble = scrobble_enabled if scrobble_enabled is not None else current.scrobble_enabled
        listenbrainz_on = (
            listenbrainz_enabled
            if listenbrainz_enabled is not None
            else current.listenbrainz_enabled
        )

        async with self._db.lock:
            await self._db.conn.execute(
                """
                INSERT INTO user_preferences (
                    user_id, preferred_lyrics_offset, preferred_source,
                    compact_mode, analytics_opt_out, scrobble_enabled,
                    listenbrainz_enabled, locale
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(user_id) DO UPDATE SET
                    preferred_lyrics_offset = excluded.preferred_lyrics_offset,
                    preferred_source = excluded.preferred_source,
                    compact_mode = excluded.compact_mode,
                    analytics_opt_out = excluded.analytics_opt_out,
                    scrobble_enabled = excluded.scrobble_enabled,
                    listenbrainz_enabled = excluded.listenbrainz_enabled,
                    locale = excluded.locale,
                    updated_at = CURRENT_TIMESTAMP
                """,
                (
                    user_id,
                    offset,
                    source,
                    1 if compact else 0,
                    1 if opt_out else 0,
                    1 if scrobble else 0,
                    1 if listenbrainz_on else 0,
                    loc,
                ),
            )
            await self._db.conn.commit()
        return UserPreferences(
            user_id=user_id,
            preferred_lyrics_offset=offset,
            preferred_source=source,
            compact_mode=compact,
            analytics_opt_out=opt_out,
            locale=loc,
            scrobble_enabled=scrobble,
            listenbrainz_enabled=listenbrainz_on,
        )

    async def export_user_data(self, user_id: int) -> dict[str, Any]:
        """Export all stored personal records for privacy transparency."""
        prefs = await self.get_preferences(user_id)
        async with self._db.lock:
            fav_cur = await self._db.conn.execute(
                "SELECT title, url, artist, provider, created_at FROM favorites WHERE user_id = ?",
                (user_id,),
            )
            favs = [dict(r) for r in await fav_cur.fetchall()]

            pl_cur = await self._db.conn.execute(
                "SELECT id, guild_id, name, visibility, created_at FROM playlists WHERE owner_id = ?",
                (user_id,),
            )
            pls = [dict(r) for r in await pl_cur.fetchall()]
            pl_items_cur = await self._db.conn.execute(
                "SELECT pi.playlist_id, pi.position, pi.title, pi.artist, pi.url, "
                "pi.duration, pi.provider, pi.created_at "
                "FROM playlist_items pi JOIN playlists p ON p.id = pi.playlist_id "
                "WHERE p.owner_id = ?",
                (user_id,),
            )
            playlist_items = [dict(r) for r in await pl_items_cur.fetchall()]

            votes_cur = await self._db.conn.execute(
                "SELECT playlist_id, vote, created_at FROM playlist_votes WHERE user_id = ?",
                (user_id,),
            )
            playlist_votes = [dict(r) for r in await votes_cur.fetchall()]

            quiz_cur = await self._db.conn.execute(
                "SELECT guild_id, points, wins, games_played, updated_at "
                "FROM quiz_scores WHERE user_id = ?",
                (user_id,),
            )
            quiz_scores = [dict(r) for r in await quiz_cur.fetchall()]

            hist_cur = await self._db.conn.execute(
                "SELECT guild_id, title, artist, url, duration, provider, played_at "
                "FROM play_history WHERE user_id = ? ORDER BY id DESC LIMIT 500",
                (user_id,),
            )
            hist = [dict(r) for r in await hist_cur.fetchall()]

            preset_cur = await self._db.conn.execute(
                "SELECT name, filter_key, speed, pitch, bass, treble, loudnorm "
                "FROM filter_presets WHERE user_id = ?",
                (user_id,),
            )
            presets = [dict(r) for r in await preset_cur.fetchall()]

            lastfm_cur = await self._db.conn.execute(
                "SELECT username, needs_relink FROM lastfm_accounts WHERE user_id = ?",
                (user_id,),
            )
            lastfm_row = await lastfm_cur.fetchone()

            spotify_cur = await self._db.conn.execute(
                "SELECT display_name, needs_relink FROM spotify_accounts WHERE user_id = ?",
                (user_id,),
            )
            spotify_row = await spotify_cur.fetchone()

            podcast_cur = await self._db.conn.execute(
                "SELECT feed_url, episode_key, episode_title, position_seconds, duration, "
                "updated_at FROM podcast_progress WHERE user_id = ? ORDER BY updated_at DESC",
                (user_id,),
            )
            podcast_progress = [dict(r) for r in await podcast_cur.fetchall()]

            listenbrainz_cur = await self._db.conn.execute(
                "SELECT username, needs_relink FROM listenbrainz_accounts WHERE user_id = ?",
                (user_id,),
            )
            listenbrainz_row = await listenbrainz_cur.fetchone()

            library_cur = await self._db.conn.execute(
                "SELECT service, server_url, username, needs_relink, linked_at "
                "FROM media_library_accounts WHERE user_id = ?",
                (user_id,),
            )
            library_row = await library_cur.fetchone()

            schedules_cur = await self._db.conn.execute(
                "SELECT guild_id, name, voice_channel_id, text_channel_id, query, "
                "days_of_week, time_hhmm, timezone, busy_policy, enabled, next_run_utc, "
                "last_run_utc, last_status FROM scheduled_playbacks WHERE created_by = ?",
                (user_id,),
            )
            schedules = [dict(r) for r in await schedules_cur.fetchall()]

        return {
            "user_id": user_id,
            "preferences": {
                "preferred_lyrics_offset": prefs.preferred_lyrics_offset,
                "preferred_source": prefs.preferred_source,
                "compact_mode": prefs.compact_mode,
                "analytics_opt_out": prefs.analytics_opt_out,
                "scrobble_enabled": prefs.scrobble_enabled,
                "listenbrainz_enabled": prefs.listenbrainz_enabled,
                "locale": prefs.locale,
            },
            "favorites": favs,
            "playlists": pls,
            "playlist_items": playlist_items,
            "playlist_votes": playlist_votes,
            "quiz_scores": quiz_scores,
            "recent_history": hist,
            "filter_presets": presets,
            "lastfm_username": str(lastfm_row["username"]) if lastfm_row is not None else None,
            "lastfm_needs_relink": (
                bool(lastfm_row["needs_relink"]) if lastfm_row is not None else False
            ),
            "spotify_display_name": (
                str(spotify_row["display_name"]) if spotify_row is not None else None
            ),
            "spotify_needs_relink": (
                bool(spotify_row["needs_relink"]) if spotify_row is not None else False
            ),
            "podcast_progress": podcast_progress,
            "listenbrainz_username": (
                str(listenbrainz_row["username"]) if listenbrainz_row is not None else None
            ),
            "listenbrainz_needs_relink": (
                bool(listenbrainz_row["needs_relink"]) if listenbrainz_row is not None else False
            ),
            "media_library": (
                {
                    "service": str(library_row["service"]),
                    "server_url": str(library_row["server_url"]),
                    "username": str(library_row["username"]),
                    "needs_relink": bool(library_row["needs_relink"]),
                    "linked_at": str(library_row["linked_at"]),
                }
                if library_row is not None
                else None
            ),
            "scheduled_playbacks": schedules,
        }

    async def delete_user_data(self, user_id: int) -> dict[str, int]:
        """Permanently purge a user's personal history, favorites, presets, quiz scores, and prefs."""
        async with self._db.lock:
            counts: dict[str, int] = {}
            cur = await self._db.conn.execute(
                "SELECT COUNT(*) FROM playlist_items WHERE playlist_id IN "
                "(SELECT id FROM playlists WHERE owner_id = ?)",
                (user_id,),
            )
            row = await cur.fetchone()
            counts["playlist_items"] = int(row[0]) if row is not None else 0
            owned_cur = await self._db.conn.execute(
                "DELETE FROM playlists WHERE owner_id = ?", (user_id,)
            )
            counts["playlists"] = owned_cur.rowcount
            await self._db.conn.execute(
                "UPDATE playlist_items SET added_by = 0 WHERE added_by = ?", (user_id,)
            )
            await self._db.conn.execute(
                "UPDATE guild_soundboard_clips SET added_by = 0 WHERE added_by = ?", (user_id,)
            )
            for tbl, col in (
                ("play_history", "user_id"),
                ("favorites", "user_id"),
                ("filter_presets", "user_id"),
                ("playlist_votes", "user_id"),
                ("quiz_scores", "user_id"),
                ("user_preferences", "user_id"),
                ("lastfm_accounts", "user_id"),
                ("spotify_accounts", "user_id"),
                ("listenbrainz_accounts", "user_id"),
                ("media_library_accounts", "user_id"),
                ("scheduled_playbacks", "created_by"),
                ("podcast_progress", "user_id"),
                ("web_sessions", "user_id"),
            ):
                cur = await self._db.conn.execute(
                    f"DELETE FROM {tbl} WHERE {col} = ?",  # noqa: S608
                    (user_id,),
                )
                counts[tbl] = cur.rowcount
            await self._db.conn.commit()
            return counts


class SessionRepository:
    """Persists active voice/queue sessions across restarts for 24/7 recovery."""

    def __init__(self, db: DatabaseManager) -> None:
        self._db = db

    async def save_session(
        self,
        *,
        guild_id: int,
        bot_index: int = 0,
        voice_channel_id: int | None,
        text_channel_id: int | None,
        current_json: str | None,
        queue_json: str,
        loop_mode: str,
        volume: int,
        autoplay: bool,
        position_seconds: float = 0.0,
        filter_json: str = "{}",
        stay_24_7: bool = False,
        was_kicked: bool = False,
        destroyed: bool = False,
    ) -> None:
        safe_pos = max(0.0, float(position_seconds or 0.0))
        safe_filter = filter_json if isinstance(filter_json, str) and filter_json.strip() else "{}"
        async with self._db.lock:
            await self._db.conn.execute(
                """
                INSERT INTO guild_sessions (
                    guild_id, bot_index, voice_channel_id, text_channel_id,
                    current_json, queue_json, loop_mode, volume, autoplay,
                    position_seconds, filter_json, stay_24_7, was_kicked, destroyed,
                    updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
                ON CONFLICT(guild_id, bot_index) DO UPDATE SET
                    voice_channel_id = excluded.voice_channel_id,
                    text_channel_id = excluded.text_channel_id,
                    current_json = excluded.current_json,
                    queue_json = excluded.queue_json,
                    loop_mode = excluded.loop_mode,
                    volume = excluded.volume,
                    autoplay = excluded.autoplay,
                    position_seconds = excluded.position_seconds,
                    filter_json = excluded.filter_json,
                    stay_24_7 = excluded.stay_24_7,
                    was_kicked = excluded.was_kicked,
                    destroyed = excluded.destroyed,
                    updated_at = CURRENT_TIMESTAMP
                """,
                (
                    guild_id,
                    bot_index,
                    voice_channel_id,
                    text_channel_id,
                    current_json,
                    queue_json,
                    loop_mode,
                    volume,
                    1 if autoplay else 0,
                    safe_pos,
                    safe_filter,
                    1 if stay_24_7 else 0,
                    1 if was_kicked else 0,
                    1 if destroyed else 0,
                ),
            )
            await self._db.conn.commit()

    async def mark_session_terminated(
        self,
        guild_id: int,
        *,
        bot_index: int = 0,
        was_kicked: bool = False,
        destroyed: bool = False,
    ) -> None:
        """Flag an existing session snapshot so auto-rejoin skips it on restart."""
        async with self._db.lock:
            await self._db.conn.execute(
                """
                UPDATE guild_sessions
                SET was_kicked = ?, destroyed = ?, updated_at = CURRENT_TIMESTAMP
                WHERE guild_id = ? AND bot_index = ?
                """,
                (1 if was_kicked else 0, 1 if destroyed else 0, guild_id, bot_index),
            )
            await self._db.conn.commit()

    async def list_sessions(self) -> list[GuildSessionRecord]:
        async with self._db.lock:
            cur = await self._db.conn.execute("SELECT * FROM guild_sessions")
            rows = await cur.fetchall()
            out: list[GuildSessionRecord] = []
            for r in rows:
                keys = set(r.keys())
                raw_pos = r["position_seconds"]
                raw_filter = r["filter_json"]
                out.append(
                    GuildSessionRecord(
                        guild_id=int(r["guild_id"]),
                        bot_index=int(r["bot_index"]),
                        voice_channel_id=(
                            int(r["voice_channel_id"])
                            if r["voice_channel_id"] is not None
                            else None
                        ),
                        text_channel_id=(
                            int(r["text_channel_id"]) if r["text_channel_id"] is not None else None
                        ),
                        current_json=(
                            str(r["current_json"]) if r["current_json"] is not None else None
                        ),
                        queue_json=str(r["queue_json"]),
                        loop_mode=str(r["loop_mode"]),
                        volume=int(r["volume"]),
                        autoplay=bool(r["autoplay"]),
                        updated_at=str(r["updated_at"]),
                        position_seconds=max(0.0, float(raw_pos or 0.0)),
                        filter_json=str(raw_filter or "{}"),
                        stay_24_7=bool(r["stay_24_7"]) if "stay_24_7" in keys else False,
                        was_kicked=bool(r["was_kicked"]) if "was_kicked" in keys else False,
                        destroyed=bool(r["destroyed"]) if "destroyed" in keys else False,
                    )
                )
            return out

    async def delete_session(self, guild_id: int, *, bot_index: int = 0) -> None:
        async with self._db.lock:
            await self._db.conn.execute(
                "DELETE FROM guild_sessions WHERE guild_id = ? AND bot_index = ?",
                (guild_id, bot_index),
            )
            await self._db.conn.commit()


class SoundboardRepository:
    """Per-guild short audio soundboard clip registry (max 25 clips/guild)."""

    MAX_CLIPS_PER_GUILD = 25

    def __init__(self, db: DatabaseManager) -> None:
        self._db = db

    async def add_clip(
        self,
        *,
        guild_id: int,
        name: str,
        file_path: str,
        duration_seconds: float,
        size_bytes: int,
        added_by: int,
    ) -> SoundboardClipRecord:
        clean = _clip(name.lower(), 32)
        if not clean:
            raise ValueError("Clip name cannot be empty.")
        async with self._db.lock:
            cnt_cur = await self._db.conn.execute(
                "SELECT COUNT(*) AS cnt FROM guild_soundboard_clips WHERE guild_id = ?",
                (guild_id,),
            )
            cnt_row = await cnt_cur.fetchone()
            if cnt_row and int(cnt_row["cnt"]) >= self.MAX_CLIPS_PER_GUILD:
                raise ValueError(f"Soundboard clip limit ({self.MAX_CLIPS_PER_GUILD}) reached.")

            await self._db.conn.execute(
                """
                INSERT INTO guild_soundboard_clips (
                    guild_id, name, file_path, duration_seconds, size_bytes, added_by
                )
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(guild_id, name) DO UPDATE SET
                    file_path = excluded.file_path,
                    duration_seconds = excluded.duration_seconds,
                    size_bytes = excluded.size_bytes,
                    added_by = excluded.added_by
                """,
                (guild_id, clean, file_path, duration_seconds, size_bytes, added_by),
            )
            await self._db.conn.commit()
        clip = await self.get_clip(guild_id, clean)
        if clip is None:
            raise RuntimeError("Saved soundboard clip missing.")
        return clip

    async def get_clip(self, guild_id: int, name: str) -> SoundboardClipRecord | None:
        clean = _clip(name.lower(), 32)
        async with self._db.lock:
            cur = await self._db.conn.execute(
                "SELECT * FROM guild_soundboard_clips WHERE guild_id = ? AND LOWER(name) = LOWER(?)",
                (guild_id, clean),
            )
            row = await cur.fetchone()
            return _row_to_soundboard_clip(row) if row else None

    async def list_clips(self, guild_id: int) -> list[SoundboardClipRecord]:
        async with self._db.lock:
            cur = await self._db.conn.execute(
                "SELECT * FROM guild_soundboard_clips WHERE guild_id = ? ORDER BY name ASC",
                (guild_id,),
            )
            return [_row_to_soundboard_clip(r) for r in await cur.fetchall()]

    async def remove_clip(self, guild_id: int, name: str) -> SoundboardClipRecord | None:
        clip = await self.get_clip(guild_id, name)
        if clip is None:
            return None
        async with self._db.lock:
            await self._db.conn.execute(
                "DELETE FROM guild_soundboard_clips WHERE id = ?",
                (clip.id,),
            )
            await self._db.conn.commit()
        return clip


class QuizRepository:
    """Guild music trivia score & win leaderboard."""

    def __init__(self, db: DatabaseManager) -> None:
        self._db = db

    async def record_result(
        self, *, guild_id: int, user_id: int, points_delta: int, won: bool = False
    ) -> None:
        async with self._db.lock:
            await self._db.conn.execute(
                """
                INSERT INTO quiz_scores (guild_id, user_id, points, wins, games_played)
                VALUES (?, ?, ?, ?, 1)
                ON CONFLICT(guild_id, user_id) DO UPDATE SET
                    points = points + excluded.points,
                    wins = wins + excluded.wins,
                    games_played = games_played + 1,
                    updated_at = CURRENT_TIMESTAMP
                """,
                (guild_id, user_id, max(0, points_delta), 1 if won else 0),
            )
            await self._db.conn.commit()

    async def get_leaderboard(self, guild_id: int, *, limit: int = 10) -> list[QuizScoreRecord]:
        async with self._db.lock:
            cur = await self._db.conn.execute(
                """
                SELECT * FROM quiz_scores
                WHERE guild_id = ?
                ORDER BY points DESC, wins DESC
                LIMIT ?
                """,
                (guild_id, limit),
            )
            return [
                QuizScoreRecord(
                    guild_id=int(r["guild_id"]),
                    user_id=int(r["user_id"]),
                    points=int(r["points"]),
                    wins=int(r["wins"]),
                    games_played=int(r["games_played"]),
                    updated_at=str(r["updated_at"]),
                )
                for r in await cur.fetchall()
            ]


class SkipSignalRepository:
    """Records early-skip signals so Autoplay can downweight disliked tracks/artists."""

    def __init__(self, db: DatabaseManager) -> None:
        self._db = db

    async def record_early_skip(
        self, *, guild_id: int, track_key: str, artist: str, skipped_at_seconds: float
    ) -> None:
        async with self._db.lock:
            await self._db.conn.execute(
                """
                INSERT INTO skip_signals (guild_id, track_key, artist, skipped_at_seconds, signal_type)
                VALUES (?, ?, ?, ?, 'skip')
                """,
                (
                    guild_id,
                    _clip(track_key, MAX_URL_LEN),
                    _clip(artist, MAX_TEXT_LEN),
                    max(0.0, float(skipped_at_seconds)),
                ),
            )
            await self._db.conn.commit()

    async def record_dislike(self, *, guild_id: int, track_key: str, artist: str) -> bool:
        """Record an explicit 'Not for me' dislike signal; returns True if newly added."""
        clean_key = _clip(track_key, MAX_URL_LEN)
        clean_artist = _clip(artist, MAX_TEXT_LEN)
        if not clean_key:
            return False
        async with self._db.lock:
            cur = await self._db.conn.execute(
                """
                SELECT 1 FROM skip_signals
                WHERE guild_id = ? AND track_key = ? AND signal_type = 'dislike'
                LIMIT 1
                """,
                (guild_id, clean_key),
            )
            if await cur.fetchone() is not None:
                return False
            await self._db.conn.execute(
                """
                INSERT INTO skip_signals (guild_id, track_key, artist, skipped_at_seconds, signal_type)
                VALUES (?, ?, ?, 0.0, 'dislike')
                """,
                (guild_id, clean_key, clean_artist),
            )
            await self._db.conn.commit()
        return True

    async def remove_dislike(self, *, guild_id: int, track_key: str) -> bool:
        clean_key = _clip(track_key, MAX_URL_LEN)
        async with self._db.lock:
            cur = await self._db.conn.execute(
                """
                DELETE FROM skip_signals
                WHERE guild_id = ? AND track_key = ? AND signal_type = 'dislike'
                """,
                (guild_id, clean_key),
            )
            await self._db.conn.commit()
            return (cur.rowcount or 0) > 0

    async def get_downweighted(
        self, guild_id: int, *, limit: int = 60
    ) -> tuple[set[str], set[str]]:
        """Return (skipped_urls, skipped_artists_lower) from explicit dislikes & early skips (<35s)."""
        async with self._db.lock:
            cur = await self._db.conn.execute(
                """
                SELECT track_key, artist
                FROM skip_signals
                WHERE guild_id = ? AND (signal_type = 'dislike' OR skipped_at_seconds < 35.0)
                ORDER BY id DESC
                LIMIT ?
                """,
                (guild_id, limit),
            )
            rows = await cur.fetchall()
        urls = {str(r["track_key"]) for r in rows if r["track_key"]}
        artists = {str(r["artist"]).strip().lower() for r in rows if r["artist"]}
        return urls, artists

    async def list_dislikes(self, guild_id: int, *, limit: int = 50) -> list[dict[str, Any]]:
        """List explicit autoplay dislikes recorded for a guild, newest first."""
        async with self._db.lock:
            cur = await self._db.conn.execute(
                """
                SELECT track_key, artist, created_at
                FROM skip_signals
                WHERE guild_id = ? AND signal_type = 'dislike'
                ORDER BY id DESC
                LIMIT ?
                """,
                (guild_id, limit),
            )
            rows = await cur.fetchall()
        results: list[dict[str, Any]] = []
        for r in rows:
            keys = set(r.keys())
            results.append(
                {
                    "trackKey": str(r["track_key"]),
                    "artist": str(r["artist"] or ""),
                    "createdAt": str(r["created_at"])
                    if "created_at" in keys and r["created_at"]
                    else "",
                }
            )
        return results

    async def clear_dislikes(self, guild_id: int) -> int:
        """Delete all explicit autoplay dislike signals for a guild."""
        async with self._db.lock:
            cur = await self._db.conn.execute(
                """
                DELETE FROM skip_signals
                WHERE guild_id = ? AND signal_type = 'dislike'
                """,
                (guild_id,),
            )
            await self._db.conn.commit()
            return int(cur.rowcount or 0)


def _row_to_playlist(row: Any) -> PlaylistRecord:
    keys = set(row.keys())
    return PlaylistRecord(
        id=int(row["id"]),
        guild_id=int(row["guild_id"]),
        owner_id=int(row["owner_id"]),
        name=str(row["name"]),
        visibility=str(row["visibility"]),
        created_at=str(row["created_at"]),
        updated_at=str(row["updated_at"]),
        item_count=int(row["item_count"]) if "item_count" in keys else 0,
        vote_score=int(row["vote_score"]) if "vote_score" in keys else 0,
        share_code=str(row["share_code"]) if "share_code" in keys and row["share_code"] else None,
    )


def _row_to_playlist_item(row: Any) -> PlaylistItemRecord:
    return PlaylistItemRecord(
        id=int(row["id"]),
        playlist_id=int(row["playlist_id"]),
        position=int(row["position"]),
        title=str(row["title"]),
        url=str(row["url"]),
        artist=str(row["artist"]),
        duration=int(row["duration"]) if row["duration"] is not None else None,
        thumbnail_url=str(row["thumbnail_url"]) if row["thumbnail_url"] is not None else None,
        provider=str(row["provider"]),
        added_by=int(row["added_by"]),
        created_at=str(row["created_at"]),
    )


def _row_to_favorite(row: Any) -> FavoriteRecord:
    return FavoriteRecord(
        id=int(row["id"]),
        user_id=int(row["user_id"]),
        title=str(row["title"]),
        url=str(row["url"]),
        artist=str(row["artist"]),
        duration=int(row["duration"]) if row["duration"] is not None else None,
        thumbnail_url=str(row["thumbnail_url"]) if row["thumbnail_url"] is not None else None,
        provider=str(row["provider"]),
        created_at=str(row["created_at"]),
    )


def _row_to_history(row: Any) -> HistoryRecord:
    raw_status = "played"
    try:
        val = row["status"]
        if val in {"played", "skipped"}:
            raw_status = str(val)
    except (KeyError, IndexError):
        raw_status = "played"
    return HistoryRecord(
        id=int(row["id"]),
        guild_id=int(row["guild_id"]),
        user_id=int(row["user_id"]),
        track_key=str(row["track_key"]),
        title=str(row["title"]),
        url=str(row["url"]),
        artist=str(row["artist"]),
        duration=int(row["duration"]) if row["duration"] is not None else None,
        provider=str(row["provider"]),
        played_at=str(row["played_at"]),
        status=raw_status,
    )


def _row_to_filter_preset(row: Any) -> FilterPresetRecord:
    return FilterPresetRecord(
        id=int(row["id"]),
        user_id=int(row["user_id"]),
        name=str(row["name"]),
        filter_key=str(row["filter_key"]),
        speed=float(row["speed"]),
        pitch=float(row["pitch"]),
        bass=float(row["bass"]),
        treble=float(row["treble"]),
        loudnorm=bool(row["loudnorm"]),
        created_at=str(row["created_at"]),
        extra_json=str(row["extra_json"]),
    )


def _row_to_snapshot(row: Any) -> QueueSnapshotRecord:
    return QueueSnapshotRecord(
        id=int(row["id"]),
        guild_id=int(row["guild_id"]),
        owner_id=int(row["owner_id"]),
        name=str(row["name"]),
        tracks_json=str(row["tracks_json"]),
        track_count=int(row["track_count"]),
        created_at=str(row["created_at"]),
        updated_at=str(row["updated_at"]),
    )


def _row_to_soundboard_clip(row: Any) -> SoundboardClipRecord:
    return SoundboardClipRecord(
        id=int(row["id"]),
        guild_id=int(row["guild_id"]),
        name=str(row["name"]),
        file_path=str(row["file_path"]),
        duration_seconds=float(row["duration_seconds"]),
        size_bytes=int(row["size_bytes"]),
        added_by=int(row["added_by"]),
        created_at=str(row["created_at"]),
    )


def _row_to_scheduled_playback(row: Any) -> ScheduledPlayback:
    return ScheduledPlayback(
        id=int(row["id"]),
        guild_id=int(row["guild_id"]),
        name=str(row["name"]),
        voice_channel_id=int(row["voice_channel_id"]),
        text_channel_id=int(row["text_channel_id"]) if row["text_channel_id"] is not None else None,
        query=str(row["query"]),
        days_of_week=str(row["days_of_week"]),
        time_hhmm=str(row["time_hhmm"]),
        timezone=str(row["timezone"]),
        busy_policy=str(row["busy_policy"]),
        enabled=bool(row["enabled"]),
        next_run_utc=str(row["next_run_utc"]) if row["next_run_utc"] else None,
        last_run_utc=str(row["last_run_utc"]) if row["last_run_utc"] else None,
        last_status=str(row["last_status"] or ""),
        created_by=int(row["created_by"]),
        created_at=str(row["created_at"]),
        updated_at=str(row["updated_at"]),
    )


class MediaLibraryRepository:
    """Stores per-user Navidrome/Subsonic & Jellyfin server links with encrypted secrets."""

    def __init__(self, db: DatabaseManager, *, encryption_secret: str) -> None:
        self._db = db
        primary = (encryption_secret or "").strip()
        self._key = (
            derive_encryption_key(primary, context="szeckbot-library-v1") if primary else None
        )

    @property
    def can_store(self) -> bool:
        return self._key is not None

    async def link_account(
        self,
        user_id: int,
        *,
        service: str,
        server_url: str,
        username: str,
        secret: str,
    ) -> bool:
        if self._key is None:
            raise ValueError(
                "Media library credential encryption is not configured; set SZECKBOT_SESSION_SECRET."
            )
        clean_service = (service or "").strip().lower()
        if clean_service not in {"subsonic", "jellyfin"}:
            raise ValueError("Service must be 'subsonic' or 'jellyfin'.")
        clean_url = _clip(server_url, MAX_URL_LEN).rstrip("/")
        clean_user = _clip(username, 128)
        clean_secret = (secret or "").strip()
        if not clean_url or not clean_secret:
            raise ValueError("Server URL and password/API key are required.")
        if clean_service == "subsonic" and not clean_user:
            raise ValueError("Username is required for Subsonic/Navidrome accounts.")
        encrypted = encrypt_secret(self._key, clean_secret)
        async with self._db.lock:
            await self._db.conn.execute(
                """
                INSERT INTO media_library_accounts (
                    user_id, service, server_url, username, secret_encrypted,
                    needs_relink, linked_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, 0, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)
                ON CONFLICT(user_id) DO UPDATE SET
                    service = excluded.service,
                    server_url = excluded.server_url,
                    username = excluded.username,
                    secret_encrypted = excluded.secret_encrypted,
                    needs_relink = 0,
                    linked_at = CURRENT_TIMESTAMP,
                    updated_at = CURRENT_TIMESTAMP
                """,
                (user_id, clean_service, clean_url, clean_user, encrypted),
            )
            await self._db.conn.commit()
        return True

    async def get_account(self, user_id: int) -> MediaLibraryAccount | None:
        if self._key is None:
            return None
        async with self._db.lock:
            cur = await self._db.conn.execute(
                "SELECT user_id, service, server_url, username, secret_encrypted, "
                "needs_relink, linked_at, updated_at FROM media_library_accounts WHERE user_id = ?",
                (user_id,),
            )
            row = await cur.fetchone()
        if row is None:
            return None
        decrypted = decrypt_secret(self._key, str(row["secret_encrypted"]))
        if decrypted is None:
            async with self._db.lock:
                await self._db.conn.execute(
                    "UPDATE media_library_accounts SET needs_relink = 1 WHERE user_id = ?",
                    (user_id,),
                )
                await self._db.conn.commit()
            return None
        return MediaLibraryAccount(
            user_id=int(row["user_id"]),
            service=str(row["service"]),
            server_url=str(row["server_url"]),
            username=str(row["username"]),
            secret=decrypted,
            linked_at=str(row["linked_at"]),
            updated_at=str(row["updated_at"]),
            needs_relink=bool(row["needs_relink"]),
        )

    async def get_metadata(self, user_id: int) -> dict[str, Any] | None:
        """Return safe non-secret link metadata for status commands and exports."""
        async with self._db.lock:
            cur = await self._db.conn.execute(
                "SELECT service, server_url, username, needs_relink, linked_at, updated_at "
                "FROM media_library_accounts WHERE user_id = ?",
                (user_id,),
            )
            row = await cur.fetchone()
        if row is None:
            return None
        return {
            "service": str(row["service"]),
            "server_url": str(row["server_url"]),
            "username": str(row["username"]),
            "needs_relink": bool(row["needs_relink"]),
            "linked_at": str(row["linked_at"]),
            "updated_at": str(row["updated_at"]),
        }

    async def unlink_account(self, user_id: int) -> bool:
        async with self._db.lock:
            cur = await self._db.conn.execute(
                "DELETE FROM media_library_accounts WHERE user_id = ?",
                (user_id,),
            )
            await self._db.conn.commit()
            return cur.rowcount > 0


class ScheduleRepository:
    """Persistent guild-scoped scheduled playback jobs."""

    MAX_SCHEDULES_PER_GUILD = 25

    def __init__(self, db: DatabaseManager) -> None:
        self._db = db

    async def create(
        self,
        *,
        guild_id: int,
        name: str,
        voice_channel_id: int,
        text_channel_id: int | None,
        query: str,
        days_of_week: str,
        time_hhmm: str,
        timezone: str,
        busy_policy: str,
        next_run_utc: str,
        created_by: int,
    ) -> ScheduledPlayback:
        clean_name = _clip(name, 64)
        clean_query = _clip(query, 512)
        clean_policy = (busy_policy or "skip").strip().lower()
        if not clean_name or not clean_query:
            raise ValueError("Schedule name and query are required.")
        if clean_policy not in {"skip", "queue", "replace"}:
            raise ValueError("busy_policy must be 'skip', 'queue', or 'replace'.")
        async with self._db.lock:
            cnt_cur = await self._db.conn.execute(
                "SELECT COUNT(*) FROM scheduled_playbacks WHERE guild_id = ?",
                (guild_id,),
            )
            cnt_row = await cnt_cur.fetchone()
            if cnt_row is not None and int(cnt_row[0]) >= self.MAX_SCHEDULES_PER_GUILD:
                raise ValueError(
                    f"This server already has the maximum of {self.MAX_SCHEDULES_PER_GUILD} schedules."
                )
            dup_cur = await self._db.conn.execute(
                "SELECT 1 FROM scheduled_playbacks WHERE guild_id = ? AND LOWER(name) = LOWER(?)",
                (guild_id, clean_name),
            )
            if await dup_cur.fetchone() is not None:
                raise ValueError(f"A schedule named '{clean_name}' already exists.")
            cur = await self._db.conn.execute(
                """
                INSERT INTO scheduled_playbacks (
                    guild_id, name, voice_channel_id, text_channel_id, query,
                    days_of_week, time_hhmm, timezone, busy_policy, enabled,
                    next_run_utc, last_status, created_by
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, '', ?)
                """,
                (
                    guild_id,
                    clean_name,
                    voice_channel_id,
                    text_channel_id,
                    clean_query,
                    days_of_week,
                    time_hhmm,
                    timezone,
                    clean_policy,
                    next_run_utc,
                    created_by,
                ),
            )
            await self._db.conn.commit()
            row_id = int(cur.lastrowid or 0)
            fetch = await self._db.conn.execute(
                "SELECT * FROM scheduled_playbacks WHERE id = ?", (row_id,)
            )
            row = await fetch.fetchone()
        if row is None:
            raise RuntimeError("Failed to read created schedule row.")
        return _row_to_scheduled_playback(row)

    async def list_for_guild(self, guild_id: int) -> list[ScheduledPlayback]:
        async with self._db.lock:
            cur = await self._db.conn.execute(
                "SELECT * FROM scheduled_playbacks WHERE guild_id = ? ORDER BY LOWER(name) ASC",
                (guild_id,),
            )
            rows = await cur.fetchall()
        return [_row_to_scheduled_playback(r) for r in rows]

    async def get_by_name(self, guild_id: int, name: str) -> ScheduledPlayback | None:
        clean_name = _clip(name, 64)
        async with self._db.lock:
            cur = await self._db.conn.execute(
                "SELECT * FROM scheduled_playbacks WHERE guild_id = ? AND LOWER(name) = LOWER(?)",
                (guild_id, clean_name),
            )
            row = await cur.fetchone()
        return _row_to_scheduled_playback(row) if row is not None else None

    async def set_enabled(
        self,
        guild_id: int,
        name: str,
        *,
        enabled: bool,
        next_run_utc: str | None = None,
    ) -> ScheduledPlayback | None:
        clean_name = _clip(name, 64)
        async with self._db.lock:
            if next_run_utc is not None:
                await self._db.conn.execute(
                    "UPDATE scheduled_playbacks SET enabled = ?, next_run_utc = ?, "
                    "updated_at = CURRENT_TIMESTAMP "
                    "WHERE guild_id = ? AND LOWER(name) = LOWER(?)",
                    (1 if enabled else 0, next_run_utc, guild_id, clean_name),
                )
            else:
                await self._db.conn.execute(
                    "UPDATE scheduled_playbacks SET enabled = ?, updated_at = CURRENT_TIMESTAMP "
                    "WHERE guild_id = ? AND LOWER(name) = LOWER(?)",
                    (1 if enabled else 0, guild_id, clean_name),
                )
            await self._db.conn.commit()
            cur = await self._db.conn.execute(
                "SELECT * FROM scheduled_playbacks WHERE guild_id = ? AND LOWER(name) = LOWER(?)",
                (guild_id, clean_name),
            )
            row = await cur.fetchone()
        return _row_to_scheduled_playback(row) if row is not None else None

    async def delete(self, guild_id: int, name: str) -> bool:
        clean_name = _clip(name, 64)
        async with self._db.lock:
            cur = await self._db.conn.execute(
                "DELETE FROM scheduled_playbacks WHERE guild_id = ? AND LOWER(name) = LOWER(?)",
                (guild_id, clean_name),
            )
            await self._db.conn.commit()
            return cur.rowcount > 0

    async def list_due(self, now_utc_iso: str) -> list[ScheduledPlayback]:
        async with self._db.lock:
            cur = await self._db.conn.execute(
                "SELECT * FROM scheduled_playbacks "
                "WHERE enabled = 1 AND next_run_utc IS NOT NULL AND next_run_utc <= ? "
                "ORDER BY next_run_utc ASC LIMIT 50",
                (now_utc_iso,),
            )
            rows = await cur.fetchall()
        return [_row_to_scheduled_playback(r) for r in rows]

    async def mark_run(
        self,
        schedule_id: int,
        *,
        last_run_utc: str,
        last_status: str,
        next_run_utc: str,
    ) -> None:
        async with self._db.lock:
            await self._db.conn.execute(
                "UPDATE scheduled_playbacks "
                "SET last_run_utc = ?, last_status = ?, next_run_utc = ?, "
                "updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                (last_run_utc, _clip(last_status, 120), next_run_utc, schedule_id),
            )
            await self._db.conn.commit()

    async def delete_for_user(self, user_id: int) -> int:
        async with self._db.lock:
            cur = await self._db.conn.execute(
                "DELETE FROM scheduled_playbacks WHERE created_by = ?",
                (user_id,),
            )
            await self._db.conn.commit()
            return cur.rowcount
