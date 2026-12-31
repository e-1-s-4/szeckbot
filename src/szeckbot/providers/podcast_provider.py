"""SSRF-safe podcast RSS/Atom feed parser and episode resolver with resume support."""

from __future__ import annotations

import hashlib
import logging
import math
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import parse_qs, urlparse

import aiohttp

from szeckbot.providers.models import (
    PlaylistResolution,
    ProviderError,
    TrackMetadata,
    TrackNotFoundError,
    TrackUnavailableError,
)
from szeckbot.security.ssrf import (
    SSRFError,
    safe_fetch_bytes,
    sanitize_input_text,
    validate_http_url_async,
    validate_thumbnail_url,
)

logger = logging.getLogger(__name__)

_MAX_FEED_BYTES = 3 * 1024 * 1024
_MAX_FEED_ITEMS = 100
_MAX_EPISODE_DURATION = 86_400 * 2
_HTML_TAG_RE = re.compile(r"<[^>]+>")


@dataclass(frozen=True, slots=True)
class PodcastEpisode:
    guid: str
    title: str
    enclosure_url: str
    webpage_url: str
    duration: int | None = None
    published: str = ""
    description: str = ""
    image_url: str | None = None


@dataclass(frozen=True, slots=True)
class PodcastFeed:
    title: str
    webpage_url: str
    description: str = ""
    image_url: str | None = None
    episodes: list[PodcastEpisode] = field(default_factory=list)


def _local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].lower()


def _text(element: ET.Element | None, *, max_len: int = 400) -> str:
    if element is None or element.text is None:
        return ""
    return sanitize_input_text(element.text, max_length=max_len)


def _clean_description(value: str, *, max_len: int = 400) -> str:
    return sanitize_input_text(_HTML_TAG_RE.sub(" ", value or ""), max_length=max_len)


def _children(element: ET.Element, name: str) -> list[ET.Element]:
    target = name.lower()
    return [child for child in list(element) if _local_name(child.tag) == target]


def _first_child(element: ET.Element, *names: str) -> ET.Element | None:
    for name in names:
        matches = _children(element, name)
        if matches:
            return matches[0]
    return None


def _attr(element: ET.Element | None, name: str) -> str:
    if element is None:
        return ""
    for key, val in element.attrib.items():
        if _local_name(key) == name.lower():
            return str(val or "").strip()
    return ""


def _is_http_url(raw: str) -> bool:
    try:
        parsed = urlparse(raw.strip())
    except ValueError:
        return False
    return parsed.scheme.lower() in {"http", "https"} and bool(parsed.hostname)


def parse_podcast_duration(raw: Any) -> int | None:
    """Parse iTunes duration values (seconds, mm:ss, or hh:mm:ss) into bounded seconds."""
    if raw is None or isinstance(raw, bool):
        return None
    text = str(raw).strip()
    if not text:
        return None
    try:
        if ":" not in text:
            parsed = float(text)
            if not math.isfinite(parsed):
                return None
            value = int(parsed)
        else:
            parts = text.split(":")
            if len(parts) == 2:
                value = int(parts[0]) * 60 + int(parts[1])
            elif len(parts) == 3:
                value = int(parts[0]) * 3600 + int(parts[1]) * 60 + int(parts[2])
            else:
                return None
    except (TypeError, ValueError, OverflowError):
        return None
    if value <= 0:
        return None
    return min(_MAX_EPISODE_DURATION, value)


def looks_like_podcast_feed_url(url: str) -> bool:
    """Heuristic detection for common RSS/Atom podcast feed URLs (fetch is still verified)."""
    try:
        parsed = urlparse(url.strip())
    except ValueError:
        return False
    if parsed.scheme.lower() not in {"http", "https"} or not parsed.hostname:
        return False
    host = parsed.hostname.lower()
    path = parsed.path.lower()
    query_keys = {k.lower() for k in parse_qs(parsed.query)}
    if host.startswith(("feeds.", "feed.", "rss.")):
        return True
    if path.endswith((".rss", ".atom")) or path.rstrip("/").endswith(("/feed", "/rss")):
        return True
    segments = {seg for seg in path.lower().split("/") if seg}
    if segments & {"feed", "feeds", "rss"}:
        return True
    return bool(query_keys & {"feed", "rss"}) or any(
        key.lower() == "format" and value.lower() in {"rss", "atom"}
        for key, values in parse_qs(parsed.query).items()
        for value in values
    )


def _extract_image(element: ET.Element) -> str | None:
    for child in list(element):
        name = _local_name(child.tag)
        if name in {"image", "thumbnail"}:
            href = _attr(child, "href") or _attr(child, "url")
            if href:
                return href
            url_el = _first_child(child, "url")
            if url_el is not None and url_el.text:
                return url_el.text.strip()
        if name in {"image", "icon"} and child.text and _is_http_url(child.text.strip()):
            return child.text.strip()
    return None


