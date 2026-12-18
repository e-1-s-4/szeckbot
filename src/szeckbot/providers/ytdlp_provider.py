"""Isolated yt-dlp audio provider supporting YouTube, SoundCloud, and Bandcamp."""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Any
from urllib.parse import parse_qs, urlparse

import yt_dlp

from szeckbot.providers.models import (
    AgeRestrictedError,
    Chapter,
    PlaylistResolution,
    ProviderRateLimitError,
    ProviderTemporaryError,
    TrackMetadata,
    TrackNotFoundError,
    TrackUnavailableError,
)
from szeckbot.security.ssrf import sanitize_input_text, validate_http_url_async

logger = logging.getLogger(__name__)

# Conservative cache window before refreshing extracted stream URLs
STREAM_URL_TTL_SECONDS = 3600.0


def _classify_ytdlp_error(exc: Exception) -> Exception:
    msg = str(exc)
    lower = msg.lower()
    if "429" in lower or "too many requests" in lower or "rate limit" in lower:
        return ProviderRateLimitError(
            "Provider rate-limited the request. Please try again shortly."
        )
    if "sign in" in lower or "age" in lower or "confirm your age" in lower:
        return AgeRestrictedError("This track is age-restricted or requires sign-in.")
    if any(
        token in lower
        for token in (
            "private video",
            "unavailable",
            "copyright",
            "blocked",
            "removed",
            "not available",
            "unsupported url",
        )
    ):
        return TrackUnavailableError(f"Track unavailable: {msg[:200]}")
    if "no video results" in lower or "not found" in lower or "404" in lower:
        return TrackNotFoundError("No matching playable tracks were found.")
    return ProviderTemporaryError(f"Media extraction failed: {msg[:200]}")


def _detect_provider(url: str, extractor_key: str | None = None) -> str:
    if extractor_key:
        key = extractor_key.lower()
        if "youtube" in key:
            return "youtube"
        if "soundcloud" in key:
            return "soundcloud"
        if "bandcamp" in key:
            return "bandcamp"
    host = (urlparse(url).hostname or "").lower()
    if "youtube" in host or "youtu.be" in host:
        return "youtube"
    if "soundcloud" in host:
        return "soundcloud"
    if "bandcamp" in host:
        return "bandcamp"
    return "ytdlp"


def _is_playlist_url(url: str) -> bool:
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    path = parsed.path.lower()
    qs = parse_qs(parsed.query)
    if "youtube" in host or "youtu.be" in host:
        return "list" in qs or "/playlist" in path
    if "soundcloud" in host:
        return "/sets/" in path
    if "bandcamp" in host:
        return "/album/" in path
    return False


def _select_audio_stream(info: dict[str, Any]) -> tuple[str | None, dict[str, str]]:
    headers: dict[str, str] = {}
    raw_headers = info.get("http_headers")
    if isinstance(raw_headers, dict):
        headers = {str(k): str(v) for k, v in raw_headers.items()}

    # Prefer pure audio formats first
    formats = info.get("formats") or []
    audio_only = [
        f
        for f in formats
        if f.get("url")
        and f.get("acodec") not in (None, "none")
        and f.get("vcodec") in (None, "none")
    ]
    if audio_only:
        best = max(audio_only, key=lambda f: float(f.get("abr") or f.get("tbr") or 0.0))
        f_headers = best.get("http_headers")
        if isinstance(f_headers, dict):
            headers = {str(k): str(v) for k, v in f_headers.items()}
        return str(best["url"]), headers

    if info.get("url"):
        return str(info["url"]), headers

    for fmt in reversed(formats):
        if fmt.get("url"):
            return str(fmt["url"]), headers
    return None, headers


def _parse_chapters(info: dict[str, Any]) -> list[Chapter]:
    raw_chapters = info.get("chapters")
    if not isinstance(raw_chapters, list):
        return []
    chapters: list[Chapter] = []
    for item in raw_chapters:
        if not isinstance(item, dict):
            continue
        title = sanitize_input_text(str(item.get("title") or "Chapter"), max_length=120)
        start = float(item.get("start_time") or 0.0)
        end = float(item.get("end_time") or start)
        if end >= start:
            chapters.append(Chapter(title=title or "Chapter", start_time=start, end_time=end))
    return chapters


