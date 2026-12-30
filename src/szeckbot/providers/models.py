"""Typed track, playlist, lyrics, and provider error models."""

from __future__ import annotations

from dataclasses import dataclass, field


class ProviderError(Exception):
    """Base exception for audio provider failures."""


class TrackNotFoundError(ProviderError):
    """Raised when a search query or URL yields no tracks."""


class TrackUnavailableError(ProviderError):
    """Raised when a track is private, deleted, geo-blocked, or unsupported."""


class AgeRestrictedError(ProviderError):
    """Raised when a track requires age verification or sign-in."""


class BotCheckError(TrackUnavailableError):
    """Raised when an upstream host blocks a server/cloud IP with an anti-bot verification check."""


class ProviderRateLimitError(ProviderError):
    """Raised when an upstream provider throttles or rate-limits requests."""


class ProviderTemporaryError(ProviderError):
    """Raised on transient network or upstream extraction errors."""


@dataclass(frozen=True, slots=True)
class Chapter:
    title: str
    start_time: float
    end_time: float


@dataclass(slots=True)
class TrackMetadata:
    track_id: str
    title: str
    artist: str
    webpage_url: str
    provider: str
    duration: int | None = None
    album: str | None = None
    thumbnail_url: str | None = None
    stream_url: str | None = None
    stream_expires_at: float | None = None
    is_live: bool = False
    chapters: list[Chapter] = field(default_factory=list)
    needs_stream_refresh: bool = True
    http_headers: dict[str, str] = field(default_factory=dict)
    encoded_track: str | None = None
    isrc: str | None = None
    search_query: str | None = None
    scrobble_eligible: bool | None = None
    fallback_from: str | None = None
    fallback_reason: str | None = None
    podcast_feed_url: str | None = None
    podcast_episode_guid: str | None = None


@dataclass(frozen=True, slots=True)
class PlaylistResolution:
    title: str
    webpage_url: str
    tracks: list[TrackMetadata]
    truncated: bool = False


@dataclass(frozen=True, slots=True)
class LyricLine:
    timestamp_seconds: float
    text: str


@dataclass(frozen=True, slots=True)
class LyricsResult:
    track_name: str
    artist_name: str
    album_name: str | None
    duration: int | None
    plain_lyrics: str | None
    synced_lyrics: list[LyricLine]
    source: str = "LRCLIB"


@dataclass(frozen=True, slots=True)
class SponsorSegment:
    start_time: float
    end_time: float
    category: str
