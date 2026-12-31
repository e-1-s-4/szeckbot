"""Personal media library clients (Navidrome/Subsonic & Jellyfin)."""

from __future__ import annotations

import hashlib
import logging
import secrets
from dataclasses import dataclass
from typing import Any
from urllib.parse import quote, urlencode

import aiohttp

from szeckbot.providers.models import TrackMetadata
from szeckbot.security.ssrf import (
    SSRFError,
    make_media_server_session,
    media_server_fetch_json,
    validate_media_server_url_async,
)

logger = logging.getLogger(__name__)

SUBSONIC_API_VERSION = "1.16.1"
SUBSONIC_CLIENT_NAME = "szeckbot"


class MediaLibraryError(RuntimeError):
    """Raised when a personal media library request fails safely."""


@dataclass(frozen=True, slots=True)
class LibraryAlbum:
    id: str
    title: str
    artist: str
    track_count: int = 0
    year: int | None = None


@dataclass(frozen=True, slots=True)
class LibraryPlaylist:
    id: str
    name: str
    track_count: int = 0


def parse_library_uri(uri: str) -> tuple[str, int, str] | None:
    """Parse ``library://<service>/<owner_user_id>/<item_id>`` into components."""
    raw = (uri or "").strip()
    if not raw.startswith("library://"):
        return None
    parts = raw[len("library://") :].split("/", 2)
    if len(parts) != 3:
        return None
    service, raw_uid, item_id = parts
    if service not in {"subsonic", "jellyfin"} or not item_id:
        return None
    try:
        owner_id = int(raw_uid)
    except ValueError:
        return None
    return service, owner_id, item_id


def make_library_uri(service: str, owner_user_id: int, item_id: str) -> str:
    return f"library://{service}/{owner_user_id}/{quote(str(item_id), safe='')}"


class _BaseLibraryClient:
    service: str

    def __init__(
        self,
        *,
        server_url: str,
        owner_user_id: int,
        allowlisted_lan_hosts: tuple[str, ...] | set[str] | list[str] = (),
        http_session: aiohttp.ClientSession | None = None,
        timeout_seconds: float = 10.0,
    ) -> None:
        self.server_url = (server_url or "").strip().rstrip("/")
        self.owner_user_id = owner_user_id
        self.allowlisted_lan_hosts = tuple(allowlisted_lan_hosts)
        self._external_session = http_session
        self._timeout_seconds = max(2.0, min(float(timeout_seconds), 20.0))

    async def _fetch_json(
        self, url: str, *, headers: dict[str, str] | None = None
    ) -> tuple[int, Any]:
        if self._external_session is not None:
            return await media_server_fetch_json(
                self._external_session,
                url,
                headers=headers,
                timeout_seconds=self._timeout_seconds,
                allowlisted_lan_hosts=self.allowlisted_lan_hosts,
            )
        async with make_media_server_session(
            allowlisted_lan_hosts=self.allowlisted_lan_hosts,
            timeout_seconds=self._timeout_seconds,
        ) as session:
            return await media_server_fetch_json(
                session,
                url,
                headers=headers,
                timeout_seconds=self._timeout_seconds,
                allowlisted_lan_hosts=self.allowlisted_lan_hosts,
            )

    def _safe_duration(self, raw: Any) -> int | None:
        if raw is None or isinstance(raw, bool):
            return None
        try:
            val = int(float(raw))
        except (TypeError, ValueError, OverflowError):
            return None
        return val if val > 0 else None