def _extract_enclosure(item: ET.Element) -> str:
    for child in list(item):
        name = _local_name(child.tag)
        if name == "enclosure":
            url = _attr(child, "url")
            if _is_http_url(url):
                return url[:2048]
        elif name == "link":
            rel = _attr(child, "rel").lower()
            url = _attr(child, "href")
            if rel == "enclosure" and _is_http_url(url):
                return url[:2048]
        elif name == "content":
            url = _attr(child, "url")
            ctype = _attr(child, "type").lower()
            if _is_http_url(url) and ("audio" in ctype or not ctype):
                return url[:2048]
    return ""


def _extract_link(item: ET.Element) -> str:
    for child in list(item):
        name = _local_name(child.tag)
        if name == "link":
            href = _attr(child, "href")
            if href and _is_http_url(href) and _attr(child, "rel").lower() in {"", "alternate"}:
                return href[:2048]
            if child.text and _is_http_url(child.text.strip()):
                return child.text.strip()[:2048]
    return ""


def parse_podcast_feed(raw: bytes | str, feed_url: str) -> PodcastFeed:
    """Parse an RSS 2.0, RSS 1.0/RDF, or Atom feed into typed podcast episodes."""
    if isinstance(raw, bytes):
        try:
            text_xml = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            text_xml = raw.decode("utf-8", errors="replace")
    else:
        text_xml = raw
    if not text_xml.strip():
        raise TrackNotFoundError("Podcast feed was empty.")
    # Reject XML entity/DOCTYPE constructs anywhere in the document (bounded feed size)
    # before parsing to avoid entity-expansion abuse.
    lowered = text_xml.lower()
    if "<!doctype" in lowered or "<!entity" in lowered:
        raise TrackNotFoundError(
            "Podcast feed contains unsupported XML DOCTYPE/entity declarations."
        )
    try:
        root = ET.fromstring(text_xml)  # noqa: S314 - DOCTYPE/ENTITY rejected above
    except ET.ParseError as exc:
        raise TrackNotFoundError("Podcast feed is not valid XML/RSS/Atom.") from exc

    root_name = _local_name(root.tag)
    channel: ET.Element | None = None
    entries: list[ET.Element] = []
    if root_name == "rss":
        channel = _first_child(root, "channel")
        if channel is not None:
            entries = _children(channel, "item")
    elif root_name == "feed":
        channel = root
        entries = _children(root, "entry")
    elif root_name == "rdf":
        channel = _first_child(root, "channel")
        if channel is not None:
            entries = _children(channel, "item") or _children(root, "item")
    else:
        raise TrackNotFoundError("URL did not return an RSS or Atom podcast feed.")

    if channel is None:
        raise TrackNotFoundError("Podcast feed has no channel information.")

    feed_title = sanitize_input_text(
        _text(_first_child(channel, "title"), max_len=240) or "Podcast", max_length=240
    )
    feed_desc = _clean_description(
        _text(_first_child(channel, "description", "subtitle"), max_len=500)
    )
    feed_image = validate_thumbnail_url(_extract_image(channel))
    episodes: list[PodcastEpisode] = []
    for item in entries:
        enclosure_url = _extract_enclosure(item)
        if not enclosure_url:
            continue
        title = sanitize_input_text(
            _text(_first_child(item, "title"), max_len=220) or "Untitled Episode",
            max_length=220,
        )
        guid = sanitize_input_text(
            _text(_first_child(item, "guid", "id"), max_len=300)
            or _extract_link(item)
            or enclosure_url,
            max_length=300,
        )
        duration_el = _first_child(item, "duration")
        duration = parse_podcast_duration(
            _text(duration_el, max_len=40) if duration_el is not None else None
        )
        if duration is None:
            for child in list(item):
                if _local_name(child.tag) == "content":
                    duration = parse_podcast_duration(_attr(child, "duration"))
                    if duration is not None:
                        break
        published = _text(_first_child(item, "pubdate", "published", "updated"), max_len=80)
        desc = _clean_description(_text(_first_child(item, "description", "summary"), max_len=500))
        webpage = _extract_link(item) or feed_url
        image = validate_thumbnail_url(_extract_image(item)) or feed_image
        episodes.append(
            PodcastEpisode(
                guid=guid or enclosure_url,
                title=title,
                enclosure_url=enclosure_url,
                webpage_url=webpage,
                duration=duration,
                published=published,
                description=desc,
                image_url=image,
            )
        )
        if len(episodes) >= _MAX_FEED_ITEMS:
            break

    if not episodes:
        raise TrackNotFoundError(
            "No podcast episodes with playable audio enclosures were found in this feed."
        )
    return PodcastFeed(
        title=feed_title,
        webpage_url=feed_url,
        description=feed_desc,
        image_url=feed_image,
        episodes=episodes,
    )


