"""Metadata-only resolver for Spotify and Apple Music links (no DRM circumvention)."""

from __future__ import annotations

import html
import json
import logging
import re
from dataclasses import dataclass
from typing import Any
from urllib.parse import quote, urlparse

import aiohttp

from szeckbot.providers.models import TrackNotFoundError
from szeckbot.security.ssrf import (
    safe_fetch_bytes,
    safe_fetch_json,
    sanitize_input_text,
    validate_thumbnail_url,
)

logger = logging.getLogger(__name__)

_META_TAG_PATTERN = re.compile(
    r'<meta\s+(?:property|name)=["\']([^"\']+)["\']\s+content=["\']([^"\']*)["\']',
    re.IGNORECASE,
)
_META_TAG_REV_PATTERN = re.compile(
    r'<meta\s+content=["\']([^"\']*)["\']\s+(?:property|name)=["\']([^"\']+)["\']',
    re.IGNORECASE,
)
_NEXT_DATA_PATTERN = re.compile(
    r'<script[^>]+id=["\']__NEXT_DATA__["\'][^>]*>(.*?)</script>',
    re.IGNORECASE | re.DOTALL,
)


@dataclass(frozen=True, slots=True)
class MetadataQuery:
    title: str
    artist: str
    source_provider: str
    source_url: str
    duration: int | None = None
    thumbnail_url: str | None = None

    @property
    def duration_seconds(self) -> int | None:
        return self.duration

    @property
    def search_query(self) -> str:
        if self.artist:
            return f"{self.artist} - {self.title}"
        return self.title


@dataclass(frozen=True, slots=True)
class MetadataCollection:
    title: str
    source_provider: str
    source_url: str
    tracks: list[MetadataQuery]
    truncated: bool = False


_AMAZON_MUSIC_HOST_RE = re.compile(
    r"^music\.amazon\.(?:com|co\.uk|de|fr|es|it|co\.jp|ca|com\.au|com\.br|com\.mx|in|nl|se|pl|sg|sa|ae|eg|tr|com\.be)$"
)
_OG_PLATFORM_SUFFIX_RE = re.compile(
    r"\s+(?:on\s+(?:Apple Music|Amazon Music|Spotify|TIDAL|Deezer)|\|\s*(?:Qobuz|JioSaavn|TIDAL|Deezer)|-\s*Listen on Deezer)\s*$",
    re.IGNORECASE,
)


def _is_amazon_music_host(host: str) -> bool:
    return bool(_AMAZON_MUSIC_HOST_RE.fullmatch(host))


def is_metadata_only_url(url: str) -> str | None:
    """Return provider key if URL is a metadata-only external link."""
    host = (urlparse(url).hostname or "").lower().rstrip(".")
    if host == "open.spotify.com" or host.endswith(".spotify.com"):
        return "spotify"
    if host == "music.apple.com":
        return "apple_music"
    if host == "deezer.com" or host.endswith(".deezer.com"):
        return "deezer"
    if host == "tidal.com" or host == "listen.tidal.com":
        return "tidal"
    if _is_amazon_music_host(host):
        return "amazon_music"
    if host in {"play.qobuz.com", "open.qobuz.com", "www.qobuz.com", "qobuz.com"}:
        return "qobuz"
    if host in {"www.jiosaavn.com", "jiosaavn.com"}:
        return "jiosaavn"
    return None


def _clean_meta_text(text: str, *, max_length: int) -> str:
    return sanitize_input_text(text.replace("\xa0", " "), max_length=max_length)


def _is_spotify_collection_url(url: str) -> tuple[str, str] | None:
    parsed = urlparse(url)
    parts = [p for p in parsed.path.split("/") if p]
    for kind in ("playlist", "album", "artist"):
        if kind in parts:
            idx = parts.index(kind)
            if idx + 1 < len(parts):
                return kind, parts[idx + 1]
    return None


def _extract_meta_tags(raw_html: str) -> dict[str, str]:
    tags: dict[str, str] = {}
    for prop, content in _META_TAG_PATTERN.findall(raw_html):
        tags[prop.lower()] = html.unescape(content).strip()
    for content, prop in _META_TAG_REV_PATTERN.findall(raw_html):
        tags.setdefault(prop.lower(), html.unescape(content).strip())
    return tags


