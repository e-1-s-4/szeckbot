"""Unified media resolver routing URLs, searches, attachments, and metadata links."""

from __future__ import annotations

from urllib.parse import urlparse

import aiohttp

from szeckbot.providers.direct_provider import (
    DirectStreamProvider,
    looks_like_direct_audio_url,
)
from szeckbot.providers.metadata_resolver import MetadataResolver, is_metadata_only_url
from szeckbot.providers.models import (
    PlaylistResolution,
    TrackMetadata,
    TrackNotFoundError,
)
from szeckbot.providers.ytdlp_provider import YtDlpProvider
from szeckbot.security.ssrf import sanitize_input_text, validate_http_url_async


def is_http_url(text: str) -> bool:
    stripped = text.strip()
    if " " in stripped:
        return False
    parsed = urlparse(stripped)
    return parsed.scheme.lower() in {"http", "https"} and bool(parsed.netloc)


class MediaResolver:
    """Routes user queries and URLs to the appropriate AudioProvider."""

    def __init__(
        self,
        *,
        ytdlp: YtDlpProvider,
        direct: DirectStreamProvider,
        metadata: MetadataResolver,
        http_session: aiohttp.ClientSession,
    ) -> None:
        self._ytdlp = ytdlp
        self._direct = direct
        self._metadata = metadata
        self._http = http_session

    async def resolve_query(
        self,
        query: str,
        *,
        max_playlist_items: int = 100,
    ) -> TrackMetadata | PlaylistResolution:
        clean = sanitize_input_text(query, max_length=2048)
        if not clean:
            raise TrackNotFoundError("Please provide a song name or URL.")

        if is_http_url(clean):
            validated = await validate_http_url_async(clean)
            if is_metadata_only_url(validated):
                meta = await self._metadata.resolve(self._http, validated)
                matches = await self._ytdlp.search(meta.search_query, limit=1)
                resolved = matches[0]
                return await self._ytdlp.resolve_stream(resolved)

            if looks_like_direct_audio_url(validated):
                return await self._direct.resolve_direct_url(self._http, validated)

            try:
                return await self._ytdlp.resolve_url(
                    validated, max_playlist_items=max_playlist_items
                )
            except Exception as ytdlp_exc:
                # Fallback to direct audio content-type probe if URL wasn't handled by yt-dlp
                try:
                    return await self._direct.resolve_direct_url(self._http, validated)
                except Exception:
                    raise ytdlp_exc from None

        matches = await self._ytdlp.search(clean, limit=1)
        return await self._ytdlp.resolve_stream(matches[0])

    async def search_tracks(
        self, query: str, *, limit: int = 5, source: str = "youtube"
    ) -> list[TrackMetadata]:
        return await self._ytdlp.search(query, limit=limit, source=source)

    async def ensure_stream_ready(self, track: TrackMetadata) -> TrackMetadata:
        if track.provider in {"direct", "attachment"} and track.stream_url:
            return track
        return await self._ytdlp.resolve_stream(track)

    async def get_related_tracks(
        self, track: TrackMetadata, *, exclude_urls: set[str], limit: int = 5
    ) -> list[TrackMetadata]:
        return await self._ytdlp.get_related(track, exclude_urls=exclude_urls, limit=limit)