class PodcastProvider:
    """Fetches podcast feeds through the SSRF-safe HTTP layer and builds playable tracks."""

    def __init__(self, *, user_agent: str) -> None:
        self._user_agent = user_agent

    async def fetch_feed(
        self, session: aiohttp.ClientSession, feed_url: str, *, max_items: int = 50
    ) -> PodcastFeed:
        try:
            validated = await validate_http_url_async(feed_url)
        except SSRFError as exc:
            raise TrackUnavailableError(str(exc)) from exc
        try:
            status, _headers, body = await safe_fetch_bytes(
                session,
                validated,
                headers={
                    "User-Agent": self._user_agent,
                    "Accept": "application/rss+xml, application/atom+xml, application/xml, text/xml, */*;q=0.5",
                },
                timeout_seconds=12.0,
                max_bytes=_MAX_FEED_BYTES,
                max_redirects=4,
            )
        except (SSRFError, ValueError) as exc:
            raise TrackUnavailableError(f"Could not fetch podcast feed: {exc}") from exc
        except (aiohttp.ClientError, TimeoutError) as exc:
            raise ProviderError(f"Podcast feed request failed: {exc}") from exc
        if status >= 400:
            raise TrackUnavailableError(f"Podcast feed returned HTTP {status}.")
        feed = parse_podcast_feed(body, validated)
        bounded = max(1, min(int(max_items), _MAX_FEED_ITEMS))
        if len(feed.episodes) <= bounded:
            return feed
        return PodcastFeed(
            title=feed.title,
            webpage_url=feed.webpage_url,
            description=feed.description,
            image_url=feed.image_url,
            episodes=feed.episodes[:bounded],
        )

    @staticmethod
    def episode_track_id(feed_url: str, episode: PodcastEpisode) -> str:
        digest = hashlib.sha256(f"{feed_url}|{episode.guid}".encode()).hexdigest()[:16]
        return f"podcast:{digest}"

    async def episode_to_track(self, feed: PodcastFeed, episode: PodcastEpisode) -> TrackMetadata:
        try:
            safe_stream = await validate_http_url_async(episode.enclosure_url)
        except SSRFError as exc:
            raise TrackUnavailableError(f"Podcast audio URL rejected: {exc}") from exc
        return TrackMetadata(
            track_id=self.episode_track_id(feed.webpage_url, episode),
            title=episode.title,
            artist=feed.title,
            album=feed.title,
            webpage_url=episode.webpage_url or feed.webpage_url,
            provider="podcast",
            duration=episode.duration,
            thumbnail_url=episode.image_url or feed.image_url,
            stream_url=safe_stream,
            is_live=False,
            needs_stream_refresh=False,
            http_headers={},
            podcast_feed_url=feed.webpage_url,
            podcast_episode_guid=episode.guid,
        )

    async def resolve_feed(
        self,
        session: aiohttp.ClientSession,
        feed_url: str,
        *,
        max_items: int = 50,
    ) -> PlaylistResolution:
        """Resolve a feed URL into a playlist of episodes for /play-style queueing.

        Audio enclosure URLs are validated again right before playback; metadata URLs are
        syntax-validated by the feed parser so listing never performs unbounded DNS lookups.
        """
        feed = await self.fetch_feed(session, feed_url, max_items=max_items)
        tracks: list[TrackMetadata] = []
        for episode in feed.episodes:
            if not _is_http_url(episode.enclosure_url):
                continue
            tracks.append(
                TrackMetadata(
                    track_id=self.episode_track_id(feed.webpage_url, episode),
                    title=episode.title,
                    artist=feed.title,
                    album=feed.title,
                    webpage_url=episode.webpage_url or feed.webpage_url,
                    provider="podcast",
                    duration=episode.duration,
                    thumbnail_url=episode.image_url or feed.image_url,
                    stream_url=episode.enclosure_url,
                    is_live=False,
                    needs_stream_refresh=False,
                    podcast_feed_url=feed.webpage_url,
                    podcast_episode_guid=episode.guid,
                )
            )
        if not tracks:
            raise TrackNotFoundError("Podcast feed did not contain playable audio episodes.")
        return PlaylistResolution(
            title=feed.title,
            webpage_url=feed.webpage_url,
            tracks=tracks,
            truncated=len(feed.episodes) >= max_items and len(feed.episodes) == max_items,
        )
