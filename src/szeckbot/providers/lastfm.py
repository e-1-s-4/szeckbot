"""Last.fm 2.0 Web Services API client for optional Now Playing & scrobbling."""

from __future__ import annotations

import hashlib
import logging
import re
import time
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any
from urllib.parse import urlencode

if TYPE_CHECKING:
    import aiohttp

logger = logging.getLogger(__name__)

LASTFM_API_ENDPOINT = "https://ws.audioscrobbler.com/2.0/"
LASTFM_AUTH_URL = "https://www.last.fm/api/auth/"
MIN_SCROBBLE_DURATION_SECONDS = 30.0
MAX_SCROBBLE_WAIT_SECONDS = 240.0

_TITLE_NOISE_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"\s*[\(\[]\s*(?:official\s+(?:music\s+)?video|official\s+audio|official\s+visualizer|"
        r"official\s+lyric\s+video|lyric\s+video|lyrics?|visualizer|music\s+video|"
        r"audio|hd|4k|hq|mv|m/v|explicit|clean(?:\s+version)?|remaster(?:ed)?(?:\s+\d{4})?|"
        r"full\s+song|video\s+clip)\s*[\)\]]\s*",
        re.IGNORECASE,
    ),
    re.compile(r"\s*[\(\[]\s*(?:prod\.?\s+by|directed\s+by)\s+[^\)\]]+[\)\]]\s*", re.IGNORECASE),
)
_ARTIST_TITLE_SPLIT = re.compile(r"\s+(?:-|\u2013|\u2014)\s+")
_UNKNOWN_ARTISTS = frozenset({"", "unknown", "unknown artist", "various artists"})


def clean_track_title(raw_title: str) -> str:
    """Strip common video/upload noise tags from a track title for scrobbling."""
    cleaned = (raw_title or "").strip()
    for pat in _TITLE_NOISE_PATTERNS:
        cleaned = pat.sub(" ", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" -\u2013\u2014")
    return cleaned


def parse_artist_title(raw_title: str) -> tuple[str, str] | None:
    """Parse ``'Artist - Title'`` from a video title; return ``None`` if ambiguous."""
    cleaned = clean_track_title(raw_title)
    if not cleaned:
        return None
    parts = _ARTIST_TITLE_SPLIT.split(cleaned, maxsplit=1)
    if len(parts) != 2:
        return None
    artist = parts[0].strip(" -\u2013\u2014")
    track = parts[1].strip(" -\u2013\u2014")
    if not artist or not track or artist.lower() in _UNKNOWN_ARTISTS:
        return None
    return artist, track


def resolve_scrobble_metadata(
    *,
    title: str,
    artist: str,
    track_field: str | None = None,
    structured_artist: str | None = None,
    artist_is_fallback: bool = False,
) -> tuple[str, str] | None:
    """Determine reliable ``(artist, track)`` metadata for Last.fm or return ``None``."""
    s_artist = (structured_artist or "").strip()
    s_track = clean_track_title(track_field or "")
    if s_artist and s_track and s_artist.lower() not in _UNKNOWN_ARTISTS:
        return s_artist, s_track

    parsed = parse_artist_title(title)
    if parsed is not None:
        return parsed

    if artist_is_fallback:
        return None

    clean_artist = (artist or "").strip()
    clean_title = clean_track_title(title)
    if not clean_artist or not clean_title or clean_artist.lower() in _UNKNOWN_ARTISTS:
        return None
    return clean_artist, clean_title


@dataclass(frozen=True, slots=True)
class LastFmResult:
    ok: bool
    status_code: int
    message: str


@dataclass(frozen=True, slots=True)
class LastFmTokenResult:
    ok: bool
    token: str = ""
    message: str = ""


@dataclass(frozen=True, slots=True)
class LastFmSessionResult:
    ok: bool
    username: str = ""
    session_key: str = field(default="", repr=False)
    message: str = ""


def build_api_sig(params: dict[str, str], api_secret: str) -> str:
    """Compute the MD5 ``api_sig`` required by Last.fm's 2.0 signed write endpoints.

    Per Last.fm specification, ``format`` and ``callback`` are excluded, keys are
    sorted alphabetically, concatenated as ``key + value``, suffixed with
    ``api_secret``, and hashed with UTF-8 MD5 hex digest.
    """
    if not api_secret:
        raise ValueError("Last.fm api_secret is required for request signing.")
    parts: list[str] = []
    for key in sorted(params.keys()):
        if key in {"format", "callback", "api_sig"}:
            continue
        parts.append(f"{key}{params[key]}")
    payload = ("".join(parts) + api_secret).encode("utf-8")
    return hashlib.md5(payload, usedforsecurity=False).hexdigest()


def is_scrobble_eligible(*, duration_seconds: float | None, played_seconds: float) -> bool:
    """Apply Last.fm's official scrobble rule: duration >= 30s and played >= min(50%, 4m)."""
    if duration_seconds is None or duration_seconds < MIN_SCROBBLE_DURATION_SECONDS:
        return False
    required = min(duration_seconds * 0.5, MAX_SCROBBLE_WAIT_SECONDS)
    return played_seconds >= required


