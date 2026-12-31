"""Internet radio provider with curated streams, Radio Browser search, and ICY metadata probing."""

from __future__ import annotations

import logging
import math
import re
from dataclasses import dataclass
from urllib.parse import quote, urljoin

import aiohttp

from szeckbot.providers.models import TrackMetadata, TrackUnavailableError
from szeckbot.security.ssrf import (
    SSRFError,
    _verify_response_peer_ip,
    safe_fetch_json,
    sanitize_input_text,
    validate_http_url_async,
)

logger = logging.getLogger(__name__)

_ICY_STREAM_TITLE_RE = re.compile(r"StreamTitle='(.*?)';", re.IGNORECASE)


@dataclass(frozen=True, slots=True)
class RadioStation:
    key: str
    name: str
    genre: str
    stream_url: str
    homepage_url: str
    bitrate: int = 128


# Verified open community Icecast streams (non-DRM, open MP3/AAC HTTP radio)
CURATED_STATIONS: dict[str, RadioStation] = {
    "lofi": RadioStation(
        key="lofi",
        name="SomaFM Groove Salad",
        genre="Lofi / Ambient Beats",
        stream_url="https://ice1.somafm.com/groovesalad-128-mp3",
        homepage_url="https://somafm.com/groovesalad/",
    ),
    "synthwave": RadioStation(
        key="synthwave",
        name="Nightride FM Synthwave",
        genre="Synthwave / Retrowave",
        stream_url="https://stream.nightride.fm/nightride.mp3",
        homepage_url="https://nightride.fm/",
    ),
    "chill": RadioStation(
        key="chill",
        name="SomaFM Drone Zone",
        genre="Ambient / Deep Space",
        stream_url="https://ice1.somafm.com/dronezone-128-mp3",
        homepage_url="https://somafm.com/dronezone/",
    ),
    "jazz": RadioStation(
        key="jazz",
        name="SomaFM Sonic Universe",
        genre="Nu-Jazz / Avant-Garde",
        stream_url="https://ice1.somafm.com/sonicuniverse-128-mp3",
        homepage_url="https://somafm.com/sonicuniverse/",
    ),
    "electronic": RadioStation(
        key="electronic",
        name="SomaFM Beat Blender",
        genre="Deep House / Downtempo",
        stream_url="https://ice1.somafm.com/beatblender-128-mp3",
        homepage_url="https://somafm.com/beatblender/",
    ),
    "rock": RadioStation(
        key="rock",
        name="SomaFM Underground 80s",
        genre="New Wave / Indie Rock",
        stream_url="https://ice1.somafm.com/u80s-128-mp3",
        homepage_url="https://somafm.com/u80s/",
    ),
    "classical": RadioStation(
        key="classical",
        name="Radio Swiss Classic",
        genre="Classical",
        stream_url="https://stream.srg-ssr.ch/m/rsc_de/mp3_128",
        homepage_url="https://www.radioswissclassic.ch/",
    ),
    "focus": RadioStation(
        key="focus",
        name="SomaFM Deep Space One",
        genre="Deep Ambient / Focus",
        stream_url="https://ice1.somafm.com/deepspaceone-128-mp3",
        homepage_url="https://somafm.com/deepspaceone/",
    ),
}


def parse_icy_stream_title(meta_block: bytes) -> str | None:
    """Parse StreamTitle='...' from raw ICY metadata bytes."""
    text = meta_block.rstrip(b"\x00").decode("utf-8", errors="ignore")
    m = _ICY_STREAM_TITLE_RE.search(text)
    if not m:
        return None
    cleaned = sanitize_input_text(m.group(1), max_length=200)
    return cleaned or None


