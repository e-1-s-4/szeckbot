"""Provider registry, source capabilities, URL classification, and per-guild filtering."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any
from urllib.parse import urlparse

from szeckbot.providers.direct_provider import looks_like_direct_audio_url
from szeckbot.providers.metadata_resolver import is_metadata_only_url
from szeckbot.providers.podcast_provider import looks_like_podcast_feed_url
from szeckbot.providers.resilience import BreakerRegistry


@dataclass(frozen=True, slots=True)
class ProviderDescriptor:
    key: str
    name: str
    kind: str  # "playable" | "metadata_only" | "radio" | "direct"
    browser_playable: bool
    enabled: bool = True
    description: str = ""


DEFAULT_PROVIDERS: dict[str, ProviderDescriptor] = {
    "youtube": ProviderDescriptor(
        key="youtube",
        name="YouTube",
        kind="playable",
        browser_playable=False,
        description="yt-dlp search & URL extraction (Discord Voice)",
    ),
    "soundcloud": ProviderDescriptor(
        key="soundcloud",
        name="SoundCloud",
        kind="playable",
        browser_playable=False,
        description="SoundCloud tracks, playlists & search (Discord Voice)",
    ),
    "bandcamp": ProviderDescriptor(
        key="bandcamp",
        name="Bandcamp",
        kind="playable",
        browser_playable=False,
        description="Bandcamp tracks & albums (Discord Voice)",
    ),
    "mixcloud": ProviderDescriptor(
        key="mixcloud",
        name="Mixcloud",
        kind="playable",
        browser_playable=False,
        description="Mixcloud DJ sets & mixes via yt-dlp (Discord Voice)",
    ),
    "vimeo": ProviderDescriptor(
        key="vimeo",
        name="Vimeo",
        kind="playable",
        browser_playable=False,
        description="Vimeo audio tracks via yt-dlp (Discord Voice)",
    ),
    "twitch": ProviderDescriptor(
        key="twitch",
        name="Twitch",
        kind="playable",
        browser_playable=False,
        description="Twitch streams, clips & VOD audio via yt-dlp (Discord Voice)",
    ),
    "spotify": ProviderDescriptor(
        key="spotify",
        name="Spotify (Metadata Match)",
        kind="metadata_only",
        browser_playable=False,
        description="Public metadata-only link matching to open playable sources",
    ),
    "apple_music": ProviderDescriptor(
        key="apple_music",
        name="Apple Music (Metadata Match)",
        kind="metadata_only",
        browser_playable=False,
        description="Public metadata-only link matching to open playable sources",
    ),
    "deezer": ProviderDescriptor(
        key="deezer",
        name="Deezer (Metadata Match)",
        kind="metadata_only",
        browser_playable=False,
        description="Public Deezer API metadata matching to open playable sources",
    ),
    "tidal": ProviderDescriptor(
        key="tidal",
        name="Tidal (Metadata Match)",
        kind="metadata_only",
        browser_playable=False,
        description="Best-effort public OpenGraph metadata matching (may fail if JS-gated)",
    ),
    "amazon_music": ProviderDescriptor(
        key="amazon_music",
        name="Amazon Music (Metadata Match)",
        kind="metadata_only",
        browser_playable=False,
        description="Best-effort public OpenGraph metadata matching (may fail if JS-gated)",
    ),
    "qobuz": ProviderDescriptor(
        key="qobuz",
        name="Qobuz (Metadata Match)",
        kind="metadata_only",
        browser_playable=False,
        description="Best-effort public OpenGraph metadata matching (may fail if JS-gated)",
    ),
    "jiosaavn": ProviderDescriptor(
        key="jiosaavn",
        name="JioSaavn (Metadata Match)",
        kind="metadata_only",
        browser_playable=False,
        description="Best-effort public OpenGraph metadata matching (may fail if JS-gated)",
    ),
    "radio": ProviderDescriptor(
        key="radio",
        name="Internet Radio (ICY/Icecast)",
        kind="radio",
        browser_playable=True,
        description="Open Shoutcast/Icecast/Radio Browser live radio streams",
    ),
    "direct": ProviderDescriptor(
        key="direct",
        name="Direct Audio URL",
        kind="direct",
        browser_playable=True,
        description="SSRF-validated direct MP3/FLAC/Opus/HLS HTTP streams",
    ),
    "attachment": ProviderDescriptor(
        key="attachment",
        name="Discord Attachment",
        kind="direct",
        browser_playable=True,
        description="Uploaded audio files inside Discord messages",
    ),
    "audius": ProviderDescriptor(
        key="audius",
        name="Audius",
        kind="playable",
        browser_playable=True,
        description="Open artist streaming catalog via yt-dlp / public API (no key required)",
    ),
    "internet_archive": ProviderDescriptor(
        key="internet_archive",
        name="Internet Archive",
        kind="playable",
        browser_playable=True,
        description="Public-domain audio, live concerts, and archive.org recordings",
    ),
    "bilibili": ProviderDescriptor(
        key="bilibili",
        name="Bilibili",
        kind="playable",
        browser_playable=False,
        description="Bilibili audio/video extraction via yt-dlp (Discord Voice)",
    ),
    "podcast": ProviderDescriptor(
        key="podcast",
        name="Podcast RSS",
        kind="direct",
        browser_playable=True,
        description="SSRF-validated RSS/Atom podcast episode feeds",
    ),
    "library": ProviderDescriptor(
        key="library",
        name="Personal Media Library",
        kind="direct",
        browser_playable=False,
        description="User-linked Navidrome/Subsonic & Jellyfin personal music libraries",
    ),
    "test_tone": ProviderDescriptor(
        key="test_tone",
        name="Diagnostic Test Tone",
        kind="direct",
        browser_playable=False,
        description="Built-in synthesized sine tone (tone:<hz>:<ms>) for /diagnose",
    ),
}


def parse_source_csv(raw: str) -> set[str]:
    if not raw.strip():
        return set()
    return {part.strip().lower() for part in raw.split(",") if part.strip()}


class ProviderRegistry:
    """Central catalog & health status tracker for Szeckbot audio providers."""

    def __init__(
        self, breakers: BreakerRegistry | None = None, *, youtube_disabled: bool = False
    ) -> None:
        self._providers: dict[str, ProviderDescriptor] = dict(DEFAULT_PROVIDERS)
        if youtube_disabled and "youtube" in self._providers:
            yt = self._providers["youtube"]
            self._providers["youtube"] = ProviderDescriptor(
                key=yt.key,
                name=yt.name,
                kind=yt.kind,
                browser_playable=yt.browser_playable,
                enabled=False,
                description="Disabled by operator (SZECKBOT_DISABLE_YOUTUBE=true)",
            )
        self._breakers = breakers

    def list_providers(self) -> list[ProviderDescriptor]:
        return list(self._providers.values())

    def get(self, key: str) -> ProviderDescriptor | None:
        return self._providers.get(key.strip().lower())

    def match_url(self, url: str) -> str:
        raw = url.strip()
        if raw.lower().startswith("tone:"):
            return "test_tone"
        if raw.lower().startswith("library://"):
            return "library"
        meta_provider = is_metadata_only_url(raw)
        if meta_provider:
            return meta_provider
        if looks_like_direct_audio_url(raw):
            return "direct"
        if looks_like_podcast_feed_url(raw):
            return "podcast"
        host = (urlparse(raw).hostname or "").lower()
        if "youtube" in host or "youtu.be" in host:
            return "youtube"
        if "soundcloud" in host:
            return "soundcloud"
        if "bandcamp" in host:
            return "bandcamp"
        if "mixcloud" in host:
            return "mixcloud"
        if "vimeo" in host:
            return "vimeo"
        if "twitch.tv" in host:
            return "twitch"
        if "audius.co" in host:
            return "audius"
        if "archive.org" in host:
            return "internet_archive"
        if "bilibili.com" in host or "b23.tv" in host:
            return "bilibili"
        if "somafm.com" in host or "radio-browser.info" in host:
            return "radio"
        return "ytdlp"

    def is_source_allowed(
        self,
        provider_key: str,
        *,
        enabled_sources_csv: str = "",
        disabled_sources_csv: str = "",
    ) -> bool:
        key = provider_key.strip().lower()
        desc = self._providers.get(key)
        if desc is not None and not desc.enabled:
            return False
        disabled = parse_source_csv(disabled_sources_csv)
        if key in disabled:
            return False
        enabled = parse_source_csv(enabled_sources_csv)
        return not (enabled and key not in enabled)

    def health_snapshot(self) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for p in self._providers.values():
            breaker_state = "closed"
            if self._breakers is not None and p.key in self._breakers._breakers:
                st = self._breakers.get(p.key).snapshot()
                breaker_state = "open" if st.is_open else "closed"
            out.append(
                {
                    "key": p.key,
                    "name": p.name,
                    "kind": p.kind,
                    "browserPlayable": p.browser_playable,
                    "enabled": p.enabled,
                    "breaker": breaker_state,
                }
            )
        return out
