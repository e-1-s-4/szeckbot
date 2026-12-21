"""Forward-only SQLite schema migrations."""

from __future__ import annotations

MIGRATIONS: list[tuple[int, str, str]] = [
    (
        1,
        "initial_schema",
        """
        CREATE TABLE IF NOT EXISTS guild_settings (
            guild_id INTEGER PRIMARY KEY,
            dj_role_id INTEGER,
            request_channel_id INTEGER,
            now_playing_channel_id INTEGER,
            now_playing_message_id INTEGER,
            default_volume INTEGER NOT NULL DEFAULT 80,
            max_queue_size INTEGER NOT NULL DEFAULT 500,
            max_track_duration INTEGER NOT NULL DEFAULT 14400,
            inactivity_timeout INTEGER NOT NULL DEFAULT 180,
            autoplay_default INTEGER NOT NULL DEFAULT 0,
            vote_skip_ratio REAL NOT NULL DEFAULT 0.5,
            fair_queue INTEGER NOT NULL DEFAULT 0,
            stay_24_7 INTEGER NOT NULL DEFAULT 0,
            announce_tracks INTEGER NOT NULL DEFAULT 1,
            loudnorm INTEGER NOT NULL DEFAULT 0,
            sponsorblock INTEGER NOT NULL DEFAULT 0,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS playlists (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            guild_id INTEGER NOT NULL,
            owner_id INTEGER NOT NULL,
            name TEXT NOT NULL,
            visibility TEXT NOT NULL DEFAULT 'private' CHECK (visibility IN ('private', 'shared')),
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            UNIQUE (guild_id, owner_id, name)
        );

        CREATE INDEX IF NOT EXISTS idx_playlists_guild_owner
            ON playlists (guild_id, owner_id, visibility);

        CREATE TABLE IF NOT EXISTS playlist_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            playlist_id INTEGER NOT NULL REFERENCES playlists(id) ON DELETE CASCADE,
            position INTEGER NOT NULL,
            title TEXT NOT NULL,
            url TEXT NOT NULL,
            artist TEXT NOT NULL DEFAULT 'Unknown',
            duration INTEGER,
            thumbnail_url TEXT,
            provider TEXT NOT NULL DEFAULT 'youtube',
            added_by INTEGER NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );

        CREATE INDEX IF NOT EXISTS idx_playlist_items_playlist_pos
            ON playlist_items (playlist_id, position);

        CREATE TABLE IF NOT EXISTS favorites (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            title TEXT NOT NULL,
            url TEXT NOT NULL,
            artist TEXT NOT NULL DEFAULT 'Unknown',
            duration INTEGER,
            thumbnail_url TEXT,
            provider TEXT NOT NULL DEFAULT 'youtube',
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            UNIQUE (user_id, url)
        );

        CREATE INDEX IF NOT EXISTS idx_favorites_user_created
            ON favorites (user_id, created_at DESC);

        CREATE TABLE IF NOT EXISTS play_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            guild_id INTEGER NOT NULL,
            user_id INTEGER NOT NULL,
            track_key TEXT NOT NULL,
            title TEXT NOT NULL,
            url TEXT NOT NULL,
            artist TEXT NOT NULL DEFAULT 'Unknown',
            duration INTEGER,
            provider TEXT NOT NULL DEFAULT 'youtube',
            played_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );

        CREATE INDEX IF NOT EXISTS idx_history_guild_time
            ON play_history (guild_id, played_at DESC);

        CREATE INDEX IF NOT EXISTS idx_history_user_time
            ON play_history (user_id, played_at DESC);

        CREATE INDEX IF NOT EXISTS idx_history_guild_track
            ON play_history (guild_id, track_key);

        CREATE TABLE IF NOT EXISTS filter_presets (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            name TEXT NOT NULL,
            filter_key TEXT NOT NULL DEFAULT 'custom',
            speed REAL NOT NULL DEFAULT 1.0,
            pitch REAL NOT NULL DEFAULT 1.0,
            bass REAL NOT NULL DEFAULT 0.0,
            treble REAL NOT NULL DEFAULT 0.0,
            loudnorm INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            UNIQUE (user_id, name)
        );

        CREATE INDEX IF NOT EXISTS idx_filter_presets_user
            ON filter_presets (user_id, name);
        """,
    ),
    (
        2,
        "sponsorblock_categories",
        """
        ALTER TABLE guild_settings
            ADD COLUMN sponsorblock_categories TEXT NOT NULL DEFAULT 'music_offtopic,intro,outro';
        """,
    ),
    (
        3,
        "queue_snapshots_and_user_prefs",
        """
        ALTER TABLE guild_settings
            ADD COLUMN autoplay_mode TEXT NOT NULL DEFAULT 'balanced';

        ALTER TABLE guild_settings
            ADD COLUMN crossfade_seconds REAL NOT NULL DEFAULT 0.0;

        ALTER TABLE guild_settings
            ADD COLUMN dj_only_queue INTEGER NOT NULL DEFAULT 0;

        ALTER TABLE guild_settings
            ADD COLUMN max_user_queue_items INTEGER NOT NULL DEFAULT 0;

        ALTER TABLE filter_presets
            ADD COLUMN extra_json TEXT NOT NULL DEFAULT '{}';

        CREATE TABLE IF NOT EXISTS queue_snapshots (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            guild_id INTEGER NOT NULL,
            owner_id INTEGER NOT NULL,
            name TEXT NOT NULL,
            tracks_json TEXT NOT NULL,
            track_count INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            UNIQUE (guild_id, name)
        );

        CREATE INDEX IF NOT EXISTS idx_queue_snapshots_guild
            ON queue_snapshots (guild_id, updated_at DESC);

        CREATE TABLE IF NOT EXISTS user_preferences (
            user_id INTEGER PRIMARY KEY,
            preferred_lyrics_offset REAL NOT NULL DEFAULT 0.0,
            preferred_source TEXT NOT NULL DEFAULT 'youtube',
            compact_mode INTEGER NOT NULL DEFAULT 0,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS playlist_votes (
            playlist_id INTEGER NOT NULL REFERENCES playlists(id) ON DELETE CASCADE,
            user_id INTEGER NOT NULL,
            vote INTEGER NOT NULL DEFAULT 1 CHECK (vote IN (-1, 1)),
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY (playlist_id, user_id)
        );
        """,
    ),
    (
        4,
        "guild_sessions_persistence",
        """
        CREATE TABLE IF NOT EXISTS guild_sessions (
            guild_id INTEGER NOT NULL,
            bot_index INTEGER NOT NULL DEFAULT 0,
            voice_channel_id INTEGER,
            text_channel_id INTEGER,
            current_json TEXT,
            queue_json TEXT NOT NULL DEFAULT '[]',
            loop_mode TEXT NOT NULL DEFAULT 'off',
            volume INTEGER NOT NULL DEFAULT 80,
            autoplay INTEGER NOT NULL DEFAULT 0,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY (guild_id, bot_index)
        );
        """,
    ),
    (
        5,
        "sources_social_discovery_moderation_i18n",
        """
        ALTER TABLE guild_settings
            ADD COLUMN enabled_sources TEXT NOT NULL DEFAULT '';

        ALTER TABLE guild_settings
            ADD COLUMN disabled_sources TEXT NOT NULL DEFAULT '';

        ALTER TABLE guild_settings
            ADD COLUMN allowed_text_channel_ids TEXT NOT NULL DEFAULT '';

        ALTER TABLE guild_settings
            ADD COLUMN blocked_words_json TEXT NOT NULL DEFAULT '[]';

        ALTER TABLE guild_settings
            ADD COLUMN audit_channel_id INTEGER;

        ALTER TABLE guild_settings
            ADD COLUMN soundboard_enabled INTEGER NOT NULL DEFAULT 0;

        ALTER TABLE guild_settings
            ADD COLUMN locale TEXT NOT NULL DEFAULT 'en';

        ALTER TABLE playlists
            ADD COLUMN share_code TEXT;

        CREATE UNIQUE INDEX IF NOT EXISTS idx_playlists_share_code
            ON playlists (share_code) WHERE share_code IS NOT NULL;

        ALTER TABLE user_preferences
            ADD COLUMN analytics_opt_out INTEGER NOT NULL DEFAULT 0;

        ALTER TABLE user_preferences
            ADD COLUMN locale TEXT NOT NULL DEFAULT '';

        CREATE TABLE IF NOT EXISTS guild_soundboard_clips (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            guild_id INTEGER NOT NULL,
            name TEXT NOT NULL,
            file_path TEXT NOT NULL,
            duration_seconds REAL NOT NULL DEFAULT 0.0,
            size_bytes INTEGER NOT NULL DEFAULT 0,
            added_by INTEGER NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            UNIQUE (guild_id, name)
        );

        CREATE INDEX IF NOT EXISTS idx_soundboard_guild
            ON guild_soundboard_clips (guild_id, name);

        CREATE TABLE IF NOT EXISTS quiz_scores (
            guild_id INTEGER NOT NULL,
            user_id INTEGER NOT NULL,
            points INTEGER NOT NULL DEFAULT 0,
            wins INTEGER NOT NULL DEFAULT 0,
            games_played INTEGER NOT NULL DEFAULT 0,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY (guild_id, user_id)
        );

        CREATE INDEX IF NOT EXISTS idx_quiz_scores_guild
            ON quiz_scores (guild_id, points DESC, wins DESC);

        CREATE TABLE IF NOT EXISTS skip_signals (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            guild_id INTEGER NOT NULL,
            track_key TEXT NOT NULL,
            artist TEXT NOT NULL DEFAULT '',
            skipped_at_seconds REAL NOT NULL DEFAULT 0.0,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );

        CREATE INDEX IF NOT EXISTS idx_skip_signals_guild
            ON skip_signals (guild_id, created_at DESC);
        """,
    ),
    (
        6,
        "session_position_and_filter",
        """
        ALTER TABLE guild_sessions
            ADD COLUMN position_seconds REAL NOT NULL DEFAULT 0.0;

        ALTER TABLE guild_sessions
            ADD COLUMN filter_json TEXT NOT NULL DEFAULT '{}';
        """,
    ),
    (
        7,
        "player_style_setting",
        """
        ALTER TABLE guild_settings
            ADD COLUMN player_style TEXT NOT NULL DEFAULT 'modern';
        """,
    ),
]
