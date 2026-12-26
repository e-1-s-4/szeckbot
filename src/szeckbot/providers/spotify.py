"""Spotify Web API client for optional per-user playlist linking (metadata only)."""

from __future__ import annotations

import base64
import logging
import time
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any
from urllib.parse import urlencode

from szeckbot.security.ssrf import sanitize_input_text, validate_thumbnail_url

if TYPE_CHECKING:
    import aiohttp

logger = logging.getLogger(__name__)

SPOTIFY_ACCOUNTS_BASE = "https://accounts.spotify.com"
SPOTIFY_API_BASE = "https://api.spotify.com/v1"
SPOTIFY_AUTHORIZE_URL = f"{SPOTIFY_ACCOUNTS_BASE}/authorize"
SPOTIFY_SCOPES = (
    "playlist-read-private",
    "playlist-read-collaborative",
)
MAX_PLAYLISTS_LISTED = 200
MAX_PLAYLIST_ITEMS = 100


class SpotifyAPIError(Exception):
    """Raised when Spotify OAuth or Web API requests fail."""

    def __init__(self, message: str, *, status_code: int = 0) -> None:
        super().__init__(message)
        self.status_code = status_code


@dataclass(frozen=True, slots=True)
class SpotifyToken:
    access_token: str = field(repr=False)
    refresh_token: str = field(default="", repr=False)
    expires_at: float = 0.0
    scope: str = ""


@dataclass(frozen=True, slots=True)
class SpotifyUser:
    id: str
    display_name: str


@dataclass(frozen=True, slots=True)
class SpotifyPlaylist:
    id: str
    name: str
    url: str
    track_count: int = 0
    owner_name: str = ""
    thumbnail_url: str | None = None


@dataclass(frozen=True, slots=True)
class SpotifyTrack:
    id: str
    title: str
    artist: str
    duration: int | None
    url: str
    thumbnail_url: str | None = None


def _pick_image_url(images: Any) -> str | None:
    if not isinstance(images, list):
        return None
    for image in images:
        if isinstance(image, dict):
            raw = str(image.get("url") or "").strip()
            validated = validate_thumbnail_url(raw)
            if validated:
                return validated
    return None


def _playlist_total_count(raw: dict[str, Any]) -> int:
    for key in ("items", "tracks"):
        obj = raw.get(key)
        if isinstance(obj, dict) and isinstance(obj.get("total"), int):
            return max(0, int(obj["total"]))
    return 0


def parse_playlist_object(raw: Any) -> SpotifyPlaylist | None:
    if not isinstance(raw, dict):
        return None
    pid = str(raw.get("id") or "").strip()
    name = sanitize_input_text(str(raw.get("name") or ""), max_length=200)
    if not pid or not name:
        return None
    urls = raw.get("external_urls")
    url = str(urls.get("spotify") or "").strip() if isinstance(urls, dict) else ""
    if not url:
        url = f"https://open.spotify.com/playlist/{pid}"
    owner = raw.get("owner")
    owner_name = (
        sanitize_input_text(str(owner.get("display_name") or ""), max_length=120)
        if isinstance(owner, dict)
        else ""
    )
    return SpotifyPlaylist(
        id=pid,
        name=name,
        url=url
        if url.startswith("https://open.spotify.com/")
        else f"https://open.spotify.com/playlist/{pid}",
        track_count=_playlist_total_count(raw),
        owner_name=owner_name,
        thumbnail_url=_pick_image_url(raw.get("images")),
    )


def parse_playlist_items(raw: Any) -> list[SpotifyTrack]:
    if not isinstance(raw, dict):
        return []
    rows = raw.get("items")
    if not isinstance(rows, list):
        return []
    tracks: list[SpotifyTrack] = []
    for row in rows:
        if not isinstance(row, dict) or row.get("is_local"):
            continue
        item = row.get("item") if isinstance(row.get("item"), dict) else row.get("track")
        if not isinstance(item, dict):
            continue
        if str(item.get("type") or "track").lower() != "track":
            continue
        tid = str(item.get("id") or "").strip()
        title = sanitize_input_text(str(item.get("name") or ""), max_length=200)
        if not tid or not title:
            continue
        artists_raw = item.get("artists")
        artists = (
            [
                sanitize_input_text(str(a.get("name") or ""), max_length=100)
                for a in artists_raw
                if isinstance(a, dict) and a.get("name")
            ]
            if isinstance(artists_raw, list)
            else []
        )
        artist = ", ".join(artists)[:200] or "Unknown"
        dur_ms = item.get("duration_ms")
        duration = int(dur_ms) // 1000 if isinstance(dur_ms, int) and dur_ms > 0 else None
        urls = item.get("external_urls")
        url = str(urls.get("spotify") or "").strip() if isinstance(urls, dict) else ""
        if not url:
            url = f"https://open.spotify.com/track/{tid}"
        album = item.get("album")
        thumb = _pick_image_url(album.get("images")) if isinstance(album, dict) else None
        tracks.append(
            SpotifyTrack(
                id=tid,
                title=title,
                artist=artist,
                duration=duration,
                url=url,
                thumbnail_url=thumb,
            )
        )
    return tracks