def _extract_spotify_embed_tracks(
    raw_html: str,
    *,
    source_url: str,
    max_items: int,
) -> MetadataCollection | None:
    match = _NEXT_DATA_PATTERN.search(raw_html)
    if not match:
        return None
    try:
        payload = json.loads(match.group(1))
    except json.JSONDecodeError:
        return None

    entity = (
        payload.get("props", {}).get("pageProps", {}).get("state", {}).get("data", {}).get("entity")
    )
    if not isinstance(entity, dict):
        return None

    track_list = entity.get("trackList")
    if not isinstance(track_list, list) or not track_list:
        return None

    collection_title = _clean_meta_text(
        str(entity.get("name") or entity.get("title") or "Spotify Collection"),
        max_length=200,
    )
    cover_url: str | None = None
    cover_sources = (entity.get("coverArt") or {}).get("sources")
    if isinstance(cover_sources, list) and cover_sources:
        first_src = cover_sources[0]
        if isinstance(first_src, dict) and first_src.get("url"):
            cover_url = validate_thumbnail_url(str(first_src["url"]))

    parsed_tracks: list[MetadataQuery] = []
    for item in track_list[:max_items]:
        if not isinstance(item, dict):
            continue
        title = _clean_meta_text(str(item.get("title") or ""), max_length=200)
        artist = _clean_meta_text(str(item.get("subtitle") or ""), max_length=120)
        dur_ms = item.get("duration")
        dur_sec = int(dur_ms / 1000) if isinstance(dur_ms, (int, float)) and dur_ms > 0 else None
        raw_uri = str(item.get("uri") or "").strip()
        item_url = source_url
        if raw_uri.startswith("spotify:track:"):
            tid = raw_uri.split(":", 2)[-1].strip()
            if tid:
                item_url = f"https://open.spotify.com/track/{tid}"
        if title:
            parsed_tracks.append(
                MetadataQuery(
                    title=title,
                    artist=artist,
                    source_provider="spotify",
                    source_url=item_url,
                    duration=dur_sec,
                    thumbnail_url=cover_url,
                )
            )
    if not parsed_tracks:
        return None
    return MetadataCollection(
        title=collection_title or "Spotify Collection",
        source_provider="spotify",
        source_url=source_url,
        tracks=parsed_tracks,
        truncated=len(track_list) > max_items,
    )