class SubsonicClient(_BaseLibraryClient):
    """Navidrome / OpenSubsonic / Subsonic REST client using salted MD5 token auth."""

    service = "subsonic"

    def __init__(
        self,
        *,
        server_url: str,
        username: str,
        password: str,
        owner_user_id: int,
        allowlisted_lan_hosts: tuple[str, ...] | set[str] | list[str] = (),
        http_session: aiohttp.ClientSession | None = None,
        timeout_seconds: float = 10.0,
    ) -> None:
        super().__init__(
            server_url=server_url,
            owner_user_id=owner_user_id,
            allowlisted_lan_hosts=allowlisted_lan_hosts,
            http_session=http_session,
            timeout_seconds=timeout_seconds,
        )
        self.username = (username or "").strip()
        self._password = password or ""

    def _auth_params(self) -> dict[str, str]:
        salt = secrets.token_hex(8)
        # Subsonic protocol requires salted MD5 token auth (api spec 1.13+).
        token = hashlib.md5(f"{self._password}{salt}".encode()).hexdigest()  # noqa: S324
        return {
            "u": self.username,
            "t": token,
            "s": salt,
            "v": SUBSONIC_API_VERSION,
            "c": SUBSONIC_CLIENT_NAME,
            "f": "json",
        }

    def _endpoint(self, path: str, extra: dict[str, str] | None = None) -> str:
        params = self._auth_params()
        if extra:
            params.update(extra)
        return f"{self.server_url}/rest/{path.lstrip('/')}?{urlencode(params)}"

    def build_stream_url(self, item_id: str) -> str:
        return self._endpoint("stream", {"id": str(item_id)})

    async def _call(self, path: str, extra: dict[str, str] | None = None) -> dict[str, Any]:
        url = self._endpoint(path, extra)
        try:
            status, data = await self._fetch_json(url)
        except SSRFError as exc:
            raise MediaLibraryError(str(exc)) from exc
        except Exception as exc:
            logger.debug("Subsonic request %s failed: %s", path, type(exc).__name__)
            raise MediaLibraryError(
                f"Could not reach media server ({type(exc).__name__})."
            ) from exc
        if status != 200 or not isinstance(data, dict):
            raise MediaLibraryError(f"Media server returned HTTP {status}.")
        wrapper = data.get("subsonic-response")
        if not isinstance(wrapper, dict):
            raise MediaLibraryError("Unexpected Subsonic response format.")
        if wrapper.get("status") != "ok":
            err = wrapper.get("error") or {}
            msg = str(err.get("message") or "Authentication or request failed.")
            raise MediaLibraryError(msg[:200])
        return wrapper

    def _song_to_track(self, item: dict[str, Any]) -> TrackMetadata:
        item_id = str(item.get("id") or "")
        title = str(item.get("title") or "Untitled").strip()[:200]
        artist = str(item.get("artist") or "Unknown").strip()[:200]
        album = str(item.get("album") or "").strip()[:200] or None
        return TrackMetadata(
            track_id=f"subsonic:{item_id}",
            title=title,
            artist=artist,
            album=album,
            duration=self._safe_duration(item.get("duration")),
            webpage_url=make_library_uri(self.service, self.owner_user_id, item_id),
            provider="library",
            needs_stream_refresh=True,
        )

    async def ping(self) -> tuple[bool, str]:
        await self._call("ping")
        return True, "Subsonic/Navidrome connected"

    async def search_songs(self, query: str, *, limit: int = 10) -> list[TrackMetadata]:
        wrapper = await self._call(
            "search3",
            {
                "query": query,
                "songCount": str(max(1, min(limit, 50))),
                "albumCount": "0",
                "artistCount": "0",
            },
        )
        songs = (wrapper.get("searchResult3") or {}).get("song") or []
        return [self._song_to_track(s) for s in songs if isinstance(s, dict) and s.get("id")]

    async def search_albums(self, query: str, *, limit: int = 10) -> list[LibraryAlbum]:
        wrapper = await self._call(
            "search3",
            {
                "query": query,
                "songCount": "0",
                "albumCount": str(max(1, min(limit, 50))),
                "artistCount": "0",
            },
        )
        albums = (wrapper.get("searchResult3") or {}).get("album") or []
        out: list[LibraryAlbum] = []
        for a in albums:
            if not isinstance(a, dict) or not a.get("id"):
                continue
            year_raw = a.get("year")
            year = (
                int(year_raw)
                if isinstance(year_raw, int) and not isinstance(year_raw, bool)
                else None
            )
            out.append(
                LibraryAlbum(
                    id=str(a["id"]),
                    title=str(a.get("name") or a.get("title") or "Untitled Album")[:200],
                    artist=str(a.get("artist") or "Unknown")[:200],
                    track_count=int(a.get("songCount") or 0),
                    year=year,
                )
            )
        return out

    async def get_album_tracks(self, album_id: str) -> tuple[str, list[TrackMetadata]]:
        wrapper = await self._call("getAlbum", {"id": str(album_id)})
        album = wrapper.get("album") or {}
        title = str(album.get("name") or album.get("title") or "Album")[:200]
        songs = album.get("song") or []
        tracks = [self._song_to_track(s) for s in songs if isinstance(s, dict) and s.get("id")]
        return title, tracks

    async def list_playlists(self) -> list[LibraryPlaylist]:
        wrapper = await self._call("getPlaylists")
        items = (wrapper.get("playlists") or {}).get("playlist") or []
        return [
            LibraryPlaylist(
                id=str(p["id"]),
                name=str(p.get("name") or "Untitled Playlist")[:200],
                track_count=int(p.get("songCount") or 0),
            )
            for p in items
            if isinstance(p, dict) and p.get("id")
        ]

    async def get_playlist_tracks(self, playlist_id: str) -> tuple[str, list[TrackMetadata]]:
        wrapper = await self._call("getPlaylist", {"id": str(playlist_id)})
        pl = wrapper.get("playlist") or {}
        name = str(pl.get("name") or "Playlist")[:200]
        entries = pl.get("entry") or []
        tracks = [self._song_to_track(s) for s in entries if isinstance(s, dict) and s.get("id")]
        return name, tracks

    def resolve_stream_spec(self, item_id: str) -> tuple[str, dict[str, str]]:
        return self.build_stream_url(item_id), {}