def _info_to_track(info: dict[str, Any], *, include_stream: bool) -> TrackMetadata:
    webpage_url = str(info.get("webpage_url") or info.get("original_url") or info.get("url") or "")
    if (
        webpage_url
        and not webpage_url.startswith(("http://", "https://"))
        and (info.get("ie_key", "").lower().startswith("youtube") or info.get("id"))
    ):
        # Flat playlist entries on YouTube sometimes return video IDs in 'url'
        webpage_url = f"https://www.youtube.com/watch?v={info['id']}"

    raw_duration = info.get("duration")
    duration = (
        int(raw_duration) if isinstance(raw_duration, (int, float)) and raw_duration > 0 else None
    )
    is_live = bool(info.get("is_live"))

    stream_url: str | None = None
    headers: dict[str, str] = {}
    expires_at: float | None = None
    if include_stream:
        stream_url, headers = _select_audio_stream(info)
        if stream_url:
            expires_at = time.monotonic() + STREAM_URL_TTL_SECONDS

    title = sanitize_input_text(str(info.get("title") or "Unknown Title"), max_length=250)
    artist = sanitize_input_text(
        str(
            info.get("artist")
            or info.get("creator")
            or info.get("uploader")
            or info.get("channel")
            or "Unknown"
        ),
        max_length=160,
    )
    album = info.get("album")
    album_clean = sanitize_input_text(str(album), max_length=160) if album else None
    thumb = info.get("thumbnail")
    if not thumb and isinstance(info.get("thumbnails"), list) and info["thumbnails"]:
        last_thumb = info["thumbnails"][-1]
        if isinstance(last_thumb, dict):
            thumb = last_thumb.get("url")

    track_id = str(info.get("id") or webpage_url)
    provider = _detect_provider(
        webpage_url, str(info.get("extractor_key") or info.get("ie_key") or "")
    )

    return TrackMetadata(
        track_id=track_id,
        title=title or "Unknown Title",
        artist=artist or "Unknown",
        webpage_url=webpage_url,
        provider=provider,
        duration=duration,
        album=album_clean,
        thumbnail_url=str(thumb) if thumb else None,
        stream_url=stream_url,
        stream_expires_at=expires_at,
        is_live=is_live,
        chapters=_parse_chapters(info),
        needs_stream_refresh=True,
        http_headers=headers,
    )