class MetadataResolver:
    """Extracts public track title/artist metadata from Spotify/Apple Music links."""

    def __init__(self, *, user_agent: str) -> None:
        self._user_agent = user_agent

    async def resolve(
        self,
        session: aiohttp.ClientSession,
        url: str,
        *,
        max_items: int = 50,
    ) -> MetadataQuery | MetadataCollection:
        provider = is_metadata_only_url(url)
        if provider == "spotify":
            return await self._resolve_spotify(session, url, max_items=max_items)
        if provider == "apple_music":
            return await self._resolve_apple_music(session, url)
        if provider == "deezer":
            return await self._resolve_deezer(session, url, max_items=max_items)
        if provider == "tidal":
            return await self._resolve_tidal(session, url)
        if provider == "amazon_music":
            return await self._resolve_amazon_music(session, url)
        if provider == "qobuz":
            return await self._resolve_qobuz(session, url)
        if provider == "jiosaavn":
            return await self._resolve_jiosaavn(session, url)
        raise TrackNotFoundError("URL is not a supported metadata-only service link.")

    async def resolve_collection(
        self,
        session: aiohttp.ClientSession,
        url: str,
        *,
        max_items: int = 50,
    ) -> MetadataCollection:
        res = await self.resolve(session, url, max_items=max_items)
        if isinstance(res, MetadataCollection):
            return res
        return MetadataCollection(
            title=res.title,
            source_provider=res.source_provider,
            source_url=url,
            tracks=[res],
            truncated=False,
        )

    async def _resolve_spotify(
        self, session: aiohttp.ClientSession, url: str, *, max_items: int
    ) -> MetadataQuery | MetadataCollection:
        collection_info = _is_spotify_collection_url(url)
        if collection_info is not None:
            kind, item_id = collection_info
            embed_url = f"https://open.spotify.com/embed/{kind}/{item_id}"
            embed_status: int | None = None
            try:
                status, _, body = await safe_fetch_bytes(
                    session,
                    embed_url,
                    headers={"User-Agent": self._user_agent},
                    timeout_seconds=8.0,
                    max_bytes=1024 * 1024,
                    allowed_hosts={"open.spotify.com"},
                )
                embed_status = status
                if status == 200:
                    collection = _extract_spotify_embed_tracks(
                        body.decode("utf-8", errors="ignore"),
                        source_url=url,
                        max_items=max_items,
                    )
                    if collection is not None:
                        return collection
            except Exception as exc:
                logger.debug("Spotify embed collection lookup failed: %s", exc)

            # Never fall through to oEmbed/OG tags for collections — that would return only the
            # playlist/album title and queue a single unrelated song instead of its tracks.
            if embed_status in {401, 403, 404}:
                raise TrackNotFoundError(
                    f"Spotify {kind} could not be read (HTTP {embed_status}). It may be private, "
                    "editorial, or restricted under Spotify's 2026 access limits. Make the playlist "
                    "public, share individual track links, or search songs by title."
                )
            raise TrackNotFoundError(
                f"Could not read tracks from this Spotify {kind}. Spotify restricts automated access "
                "to private, editorial, and some public collections. Try sharing individual track "
                "links, searching songs by title, or importing a JSON/text list."
            )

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
                raw_thumb = data.get("thumbnail_url")
                thumb_url = validate_thumbnail_url(str(raw_thumb)) if raw_thumb else None
                return MetadataQuery(
                    title=title,
                    artist=author,
                    source_provider="spotify",
                    source_url=url,
                    thumbnail_url=thumb_url,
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

    async def _resolve_deezer(
        self, session: aiohttp.ClientSession, url: str, *, max_items: int
    ) -> MetadataQuery | MetadataCollection:
        parts = [p for p in urlparse(url).path.split("/") if p]
        entity_type: str | None = None
        entity_id: str | None = None
        for kind in ("track", "album", "playlist"):
            if kind in parts:
                idx = parts.index(kind)
                if idx + 1 < len(parts) and parts[idx + 1].isdigit():
                    entity_type = kind
                    entity_id = parts[idx + 1]
                    break
        if entity_type and entity_id:
            api_url = f"https://api.deezer.com/{entity_type}/{entity_id}"
            try:
                status, data = await safe_fetch_json(
                    session,
                    api_url,
                    headers={"User-Agent": self._user_agent},
                    timeout_seconds=8.0,
                    allowed_hosts={"api.deezer.com"},
                )
                if status == 200 and isinstance(data, dict) and not data.get("error"):
                    if entity_type == "track":
                        title = sanitize_input_text(str(data.get("title") or ""), max_length=200)
                        artist_obj = data.get("artist")
                        artist = (
                            sanitize_input_text(str(artist_obj.get("name") or ""), max_length=120)
                            if isinstance(artist_obj, dict)
                            else ""
                        )
                        dur = (
                            int(data["duration"]) if isinstance(data.get("duration"), int) else None
                        )
                        album_obj = data.get("album")
                        raw_cover = (
                            album_obj.get("cover_big") or album_obj.get("cover_medium")
                            if isinstance(album_obj, dict)
                            else None
                        )
                        thumb_url = validate_thumbnail_url(str(raw_cover)) if raw_cover else None
                        if title:
                            return MetadataQuery(
                                title=title,
                                artist=artist,
                                source_provider="deezer",
                                source_url=url,
                                duration=dur,
                                thumbnail_url=thumb_url,
                            )
                    else:
                        col_title = sanitize_input_text(
                            str(data.get("title") or f"Deezer {entity_type.title()}"),
                            max_length=200,
                        )
                        tracks_obj = data.get("tracks")
                        raw_list = (
                            tracks_obj.get("data", []) if isinstance(tracks_obj, dict) else []
                        )
                        next_url = (
                            str(tracks_obj.get("next") or "").strip()
                            if isinstance(tracks_obj, dict)
                            else ""
                        )
                        raw_col_cover = data.get("cover_big") or data.get("picture_big")
                        col_thumb = (
                            validate_thumbnail_url(str(raw_col_cover)) if raw_col_cover else None
                        )
                        parsed: list[MetadataQuery] = []
                        truncated_mid_page = False
                        pages = 0
                        while isinstance(raw_list, list) and raw_list and len(parsed) < max_items:
                            for row_idx, row in enumerate(raw_list):
                                if len(parsed) >= max_items:
                                    if row_idx < len(raw_list):
                                        truncated_mid_page = True
                                    break
                                if not isinstance(row, dict):
                                    continue
                                t_title = sanitize_input_text(
                                    str(row.get("title") or ""), max_length=200
                                )
                                a_obj = row.get("artist")
                                t_artist = (
                                    sanitize_input_text(
                                        str(a_obj.get("name") or ""), max_length=120
                                    )
                                    if isinstance(a_obj, dict)
                                    else ""
                                )
                                t_dur = (
                                    int(row["duration"])
                                    if isinstance(row.get("duration"), int)
                                    else None
                                )
                                t_link = str(row.get("link") or "").strip() or url
                                t_album = row.get("album")
                                t_cover = (
                                    t_album.get("cover_medium") or t_album.get("cover")
                                    if isinstance(t_album, dict)
                                    else None
                                )
                                t_thumb = (
                                    validate_thumbnail_url(str(t_cover)) if t_cover else col_thumb
                                )
                                if t_title:
                                    parsed.append(
                                        MetadataQuery(
                                            title=t_title,
                                            artist=t_artist,
                                            source_provider="deezer",
                                            source_url=t_link,
                                            duration=t_dur,
                                            thumbnail_url=t_thumb,
                                        )
                                    )
                            if not next_url or len(parsed) >= max_items or pages >= 3:
                                break
                            pages += 1
                            n_status, n_data = await safe_fetch_json(
                                session,
                                next_url,
                                headers={"User-Agent": self._user_agent},
                                timeout_seconds=8.0,
                                allowed_hosts={"api.deezer.com"},
                            )
                            if n_status != 200 or not isinstance(n_data, dict):
                                break
                            raw_list = n_data.get("data", [])
                            next_url = str(n_data.get("next") or "").strip()
                        has_more = (
                            truncated_mid_page
                            or bool(next_url)
                            or (isinstance(raw_list, list) and len(raw_list) > max_items)
                        )
                        if parsed:
                            return MetadataCollection(
                                title=col_title or "Deezer Collection",
                                source_provider="deezer",
                                source_url=url,
                                tracks=parsed,
                                truncated=has_more,
                            )
            except Exception as exc:
                logger.debug("Deezer public API lookup failed: %s", exc)

            if entity_type in {"album", "playlist"}:
                raise TrackNotFoundError(
                    f"Could not read tracks from this Deezer {entity_type}. It may be private, "
                    "region-restricted, or temporarily unavailable. Try sharing individual track "
                    "links or searching songs by title."
                )

        return await self._resolve_opengraph(
            session,
            url,
            source_provider="deezer",
            allowed_hosts={"deezer.com", "www.deezer.com"},
        )

    async def _resolve_tidal(self, session: aiohttp.ClientSession, url: str) -> MetadataQuery:
        try:
            return await self._resolve_opengraph(
                session,
                url,
                source_provider="tidal",
                allowed_hosts={"tidal.com", "listen.tidal.com"},
            )
        except TrackNotFoundError as exc:
            raise TrackNotFoundError(
                "Could not extract public metadata from Tidal link (page may require JS). "
                "Try searching the song title directly."
            ) from exc

    async def _resolve_amazon_music(
        self, session: aiohttp.ClientSession, url: str
    ) -> MetadataQuery:
        host = (urlparse(url).hostname or "").lower().rstrip(".")
        if not _is_amazon_music_host(host):
            raise TrackNotFoundError("URL is not a valid Amazon Music link.")
        try:
            return await self._resolve_opengraph(
                session,
                url,
                source_provider="amazon_music",
                allowed_hosts={host},
            )
        except TrackNotFoundError as exc:
            raise TrackNotFoundError(
                "Could not extract public metadata from Amazon Music link (page may require JS). "
                "Try searching the song title directly."
            ) from exc

    async def _resolve_qobuz(self, session: aiohttp.ClientSession, url: str) -> MetadataQuery:
        host = (urlparse(url).hostname or "").lower()
        if host not in {"play.qobuz.com", "open.qobuz.com", "www.qobuz.com", "qobuz.com"}:
            raise TrackNotFoundError("URL is not a valid Qobuz link.")
        try:
            return await self._resolve_opengraph(
                session,
                url,
                source_provider="qobuz",
                allowed_hosts={"play.qobuz.com", "open.qobuz.com", "www.qobuz.com", "qobuz.com"},
            )
        except TrackNotFoundError as exc:
            raise TrackNotFoundError(
                "Could not extract public metadata from Qobuz link (page may require JS). "
                "Try searching the song title directly."
            ) from exc

    async def _resolve_jiosaavn(self, session: aiohttp.ClientSession, url: str) -> MetadataQuery:
        host = (urlparse(url).hostname or "").lower()
        if host not in {"www.jiosaavn.com", "jiosaavn.com"}:
            raise TrackNotFoundError("URL is not a valid JioSaavn link.")
        try:
            return await self._resolve_opengraph(
                session,
                url,
                source_provider="jiosaavn",
                allowed_hosts={"www.jiosaavn.com", "jiosaavn.com"},
            )
        except TrackNotFoundError as exc:
            raise TrackNotFoundError(
                "Could not extract public metadata from JioSaavn link (page may require JS). "
                "Try searching the song title directly."
            ) from exc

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

        title = _OG_PLATFORM_SUFFIX_RE.sub("", og_title).strip() or og_title
        artist = ""
        if " by " in title:
            left, right = title.rsplit(" by ", 1)
            candidate_title = left.strip()
            candidate_artist = right.strip()
            if candidate_title and candidate_artist:
                title = candidate_title
                artist = candidate_artist
        elif " - song and lyrics by " in og_desc.lower():
            parts = og_desc.split("·")
            if parts:
                artist = parts[0].strip()

        dur_raw: Any = tags.get("music:duration")
        dur_sec = int(dur_raw) if isinstance(dur_raw, str) and dur_raw.isdigit() else None
        raw_og_image = tags.get("og:image")
        thumb_url = validate_thumbnail_url(raw_og_image) if raw_og_image else None

        return MetadataQuery(
            title=title,
            artist=artist,
            source_provider=source_provider,
            source_url=url,
            duration=dur_sec,
            thumbnail_url=thumb_url,
        )
