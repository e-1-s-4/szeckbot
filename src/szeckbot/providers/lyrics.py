"""Official LRCLIB plain and synced lyrics client with LRU caching and backoff."""

from __future__ import annotations

import asyncio
import json
import logging
import re
from collections import OrderedDict
from urllib.parse import urlencode

import aiohttp

from szeckbot.providers.models import LyricLine, LyricsResult
from szeckbot.security.ssrf import SSRFError, safe_fetch_bytes, sanitize_input_text

logger = logging.getLogger(__name__)

_LRCLIB_HOSTS = {"lrclib.net"}
_LRC_LINE_PATTERN = re.compile(r"\[(\d{1,3}):(\d{2})(?:\.(\d{1,3}))?\](.*)")


def parse_lrc_lines(synced_lrc: str | None) -> list[LyricLine]:
    """Parse LRC timestamped text into sorted LyricLine entries."""
    if not synced_lrc:
        return []
    parsed: list[LyricLine] = []
    for raw_line in synced_lrc.splitlines():
        matches = list(_LRC_LINE_PATTERN.finditer(raw_line))
        if not matches:
            continue
        # Handle multiple timestamps on one line: [00:12.00][01:02.00]Chorus
        lyric_text = matches[-1].group(4).strip()
        if not lyric_text:
            lyric_text = "♪"
        for m in matches:
            minutes = int(m.group(1))
            seconds = int(m.group(2))
            frac_raw = m.group(3) or "0"
            if len(frac_raw) == 1:
                frac = int(frac_raw) / 10.0
            elif len(frac_raw) == 2:
                frac = int(frac_raw) / 100.0
            else:
                frac = int(frac_raw[:3]) / 1000.0
            ts = minutes * 60.0 + seconds + frac
            parsed.append(LyricLine(timestamp_seconds=ts, text=lyric_text))

    parsed.sort(key=lambda item: item.timestamp_seconds)
    return parsed


def _clean_search_title(title: str) -> str:
    """Strip noisy YouTube suffixes like '(Official Music Video)' for better LRCLIB hits."""
    cleaned = re.sub(
        r"\s*[\(\[](?:official\s*(?:music\s*)?video|official\s*audio|lyrics?|hd|4k|mv|visualizer)[\)\]]",
        "",
        title,
        flags=re.IGNORECASE,
    )
    return sanitize_input_text(cleaned, max_length=200) or title