class JellyfinClient(_BaseLibraryClient):
    """Jellyfin REST client using API key header auth (never embedded in stored URIs)."""

    service = "jellyfin"

    def __init__(
        self,
        *,
        server_url: str,
        api_key: str,
        owner_user_id: int,
        allowlisted_lan_hosts: tuple[str, ...] | set[str] | list[str] = (),
        http_session: aiohttp.ClientSession | None = None,
        timeout_seconds: float = 10.0,
    ) -> None:
        super().__init__(
            server_url=server_url,
            owner_user_id=owner_user_id,
            allowlisted_lan_hosts=allowlisted_lan_hosts,
            http_session=http_session,
            timeout_seconds=timeout_seconds,
        )
        self._api_key = (api_key or "").strip()

    def _headers(self) -> dict[str, str]:
        return {
            "X-Emby-Token": self._api_key,
            "Accept": "application/json",
        }

    def build_stream_url(self, item_id: str) -> str:
        safe_id = quote(str(item_id), safe="")
        return f"{self.server_url}/Audio/{safe_id}/stream?static=true"

    def resolve_stream_spec(self, item_id: str) -> tuple[str, dict[str, str]]:
        return self.build_stream_url(item_id), {"X-Emby-Token": self._api_key}

    async def _call(self, path: str, params: dict[str, str] | None = None) -> Any:
        qs = f"?{urlencode(params)}" if params else ""
        url = f"{self.server_url}/{path.lstrip('/')}{qs}"
        try:
            status, data = await self._fetch_json(url, headers=self._headers())
        except SSRFError as exc:
            raise MediaLibraryError(str(exc)) from exc
        except Exception as exc:
            logger.debug("Jellyfin request %s failed: %s", path, type(exc).__name__)
            raise MediaLibraryError(
                f"Could not reach media server ({type(exc).__name__})."
            ) from exc
        if status == 401 or status == 403:
            raise MediaLibraryError("Jellyfin rejected the API key (unauthorized).")
        if status != 200:
            raise MediaLibraryError(f"Media server returned HTTP {status}.")
        return data

    def _item_to_track(self, item: dict[str, Any]) -> TrackMetadata:
        item_id = str(item.get("Id") or "")
        title = str(item.get("Name") or "Untitled").strip()[:200]
        artists = item.get("Artists") or []
        artist = (
            str(artists[0]).strip()[:200]
            if isinstance(artists, list) and artists
            else str(item.get("AlbumArtist") or "Unknown").strip()[:200]
        )
        album = str(item.get("Album") or "").strip()[:200] or None
        ticks = item.get("RunTimeTicks")
        duration = (
            self._safe_duration(ticks / 10_000_000.0) if isinstance(ticks, (int, float)) else None
        )
        return TrackMetadata(
            track_id=f"jellyfin:{item_id}",
            title=title,
            artist=artist,
            album=album,
            duration=duration,
            webpage_url=make_library_uri(self.service, self.owner_user_id, item_id),
            provider="library",
            needs_stream_refresh=True,
        )

    async def ping(self) -> tuple[bool, str]:
        data = await self._call("System/Info")
        name = str(data.get("ServerName") or "Jellyfin") if isinstance(data, dict) else "Jellyfin"
        return True, f"Connected to {name}"

    async def search_songs(self, query: str, *, limit: int = 10) -> list[TrackMetadata]:
        data = await self._call(
            "Items",
            {
                "searchTerm": query,
                "IncludeItemTypes": "Audio",
                "Recursive": "true",
                "Limit": str(max(1, min(limit, 50))),
            },
        )
        items = data.get("Items") if isinstance(data, dict) else []
        return [
            self._item_to_track(i) for i in (items or []) if isinstance(i, dict) and i.get("Id")
        ]

    async def search_albums(self, query: str, *, limit: int = 10) -> list[LibraryAlbum]:
        data = await self._call(
            "Items",
            {
                "searchTerm": query,
                "IncludeItemTypes": "MusicAlbum",
                "Recursive": "true",
                "Limit": str(max(1, min(limit, 50))),
            },
        )
        items = data.get("Items") if isinstance(data, dict) else []
        out: list[LibraryAlbum] = []
        for a in items or []:
            if not isinstance(a, dict) or not a.get("Id"):
                continue
            year_raw = a.get("ProductionYear")
            year = (
                int(year_raw)
                if isinstance(year_raw, int) and not isinstance(year_raw, bool)
                else None
            )
            out.append(
                LibraryAlbum(
                    id=str(a["Id"]),
                    title=str(a.get("Name") or "Untitled Album")[:200],
                    artist=str(a.get("AlbumArtist") or "Unknown")[:200],
                    track_count=int(a.get("ChildCount") or 0),
                    year=year,
                )
            )
        return out

    async def get_album_tracks(self, album_id: str) -> tuple[str, list[TrackMetadata]]:
        data = await self._call(
            "Items",
            {
                "ParentId": str(album_id),
                "IncludeItemTypes": "Audio",
                "Recursive": "true",
                "SortBy": "IndexNumber",
            },
        )
        items = data.get("Items") if isinstance(data, dict) else []
        tracks = [
            self._item_to_track(i) for i in (items or []) if isinstance(i, dict) and i.get("Id")
        ]
        title = tracks[0].album if tracks and tracks[0].album else "Album"
        return title, tracks

    async def list_playlists(self) -> list[LibraryPlaylist]:
        data = await self._call(
            "Items",
            {
                "IncludeItemTypes": "Playlist",
                "Recursive": "true",
                "Limit": "50",
            },
        )
        items = data.get("Items") if isinstance(data, dict) else []
        return [
            LibraryPlaylist(
                id=str(p["Id"]),
                name=str(p.get("Name") or "Untitled Playlist")[:200],
                track_count=int(p.get("ChildCount") or 0),
            )
            for p in (items or [])
            if isinstance(p, dict) and p.get("Id")
        ]

    async def get_playlist_tracks(self, playlist_id: str) -> tuple[str, list[TrackMetadata]]:
        data = await self._call(
            "Items",
            {
                "ParentId": str(playlist_id),
                "IncludeItemTypes": "Audio",
                "Recursive": "true",
            },
        )
        items = data.get("Items") if isinstance(data, dict) else []
        tracks = [
            self._item_to_track(i) for i in (items or []) if isinstance(i, dict) and i.get("Id")
        ]
        return "Playlist", tracks


