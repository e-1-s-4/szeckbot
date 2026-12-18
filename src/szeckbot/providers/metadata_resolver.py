"""Metadata-only resolver for Spotify and Apple Music links (no DRM circumvention)."""

from __future__ import annotations

import html
import logging
import re
from dataclasses import dataclass
from urllib.parse import quote, urlparse

import aiohttp

from szeckbot.providers.models import TrackNotFoundError
from szeckbot.security.ssrf import safe_fetch_bytes, safe_fetch_json, sanitize_input_text

logger = logging.getLogger(__name__)

_META_TAG_PATTERN = re.compile(
    r'<meta\s+(?:property|name)=["\']([^"\']+)["\']\s+content=["\']([^"\']*)["\']',
    re.IGNORECASE,
)
_META_TAG_REV_PATTERN = re.compile(
    r'<meta\s+content=["\']([^"\']*)["\']\s+(?:property|name)=["\']([^"\']+)["\']',
    re.IGNORECASE,
)


@dataclass(frozen=True, slots=True)
class MetadataQuery:
    title: str
    artist: str
    source_provider: str
    source_url: str

    @property
    def search_query(self) -> str:
        if self.artist:
            return f"{self.artist} - {self.title}"
        return self.title


def is_metadata_only_url(url: str) -> str | None:
    """Return 'spotify' or 'apple_music' if URL is a metadata-only external link."""
    host = (urlparse(url).hostname or "").lower()
    if host == "open.spotify.com" or host.endswith(".spotify.com"):
        return "spotify"
    if host == "music.apple.com":
        return "apple_music"
    return None


def _extract_meta_tags(raw_html: str) -> dict[str, str]:
    tags: dict[str, str] = {}
    for prop, content in _META_TAG_PATTERN.findall(raw_html):
        tags[prop.lower()] = html.unescape(content).strip()
    for content, prop in _META_TAG_REV_PATTERN.findall(raw_html):
        tags.setdefault(prop.lower(), html.unescape(content).strip())
    return tags


class MetadataResolver:
    """Extracts public track title/artist metadata from Spotify/Apple Music links."""

    def __init__(self, *, user_agent: str) -> None:
        self._user_agent = user_agent

    async def resolve(self, session: aiohttp.ClientSession, url: str) -> MetadataQuery:
        provider = is_metadata_only_url(url)
        if provider == "spotify":
            return await self._resolve_spotify(session, url)
        if provider == "apple_music":
            return await self._resolve_apple_music(session, url)
        raise TrackNotFoundError("URL is not a supported metadata-only service link.")

    async def _resolve_spotify(self, session: aiohttp.ClientSession, url: str) -> MetadataQuery:
        oembed_url = f"https://open.spotify.com/oembed?url={quote(url, safe='')}"
        headers = {"User-Agent": self._user_agent}
        try:
            status, data = await safe_fetch_json(
                session,
                oembed_url,
                headers=headers,
                timeout_seconds=8.0,
                allowed_hosts={"open.spotify.com"},
            )
            if status == 200 and isinstance(data, dict) and data.get("title"):
                title = sanitize_input_text(str(data["title"]), max_length=200)
                author = sanitize_input_text(str(data.get("author_name") or ""), max_length=120)
                return MetadataQuery(
                    title=title,
                    artist=author,
                    source_provider="spotify",
                    source_url=url,
                )
        except Exception as exc:
            logger.debug("Spotify oEmbed lookup failed, falling back to OG tags: %s", exc)

        return await self._resolve_opengraph(
            session, url, source_provider="spotify", allowed_hosts={"open.spotify.com"}
        )

    async def _resolve_apple_music(self, session: aiohttp.ClientSession, url: str) -> MetadataQuery:
        return await self._resolve_opengraph(
            session, url, source_provider="apple_music", allowed_hosts={"music.apple.com"}
        )

    async def _resolve_opengraph(
        self,
        session: aiohttp.ClientSession,
        url: str,
        *,
        source_provider: str,
        allowed_hosts: set[str],
    ) -> MetadataQuery:
        headers = {"User-Agent": self._user_agent}
        status, _, body = await safe_fetch_bytes(
            session,
            url,
            headers=headers,
            timeout_seconds=8.0,
            max_bytes=512 * 1024,
            allowed_hosts=allowed_hosts,
        )
        if status >= 400:
            raise TrackNotFoundError(
                f"Could not read public metadata from {source_provider} (HTTP {status})."
            )
        tags = _extract_meta_tags(body.decode("utf-8", errors="ignore"))
        og_title = sanitize_input_text(tags.get("og:title", ""), max_length=200)
        og_desc = sanitize_input_text(tags.get("og:description", ""), max_length=200)

        if not og_title:
            raise TrackNotFoundError(f"No public track metadata found at {source_provider} link.")

        # Apple Music / Spotify OG titles frequently format as "Song by Artist" or "Song - Single by Artist"
        title = og_title
        artist = ""
        if " by " in og_title:
            left, right = og_title.rsplit(" by ", 1)
            title = left.strip()
            artist = right.split(" on Apple Music")[0].strip()
        elif " - song and lyrics by " in og_desc.lower():
            parts = og_desc.split("·")
            if parts:
                artist = parts[0].strip()

        return MetadataQuery(
            title=title,
            artist=artist,
            source_provider=source_provider,
            source_url=url,
        )