class SpotifyClient:
    """Async client for Spotify OAuth and playlist metadata endpoints."""

    def __init__(
        self,
        *,
        client_id: str = "",
        client_secret: str = "",
        redirect_uri: str = "",
    ) -> None:
        self._client_id = client_id.strip()
        self._client_secret = client_secret.strip()
        self._redirect_uri = redirect_uri.strip()

    @property
    def configured(self) -> bool:
        return bool(self._client_id and self._client_secret and self._redirect_uri)

    @property
    def redirect_uri(self) -> str:
        return self._redirect_uri

    def authorization_url(self, state: str) -> str:
        if not self.configured:
            raise ValueError("Spotify OAuth is not configured.")
        query = urlencode(
            {
                "response_type": "code",
                "client_id": self._client_id,
                "redirect_uri": self._redirect_uri,
                "scope": " ".join(SPOTIFY_SCOPES),
                "state": state,
            }
        )
        return f"{SPOTIFY_AUTHORIZE_URL}?{query}"

    def _basic_auth_header(self) -> str:
        raw = f"{self._client_id}:{self._client_secret}".encode()
        return "Basic " + base64.b64encode(raw).decode("ascii")

    async def _request_json(
        self,
        http_session: aiohttp.ClientSession,
        method: str,
        url: str,
        *,
        headers: dict[str, str] | None = None,
        data: dict[str, str] | None = None,
        request_timeout: float = 10.0,
    ) -> dict[str, Any]:
        import aiohttp

        try:
            async with http_session.request(
                method,
                url,
                headers=headers,
                data=data,
                timeout=aiohttp.ClientTimeout(total=request_timeout),
                allow_redirects=False,
            ) as resp:
                body = await resp.json(content_type=None)
                if resp.status >= 400 or not isinstance(body, dict):
                    message = ""
                    if isinstance(body, dict):
                        message = str(
                            body.get("error_description")
                            or body.get("error")
                            or body.get("message")
                            or ""
                        )
                    raise SpotifyAPIError(
                        message or f"Spotify returned HTTP {resp.status}.",
                        status_code=resp.status,
                    )
                return body
        except SpotifyAPIError:
            raise
        except Exception as exc:
            logger.debug("Spotify request failed: %s", type(exc).__name__)
            raise SpotifyAPIError(f"Spotify request failed ({type(exc).__name__}).") from exc

    async def _token_request(
        self, http_session: aiohttp.ClientSession, form: dict[str, str]
    ) -> dict[str, Any]:
        headers = {
            "Authorization": self._basic_auth_header(),
            "Content-Type": "application/x-www-form-urlencoded",
        }
        return await self._request_json(
            http_session,
            "POST",
            f"{SPOTIFY_ACCOUNTS_BASE}/api/token",
            headers=headers,
            data=form,
        )

    async def exchange_code(
        self,
        http_session: aiohttp.ClientSession,
        *,
        code: str,
        redirect_uri: str | None = None,
    ) -> tuple[SpotifyToken, SpotifyUser]:
        if not self.configured:
            raise SpotifyAPIError("Spotify OAuth is not configured.")
        clean_code = (code or "").strip()
        if not clean_code:
            raise SpotifyAPIError("Missing Spotify authorization code.")
        body = await self._token_request(
            http_session,
            {
                "grant_type": "authorization_code",
                "code": clean_code,
                "redirect_uri": redirect_uri or self._redirect_uri,
            },
        )
        token = _parse_token_response(body, fallback_refresh="")
        if not token.refresh_token:
            raise SpotifyAPIError("Spotify did not return a refresh token.")
        user = await self.get_current_user(http_session, token.access_token)
        return token, user

    async def refresh_token(
        self, http_session: aiohttp.ClientSession, *, refresh_token: str
    ) -> SpotifyToken:
        if not self.configured:
            raise SpotifyAPIError("Spotify OAuth is not configured.")
        clean = (refresh_token or "").strip()
        if not clean:
            raise SpotifyAPIError("Missing Spotify refresh token.")
        body = await self._token_request(
            http_session,
            {"grant_type": "refresh_token", "refresh_token": clean},
        )
        return _parse_token_response(body, fallback_refresh=clean)

    async def get_current_user(
        self, http_session: aiohttp.ClientSession, access_token: str
    ) -> SpotifyUser:
        body = await self._request_json(
            http_session,
            "GET",
            f"{SPOTIFY_API_BASE}/me",
            headers={"Authorization": f"Bearer {access_token}"},
        )
        uid = str(body.get("id") or "").strip()
        if not uid:
            raise SpotifyAPIError("Spotify profile response did not include a user ID.")
        display = sanitize_input_text(
            str(body.get("display_name") or body.get("email") or "Spotify User"),
            max_length=120,
        )
        return SpotifyUser(id=uid, display_name=display or "Spotify User")

    async def list_playlists(
        self,
        http_session: aiohttp.ClientSession,
        access_token: str,
        *,
        limit: int = 50,
    ) -> list[SpotifyPlaylist]:
        page_limit = max(1, min(50, int(limit)))
        body = await self._request_json(
            http_session,
            "GET",
            f"{SPOTIFY_API_BASE}/me/playlists?limit={page_limit}",
            headers={"Authorization": f"Bearer {access_token}"},
        )
        rows = body.get("items")
        if not isinstance(rows, list):
            return []
        playlists: list[SpotifyPlaylist] = []
        for row in rows[:MAX_PLAYLISTS_LISTED]:
            parsed = parse_playlist_object(row)
            if parsed is not None:
                playlists.append(parsed)
        return playlists

    async def get_playlist(
        self,
        http_session: aiohttp.ClientSession,
        access_token: str,
        playlist_id: str,
        *,
        max_items: int = MAX_PLAYLIST_ITEMS,
    ) -> tuple[SpotifyPlaylist, list[SpotifyTrack]]:
        clean_id = "".join(ch for ch in str(playlist_id or "") if ch.isalnum())
        if not clean_id or len(clean_id) > 64:
            raise SpotifyAPIError("Invalid Spotify playlist ID.")
        headers = {"Authorization": f"Bearer {access_token}"}
        meta = await self._request_json(
            http_session,
            "GET",
            f"{SPOTIFY_API_BASE}/playlists/{clean_id}",
            headers=headers,
        )
        playlist = parse_playlist_object(meta) or SpotifyPlaylist(
            id=clean_id,
            name="Spotify Playlist",
            url=f"https://open.spotify.com/playlist/{clean_id}",
        )
        cap = max(1, min(MAX_PLAYLIST_ITEMS, int(max_items)))
        tracks: list[SpotifyTrack] = []
        offset = 0
        while len(tracks) < cap:
            limit = min(100, cap - len(tracks))
            page = await self._request_json(
                http_session,
                "GET",
                f"{SPOTIFY_API_BASE}/playlists/{clean_id}/items?limit={limit}&offset={offset}",
                headers=headers,
            )
            parsed = parse_playlist_items(page)
            tracks.extend(parsed[: cap - len(tracks)])
            raw_rows = page.get("items")
            raw_count = len(raw_rows) if isinstance(raw_rows, list) else 0
            if raw_count == 0 or offset + raw_count >= int(page.get("total") or 0):
                break
            if offset >= 500 or len(parsed) == 0:
                break
            offset += raw_count
        return playlist, tracks


def _parse_token_response(body: dict[str, Any], *, fallback_refresh: str) -> SpotifyToken:
    access = str(body.get("access_token") or "").strip()
    if not access:
        raise SpotifyAPIError("Spotify token response did not include an access token.")
    expires_in = body.get("expires_in")
    ttl = int(expires_in) if isinstance(expires_in, (int, float)) and expires_in > 0 else 3600
    refresh = str(body.get("refresh_token") or "").strip() or fallback_refresh
    return SpotifyToken(
        access_token=access,
        refresh_token=refresh,
        expires_at=time.time() + ttl,
        scope=str(body.get("scope") or ""),
    )