class LastFmClient:
    """Async client for Last.fm ``track.updateNowPlaying`` and ``track.scrobble``.

    Disabled cleanly when ``api_key`` or ``api_secret`` is unset. Never logs secrets
    or user session keys.
    """

    def __init__(self, *, api_key: str = "", api_secret: str = "") -> None:
        self._api_key = api_key.strip()
        self._api_secret = api_secret.strip()

    @property
    def configured(self) -> bool:
        return bool(self._api_key and self._api_secret)

    def auth_url(self, token: str = "", *, callback_url: str | None = None) -> str:
        """Return the Last.fm authorization URL for a request token or callback URL."""
        if not self._api_key:
            raise ValueError("Last.fm api_key is not configured.")
        params: dict[str, str] = {"api_key": self._api_key}
        if token and token.strip():
            params["token"] = token.strip()
        if callback_url and callback_url.strip():
            params["cb"] = callback_url.strip()
        return f"{LASTFM_AUTH_URL}?{urlencode(params)}"

    async def get_token(self, http_session: aiohttp.ClientSession) -> LastFmTokenResult:
        """Request a temporary token for the browser-based Last.fm authorization flow."""
        if not self.configured:
            return LastFmTokenResult(ok=False, message="Last.fm not configured.")
        result, body = await self._post_signed_payload(
            http_session,
            {"method": "auth.getToken", "api_key": self._api_key},
        )
        if not result.ok:
            return LastFmTokenResult(ok=False, message=result.message)
        token = str(body.get("token") or "").strip()
        if not token:
            return LastFmTokenResult(ok=False, message="Last.fm returned no auth token.")
        return LastFmTokenResult(ok=True, token=token, message="ok")

    async def get_session(
        self, http_session: aiohttp.ClientSession, *, token: str
    ) -> LastFmSessionResult:
        """Exchange an authorized request token for a persistent user session key."""
        if not self.configured:
            return LastFmSessionResult(ok=False, message="Last.fm not configured.")
        clean_token = (token or "").strip()
        if not clean_token:
            return LastFmSessionResult(ok=False, message="Missing auth token.")
        result, body = await self._post_signed_payload(
            http_session,
            {
                "method": "auth.getSession",
                "api_key": self._api_key,
                "token": clean_token,
            },
        )
        if not result.ok:
            return LastFmSessionResult(ok=False, message=result.message)
        raw_session = body.get("session")
        session = raw_session if isinstance(raw_session, dict) else {}
        session_key = str(session.get("key") or "").strip()
        username = str(session.get("name") or "").strip()
        if not session_key or not username:
            return LastFmSessionResult(ok=False, message="Last.fm returned an incomplete session.")
        return LastFmSessionResult(
            ok=True,
            username=username,
            session_key=session_key,
            message="ok",
        )

    async def update_now_playing(
        self,
        http_session: aiohttp.ClientSession,
        *,
        session_key: str,
        artist: str,
        track: str,
        duration_seconds: int | None = None,
        album: str | None = None,
    ) -> LastFmResult:
        if not self.configured:
            return LastFmResult(ok=False, status_code=0, message="Last.fm not configured.")
        clean_sk = session_key.strip()
        if not clean_sk or not artist.strip() or not track.strip():
            return LastFmResult(ok=False, status_code=0, message="Missing required fields.")
        params: dict[str, str] = {
            "method": "track.updateNowPlaying",
            "api_key": self._api_key,
            "sk": clean_sk,
            "artist": artist.strip()[:200],
            "track": track.strip()[:200],
        }
        if duration_seconds and duration_seconds > 0:
            params["duration"] = str(int(duration_seconds))
        if album and album.strip():
            params["album"] = album.strip()[:200]
        return await self._post_signed(http_session, params)

    async def scrobble(
        self,
        http_session: aiohttp.ClientSession,
        *,
        session_key: str,
        artist: str,
        track: str,
        started_at_unix: int | None = None,
        duration_seconds: int | None = None,
        album: str | None = None,
    ) -> LastFmResult:
        if not self.configured:
            return LastFmResult(ok=False, status_code=0, message="Last.fm not configured.")
        clean_sk = session_key.strip()
        if not clean_sk or not artist.strip() or not track.strip():
            return LastFmResult(ok=False, status_code=0, message="Missing required fields.")
        ts = int(started_at_unix if started_at_unix is not None else time.time())
        params: dict[str, str] = {
            "method": "track.scrobble",
            "api_key": self._api_key,
            "sk": clean_sk,
            "artist[0]": artist.strip()[:200],
            "track[0]": track.strip()[:200],
            "timestamp[0]": str(ts),
        }
        if duration_seconds and duration_seconds > 0:
            params["duration[0]"] = str(int(duration_seconds))
        if album and album.strip():
            params["album[0]"] = album.strip()[:200]
        return await self._post_signed(http_session, params)

    async def _post_signed_payload(
        self,
        http_session: aiohttp.ClientSession,
        params: dict[str, str],
    ) -> tuple[LastFmResult, dict[str, Any]]:
        import aiohttp

        signed = dict(params)
        signed["api_sig"] = build_api_sig(params, self._api_secret)
        signed["format"] = "json"
        try:
            async with http_session.post(
                LASTFM_API_ENDPOINT,
                data=signed,
                timeout=aiohttp.ClientTimeout(total=8.0),
            ) as resp:
                body = await resp.json(content_type=None)
                if resp.status >= 400 or (isinstance(body, dict) and "error" in body):
                    err_msg = (
                        str(body.get("message") or body.get("error"))
                        if isinstance(body, dict)
                        else f"HTTP {resp.status}"
                    )
                    return (
                        LastFmResult(ok=False, status_code=resp.status, message=err_msg[:200]),
                        body if isinstance(body, dict) else {},
                    )
                return (
                    LastFmResult(ok=True, status_code=resp.status, message="ok"),
                    body if isinstance(body, dict) else {},
                )
        except Exception as exc:
            logger.debug("Last.fm request failed: %s", type(exc).__name__)
            return (
                LastFmResult(ok=False, status_code=0, message=type(exc).__name__),
                {},
            )

    async def _post_signed(
        self,
        http_session: aiohttp.ClientSession,
        params: dict[str, str],
    ) -> LastFmResult:
        result, _ = await self._post_signed_payload(http_session, params)
        return result
