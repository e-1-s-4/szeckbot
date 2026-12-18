"""Audio providers, lyrics, and metadata resolvers for Szeckbot."""

from szeckbot.providers.direct_provider import DirectStreamProvider, is_supported_audio_attachment
from szeckbot.providers.lyrics import LrclibClient, parse_lrc_lines
from szeckbot.providers.metadata_resolver import MetadataResolver
from szeckbot.providers.models import (
    AgeRestrictedError,
    Chapter,
    LyricLine,
    LyricsResult,
    PlaylistResolution,
    ProviderError,
    ProviderRateLimitError,
    ProviderTemporaryError,
    SponsorSegment,
    TrackMetadata,
    TrackNotFoundError,
    TrackUnavailableError,
)
from szeckbot.providers.resolver import MediaResolver
from szeckbot.providers.sponsorblock import SponsorBlockClient, extract_youtube_video_id
from szeckbot.providers.ytdlp_provider import YtDlpProvider

__all__ = [
    "AgeRestrictedError",
    "Chapter",
    "DirectStreamProvider",
    "LrclibClient",
    "LyricLine",
    "LyricsResult",
    "MediaResolver",
    "MetadataResolver",
    "PlaylistResolution",
    "ProviderError",
    "ProviderRateLimitError",
    "ProviderTemporaryError",
    "SponsorBlockClient",
    "SponsorSegment",
    "TrackMetadata",
    "TrackNotFoundError",
    "TrackUnavailableError",
    "YtDlpProvider",
    "extract_youtube_video_id",
    "is_supported_audio_attachment",
    "parse_lrc_lines",
]