class YtDlpProvider:
    """Thread-isolated yt-dlp provider with TLS verification intact."""

    def _base_options(
        self, *, flat: bool = False, playlist_end: int | None = None
    ) -> dict[str, Any]:
        opts: dict[str, Any] = {
            "format": "bestaudio/best",
            "quiet": True,
            "no_warnings": True,
            "ignoreerrors": False,
            "logtostderr": False,
            "restrictfilenames": True,
            "nocheckcertificate": False,  # TLS verification strictly enabled
            "extract_flat": "in_playlist" if flat else False,
            "noplaylist": playlist_end is None and not flat,
        }
        if playlist_end is not None:
            opts["playlistend"] = playlist_end
        return opts

    def _extract_sync(self, target: str, opts: dict[str, Any]) -> dict[str, Any]:
        # Instantiate YoutubeDL per call so no shared instance crosses threads
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(target, download=False)
        if not isinstance(info, dict):
            raise TrackNotFoundError("Extractor returned no metadata.")
        return info

    async def search(
        self, query: str, *, limit: int = 5, source: str = "youtube"
    ) -> list[TrackMetadata]:
        clean = sanitize_input_text(query, max_length=300)
        if not clean:
            raise TrackNotFoundError("Search query cannot be empty.")
        bounded_limit = max(1, min(limit, 10))
        prefix = "scsearch" if source == "soundcloud" else "ytsearch"
        search_expr = f"{prefix}{bounded_limit}:{clean}"
        opts = self._base_options(flat=True, playlist_end=bounded_limit)

        try:
            info = await asyncio.to_thread(self._extract_sync, search_expr, opts)
        except Exception as exc:
            raise _classify_ytdlp_error(exc) from exc

        entries = info.get("entries")
        if not entries:
            raise TrackNotFoundError(f"No results found for '{clean}'.")

        results: list[TrackMetadata] = []
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            track = _info_to_track(entry, include_stream=False)
            if track.webpage_url:
                results.append(track)

        if not results:
            raise TrackNotFoundError(f"No playable results found for '{clean}'.")
        return results[:bounded_limit]

    async def resolve_url(
        self, url: str, *, max_playlist_items: int = 100
    ) -> TrackMetadata | PlaylistResolution:
        validated_url = await validate_http_url_async(url)
        is_playlist = _is_playlist_url(validated_url)
        opts = self._base_options(
            flat=is_playlist,
            playlist_end=max_playlist_items if is_playlist else None,
        )

        try:
            info = await asyncio.to_thread(self._extract_sync, validated_url, opts)
        except Exception as exc:
            raise _classify_ytdlp_error(exc) from exc

        entries = info.get("entries")
        if isinstance(entries, list) or info.get("_type") == "playlist":
            raw_entries = list(entries or [])
            tracks: list[TrackMetadata] = []
            for entry in raw_entries[:max_playlist_items]:
                if isinstance(entry, dict):
                    track = _info_to_track(entry, include_stream=False)
                    if track.webpage_url:
                        tracks.append(track)
            if not tracks:
                raise TrackNotFoundError("Playlist contained no playable tracks.")
            playlist_title = sanitize_input_text(
                str(info.get("title") or "Playlist"), max_length=200
            )
            return PlaylistResolution(
                title=playlist_title or "Playlist",
                webpage_url=validated_url,
                tracks=tracks,
                truncated=len(raw_entries) > max_playlist_items,
            )

        return _info_to_track(info, include_stream=True)

    async def resolve_stream(self, track: TrackMetadata) -> TrackMetadata:
        now = time.monotonic()
        if not track.needs_stream_refresh and track.stream_url:
            return track
        if (
            track.stream_url
            and track.stream_expires_at is not None
            and track.stream_expires_at > now + 60.0
        ):
            return track

        validated_url = await validate_http_url_async(track.webpage_url)
        opts = self._base_options(flat=False, playlist_end=None)

        try:
            info = await asyncio.to_thread(self._extract_sync, validated_url, opts)
        except Exception as exc:
            raise _classify_ytdlp_error(exc) from exc

        if "entries" in info and isinstance(info["entries"], list) and info["entries"]:
            first = info["entries"][0]
            if isinstance(first, dict):
                info = first

        refreshed = _info_to_track(info, include_stream=True)
        if not refreshed.stream_url:
            raise TrackUnavailableError(
                f"Could not extract playable audio stream for '{track.title}'."
            )
        return refreshed

    async def get_related(
        self, track: TrackMetadata, *, exclude_urls: set[str], limit: int = 5
    ) -> list[TrackMetadata]:
        """Fetch genuine related tracks via YouTube Mix or artist/title search."""
        candidates: list[TrackMetadata] = []
        if track.provider == "youtube" and track.track_id and len(track.track_id) == 11:
            mix_url = f"https://www.youtube.com/watch?v={track.track_id}&list=RD{track.track_id}"
            try:
                resolved = await self.resolve_url(mix_url, max_playlist_items=limit + 6)
                if isinstance(resolved, PlaylistResolution):
                    candidates.extend(resolved.tracks)
            except Exception as exc:
                logger.debug("YouTube Mix autoplay fallback triggered: %s", exc)

        if len(candidates) < limit:
            query_parts = [p for p in (track.artist, track.title) if p and p != "Unknown"]
            search_query = " ".join(query_parts) or track.title
            try:
                searched = await self.search(search_query, limit=limit + 5)
                candidates.extend(searched)
            except Exception as exc:
                logger.debug("Related search fallback failed: %s", exc)

        filtered: list[TrackMetadata] = []
        seen = set(exclude_urls)
        seen.add(track.webpage_url)
        for cand in candidates:
            if cand.webpage_url in seen:
                continue
            if cand.track_id == track.track_id:
                continue
            seen.add(cand.webpage_url)
            filtered.append(cand)
            if len(filtered) >= limit:
                break
        return filtered
