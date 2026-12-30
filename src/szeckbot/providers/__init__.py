"""Audio providers, lyrics, resilience, radio, registry, and metadata resolvers for Szeckbot."""

from szeckbot.providers.direct_provider import DirectStreamProvider, is_supported_audio_attachment
from szeckbot.providers.listenbrainz import ListenBrainzClient, ListenBrainzResult
from szeckbot.providers.lyrics import LrclibClient, parse_lrc_lines
from szeckbot.providers.metadata_resolver import (
    MetadataCollection,
    MetadataQuery,
    MetadataResolver,
)
from szeckbot.providers.models import (
    AgeRestrictedError,
    BotCheckError,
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
from szeckbot.providers.podcast_provider import (
    PodcastEpisode,
    PodcastFeed,
    PodcastProvider,
    looks_like_podcast_feed_url,
    parse_podcast_duration,
    parse_podcast_feed,
)
from szeckbot.providers.radio_provider import CURATED_STATIONS, RadioProvider, RadioStation
from szeckbot.providers.registry import ProviderDescriptor, ProviderRegistry
from szeckbot.providers.resilience import BreakerRegistry, CircuitBreaker, CircuitOpenError
from szeckbot.providers.resolver import MediaResolver
from szeckbot.providers.smart_dj import (
    SmartDJPlan,
    plan_smart_dj,
    plan_smart_dj_deterministic,
)
from szeckbot.providers.sponsorblock import SponsorBlockClient, extract_youtube_video_id
from szeckbot.providers.ytdlp_provider import YtDlpProvider

__all__ = [
    "CURATED_STATIONS",
    "AgeRestrictedError",
    "BotCheckError",
    "BreakerRegistry",
    "Chapter",
    "CircuitBreaker",
    "CircuitOpenError",
    "DirectStreamProvider",
    "ListenBrainzClient",
    "ListenBrainzResult",
    "LrclibClient",
    "LyricLine",
    "LyricsResult",
    "MediaResolver",
    "MetadataCollection",
    "MetadataQuery",
    "MetadataResolver",
    "PlaylistResolution",
    "PodcastEpisode",
    "PodcastFeed",
    "PodcastProvider",
    "ProviderDescriptor",
    "ProviderError",
    "ProviderRateLimitError",
    "ProviderRegistry",
    "ProviderTemporaryError",
    "RadioProvider",
    "RadioStation",
    "SmartDJPlan",
    "SponsorBlockClient",
    "SponsorSegment",
    "TrackMetadata",
    "TrackNotFoundError",
    "TrackUnavailableError",
    "YtDlpProvider",
    "extract_youtube_video_id",
    "is_supported_audio_attachment",
    "looks_like_podcast_feed_url",
    "parse_lrc_lines",
    "parse_podcast_duration",
    "parse_podcast_feed",
    "plan_smart_dj",
    "plan_smart_dj_deterministic",
]
