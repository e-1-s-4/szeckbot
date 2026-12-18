"""Unified media resolver routing URLs, searches, attachments, metadata links, and discovery."""

from __future__ import annotations

import asyncio
from urllib.parse import urlparse

import aiohttp

from szeckbot.providers.direct_provider import (
    DirectStreamProvider,
    looks_like_direct_audio_url,
)
from szeckbot.providers.metadata_resolver import (
    MetadataCollection,
    MetadataResolver,
    is_metadata_only_url,
)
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
                meta = await self._metadata.resolve(
                    self._http, validated, max_items=min(max_playlist_items, 40)
                )
                if isinstance(meta, MetadataCollection):
                    return await self._resolve_metadata_collection(meta)
                best = await self._ytdlp.search_best_match(
                    title=meta.title,
                    artist=meta.artist,
                    target_duration=meta.duration,
                )
                return await self._ytdlp.resolve_stream(best)

            if looks_like_direct_audio_url(validated):
                return await self._direct.resolve_direct_url(self._http, validated)

            try:
                return await self._ytdlp.resolve_url(
                    validated, max_playlist_items=max_playlist_items
                )
            except Exception as ytdlp_exc:
                try:
                    return await self._direct.resolve_direct_url(self._http, validated)
                except Exception:
                    raise ytdlp_exc from None

        best = await self._ytdlp.search_best_match(title=clean)
        return await self._ytdlp.resolve_stream(best)

    async def _resolve_metadata_collection(
        self, collection: MetadataCollection
    ) -> PlaylistResolution:
        sem = asyncio.Semaphore(3)

        async def _match_one(item_title: str, item_artist: str, item_dur: int | None) -> TrackMetadata | None:
            async with sem:
                try:
                    return await self._ytdlp.search_best_match(
                        title=item_title,
                        artist=item_artist,
                        target_duration=item_dur,
                    )
                except Exception:
                    return None

        resolved_list = await asyncio.gather(
            *[
                _match_one(item.title, item.artist, item.duration)
                for item in collection.tracks
            ]
        )
        tracks = [t for t in resolved_list if t is not None]
        if not tracks:
            raise TrackNotFoundError(
                f"Could not match any playable tracks from '{collection.title}'."
            )
        return PlaylistResolution(
            title=collection.title,
            webpage_url=collection.source_url,
            tracks=tracks,
            truncated=collection.truncated,
        )

    async def search_tracks(
        self, query: str, *, limit: int = 5, source: str = "youtube"
    ) -> list[TrackMetadata]:
        return await self._ytdlp.search(query, limit=limit, source=source)

    async def ensure_stream_ready(self, track: TrackMetadata) -> TrackMetadata:
        if track.provider in {"direct", "attachment"} and track.stream_url:
            return track
        return await self._ytdlp.resolve_stream(track)

    async def get_related_tracks(
        self,
        track: TrackMetadata,
        *,
        exclude_urls: set[str],
        limit: int = 5,
        mode: str = "balanced",
    ) -> list[TrackMetadata]:
        return await self._ytdlp.get_related(
            track, exclude_urls=exclude_urls, limit=limit, mode=mode
        )