class LrclibClient:
    """HTTP client for LRCLIB (https://lrclib.net) with LRU cache and 429/503 backoff."""

    def __init__(self, *, user_agent: str, cache_size: int = 256) -> None:
        self._user_agent = user_agent
        self._cache_size = cache_size
        self._cache: OrderedDict[str, LyricsResult | None] = OrderedDict()

    def _get_cached(self, key: str) -> tuple[bool, LyricsResult | None]:
        if key in self._cache:
            self._cache.move_to_end(key)
            return True, self._cache[key]
        return False, None

    def _set_cached(self, key: str, value: LyricsResult | None) -> None:
        self._cache[key] = value
        self._cache.move_to_end(key)
        while len(self._cache) > self._cache_size:
            self._cache.popitem(last=False)

    async def get_lyrics(
        self,
        session: aiohttp.ClientSession,
        *,
        query: str,
        artist: str | None = None,
        duration: int | None = None,
    ) -> LyricsResult | None:
        clean_title = _clean_search_title(query)
        clean_artist = sanitize_input_text(artist or "", max_length=150)
        if clean_artist.lower() in {"unknown", "discord attachment", "direct stream"}:
            clean_artist = ""

        cache_key = f"{clean_title.lower()}|{clean_artist.lower()}|{duration or 0}"
        hit, cached = self._get_cached(cache_key)
        if hit:
            return cached

        result: LyricsResult | None = None
        had_transient_error = False
        if clean_artist and duration:
            result, exact_err = await self._fetch_exact(
                session,
                track_name=clean_title,
                artist_name=clean_artist,
                duration=duration,
            )
            had_transient_error = had_transient_error or exact_err

        if result is None:
            search_query = f"{clean_artist} {clean_title}".strip() if clean_artist else clean_title
            result, search_err = await self._fetch_search(
                session, q=search_query, target_duration=duration
            )
            had_transient_error = had_transient_error or search_err

        if result is not None or not had_transient_error:
            self._set_cached(cache_key, result)
        return result

    async def search_candidates(
        self,
        session: aiohttp.ClientSession,
        *,
        query: str,
        artist: str | None = None,
        duration: int | None = None,
        limit: int = 5,
    ) -> list[LyricsResult]:
        clean_title = _clean_search_title(query)
        clean_artist = sanitize_input_text(artist or "", max_length=150)
        if clean_artist.lower() in {"unknown", "discord attachment", "direct stream"}:
            clean_artist = ""
        q = f"{clean_artist} {clean_title}".strip() if clean_artist else clean_title
        params = urlencode({"q": q})
        status, data = await self._request_json_with_backoff(
            session, f"https://lrclib.net/api/search?{params}"
        )
        if status != 200 or not isinstance(data, list):
            return []
        scored: list[tuple[float, LyricsResult]] = []
        for item in data:
            if not isinstance(item, dict):
                continue
            parsed = self._payload_to_result(item)
            if parsed is None:
                continue
            score = 50.0 if parsed.synced_lyrics else 0.0
            if duration and parsed.duration:
                score -= abs(float(parsed.duration) - duration)
            scored.append((score, parsed))
        scored.sort(key=lambda pair: pair[0], reverse=True)
        return [res for _, res in scored[:limit]]

    async def _request_json_with_backoff(
        self, session: aiohttp.ClientSession, url: str
    ) -> tuple[int, object]:
        headers = {"User-Agent": self._user_agent, "Accept": "application/json"}
        delays = (0.5, 1.2)
        for attempt in range(len(delays) + 1):
            try:
                status, resp_headers, body = await safe_fetch_bytes(
                    session,
                    url,
                    headers=headers,
                    timeout_seconds=8.0,
                    allowed_hosts=_LRCLIB_HOSTS,
                )
            except (aiohttp.ClientError, TimeoutError, ValueError) as exc:
                logger.debug("LRCLIB transient fetch error (attempt %d): %s", attempt + 1, exc)
                if attempt < len(delays):
                    await asyncio.sleep(delays[attempt])
                    continue
                return 503, None
            except SSRFError as exc:
                logger.debug("LRCLIB SSRF guard rejected request: %s", exc)
                return 502, None
            if status in {429, 503} and attempt < len(delays):
                wait = delays[attempt]
                raw_retry = resp_headers.get("Retry-After") or resp_headers.get("retry-after")
                if raw_retry:
                    try:
                        wait = max(0.5, min(5.0, float(raw_retry.strip())))
                    except ValueError:
                        wait = delays[attempt]
                await asyncio.sleep(wait)
                continue
            try:
                data: object = json.loads(body.decode("utf-8")) if body else None
            except (json.JSONDecodeError, UnicodeDecodeError) as exc:
                logger.debug("LRCLIB JSON decode error (attempt %d): %s", attempt + 1, exc)
                if status == 200 and attempt < len(delays):
                    await asyncio.sleep(delays[attempt])
                    continue
                return status, None
            return status, data
        return 503, None

    async def _fetch_exact(
        self,
        session: aiohttp.ClientSession,
        *,
        track_name: str,
        artist_name: str,
        duration: int,
    ) -> tuple[LyricsResult | None, bool]:
        params = urlencode(
            {
                "track_name": track_name,
                "artist_name": artist_name,
                "duration": str(duration),
            }
        )
        status, data = await self._request_json_with_backoff(
            session, f"https://lrclib.net/api/get?{params}"
        )
        if status in {429, 500, 502, 503, 504}:
            return None, True
        if status != 200 or not isinstance(data, dict):
            return None, False
        return self._payload_to_result(data), False

    async def _fetch_search(
        self,
        session: aiohttp.ClientSession,
        *,
        q: str,
        target_duration: int | None,
    ) -> tuple[LyricsResult | None, bool]:
        params = urlencode({"q": q})
        status, data = await self._request_json_with_backoff(
            session, f"https://lrclib.net/api/search?{params}"
        )
        if status in {429, 500, 502, 503, 504}:
            return None, True
        if status != 200 or not isinstance(data, list) or not data:
            return None, False

        best: dict[str, object] | None = None
        best_score = -10_000.0
        for item in data:
            if not isinstance(item, dict):
                continue
            if not item.get("syncedLyrics") and not item.get("plainLyrics"):
                continue
            score = 0.0
            if item.get("syncedLyrics"):
                score += 50.0
            item_dur = item.get("duration")
            if target_duration and isinstance(item_dur, (int, float)):
                score -= abs(float(item_dur) - target_duration)
            if score > best_score:
                best_score = score
                best = item

        return (self._payload_to_result(best) if best else None), False

    def _payload_to_result(self, payload: dict[str, object]) -> LyricsResult | None:
        plain = payload.get("plainLyrics")
        synced_raw = payload.get("syncedLyrics")
        plain_str = str(plain).strip() if isinstance(plain, str) and plain.strip() else None
        synced_lines = parse_lrc_lines(str(synced_raw) if isinstance(synced_raw, str) else None)
        if not plain_str and not synced_lines:
            return None

        dur_raw = payload.get("duration")
        dur = int(dur_raw) if isinstance(dur_raw, (int, float)) else None
        return LyricsResult(
            track_name=str(payload.get("trackName") or "Unknown Track"),
            artist_name=str(payload.get("artistName") or "Unknown Artist"),
            album_name=str(payload["albumName"]) if payload.get("albumName") else None,
            duration=dur,
            plain_lyrics=plain_str,
            synced_lyrics=synced_lines,
        )
