"""Canonical SQLite schema for Szeckbot (single clean schema, zero migrations)."""

from __future__ import annotations

CANONICAL_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS guild_settings (
    guild_id INTEGER PRIMARY KEY,
    dj_role_id INTEGER,
    request_channel_id INTEGER,
    now_playing_channel_id INTEGER,
    now_playing_message_id INTEGER,
    default_volume INTEGER NOT NULL DEFAULT 80 CHECK (default_volume BETWEEN 0 AND 200),
    max_queue_size INTEGER NOT NULL DEFAULT 500 CHECK (max_queue_size >= 1),
    max_track_duration INTEGER NOT NULL DEFAULT 14400 CHECK (max_track_duration >= 0),
    inactivity_timeout INTEGER NOT NULL DEFAULT 180 CHECK (inactivity_timeout >= 0),
    autoplay_default INTEGER NOT NULL DEFAULT 0 CHECK (autoplay_default IN (0, 1)),
    autoplay_mode TEXT NOT NULL DEFAULT 'balanced' CHECK (autoplay_mode IN ('balanced', 'discovery', 'artist', 'chill')),
    crossfade_seconds REAL NOT NULL DEFAULT 0.0 CHECK (crossfade_seconds BETWEEN 0.0 AND 10.0),
    dj_only_queue INTEGER NOT NULL DEFAULT 0 CHECK (dj_only_queue IN (0, 1)),
    max_user_queue_items INTEGER NOT NULL DEFAULT 0 CHECK (max_user_queue_items >= 0),
    vote_skip_ratio REAL NOT NULL DEFAULT 0.5 CHECK (vote_skip_ratio BETWEEN 0.1 AND 1.0),
    fair_queue INTEGER NOT NULL DEFAULT 0 CHECK (fair_queue IN (0, 1)),
    stay_24_7 INTEGER NOT NULL DEFAULT 0 CHECK (stay_24_7 IN (0, 1)),
    announce_tracks INTEGER NOT NULL DEFAULT 1 CHECK (announce_tracks IN (0, 1)),
    loudnorm INTEGER NOT NULL DEFAULT 0 CHECK (loudnorm IN (0, 1)),
    sponsorblock INTEGER NOT NULL DEFAULT 0 CHECK (sponsorblock IN (0, 1)),
    sponsorblock_categories TEXT NOT NULL DEFAULT 'music_offtopic,intro,outro',
    voice_channel_status INTEGER NOT NULL DEFAULT 1 CHECK (voice_channel_status IN (0, 1)),
    voice_ducking INTEGER NOT NULL DEFAULT 0 CHECK (voice_ducking IN (0, 1)),
    duck_volume_pct INTEGER NOT NULL DEFAULT 20 CHECK (duck_volume_pct BETWEEN 0 AND 100),
    message_pruning INTEGER NOT NULL DEFAULT 0 CHECK (message_pruning IN (0, 1)),
    enabled_sources TEXT NOT NULL DEFAULT '',
    disabled_sources TEXT NOT NULL DEFAULT '',
    allowed_text_channel_ids TEXT NOT NULL DEFAULT '',
    blocked_words_json TEXT NOT NULL DEFAULT '[]',
    audit_channel_id INTEGER,
    soundboard_enabled INTEGER NOT NULL DEFAULT 0 CHECK (soundboard_enabled IN (0, 1)),
    locale TEXT NOT NULL DEFAULT 'en' CHECK (locale IN ('en', 'de', 'es', 'fr', 'pt-BR', 'tr', 'ja', 'ru')),
    player_style TEXT NOT NULL DEFAULT 'modern' CHECK (player_style IN ('modern', 'classic')),
    idle_fallback_type TEXT NOT NULL DEFAULT 'none' CHECK (idle_fallback_type IN ('none', 'playlist', 'radio')),
    idle_fallback_value TEXT NOT NULL DEFAULT '',
    np_controls TEXT NOT NULL DEFAULT '',
    tts_enabled INTEGER NOT NULL DEFAULT 0 CHECK (tts_enabled IN (0, 1)),
    weekly_recap_channel_id INTEGER,
    weekly_recap_last_week TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS playlists (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    guild_id INTEGER NOT NULL,
    owner_id INTEGER NOT NULL,
    name TEXT NOT NULL,
    visibility TEXT NOT NULL DEFAULT 'private' CHECK (visibility IN ('private', 'shared')),
    share_code TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (guild_id, owner_id, name)
);

CREATE INDEX IF NOT EXISTS idx_playlists_guild_owner
    ON playlists (guild_id, owner_id, visibility);

CREATE UNIQUE INDEX IF NOT EXISTS idx_playlists_share_code
    ON playlists (share_code) WHERE share_code IS NOT NULL;

CREATE TABLE IF NOT EXISTS playlist_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    playlist_id INTEGER NOT NULL REFERENCES playlists(id) ON DELETE CASCADE,
    position INTEGER NOT NULL CHECK (position >= 1),
    title TEXT NOT NULL,
    url TEXT NOT NULL,
    artist TEXT NOT NULL DEFAULT 'Unknown',
    duration INTEGER CHECK (duration IS NULL OR duration >= 0),
    thumbnail_url TEXT,
    provider TEXT NOT NULL DEFAULT 'youtube',
    added_by INTEGER NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_playlist_items_playlist_pos
    ON playlist_items (playlist_id, position);

CREATE TABLE IF NOT EXISTS playlist_votes (
    playlist_id INTEGER NOT NULL REFERENCES playlists(id) ON DELETE CASCADE,
    user_id INTEGER NOT NULL,
    vote INTEGER NOT NULL DEFAULT 1 CHECK (vote IN (-1, 1)),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (playlist_id, user_id)
);

CREATE TABLE IF NOT EXISTS favorites (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    title TEXT NOT NULL,
    url TEXT NOT NULL,
    artist TEXT NOT NULL DEFAULT 'Unknown',
    duration INTEGER CHECK (duration IS NULL OR duration >= 0),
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
    duration INTEGER CHECK (duration IS NULL OR duration >= 0),
    provider TEXT NOT NULL DEFAULT 'youtube',
    status TEXT NOT NULL DEFAULT 'played' CHECK (status IN ('played', 'skipped')),
    played_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_history_guild_time
    ON play_history (guild_id, played_at DESC);

CREATE INDEX IF NOT EXISTS idx_history_guild_id_desc
    ON play_history (guild_id, id DESC);

CREATE INDEX IF NOT EXISTS idx_history_user_time
    ON play_history (user_id, played_at DESC);

CREATE INDEX IF NOT EXISTS idx_history_guild_track
    ON play_history (guild_id, track_key);

CREATE TABLE IF NOT EXISTS filter_presets (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    name TEXT NOT NULL,
    filter_key TEXT NOT NULL DEFAULT 'custom',
    speed REAL NOT NULL DEFAULT 1.0 CHECK (speed BETWEEN 0.5 AND 2.0),
    pitch REAL NOT NULL DEFAULT 1.0 CHECK (pitch BETWEEN 0.5 AND 2.0),
    bass REAL NOT NULL DEFAULT 0.0 CHECK (bass BETWEEN -12.0 AND 15.0),
    treble REAL NOT NULL DEFAULT 0.0 CHECK (treble BETWEEN -12.0 AND 15.0),
    loudnorm INTEGER NOT NULL DEFAULT 0 CHECK (loudnorm IN (0, 1)),
    extra_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (user_id, name)
);

CREATE INDEX IF NOT EXISTS idx_filter_presets_user
    ON filter_presets (user_id, name);

CREATE TABLE IF NOT EXISTS queue_snapshots (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    guild_id INTEGER NOT NULL,
    owner_id INTEGER NOT NULL,
    name TEXT NOT NULL,
    tracks_json TEXT NOT NULL,
    track_count INTEGER NOT NULL DEFAULT 0 CHECK (track_count >= 0),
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
    compact_mode INTEGER NOT NULL DEFAULT 0 CHECK (compact_mode IN (0, 1)),
    analytics_opt_out INTEGER NOT NULL DEFAULT 0 CHECK (analytics_opt_out IN (0, 1)),
    scrobble_enabled INTEGER NOT NULL DEFAULT 1 CHECK (scrobble_enabled IN (0, 1)),
    listenbrainz_enabled INTEGER NOT NULL DEFAULT 1 CHECK (listenbrainz_enabled IN (0, 1)),
    locale TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS guild_sessions (
    guild_id INTEGER NOT NULL,
    bot_index INTEGER NOT NULL DEFAULT 0 CHECK (bot_index >= 0),
    voice_channel_id INTEGER,
    text_channel_id INTEGER,
    current_json TEXT,
    queue_json TEXT NOT NULL DEFAULT '[]',
    loop_mode TEXT NOT NULL DEFAULT 'off' CHECK (loop_mode IN ('off', 'track', 'queue')),
    volume INTEGER NOT NULL DEFAULT 80 CHECK (volume BETWEEN 0 AND 200),
    autoplay INTEGER NOT NULL DEFAULT 0 CHECK (autoplay IN (0, 1)),
    position_seconds REAL NOT NULL DEFAULT 0.0 CHECK (position_seconds >= 0.0),
    filter_json TEXT NOT NULL DEFAULT '{}',
    stay_24_7 INTEGER NOT NULL DEFAULT 0 CHECK (stay_24_7 IN (0, 1)),
    was_kicked INTEGER NOT NULL DEFAULT 0 CHECK (was_kicked IN (0, 1)),
    destroyed INTEGER NOT NULL DEFAULT 0 CHECK (destroyed IN (0, 1)),
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (guild_id, bot_index)
);

CREATE TABLE IF NOT EXISTS guild_soundboard_clips (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    guild_id INTEGER NOT NULL,
    name TEXT NOT NULL,
    file_path TEXT NOT NULL,
    duration_seconds REAL NOT NULL DEFAULT 0.0 CHECK (duration_seconds >= 0.0),
    size_bytes INTEGER NOT NULL DEFAULT 0 CHECK (size_bytes >= 0),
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
    wins INTEGER NOT NULL DEFAULT 0 CHECK (wins >= 0),
    games_played INTEGER NOT NULL DEFAULT 0 CHECK (games_played >= 0),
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
    skipped_at_seconds REAL NOT NULL DEFAULT 0.0 CHECK (skipped_at_seconds >= 0.0),
    signal_type TEXT NOT NULL DEFAULT 'skip' CHECK (signal_type IN ('skip', 'dislike')),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_skip_signals_guild
    ON skip_signals (guild_id, created_at DESC);

CREATE TABLE IF NOT EXISTS lastfm_accounts (
    user_id INTEGER PRIMARY KEY,
    username TEXT NOT NULL,
    session_key_encrypted TEXT NOT NULL,
    needs_relink INTEGER NOT NULL DEFAULT 0 CHECK (needs_relink IN (0, 1)),
    linked_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS listenbrainz_accounts (
    user_id INTEGER PRIMARY KEY,
    username TEXT NOT NULL,
    token_encrypted TEXT NOT NULL,
    needs_relink INTEGER NOT NULL DEFAULT 0 CHECK (needs_relink IN (0, 1)),
    linked_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS spotify_accounts (
    user_id INTEGER PRIMARY KEY,
    spotify_user_id TEXT NOT NULL,
    display_name TEXT NOT NULL DEFAULT '',
    access_token_encrypted TEXT NOT NULL,
    refresh_token_encrypted TEXT NOT NULL,
    expires_at REAL NOT NULL DEFAULT 0,
    scope TEXT NOT NULL DEFAULT '',
    needs_relink INTEGER NOT NULL DEFAULT 0 CHECK (needs_relink IN (0, 1)),
    linked_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS podcast_progress (
    user_id INTEGER NOT NULL,
    feed_url TEXT NOT NULL,
    episode_key TEXT NOT NULL,
    episode_title TEXT NOT NULL DEFAULT '',
    position_seconds REAL NOT NULL DEFAULT 0.0 CHECK (position_seconds >= 0.0),
    duration INTEGER CHECK (duration IS NULL OR duration >= 0),
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (user_id, episode_key)
);

CREATE INDEX IF NOT EXISTS idx_podcast_progress_user_updated
    ON podcast_progress (user_id, updated_at DESC);

CREATE TABLE IF NOT EXISTS web_sessions (
    sid TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL,
    username TEXT NOT NULL,
    avatar_url TEXT,
    guilds_json TEXT NOT NULL DEFAULT '[]',
    csrf_token TEXT NOT NULL,
    auth_type TEXT NOT NULL DEFAULT 'oauth' CHECK (auth_type IN ('oauth', 'activity')),
    expires_at REAL NOT NULL,
    bound_guild_id INTEGER,
    bound_channel_id INTEGER,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_web_sessions_expires
    ON web_sessions (expires_at);

CREATE TABLE IF NOT EXISTS media_library_accounts (
    user_id INTEGER PRIMARY KEY,
    service TEXT NOT NULL CHECK (service IN ('subsonic', 'jellyfin')),
    server_url TEXT NOT NULL,
    username TEXT NOT NULL DEFAULT '',
    secret_encrypted TEXT NOT NULL,
    needs_relink INTEGER NOT NULL DEFAULT 0 CHECK (needs_relink IN (0, 1)),
    linked_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS scheduled_playbacks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    guild_id INTEGER NOT NULL,
    name TEXT NOT NULL,
    voice_channel_id INTEGER NOT NULL,
    text_channel_id INTEGER,
    query TEXT NOT NULL,
    days_of_week TEXT NOT NULL DEFAULT '0,1,2,3,4,5,6',
    time_hhmm TEXT NOT NULL,
    timezone TEXT NOT NULL DEFAULT 'UTC',
    busy_policy TEXT NOT NULL DEFAULT 'skip' CHECK (busy_policy IN ('skip', 'queue', 'replace')),
    enabled INTEGER NOT NULL DEFAULT 1 CHECK (enabled IN (0, 1)),
    next_run_utc TEXT,
    last_run_utc TEXT,
    last_status TEXT NOT NULL DEFAULT '',
    created_by INTEGER NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (guild_id, name)
);

CREATE INDEX IF NOT EXISTS idx_scheduled_playbacks_due
    ON scheduled_playbacks (enabled, next_run_utc);

CREATE INDEX IF NOT EXISTS idx_scheduled_playbacks_guild
    ON scheduled_playbacks (guild_id, name);
"""
