"""Optional fail-open SponsorBlock client for YouTube music segment skipping."""

from __future__ import annotations

import logging
import re
from urllib.parse import parse_qs, urlencode, urlparse

import aiohttp

from szeckbot.providers.models import SponsorSegment
from szeckbot.security.ssrf import safe_fetch_json

logger = logging.getLogger(__name__)

_SPONSORBLOCK_HOSTS = {"sponsor.ajay.app"}
_YT_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{11}$")


def extract_youtube_video_id(url: str) -> str | None:
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    if "youtu.be" in host:
        vid = parsed.path.lstrip("/").split("/")[0]
        return vid if _YT_ID_PATTERN.match(vid) else None
    if "youtube" in host:
        if parsed.path.startswith("/shorts/"):
            vid = parsed.path.split("/")[2] if len(parsed.path.split("/")) > 2 else ""
            return vid if _YT_ID_PATTERN.match(vid) else None
        qs = parse_qs(parsed.query)
        vid = (qs.get("v") or [""])[0]
        return vid if _YT_ID_PATTERN.match(vid) else None
    return None


class SponsorBlockClient:
    """Queries public SponsorBlock API with fail-open timeout handling."""

    def __init__(self, *, user_agent: str) -> None:
        self._user_agent = user_agent

    async def get_segments(
        self,
        session: aiohttp.ClientSession,
        video_id: str,
        *,
        categories: list[str] | None = None,
    ) -> list[SponsorSegment]:
        if not _YT_ID_PATTERN.match(video_id):
            return []
        cats = categories or ["music_offtopic", "intro", "outro"]
        query_pairs = [("videoID", video_id), *[("category", c) for c in cats]]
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
            logger.debug("SponsorBlock lookup failed open for %s: %s", video_id, exc)
            return []

        if status != 200 or not isinstance(data, list):
            return []

        segments: list[SponsorSegment] = []
        for item in data:
            if not isinstance(item, dict):
                continue
            seg = item.get("segment")
            if isinstance(seg, list) and len(seg) == 2:
                start = float(seg[0])
                end = float(seg[1])
                if end > start:
                    segments.append(
                        SponsorSegment(
                            start_time=start,
                            end_time=end,
                            category=str(item.get("category") or "music_offtopic"),
                        )
                    )
        segments.sort(key=lambda s: s.start_time)
        return segments
