"""Optional fail-open SponsorBlock client with LRU/TTL caching and circuit-breaker cooldown."""

from __future__ import annotations

import logging
import math
import re
import time
from collections import OrderedDict
from urllib.parse import parse_qs, urlencode, urlparse

import aiohttp

from szeckbot.providers.models import SponsorSegment
from szeckbot.providers.resilience import CircuitBreaker
from szeckbot.security.ssrf import safe_fetch_json

logger = logging.getLogger(__name__)

_SPONSORBLOCK_HOSTS = {"sponsor.ajay.app"}
_YT_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{11}$")

SUPPORTED_CATEGORIES: frozenset[str] = frozenset(
    {
        "sponsor",
        "selfpromo",
        "interaction",
        "intro",
        "outro",
        "preview",
        "music_offtopic",
        "filler",
    }
)
DEFAULT_CATEGORIES: tuple[str, ...] = ("music_offtopic", "intro", "outro")


def extract_youtube_video_id(url: str) -> str | None:
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower().rstrip(".")
    if host == "youtu.be":
        vid = parsed.path.lstrip("/").split("/")[0]
        return vid if _YT_ID_PATTERN.match(vid) else None
    is_youtube_host = (
        host == "youtube.com"
        or host.endswith(".youtube.com")
        or host == "youtube-nocookie.com"
        or host.endswith(".youtube-nocookie.com")
    )
    if is_youtube_host:
        for prefix in ("/shorts/", "/live/", "/embed/"):
            if parsed.path.startswith(prefix):
                parts = parsed.path.split("/")
                vid = parts[2] if len(parts) > 2 else ""
                return vid if _YT_ID_PATTERN.match(vid) else None
        qs = parse_qs(parsed.query)
        vid = (qs.get("v") or [""])[0]
        return vid if _YT_ID_PATTERN.match(vid) else None
    return None


def _normalize_categories(categories: list[str] | None) -> tuple[str, ...]:
    if not categories:
        return DEFAULT_CATEGORIES
    cleaned = sorted(
        {c.strip().lower() for c in categories if c.strip().lower() in SUPPORTED_CATEGORIES}
    )
    return tuple(cleaned) if cleaned else DEFAULT_CATEGORIES


class SponsorBlockClient:
    """Queries public SponsorBlock API with fail-open timeout, TTL cache, and circuit breaker."""

    def __init__(
        self,
        *,
        user_agent: str,
        cache_ttl_seconds: float = 1800.0,
        cache_size: int = 512,
        failure_threshold: int = 3,
        cooldown_seconds: float = 60.0,
    ) -> None:
        self._user_agent = user_agent
        self._cache_ttl = max(30.0, float(cache_ttl_seconds))
        self._cache_size = max(16, int(cache_size))
        self._cache: OrderedDict[
            tuple[str, tuple[str, ...]], tuple[float, list[SponsorSegment]]
        ] = OrderedDict()
        self._breaker = CircuitBreaker(
            "sponsorblock",
            failure_threshold=failure_threshold,
            cooldown_seconds=cooldown_seconds,
        )

    @property
    def breaker_open(self) -> bool:
        """Return True when SponsorBlock is temporarily cooling down after repeated failures."""
        return self._breaker.is_open

    def clear_cache(self) -> None:
        self._cache.clear()

    def _cache_get(self, key: tuple[str, tuple[str, ...]]) -> list[SponsorSegment] | None:
        entry = self._cache.get(key)
        if entry is None:
            return None
        expires_at, segments = entry
        if time.monotonic() >= expires_at:
            self._cache.pop(key, None)
            return None
        self._cache.move_to_end(key)
        return list(segments)

    def _cache_set(self, key: tuple[str, tuple[str, ...]], segments: list[SponsorSegment]) -> None:
        self._cache[key] = (time.monotonic() + self._cache_ttl, list(segments))
        self._cache.move_to_end(key)
        while len(self._cache) > self._cache_size:
            self._cache.popitem(last=False)

    async def get_segments(
        self,
        session: aiohttp.ClientSession,
        video_id: str,
        *,
        categories: list[str] | None = None,
    ) -> list[SponsorSegment]:
        if not _YT_ID_PATTERN.match(video_id):
            return []
        norm_cats = _normalize_categories(categories)
        cache_key = (video_id, norm_cats)
        cached = self._cache_get(cache_key)
        if cached is not None:
            return cached

        if self._breaker.is_open:
            return []

        query_pairs = [("videoID", video_id), *[("category", c) for c in norm_cats]]
        url = f"https://sponsor.ajay.app/api/skipSegments?{urlencode(query_pairs)}"
        try:
            status, data = await safe_fetch_json(
                session,
                url,
                headers={"User-Agent": self._user_agent},
                timeout_seconds=2.5,
                allowed_hosts=_SPONSORBLOCK_HOSTS,
            )
        except Exception as exc:
            self._breaker.record_failure(exc)
            logger.debug("SponsorBlock lookup failed open for %s: %s", video_id, exc)
            return []

        if status == 404:
            self._breaker.record_success()
            self._cache_set(cache_key, [])
            return []
        if status != 200 or not isinstance(data, list):
            if status >= 500 or status == 429:
                self._breaker.record_failure(f"HTTP {status}")
            return []

        self._breaker.record_success()
        segments: list[SponsorSegment] = []
        for item in data:
            if not isinstance(item, dict):
                continue
            seg = item.get("segment")
            if not (isinstance(seg, list) and len(seg) == 2):
                continue
            try:
                start = float(seg[0])
                end = float(seg[1])
            except (TypeError, ValueError):
                continue
            if not (math.isfinite(start) and math.isfinite(end)):
                continue
            if start < 0.0 or end <= start:
                continue
            cat = str(item.get("category") or "music_offtopic").strip().lower()
            segments.append(
                SponsorSegment(
                    start_time=start,
                    end_time=end,
                    category=cat if cat in SUPPORTED_CATEGORIES else "music_offtopic",
                )
            )
        segments.sort(key=lambda s: s.start_time)
        self._cache_set(cache_key, segments)
        return segments