class RadioProvider:
    """Resolves curated stations, Radio Browser API queries, and live ICY stream titles."""

    def __init__(self, *, user_agent: str) -> None:
        self._user_agent = user_agent

    def list_curated(self) -> list[RadioStation]:
        return list(CURATED_STATIONS.values())

    def get_curated(self, key: str) -> RadioStation | None:
        return CURATED_STATIONS.get(key.strip().lower())

    async def probe_icy_metadata(
        self, session: aiohttp.ClientSession, stream_url: str
    ) -> tuple[str | None, str | None]:
        """Return (icy_name, current_stream_title) from an open Icecast/Shoutcast stream."""
        try:
            validated = await validate_http_url_async(stream_url)
        except SSRFError:
            return None, None

        headers = {
            "User-Agent": self._user_agent,
            "Icy-MetaData": "1",
        }
        timeout = aiohttp.ClientTimeout(total=6.0, sock_read=4.0)
        current_url = validated
        try:
            for _ in range(4):
                async with session.get(
                    current_url, headers=headers, timeout=timeout, allow_redirects=False
                ) as resp:
                    _verify_response_peer_ip(resp)
                    if resp.status in {301, 302, 303, 307, 308}:
                        location = resp.headers.get("Location")
                        if not location:
                            return None, None
                        current_url = await validate_http_url_async(urljoin(current_url, location))
                        continue
                    if resp.status >= 400:
                        return None, None
                    icy_name = sanitize_input_text(
                        str(resp.headers.get("icy-name") or ""), max_length=120
                    )
                    raw_metaint = resp.headers.get("icy-metaint")
                    if not raw_metaint or not raw_metaint.isdigit():
                        return icy_name or None, None
                    metaint = min(262_144, max(1, int(raw_metaint)))
                    audio_chunk = await resp.content.readexactly(metaint)
                    _ = audio_chunk
                    len_byte = await resp.content.readexactly(1)
                    meta_len = len_byte[0] * 16
                    if meta_len <= 0 or meta_len > 8192:
                        return icy_name or None, None
                    meta_bytes = await resp.content.readexactly(meta_len)
                    return icy_name or None, parse_icy_stream_title(meta_bytes)
            return None, None
        except SSRFError as exc:
            logger.debug("ICY probe blocked unsafe URL %s: %s", current_url, exc)
            return None, None
        except Exception as exc:
            logger.debug("ICY probe skipped for %s: %s", stream_url, exc)
            return None, None

    async def search_stations(
        self, session: aiohttp.ClientSession, query: str, *, limit: int = 5
    ) -> list[RadioStation]:
        clean = sanitize_input_text(query, max_length=120)
        if not clean:
            return self.list_curated()[:limit]

        # Check curated station key/name match first
        lowered = clean.lower()
        curated_matches = [
            st
            for st in CURATED_STATIONS.values()
            if lowered in st.key or lowered in st.name.lower() or lowered in st.genre.lower()
        ]
        if curated_matches:
            return curated_matches[:limit]

        url = (
            "https://de1.api.radio-browser.info/json/stations/search"
            f"?name={quote(clean)}&limit={max(1, min(10, limit))}"
            "&hidebroken=true&order=votes&reverse=true"
        )
        try:
            status, data = await safe_fetch_json(
                session,
                url,
                headers={"User-Agent": self._user_agent},
                timeout_seconds=6.0,
                allowed_hosts={"de1.api.radio-browser.info"},
            )
            if status != 200 or not isinstance(data, list):
                return []
            results: list[RadioStation] = []
            for row in data:
                if not isinstance(row, dict):
                    continue
                stream = str(row.get("url_resolved") or row.get("url") or "").strip()
                name = sanitize_input_text(str(row.get("name") or ""), max_length=120)
                genre = sanitize_input_text(str(row.get("tags") or "Internet Radio"), max_length=80)
                home = str(row.get("homepage") or stream).strip()
                if not stream or not name:
                    continue
                try:
                    await validate_http_url_async(stream)
                except SSRFError:
                    continue
                try:
                    raw_br = float(row.get("bitrate") or 128)
                    bitrate = int(raw_br) if math.isfinite(raw_br) else 128
                except (TypeError, ValueError, OverflowError):
                    bitrate = 128
                results.append(
                    RadioStation(
                        key=str(row.get("stationuuid") or name)[:32],
                        name=name,
                        genre=genre or "Internet Radio",
                        stream_url=stream,
                        homepage_url=home,
                        bitrate=max(0, bitrate),
                    )
                )
            return results[:limit]
        except Exception as exc:
            logger.debug("Radio Browser search fallback triggered: %s", exc)
            return []

    async def station_to_track(
        self, session: aiohttp.ClientSession, station: RadioStation, *, probe_title: bool = True
    ) -> TrackMetadata:
        try:
            validated = await validate_http_url_async(station.stream_url)
        except SSRFError as exc:
            raise TrackUnavailableError(str(exc)) from exc
        title = station.name
        artist = f"Radio · {station.genre}"
        if probe_title:
            icy_name, stream_title = await self.probe_icy_metadata(session, validated)
            if stream_title:
                title = f"{station.name} — {stream_title}"
            elif icy_name:
                artist = f"{icy_name} · {station.genre}"
        return TrackMetadata(
            track_id=f"radio:{station.key}",
            title=title,
            artist=artist,
            webpage_url=validated,
            provider="radio",
            duration=None,
            stream_url=validated,
            is_live=True,
            needs_stream_refresh=False,
        )

    async def resolve_radio_url(
        self, session: aiohttp.ClientSession, url: str, *, name: str | None = None
    ) -> TrackMetadata:
        try:
            validated = await validate_http_url_async(url)
        except SSRFError as exc:
            raise TrackUnavailableError(str(exc)) from exc
        station = RadioStation(
            key=validated[-24:],
            name=sanitize_input_text(name or "Live Radio", max_length=120) or "Live Radio",
            genre="Live Stream",
            stream_url=validated,
            homepage_url=validated,
        )
        return await self.station_to_track(session, station, probe_title=True)
