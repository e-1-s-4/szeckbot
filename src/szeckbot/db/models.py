"""Typed persistence models for SQLite repositories."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class GuildSettings:
    guild_id: int
    dj_role_id: int | None = None
    request_channel_id: int | None = None
    now_playing_channel_id: int | None = None
    now_playing_message_id: int | None = None
    default_volume: int = 80
    max_queue_size: int = 500
    max_track_duration: int = 14400  # 4 hours in seconds; 0 = unlimited
    inactivity_timeout: int = 180
    autoplay_default: bool = False
    vote_skip_ratio: float = 0.5
    fair_queue: bool = False
    stay_24_7: bool = False
    announce_tracks: bool = True
    loudnorm: bool = False
    sponsorblock: bool = False
    sponsorblock_categories: str = "music_offtopic,intro,outro"
    autoplay_mode: str = "balanced"
    crossfade_seconds: float = 0.0
    dj_only_queue: bool = False
    max_user_queue_items: int = 0
    enabled_sources: str = ""
    disabled_sources: str = ""
    allowed_text_channel_ids: str = ""
    blocked_words_json: str = "[]"
    audit_channel_id: int | None = None
    soundboard_enabled: bool = False
    locale: str = "en"
    player_style: str = "modern"
    voice_channel_status: bool = True
    voice_ducking: bool = False
    duck_volume_pct: int = 20
    message_pruning: bool = False
    idle_fallback_type: str = "none"
    idle_fallback_value: str = ""
    np_controls: str = ""
    tts_enabled: bool = False
    weekly_recap_channel_id: int | None = None


@dataclass(frozen=True, slots=True)
class LastFmAccount:
    user_id: int
    username: str
    session_key: str = field(repr=False)
    linked_at: str = ""
    needs_relink: bool = False


@dataclass(frozen=True, slots=True)
class PodcastProgressRecord:
    user_id: int
    feed_url: str
    episode_key: str
    episode_title: str
    position_seconds: float
    duration: int | None
    updated_at: str


@dataclass(frozen=True, slots=True)
class ListenBrainzAccount:
    user_id: int
    username: str
    token: str = field(repr=False)
    linked_at: str = ""
    needs_relink: bool = False


@dataclass(frozen=True, slots=True)
class SpotifyAccount:
    user_id: int
    spotify_user_id: str
    display_name: str
    access_token: str = field(repr=False)
    refresh_token: str = field(repr=False)
    expires_at: float = 0.0
    scope: str = ""
    linked_at: str = ""
    needs_relink: bool = False


@dataclass(frozen=True, slots=True)
class GuildSessionRecord:
    guild_id: int
    bot_index: int
    voice_channel_id: int | None
    text_channel_id: int | None
    current_json: str | None
    queue_json: str
    loop_mode: str
    volume: int
    autoplay: bool
    updated_at: str
    position_seconds: float = 0.0
    filter_json: str = "{}"
    stay_24_7: bool = False
    was_kicked: bool = False
    destroyed: bool = False


@dataclass(frozen=True, slots=True)
class PlaylistRecord:
    id: int
    guild_id: int
    owner_id: int
    name: str
    visibility: str  # "private" or "shared"
    created_at: str
    updated_at: str
    item_count: int = 0
    vote_score: int = 0
    share_code: str | None = None


@dataclass(frozen=True, slots=True)
class PlaylistItemRecord:
    id: int
    playlist_id: int
    position: int
    title: str
    url: str
    artist: str
    duration: int | None
    thumbnail_url: str | None
    provider: str
    added_by: int
    created_at: str


@dataclass(frozen=True, slots=True)
class FavoriteRecord:
    id: int
    user_id: int
    title: str
    url: str
    artist: str
    duration: int | None
    thumbnail_url: str | None
    provider: str
    created_at: str


@dataclass(frozen=True, slots=True)
class HistoryRecord:
    id: int
    guild_id: int
    user_id: int
    track_key: str
    title: str
    url: str
    artist: str
    duration: int | None
    provider: str
    played_at: str
    status: str = "played"


@dataclass(frozen=True, slots=True)
class FilterPresetRecord:
    id: int
    user_id: int
    name: str
    filter_key: str
    speed: float
    pitch: float
    bass: float
    treble: float
    loudnorm: bool
    created_at: str
    extra_json: str = "{}"


@dataclass(frozen=True, slots=True)
class QueueSnapshotRecord:
    id: int
    guild_id: int
    owner_id: int
    name: str
    tracks_json: str
    track_count: int
    created_at: str
    updated_at: str


@dataclass(frozen=True, slots=True)
class UserPreferences:
    user_id: int
    preferred_lyrics_offset: float = 0.0
    preferred_source: str = "youtube"
    compact_mode: bool = False
    analytics_opt_out: bool = False
    locale: str = ""
    scrobble_enabled: bool = True
    listenbrainz_enabled: bool = True


@dataclass(frozen=True, slots=True)
class RankedEntry:
    label: str
    count: int


@dataclass(frozen=True, slots=True)
class AnalyticsSummary:
    total_plays: int
    total_duration_seconds: int
    top_tracks: list[RankedEntry] = field(default_factory=list)
    top_artists: list[RankedEntry] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class SoundboardClipRecord:
    id: int
    guild_id: int
    name: str
    file_path: str
    duration_seconds: float
    size_bytes: int
    added_by: int
    created_at: str


@dataclass(frozen=True, slots=True)
class QuizScoreRecord:
    guild_id: int
    user_id: int
    points: int
    wins: int
    games_played: int
    updated_at: str


@dataclass(frozen=True, slots=True)
class MediaLibraryAccount:
    user_id: int
    service: str  # "subsonic" | "jellyfin"
    server_url: str
    username: str
    secret: str = field(repr=False)
    linked_at: str = ""
    updated_at: str = ""
    needs_relink: bool = False


@dataclass(frozen=True, slots=True)
class ScheduledPlayback:
    id: int
    guild_id: int
    name: str
    voice_channel_id: int
    text_channel_id: int | None
    query: str
    days_of_week: str
    time_hhmm: str
    timezone: str
    busy_policy: str
    enabled: bool
    next_run_utc: str | None
    last_run_utc: str | None
    last_status: str
    created_by: int
    created_at: str = ""
    updated_at: str = ""