def build_library_client(
    *,
    service: str,
    server_url: str,
    username: str,
    secret: str,
    owner_user_id: int,
    allowlisted_lan_hosts: tuple[str, ...] = (),
    http_session: aiohttp.ClientSession | None = None,
) -> SubsonicClient | JellyfinClient:
    """Create the appropriate personal media library client."""
    clean_service = (service or "").strip().lower()
    if clean_service == "subsonic":
        return SubsonicClient(
            server_url=server_url,
            username=username,
            password=secret,
            owner_user_id=owner_user_id,
            allowlisted_lan_hosts=allowlisted_lan_hosts,
            http_session=http_session,
        )
    if clean_service == "jellyfin":
        return JellyfinClient(
            server_url=server_url,
            api_key=secret,
            owner_user_id=owner_user_id,
            allowlisted_lan_hosts=allowlisted_lan_hosts,
            http_session=http_session,
        )
    raise ValueError(f"Unsupported media library service: {service!r}")


async def resolve_library_stream(
    track: TrackMetadata,
    *,
    library_repo: Any,
    allowlisted_lan_hosts: tuple[str, ...] = (),
) -> TrackMetadata:
    """Resolve a fresh validated stream URL (and auth headers) for a ``library://`` track."""
    parsed = parse_library_uri(track.webpage_url)
    if parsed is None:
        raise MediaLibraryError("Invalid personal library track identifier.")
    service, owner_id, item_id = parsed
    if library_repo is None:
        raise MediaLibraryError("Personal library storage is unavailable.")
    account = await library_repo.get_account(owner_id)
    if account is None or account.service != service:
        raise MediaLibraryError(
            "The linked media library account is unavailable or needs to be relinked."
        )
    await validate_media_server_url_async(
        account.server_url,
        allowlisted_lan_hosts=allowlisted_lan_hosts,
    )
    client = build_library_client(
        service=account.service,
        server_url=account.server_url,
        username=account.username,
        secret=account.secret,
        owner_user_id=owner_id,
        allowlisted_lan_hosts=allowlisted_lan_hosts,
    )
    stream_url, headers = client.resolve_stream_spec(item_id)
    track.stream_url = stream_url
    track.http_headers = headers
    track.needs_stream_refresh = False
    return track
