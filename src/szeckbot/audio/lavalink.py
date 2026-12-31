"""Production Lavalink v4.2+ runtime client (REST, WebSocket, multi-node pool, DAVE VoiceProtocol)."""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import math
import random
import time
from collections.abc import Awaitable, Callable, Coroutine
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlencode

from szeckbot import __version__
from szeckbot.audio.backend import (
    BackendHealth,
    BackendStats,
    LavalinkNodeSpec,
    build_lavalink_voice_state_payload,
    normalize_lavalink_query,
    parse_lavalink_nodes,
)
from szeckbot.providers.models import (
    PlaylistResolution,
    ProviderError,
    ProviderTemporaryError,
    TrackMetadata,
    TrackNotFoundError,
)

log = logging.getLogger(__name__)

try:  # pragma: no cover - optional runtime import for stdlib unit test compatibility
    import aiohttp
except ImportError:  # pragma: no cover
    aiohttp = None  # type: ignore[assignment]

try:  # pragma: no cover - optional runtime import for stdlib unit test compatibility
    import discord
except ImportError:  # pragma: no cover
    discord = None  # type: ignore[assignment]

EventCallback = Callable[[str, int, dict[str, Any]], Awaitable[None]]
PlayerUpdateCallback = Callable[[int, dict[str, Any]], Awaitable[None]]


class LavalinkError(ProviderError):
    """Base error raised by the Lavalink v4 client."""


class LavalinkNodeUnavailableError(LavalinkError):
    """Raised when no connected Lavalink node can satisfy a request."""


@dataclass(slots=True)
class LavalinkNodeStats:
    """Latest stats payload pushed by a Lavalink v4 node."""

    players: int = 0
    playing_players: int = 0
    uptime_ms: int = 0
    memory_used_mb: float = 0.0
    memory_allocated_mb: float = 0.0
    memory_free_mb: float = 0.0
    memory_reservable_mb: float = 0.0
    cpu_cores: int = 1
    system_load: float = 0.0
    lavalink_load: float = 0.0
    frames_sent: int = 0
    frames_nulled: int = 0
    frames_deficit: int = 0

    @classmethod
    def from_payload(cls, payload: dict[str, Any]) -> LavalinkNodeStats:
        mem = payload.get("memory") or {}
        cpu = payload.get("cpu") or {}
        frames = payload.get("frameStats") or {}
        mib = 1024.0 * 1024.0
        return cls(
            players=int(payload.get("players", 0) or 0),
            playing_players=int(payload.get("playingPlayers", 0) or 0),
            uptime_ms=int(payload.get("uptime", 0) or 0),
            memory_used_mb=round(float(mem.get("used", 0) or 0) / mib, 1),
            memory_allocated_mb=round(float(mem.get("allocated", 0) or 0) / mib, 1),
            memory_free_mb=round(float(mem.get("free", 0) or 0) / mib, 1),
            memory_reservable_mb=round(float(mem.get("reservable", 0) or 0) / mib, 1),
            cpu_cores=max(1, int(cpu.get("cores", 1) or 1)),
            system_load=float(cpu.get("systemLoad", 0.0) or 0.0),
            lavalink_load=float(cpu.get("lavalinkLoad", 0.0) or 0.0),
            frames_sent=int(frames.get("sent", 0) or 0),
            frames_nulled=int(frames.get("nulled", 0) or 0),
            frames_deficit=int(frames.get("deficit", 0) or 0),
        )

    def load_penalty(self) -> float:
        """Standard Lavalink load-balancing penalty score (lower is healthier)."""
        player_penalty = float(self.playing_players)
        cpu_penalty = pow(1.05, 100.0 * self.system_load) * 10.0 - 10.0
        lavalink_cpu_penalty = pow(1.05, 100.0 * self.lavalink_load) * 10.0 - 10.0
        deficit_penalty = 0.0
        null_penalty = 0.0
        if self.frames_deficit > 0:
            deficit_penalty = pow(1.03, 500.0 * (self.frames_deficit / 3000.0)) * 600.0 - 600.0
        if self.frames_nulled > 0:
            null_penalty = (pow(1.03, 500.0 * (self.frames_nulled / 3000.0)) * 600.0 - 600.0) * 2.0
        return float(
            player_penalty + cpu_penalty + lavalink_cpu_penalty + deficit_penalty + null_penalty
        )


@dataclass(slots=True)
class LavalinkLoadResult:
    """Typed result returned by GET /v4/loadtracks."""

    load_type: str
    tracks: list[TrackMetadata] = field(default_factory=list)
    playlist_name: str | None = None
    selected_track: int = -1
    error_message: str | None = None
    error_severity: str | None = None

    def to_playlist(self, webpage_url: str) -> PlaylistResolution:
        return PlaylistResolution(
            title=self.playlist_name or "Playlist",
            webpage_url=webpage_url,
            tracks=list(self.tracks),
            truncated=False,
        )


def _track_from_lavalink_payload(raw: dict[str, Any]) -> TrackMetadata | None:
    encoded = str(raw.get("encoded") or "").strip()
    info = raw.get("info")
    if not isinstance(info, dict):
        return None
    title = str(info.get("title") or "Unknown Title").strip()
    author = str(info.get("author") or "Unknown Artist").strip()
    identifier = str(info.get("identifier") or encoded[:24] or title).strip()
    source_name = str(info.get("sourceName") or "lavalink").strip().lower()
    is_stream = bool(info.get("isStream", False))
    length_ms = info.get("length")
    duration: int | None = None
    if not is_stream and isinstance(length_ms, (int, float)) and length_ms > 0:
        duration = max(1, round(length_ms / 1000.0))
    uri = str(info.get("uri") or "").strip()
    if not uri and source_name == "youtube" and identifier:
        uri = f"https://www.youtube.com/watch?v={identifier}"
    artwork = str(info.get("artworkUrl") or "").strip() or None
    isrc = str(info.get("isrc") or "").strip() or None

    provider_map = {
        "youtube": "youtube",
        "soundcloud": "soundcloud",
        "spotify": "spotify",
        "deezer": "deezer",
        "applemusic": "applemusic",
        "bandcamp": "bandcamp",
        "twitch": "twitch",
        "vimeo": "vimeo",
        "http": "direct",
    }
    provider = provider_map.get(source_name, source_name or "lavalink")

    return TrackMetadata(
        track_id=f"{provider}:{identifier}",
        title=title,
        artist=author,
        webpage_url=uri or f"lavalink://{provider}/{identifier}",
        provider=provider,
        duration=duration,
        thumbnail_url=artwork,
        stream_url=None,
        stream_expires_at=None,
        is_live=is_stream,
        needs_stream_refresh=False,
        encoded_track=encoded or None,
        isrc=isrc,
    )


def parse_lavalink_load_response(payload: dict[str, Any]) -> LavalinkLoadResult:
    """Parse a Lavalink v4 /v4/loadtracks JSON payload into typed TrackMetadata objects."""
    load_type = str(payload.get("loadType") or "empty").strip().lower()
    data = payload.get("data")

    if load_type == "error":
        err = data if isinstance(data, dict) else {}
        return LavalinkLoadResult(
            load_type="error",
            error_message=str(err.get("message") or "Lavalink failed to load track."),
            error_severity=str(err.get("severity") or "common"),
        )

    if load_type == "empty" or data is None:
        return LavalinkLoadResult(load_type="empty")

    if load_type == "track" and isinstance(data, dict):
        track = _track_from_lavalink_payload(data)
        return LavalinkLoadResult(
            load_type="track",
            tracks=[track] if track is not None else [],
        )

    if load_type == "search" and isinstance(data, list):
        tracks = [
            t
            for raw in data
            if isinstance(raw, dict) and (t := _track_from_lavalink_payload(raw)) is not None
        ]
        return LavalinkLoadResult(load_type="search", tracks=tracks)

    if load_type == "playlist" and isinstance(data, dict):
        raw_pl_info = data.get("info")
        pl_info: dict[str, Any] = raw_pl_info if isinstance(raw_pl_info, dict) else {}
        raw_pl_tracks = data.get("tracks")
        raw_tracks: list[Any] = raw_pl_tracks if isinstance(raw_pl_tracks, list) else []
        tracks = [
            t
            for raw in raw_tracks
            if isinstance(raw, dict) and (t := _track_from_lavalink_payload(raw)) is not None
        ]
        selected_raw = pl_info.get("selectedTrack", -1)
        selected = int(selected_raw) if isinstance(selected_raw, (int, float)) else -1
        return LavalinkLoadResult(
            load_type="playlist",
            tracks=tracks,
            playlist_name=str(pl_info.get("name") or "Playlist").strip() or "Playlist",
            selected_track=selected,
        )

    return LavalinkLoadResult(load_type=load_type)


@dataclass(slots=True)
class _CachedPlayerState:
    guild_id: int
    channel_id: int | None = None
    voice_token: str | None = None
    voice_endpoint: str | None = None
    voice_session_id: str | None = None
    encoded_track: str | None = None
    identifier: str | None = None
    position_ms: int = 0
    updated_at: float = 0.0
    volume: int = 80
    paused: bool = False
    filters: dict[str, Any] = field(default_factory=dict)


class LavalinkNode:
    """Single Lavalink v4.2+ node connection managing WebSocket events and REST calls."""

    def __init__(
        self,
        spec: LavalinkNodeSpec,
        *,
        user_id: int | str,
        client_name: str = "",
        resume_timeout: int = 60,
        retry_amount: int = 3,
        session: Any = None,
        on_event: EventCallback | None = None,
        on_player_update: PlayerUpdateCallback | None = None,
        on_disconnect: Callable[[LavalinkNode], Awaitable[None]] | None = None,
    ) -> None:
        self.spec = spec
        self.user_id = str(user_id)
        self.client_name = client_name or f"Szeckbot/{__version__}"
        self.resume_timeout = max(0, resume_timeout)
        self.retry_amount = max(1, retry_amount)
        self._external_session = session
        self._owned_session: Any = None
        self._on_event = on_event
        self._on_player_update = on_player_update
        self._on_disconnect = on_disconnect

        self.session_id: str | None = None
        self.resumed: bool = False
        self.connected: bool = False
        self.version: str | None = None
        self.source_managers: tuple[str, ...] = ()
        self.plugins: tuple[str, ...] = ()
        self.filters_supported: tuple[str, ...] = ()
        self.stats: LavalinkNodeStats = LavalinkNodeStats()
        self.last_error: str | None = None
        self.last_ready_at: float | None = None
        self.ping_ms: float | None = None
        self.draining: bool = False
        self._reconnect_attempt: int = 0
        self._closed: bool = False
        self._ready_event = asyncio.Event()
        self._ws_task: asyncio.Task[None] | None = None
        self._bg_tasks: set[asyncio.Task[Any]] = set()
        self._ws: Any = None

    def __repr__(self) -> str:
        return f"<LavalinkNode name={self.spec.name!r} uri={self.spec.uri!r} connected={self.connected}>"

    @property
    def name(self) -> str:
        return self.spec.name

    @property
    def is_ready(self) -> bool:
        return self.connected and bool(self.session_id) and not self._closed

    def _headers(self, *, include_ws: bool = False) -> dict[str, str]:
        headers = {
            "Authorization": self.spec.password,
            "Client-Name": self.client_name,
        }
        if include_ws:
            headers["User-Id"] = self.user_id
            if self.session_id and self.resume_timeout > 0:
                headers["Session-Id"] = self.session_id
        return headers

    async def _ensure_session(self) -> Any:
        if self._external_session is not None and not self._external_session.closed:
            return self._external_session
        if aiohttp is None:
            raise LavalinkError("aiohttp is required for Lavalink runtime connections.")
        if self._owned_session is None or self._owned_session.closed:
            timeout = aiohttp.ClientTimeout(total=15, connect=5)
            connector = aiohttp.TCPConnector(
                limit=64,
                keepalive_timeout=60,
                ttl_dns_cache=300,
                enable_cleanup_closed=True,
            )
            self._owned_session = aiohttp.ClientSession(timeout=timeout, connector=connector)
        return self._owned_session

    async def start(self) -> None:
        self._closed = False
        if self._ws_task is None or self._ws_task.done():
            self._ws_task = asyncio.create_task(
                self._ws_loop(), name=f"lavalink-ws-{self.spec.name}"
            )

    async def wait_ready(self, timeout: float = 5.0) -> bool:  # noqa: ASYNC109
        if self.is_ready:
            return True
        try:
            await asyncio.wait_for(self._ready_event.wait(), timeout=timeout)
            return self.is_ready
        except TimeoutError:
            return False

    async def reconnect(self) -> None:
        """Reset backoff and force an immediate WebSocket reconnect without closing the node."""
        self._closed = False
        self._reconnect_attempt = 0
        self.connected = False
        self._ready_event.clear()
        ws = self._ws
        self._ws = None
        if ws is not None:
            with contextlib.suppress(Exception):
                await ws.close()
        if self._ws_task is None or self._ws_task.done():
            await self.start()

    async def close(self) -> None:
        self._closed = True
        self.connected = False
        self._ready_event.clear()
        if self._ws is not None:
            with contextlib.suppress(Exception):
                await self._ws.close()
            self._ws = None
        if self._ws_task is not None and not self._ws_task.done():
            self._ws_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._ws_task
        if self._bg_tasks:
            pending = [t for t in self._bg_tasks if not t.done()]
            for task in pending:
                task.cancel()
            if pending:
                await asyncio.gather(*pending, return_exceptions=True)
            self._bg_tasks.clear()
        if self._owned_session is not None and not self._owned_session.closed:
            await self._owned_session.close()
            self._owned_session = None

    def _spawn_task(self, coro: Coroutine[Any, Any, Any], *, name: str) -> asyncio.Task[Any]:
        task: asyncio.Task[Any] = asyncio.create_task(coro, name=name)
        self._bg_tasks.add(task)

        def _cleanup(done: asyncio.Task[Any]) -> None:
            self._bg_tasks.discard(done)
            if done.cancelled():
                return
            exc = done.exception()
            if exc is not None:
                log.debug("Lavalink background task %s failed: %s", name, exc)

        task.add_done_callback(_cleanup)
        return task

    async def _ws_loop(self) -> None:
        if aiohttp is None:
            self.last_error = "aiohttp not installed"
            return

        while not self._closed:
            try:
                session = await self._ensure_session()
                ws_url = self.spec.ws_uri
                log.info("Connecting to Lavalink node %s (%s)", self.spec.name, ws_url)
                async with session.ws_connect(
                    ws_url,
                    headers=self._headers(include_ws=True),
                    heartbeat=30.0,
                    timeout=aiohttp.ClientWSTimeout(ws_close=5.0),
                ) as ws:
                    self._ws = ws
                    self._reconnect_attempt = 0
                    async for msg in ws:
                        if msg.type == aiohttp.WSMsgType.TEXT:
                            await self._handle_message(msg.data)
                        elif msg.type in {
                            aiohttp.WSMsgType.CLOSE,
                            aiohttp.WSMsgType.CLOSED,
                            aiohttp.WSMsgType.ERROR,
                        }:
                            break
            except asyncio.CancelledError:
                break
            except Exception as exc:
                self.last_error = str(exc)
                status = getattr(exc, "status", None)
                if status in {401, 403}:
                    log.error(
                        "Lavalink node %s rejected credentials (HTTP %s). Verify LAVALINK_SERVER_PASSWORD matches SZECKBOT_LAVALINK_NODES.",
                        self.spec.name,
                        status,
                    )
                else:
                    log.warning("Lavalink node %s websocket error: %s", self.spec.name, exc)
            finally:
                was_connected = self.connected
                self.connected = False
                self._ready_event.clear()
                self._ws = None
                if was_connected and not self._closed and self._on_disconnect is not None:
                    try:
                        await self._on_disconnect(self)
                    except Exception:
                        log.exception("Lavalink disconnect callback failed for %s", self.spec.name)

            if self._closed:
                break
            self._reconnect_attempt += 1
            base_delay = min(60.0, 2.0 ** min(self._reconnect_attempt, 6))
            delay = base_delay + random.uniform(0.0, 1.5)
            await asyncio.sleep(delay)

    async def _handle_message(self, raw_text: str) -> None:
        try:
            payload = json.loads(raw_text)
        except json.JSONDecodeError:
            log.debug("Ignoring malformed JSON frame from Lavalink %s", self.spec.name)
            return
        if not isinstance(payload, dict):
            return

        op = payload.get("op")
        if op == "ready":
            self.session_id = str(payload.get("sessionId") or "") or None
            self.resumed = bool(payload.get("resumed", False))
            self.connected = bool(self.session_id)
            self.last_ready_at = time.time()
            self.last_error = None
            self._ready_event.set()
            log.info(
                "Lavalink node %s ready (session=%s resumed=%s)",
                self.spec.name,
                self.session_id,
                self.resumed,
            )
            if self.session_id:
                if self.resume_timeout > 0:
                    self._spawn_task(
                        self.configure_session(resuming=True, timeout=self.resume_timeout),
                        name=f"lavalink-resume-{self.spec.name}",
                    )
                self._spawn_task(
                    self._refresh_node_metadata(),
                    name=f"lavalink-meta-{self.spec.name}",
                )
        elif op == "stats":
            self.stats = LavalinkNodeStats.from_payload(payload)
        elif op == "playerUpdate":
            guild_raw = payload.get("guildId")
            state = payload.get("state")
            if (
                guild_raw is not None
                and isinstance(state, dict)
                and self._on_player_update is not None
            ):
                try:
                    await self._on_player_update(int(guild_raw), state)
                except Exception:
                    log.exception("Lavalink playerUpdate callback error on %s", self.spec.name)
        elif op == "event":
            event_type = str(payload.get("type") or "")
            guild_raw = payload.get("guildId")
            if guild_raw is not None and event_type and self._on_event is not None:
                try:
                    await self._on_event(event_type, int(guild_raw), payload)
                except Exception:
                    log.exception(
                        "Lavalink event callback error (%s) on %s", event_type, self.spec.name
                    )

    async def _refresh_node_metadata(self) -> None:
        try:
            ver = await self.fetch_version()
            if ver:
                self.version = ver
        except Exception as exc:
            log.debug("Failed to fetch Lavalink version on %s: %s", self.spec.name, exc)
        try:
            info = await self.fetch_info()
            if isinstance(info, dict):
                sources = info.get("sourceManagers")
                if isinstance(sources, list):
                    self.source_managers = tuple(str(s) for s in sources)
                plugins = info.get("plugins")
                if isinstance(plugins, list):
                    self.plugins = tuple(
                        str(p.get("name") or "")
                        for p in plugins
                        if isinstance(p, dict) and p.get("name")
                    )
                filters = info.get("filters")
                if isinstance(filters, list):
                    self.filters_supported = tuple(str(f) for f in filters)
        except Exception as exc:
            log.debug("Failed to fetch Lavalink info on %s: %s", self.spec.name, exc)

    async def request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
        expect_text: bool = False,
    ) -> Any:
        session = await self._ensure_session()
        url = f"{self.spec.uri.rstrip('/')}{path}"
        if params:
            url = f"{url}?{urlencode(params)}"

        last_exc: Exception | None = None
        for attempt in range(1, self.retry_amount + 1):
            started = time.monotonic()
            try:
                async with session.request(
                    method,
                    url,
                    headers=self._headers(),
                    json=json_body,
                ) as resp:
                    self.ping_ms = round((time.monotonic() - started) * 1000.0, 1)
                    if resp.status == 204:
                        return None
                    if resp.status >= 500:
                        text = await resp.text()
                        last_exc = ProviderTemporaryError(
                            f"Lavalink {self.spec.name} HTTP {resp.status}: {text[:200]}"
                        )
                    elif resp.status >= 400:
                        text = await resp.text()
                        if (
                            resp.status == 404
                            and "/v4/sessions/" in path
                            and "session" in text.lower()
                        ):
                            log.warning(
                                "Lavalink node %s reported missing session (%s); triggering reconnect.",
                                self.spec.name,
                                text[:120],
                            )
                            self.session_id = None
                            self.connected = False
                            self._ready_event.clear()
                            if self._ws is not None and not self._ws.closed:
                                self._spawn_task(
                                    self._ws.close(),
                                    name=f"lavalink-session-reset-{self.spec.name}",
                                )
                        raise LavalinkError(
                            f"Lavalink {self.spec.name} HTTP {resp.status}: {text[:240]}"
                        )
                    elif expect_text:
                        return (await resp.text()).strip()
                    else:
                        return await resp.json()
            except LavalinkError:
                raise
            except Exception as exc:
                last_exc = exc
                self.last_error = str(exc)

            if attempt < self.retry_amount:
                await asyncio.sleep(0.25 * attempt)

        raise ProviderTemporaryError(f"Lavalink {self.spec.name} request failed: {last_exc}")

    async def fetch_version(self) -> str:
        return str(await self.request("GET", "/version", expect_text=True) or "")

    async def fetch_info(self) -> dict[str, Any]:
        res = await self.request("GET", "/v4/info")
        return res if isinstance(res, dict) else {}

    async def configure_session(
        self,
        *,
        resuming: bool = True,
        timeout: int = 60,  # noqa: ASYNC109
    ) -> dict[str, Any]:
        if not self.session_id:
            return {}
        res = await self.request(
            "PATCH",
            f"/v4/sessions/{self.session_id}",
            json_body={"resuming": resuming, "timeout": max(0, int(timeout))},
        )
        return res if isinstance(res, dict) else {}

    async def load_tracks(self, identifier: str) -> LavalinkLoadResult:
        res = await self.request(
            "GET",
            "/v4/loadtracks",
            params={"identifier": identifier},
        )
        if not isinstance(res, dict):
            return LavalinkLoadResult(load_type="empty")
        return parse_lavalink_load_response(res)

    async def update_player(
        self,
        guild_id: int,
        *,
        encoded_track: str | None = None,
        identifier: str | None = None,
        clear_track: bool = False,
        position_ms: int | None = None,
        end_time_ms: int | None = None,
        volume: int | None = None,
        paused: bool | None = None,
        filters: dict[str, Any] | None = None,
        voice: dict[str, str] | None = None,
        no_replace: bool = False,
    ) -> dict[str, Any]:
        if not self.session_id:
            raise LavalinkNodeUnavailableError(
                f"Lavalink node {self.spec.name} has no active session."
            )
        body: dict[str, Any] = {}
        if clear_track:
            body["track"] = {"encoded": None}
        elif encoded_track is not None:
            body["track"] = {"encoded": encoded_track}
        elif identifier is not None:
            body["track"] = {"identifier": identifier}
        if position_ms is not None:
            body["position"] = max(0, int(position_ms))
        if end_time_ms is not None:
            body["endTime"] = max(0, int(end_time_ms))
        if volume is not None:
            body["volume"] = max(0, min(1000, int(volume)))
        if paused is not None:
            body["paused"] = bool(paused)
        if filters is not None:
            body["filters"] = filters
        if voice is not None:
            body["voice"] = voice
        if not body:
            return {}
        params = {"noReplace": "true" if no_replace else "false"}
        res = await self.request(
            "PATCH",
            f"/v4/sessions/{self.session_id}/players/{guild_id}",
            params=params,
            json_body=body,
        )
        return res if isinstance(res, dict) else {}

    async def fetch_player(self, guild_id: int) -> dict[str, Any] | None:
        if not self.session_id:
            return None
        try:
            res = await self.request("GET", f"/v4/sessions/{self.session_id}/players/{guild_id}")
            return res if isinstance(res, dict) else None
        except LavalinkError:
            return None

    async def destroy_player(self, guild_id: int) -> None:
        if not self.session_id:
            return
        try:
            await self.request("DELETE", f"/v4/sessions/{self.session_id}/players/{guild_id}")
        except Exception:
            log.debug(
                "Failed to destroy Lavalink player for guild %s on %s", guild_id, self.spec.name
            )

    def plugin_features(self) -> dict[str, bool]:
        lowered = {p.lower() for p in self.plugins}
        return {
            "sponsorblock": any("sponsorblock" in p for p in lowered),
            "lavasrc": any("lavasrc" in p for p in lowered),
        }

    def snapshot(self) -> dict[str, Any]:
        """Public JSON-safe node telemetry snapshot (password never included)."""
        return {
            "name": self.spec.name,
            "uri": self.spec.uri,
            "connected": self.is_ready,
            "draining": self.draining,
            "resumed": self.resumed,
            "version": self.version,
            "pingMs": self.ping_ms,
            "players": self.stats.players,
            "playingPlayers": self.stats.playing_players,
            "uptimeMs": self.stats.uptime_ms,
            "cpuCores": self.stats.cpu_cores,
            "systemLoad": round(self.stats.system_load, 4),
            "lavalinkLoad": round(self.stats.lavalink_load, 4),
            "memoryUsedMb": self.stats.memory_used_mb,
            "memoryAllocatedMb": self.stats.memory_allocated_mb,
            "memoryReservableMb": self.stats.memory_reservable_mb,
            "framesSent": self.stats.frames_sent,
            "framesNulled": self.stats.frames_nulled,
            "framesDeficit": self.stats.frames_deficit,
            "penalty": round(self.stats.load_penalty(), 2),
            "plugins": list(self.plugins),
            "pluginFeatures": self.plugin_features(),
            "sources": list(self.source_managers),
            "filters": list(self.filters_supported),
            "lastError": self.last_error,
        }


class LavalinkManager:
    """Multi-node Lavalink v4.2+ pool with load balancing, failover, and track resolution."""

    def __init__(
        self,
        raw_nodes: tuple[str, ...] | list[str] | str,
        *,
        client_name: str = "",
        resume_timeout: int = 60,
        retry_amount: int = 3,
        search_prefix: str = "ytsearch:",
    ) -> None:
        self.specs: tuple[LavalinkNodeSpec, ...] = parse_lavalink_nodes(raw_nodes)
        self.client_name = client_name or f"Szeckbot/{__version__}"
        self.resume_timeout = max(0, resume_timeout)
        self.retry_amount = max(1, retry_amount)
        self.search_prefix = search_prefix or "ytsearch:"

        self.nodes: list[LavalinkNode] = []
        self._guild_nodes: dict[int, LavalinkNode] = {}
        self._cached_players: dict[int, _CachedPlayerState] = {}
        self._provider_failures: dict[str, int] = {}
        self._provider_cooldown_until: dict[str, float] = {}
        self._failover_events: int = 0
        self._event_callbacks: list[EventCallback] = []
        self._player_update_callbacks: list[PlayerUpdateCallback] = []
        self._started = False

    @property
    def configured(self) -> bool:
        return bool(self.specs)

    @property
    def available(self) -> bool:
        return any(node.is_ready for node in self.nodes)

    @property
    def connected_nodes(self) -> list[LavalinkNode]:
        return [n for n in self.nodes if n.is_ready]

    def record_provider_failure(
        self,
        provider: str,
        error_message: str = "",
        *,
        threshold: int = 2,
        cooldown_seconds: float = 300.0,
        systemic_cooldown_seconds: float = 1800.0,
    ) -> bool:
        """Record a Lavalink playback failure for a provider and trip cooldown if systemic.

        Returns ``True`` when the provider enters cooldown (so callers can route directly
        through the yt-dlp HTTP bridge or FFmpeg without retrying broken native sources).
        """
        key = (provider or "unknown").strip().lower()
        msg_low = (error_message or "").lower()
        systemic_tokens = (
            "must find sig function",
            "all clients failed",
            "no supported audio streams",
            "script extraction failed",
        )
        is_systemic = any(tok in msg_low for tok in systemic_tokens)
        count = self._provider_failures.get(key, 0) + 1
        self._provider_failures[key] = count
        if is_systemic or count >= max(1, threshold):
            chosen_cooldown = systemic_cooldown_seconds if is_systemic else cooldown_seconds
            effective_cooldown = max(30.0, chosen_cooldown)
            self._provider_cooldown_until[key] = time.monotonic() + effective_cooldown
            log.warning(
                "Cooling down native Lavalink '%s' source for %.0fs (%s); preferring yt-dlp HTTP stream bridge on Lavalink before FFmpeg fallback.",
                key,
                effective_cooldown,
                "systemic cipher/client error" if is_systemic else f"{count} consecutive errors",
            )
            return True
        return False

    def record_provider_success(self, provider: str) -> None:
        key = (provider or "unknown").strip().lower()
        self._provider_failures.pop(key, None)
        self._provider_cooldown_until.pop(key, None)

    def is_provider_cooled_down(self, provider: str) -> bool:
        key = (provider or "unknown").strip().lower()
        until = self._provider_cooldown_until.get(key)
        if until is None:
            return False
        if time.monotonic() >= until:
            self._provider_cooldown_until.pop(key, None)
            self._provider_failures.pop(key, None)
            return False
        return True

    def record_http_bridge_failure(
        self,
        error_message: str = "",
        *,
        threshold: int = 2,
        cooldown_seconds: float = 300.0,
    ) -> bool:
        """Record a Lavalink HTTP-source bridge failure and trip cooldown on 403 or repeated errors."""
        key = "http_bridge"
        msg_low = (error_message or "").lower()
        is_forbidden = any(
            tok in msg_low for tok in ("status code 403", "http 403", "403 forbidden", "forbidden")
        )
        count = self._provider_failures.get(key, 0) + 1
        self._provider_failures[key] = count
        if is_forbidden or count >= max(1, threshold):
            effective_cooldown = max(30.0, cooldown_seconds)
            self._provider_cooldown_until[key] = time.monotonic() + effective_cooldown
            log.warning(
                "Cooling down Lavalink HTTP bridge for %.0fs (%s); routing directly to FFmpeg with stream headers.",
                effective_cooldown,
                "upstream HTTP 403" if is_forbidden else f"{count} consecutive errors",
            )
            return True
        return False

    def record_http_bridge_success(self) -> None:
        self._provider_failures.pop("http_bridge", None)
        self._provider_cooldown_until.pop("http_bridge", None)

    def is_http_bridge_cooled_down(self) -> bool:
        return self.is_provider_cooled_down("http_bridge")

    def provider_cooldowns(self) -> dict[str, int]:
        now = time.monotonic()
        active: dict[str, int] = {}
        for key, until in list(self._provider_cooldown_until.items()):
            remaining = round(until - now)
            if remaining > 0:
                active[key] = remaining
            else:
                self._provider_cooldown_until.pop(key, None)
                self._provider_failures.pop(key, None)
        return active

    def supports_source(self, source_name: str) -> bool | None:
        """Return whether connected Lavalink nodes support a source, or None if unknown."""
        raw = (source_name or "").strip().lower()
        if not raw:
            return None
        aliases = {
            "yt": "youtube",
            "ytmusic": "youtube",
            "sc": "soundcloud",
            "apple_music": "applemusic",
            "direct": "http",
            "attachment": "http",
            "radio": "http",
        }
        canonical = aliases.get(raw, raw)
        metadata_sources = {"spotify", "applemusic", "deezer", "tidal"}
        nodes_with_meta = [n for n in self.connected_nodes if n.source_managers or n.plugins]
        if not nodes_with_meta:
            return None
        for node in nodes_with_meta:
            sources = {s.strip().lower() for s in node.source_managers}
            if canonical in sources:
                return True
            if canonical in metadata_sources and node.plugin_features().get("lavasrc"):
                return True
        return False

    def add_event_listener(self, cb: EventCallback) -> None:
        if cb not in self._event_callbacks:
            self._event_callbacks.append(cb)

    def add_player_update_listener(self, cb: PlayerUpdateCallback) -> None:
        if cb not in self._player_update_callbacks:
            self._player_update_callbacks.append(cb)

    async def start(self, user_id: int | str) -> None:
        if self._started or not self.specs:
            return
        self._started = True
        self.nodes = [
            LavalinkNode(
                spec,
                user_id=user_id,
                client_name=self.client_name,
                resume_timeout=self.resume_timeout,
                retry_amount=self.retry_amount,
                on_event=self._dispatch_event,
                on_player_update=self._dispatch_player_update,
                on_disconnect=self._handle_node_disconnect,
            )
            for spec in self.specs
        ]
        await asyncio.gather(*(node.start() for node in self.nodes))
        # Give primary nodes a brief window to complete ready handshake
        await asyncio.gather(*(node.wait_ready(timeout=4.0) for node in self.nodes))

    async def close(self) -> None:
        self._started = False
        if self.nodes:
            await asyncio.gather(*(node.close() for node in self.nodes), return_exceptions=True)
        self.nodes.clear()
        self._guild_nodes.clear()

    def set_draining(self, node_name: str, draining: bool = True) -> bool:
        """Mark a node as draining so new guilds route elsewhere before maintenance."""
        for node in self.nodes:
            if node.name == node_name:
                node.draining = bool(draining)
                log.info("Lavalink node %s draining=%s", node.name, node.draining)
                return True
        return False

    def get_node(self, node_name: str) -> LavalinkNode | None:
        for node in self.nodes:
            if node.name == node_name:
                return node
        return None

    async def reconnect_node(self, node_name: str) -> bool:
        """Force an immediate WebSocket reconnect on the named node."""
        node = self.get_node(node_name)
        if node is None:
            return False
        log.info("Operator requested reconnect for Lavalink node %s", node.name)
        await node.reconnect()
        return True

    def clear_provider_cooldown(self, provider: str | None = None) -> list[str]:
        """Clear a single native-source cooldown (or all active cooldowns)."""
        if provider is None or not provider.strip():
            cleared = sorted(
                set(self._provider_cooldown_until.keys()) | set(self._provider_failures.keys())
            )
            self._provider_cooldown_until.clear()
            self._provider_failures.clear()
            if cleared:
                log.info("Cleared Lavalink provider cooldowns: %s", ", ".join(cleared))
            return cleared
        key = provider.strip().lower()
        existed = key in self._provider_cooldown_until or key in self._provider_failures
        self._provider_cooldown_until.pop(key, None)
        self._provider_failures.pop(key, None)
        if existed:
            log.info("Cleared Lavalink provider cooldown for %s", key)
            return [key]
        return []

    def best_node(self, *, exclude: set[str] | None = None) -> LavalinkNode | None:
        excluded = exclude or set()
        candidates = [n for n in self.nodes if n.is_ready and n.name not in excluded]
        if not candidates:
            return None
        active = [n for n in candidates if not n.draining]
        pool = active if active else candidates
        return min(pool, key=lambda n: (n.stats.load_penalty(), n.stats.playing_players, n.name))

    def get_guild_node(self, guild_id: int, *, assign: bool = True) -> LavalinkNode | None:
        existing = self._guild_nodes.get(guild_id)
        if existing is not None and existing.is_ready:
            return existing
        if not assign:
            return existing
        chosen = self.best_node()
        if chosen is not None:
            self._guild_nodes[guild_id] = chosen
        return chosen

    def _state(self, guild_id: int) -> _CachedPlayerState:
        st = self._cached_players.get(guild_id)
        if st is None:
            st = _CachedPlayerState(guild_id=guild_id)
            self._cached_players[guild_id] = st
        return st

    @staticmethod
    def _state_speed(st: _CachedPlayerState) -> float:
        ts = st.filters.get("timescale") if isinstance(st.filters, dict) else None
        if isinstance(ts, dict):
            raw_speed = ts.get("speed")
            if (
                isinstance(raw_speed, (int, float))
                and not isinstance(raw_speed, bool)
                and math.isfinite(raw_speed)
                and raw_speed > 0
            ):
                return max(0.5, min(2.0, float(raw_speed)))
        return 1.0

    async def _dispatch_event(
        self, event_type: str, guild_id: int, payload: dict[str, Any]
    ) -> None:
        if event_type == "TrackEndEvent":
            st = self._cached_players.get(guild_id)
            if st is not None:
                reason = str(payload.get("reason") or "")
                if reason != "replaced":
                    payload_track = payload.get("track")
                    evt_encoded = (
                        str(payload_track.get("encoded") or "").strip()
                        if isinstance(payload_track, dict)
                        else ""
                    )
                    evt_info = (
                        payload_track.get("info") if isinstance(payload_track, dict) else None
                    )
                    evt_uri = (
                        str(evt_info.get("uri") or "").strip() if isinstance(evt_info, dict) else ""
                    )
                    matches_current = (
                        (not st.encoded_track and not st.identifier)
                        or (evt_encoded and st.encoded_track and evt_encoded == st.encoded_track)
                        or (evt_uri and st.identifier and evt_uri == st.identifier)
                        or (not evt_encoded and not evt_uri)
                    )
                    if matches_current:
                        st.encoded_track = None
                        st.identifier = None
                        st.position_ms = 0
        for cb in list(self._event_callbacks):
            await cb(event_type, guild_id, payload)

    async def _dispatch_player_update(self, guild_id: int, state: dict[str, Any]) -> None:
        st = self._state(guild_id)
        pos = state.get("position")
        if isinstance(pos, (int, float)):
            st.position_ms = max(0, int(pos))
        st.updated_at = time.monotonic()
        for cb in list(self._player_update_callbacks):
            await cb(guild_id, state)

    async def _migrate_guild(
        self,
        guild_id: int,
        source_node: LavalinkNode,
        replacement: LavalinkNode,
        *,
        count_failover: bool = True,
        destroy_source: bool = False,
    ) -> bool:
        self._guild_nodes[guild_id] = replacement
        if count_failover:
            self._failover_events += 1
        log.warning(
            "Migrating guild %s from Lavalink %s -> %s",
            guild_id,
            source_node.name,
            replacement.name,
        )
        st = self._cached_players.get(guild_id)
        if st is None or not (
            st.voice_token and st.voice_endpoint and st.voice_session_id and st.channel_id
        ):
            return True
        try:
            voice_payload = build_lavalink_voice_state_payload(
                token=st.voice_token,
                endpoint=st.voice_endpoint,
                session_id=st.voice_session_id,
                channel_id=st.channel_id,
            )
            has_track = bool(st.encoded_track or st.identifier)
            resume_pos = st.position_ms
            if has_track and not st.paused and st.updated_at > 0:
                resume_pos += int(
                    (time.monotonic() - st.updated_at) * 1000.0 * self._state_speed(st)
                )
            await replacement.update_player(
                guild_id,
                voice=voice_payload,
                encoded_track=st.encoded_track,
                identifier=st.identifier if not st.encoded_track else None,
                position_ms=resume_pos if has_track else None,
                volume=st.volume,
                paused=st.paused,
                filters=st.filters or None,
            )
            if destroy_source and source_node.is_ready:
                await source_node.destroy_player(guild_id)
            return True
        except Exception as exc:
            # Roll back pin if migration failed while source is still connected.
            if source_node.is_ready:
                self._guild_nodes[guild_id] = source_node
            log.warning(
                "Failed migrating guild %s to Lavalink %s: %s",
                guild_id,
                replacement.name,
                exc,
            )
            return False

    async def migrate_node_guilds(
        self, node_name: str, *, mark_draining: bool = False
    ) -> dict[str, Any]:
        """Move all guilds pinned to node_name onto healthy non-draining peers."""
        source = self.get_node(node_name)
        if source is None:
            return {
                "ok": False,
                "error": "node_not_found",
                "node": node_name,
                "migrated": 0,
                "skipped": 0,
                "failed": 0,
                "targets": [],
            }
        if mark_draining:
            source.draining = True
            log.info("Lavalink node %s draining=True", source.name)

        affected = [gid for gid, node in list(self._guild_nodes.items()) if node is source]
        if not affected:
            return {
                "ok": True,
                "node": source.name,
                "migrated": 0,
                "skipped": 0,
                "failed": 0,
                "targets": [],
            }

        migrated = 0
        skipped = 0
        failed = 0
        targets: set[str] = set()
        for guild_id in affected:
            replacement = self.best_node(exclude={source.name})
            if replacement is None:
                skipped += 1
                continue
            ok = await self._migrate_guild(
                guild_id,
                source,
                replacement,
                count_failover=False,
                destroy_source=True,
            )
            if ok:
                migrated += 1
                targets.add(replacement.name)
            else:
                failed += 1

        return {
            "ok": failed == 0 and skipped == 0,
            "node": source.name,
            "migrated": migrated,
            "skipped": skipped,
            "failed": failed,
            "targets": sorted(targets),
        }

    async def _handle_node_disconnect(self, dead_node: LavalinkNode) -> None:
        affected = [gid for gid, node in list(self._guild_nodes.items()) if node is dead_node]
        if not affected:
            return
        for guild_id in affected:
            replacement = self.best_node(exclude={dead_node.name})
            if replacement is None:
                continue
            await self._migrate_guild(
                guild_id,
                dead_node,
                replacement,
                count_failover=True,
                destroy_source=False,
            )

    async def load_tracks(
        self,
        query: str,
        *,
        default_source: str = "youtube",
    ) -> LavalinkLoadResult:
        candidates = sorted(
            self.connected_nodes,
            key=lambda n: (n.stats.load_penalty(), n.name),
        )
        if not candidates:
            raise LavalinkNodeUnavailableError("No connected Lavalink nodes available.")

        identifier = normalize_lavalink_query(query, default_source=default_source)
        if not identifier:
            raise TrackNotFoundError("Query cannot be empty.")

        last_err: Exception | None = None
        for node in candidates:
            try:
                return await node.load_tracks(identifier)
            except Exception as exc:
                last_err = exc
                log.debug("Lavalink load_tracks failed on %s: %s", node.name, exc)

        raise ProviderTemporaryError(f"All Lavalink nodes failed to load tracks: {last_err}")

    async def update_voice(
        self,
        guild_id: int,
        *,
        token: str,
        endpoint: str,
        session_id: str,
        channel_id: int | str,
    ) -> None:
        st = self._state(guild_id)
        st.voice_token = token
        st.voice_endpoint = endpoint
        st.voice_session_id = session_id
        st.channel_id = int(channel_id)
        voice_payload = build_lavalink_voice_state_payload(
            token=token,
            endpoint=endpoint,
            session_id=session_id,
            channel_id=channel_id,
        )
        node = self.get_guild_node(guild_id)
        if node is None:
            raise LavalinkNodeUnavailableError(
                "No connected Lavalink node available for voice dispatch."
            )
        await node.update_player(guild_id, voice=voice_payload)

    async def play_track(
        self,
        guild_id: int,
        *,
        encoded_track: str | None = None,
        identifier: str | None = None,
        start_seconds: float = 0.0,
        volume: int = 80,
        filters: dict[str, Any] | None = None,
        paused: bool = False,
    ) -> dict[str, Any]:
        node = self.get_guild_node(guild_id)
        if node is None:
            raise LavalinkNodeUnavailableError("No connected Lavalink node available for playback.")
        st = self._state(guild_id)
        st.encoded_track = encoded_track
        st.identifier = identifier
        st.position_ms = max(0, round(start_seconds * 1000.0))
        st.updated_at = time.monotonic()
        st.volume = max(0, min(200, int(volume)))
        st.paused = paused
        if filters is not None:
            st.filters = dict(filters)
        return await node.update_player(
            guild_id,
            encoded_track=encoded_track,
            identifier=identifier if encoded_track is None else None,
            position_ms=st.position_ms,
            volume=st.volume,
            paused=paused,
            filters=filters if filters is not None else {},
            no_replace=False,
        )

    async def set_paused(self, guild_id: int, paused: bool) -> None:
        st = self._state(guild_id)
        if (st.encoded_track or st.identifier) and not st.paused and paused and st.updated_at > 0:
            st.position_ms += int(
                (time.monotonic() - st.updated_at) * 1000.0 * self._state_speed(st)
            )
        st.paused = paused
        st.updated_at = time.monotonic()
        node = self.get_guild_node(guild_id, assign=False)
        if node is not None and node.is_ready:
            await node.update_player(guild_id, paused=paused)

    async def seek(self, guild_id: int, position_seconds: float) -> float:
        pos_ms = max(0, round(position_seconds * 1000.0))
        st = self._state(guild_id)
        st.position_ms = pos_ms
        st.updated_at = time.monotonic()
        node = self.get_guild_node(guild_id, assign=False)
        if node is not None and node.is_ready:
            await node.update_player(guild_id, position_ms=pos_ms)
        return pos_ms / 1000.0

    async def set_volume(self, guild_id: int, volume: int) -> int:
        clamped = max(0, min(200, int(volume)))
        st = self._state(guild_id)
        st.volume = clamped
        node = self.get_guild_node(guild_id, assign=False)
        if node is not None and node.is_ready:
            await node.update_player(guild_id, volume=clamped)
        return clamped

    async def set_filters(self, guild_id: int, filters: dict[str, Any]) -> None:
        st = self._state(guild_id)
        st.filters = dict(filters)
        node = self.get_guild_node(guild_id, assign=False)
        if node is not None and node.is_ready:
            await node.update_player(guild_id, filters=filters)

    async def stop_player(self, guild_id: int) -> None:
        st = self._cached_players.get(guild_id)
        if st is not None:
            st.encoded_track = None
            st.identifier = None
            st.position_ms = 0
            st.paused = False
        node = self.get_guild_node(guild_id, assign=False)
        if node is not None and node.is_ready:
            await node.update_player(guild_id, clear_track=True)

    async def destroy_player(self, guild_id: int) -> None:
        node = self._guild_nodes.pop(guild_id, None)
        self._cached_players.pop(guild_id, None)
        if node is not None and node.is_ready:
            await node.destroy_player(guild_id)

    async def fetch_player(self, guild_id: int) -> dict[str, Any] | None:
        node = self.get_guild_node(guild_id, assign=False)
        if node is None or not node.is_ready:
            return None
        return await node.fetch_player(guild_id)

    def cached_player_state(self, guild_id: int) -> dict[str, Any] | None:
        """Return a read-only snapshot of the cached Lavalink player state for a guild."""
        st = self._cached_players.get(guild_id)
        if st is None:
            return None
        return {
            "encoded_track": st.encoded_track,
            "identifier": st.identifier,
            "position_ms": st.position_ms,
            "paused": st.paused,
            "updated_at": st.updated_at,
        }

    def position_seconds(self, guild_id: int) -> float:
        st = self._cached_players.get(guild_id)
        if st is None:
            return 0.0
        pos_ms = st.position_ms
        if (st.encoded_track or st.identifier) and not st.paused and st.updated_at > 0:
            pos_ms += int((time.monotonic() - st.updated_at) * 1000.0 * self._state_speed(st))
        return max(0.0, pos_ms / 1000.0)

    def health(self) -> BackendHealth:
        total = len(self.specs)
        ready = len(self.connected_nodes)
        if total == 0:
            return BackendHealth(
                backend="lavalink",
                healthy=False,
                detail="No Lavalink nodes configured (set SZECKBOT_LAVALINK_NODES).",
                node_count=0,
                healthy_nodes=0,
            )
        if ready == 0:
            return BackendHealth(
                backend="lavalink",
                healthy=False,
                detail=f"0/{total} Lavalink node(s) connected.",
                node_count=total,
                healthy_nodes=0,
            )
        return BackendHealth(
            backend="lavalink",
            healthy=True,
            detail=f"{ready}/{total} Lavalink node(s) ready.",
            node_count=total,
            healthy_nodes=ready,
        )

    def stats(self) -> BackendStats:
        per_node = {n.name: n.stats.playing_players for n in self.nodes}
        total_players = sum(per_node.values())
        avg_cpu = (
            round(
                sum(n.stats.lavalink_load for n in self.connected_nodes)
                / len(self.connected_nodes),
                4,
            )
            if self.connected_nodes
            else None
        )
        total_mem = (
            round(sum(n.stats.memory_used_mb for n in self.connected_nodes), 1)
            if self.connected_nodes
            else None
        )
        return BackendStats(
            backend="lavalink",
            active_players=total_players,
            total_nodes=len(self.specs),
            players_per_node=per_node,
            failover_events=self._failover_events,
            memory_mb=total_mem,
            cpu_load=avg_cpu,
        )

    def snapshot(self) -> dict[str, Any]:
        h = self.health()
        assigned_counts: dict[str, int] = {}
        for pinned_node in self._guild_nodes.values():
            assigned_counts[pinned_node.name] = assigned_counts.get(pinned_node.name, 0) + 1
        nodes_payload = (
            [{**n.snapshot(), "assignedGuilds": assigned_counts.get(n.name, 0)} for n in self.nodes]
            if self.nodes
            else [
                {
                    "name": s.name,
                    "uri": s.uri,
                    "connected": False,
                    "draining": False,
                    "resumed": False,
                    "version": None,
                    "pingMs": None,
                    "players": 0,
                    "playingPlayers": 0,
                    "assignedGuilds": 0,
                    "lastError": "Not started",
                }
                for s in self.specs
            ]
        )
        return {
            "configured": self.configured,
            "available": self.available,
            "healthy": h.healthy,
            "detail": h.detail,
            "nodeCount": h.node_count,
            "healthyNodes": h.healthy_nodes,
            "failoverEvents": self._failover_events,
            "providerCooldowns": self.provider_cooldowns(),
            "nodes": nodes_payload,
        }


if discord is not None:  # pragma: no cover - requires discord.py runtime

    class LavalinkVoiceClient(discord.VoiceProtocol):
        """discord.py VoiceProtocol forwarding DAVE-compatible voice credentials to Lavalink v4.2+."""

        def __init__(self, client: Any, channel: Any) -> None:
            super().__init__(client, channel)
            self.guild = channel.guild
            self.channel = channel
            self._connected = False
            self._session_id: str | None = None
            self._token: str | None = None
            self._endpoint: str | None = None
            self._dispatch_ready = asyncio.Event()
            self._dispatch_lock = asyncio.Lock()

        def _lavalink(self) -> LavalinkManager | None:
            return getattr(self.client, "lavalink", None)

        def is_connected(self) -> bool:
            return self._connected

        def is_playing(self) -> bool:
            manager = self._lavalink()
            if manager is None:
                return False
            st = manager.cached_player_state(self.guild.id)
            return bool(
                st and (st.get("encoded_track") or st.get("identifier")) and not st.get("paused")
            )

        def is_paused(self) -> bool:
            manager = self._lavalink()
            if manager is None:
                return False
            st = manager.cached_player_state(self.guild.id)
            return bool(
                st and (st.get("encoded_track") or st.get("identifier")) and st.get("paused")
            )

        async def _try_dispatch_voice(self) -> None:
            async with self._dispatch_lock:
                manager = self._lavalink()
                if (
                    manager is None
                    or not self._token
                    or not self._endpoint
                    or not self._session_id
                    or self.channel is None
                ):
                    return
                channel_id = getattr(self.channel, "id", None)
                if channel_id is None:
                    return
                try:
                    await manager.update_voice(
                        self.guild.id,
                        token=self._token,
                        endpoint=self._endpoint,
                        session_id=self._session_id,
                        channel_id=channel_id,
                    )
                except Exception as exc:
                    self._connected = False
                    log.warning(
                        "Failed to dispatch Lavalink voice update for guild %s: %s",
                        self.guild.id,
                        exc,
                        extra={"guild_id": self.guild.id},
                    )
                    return
                self._connected = True
                self._dispatch_ready.set()

        async def on_voice_state_update(self, data: dict[str, Any]) -> None:  # type: ignore[override]
            channel_id = data.get("channel_id")
            if channel_id is None:
                self._connected = False
                self._session_id = None
                self._dispatch_ready.clear()
                manager = self._lavalink()
                if manager is not None:
                    await manager.destroy_player(self.guild.id)
                return
            self._session_id = data.get("session_id")
            ch = self.guild.get_channel(int(channel_id))
            if ch is not None:
                self.channel = ch
            await self._try_dispatch_voice()

        async def on_voice_server_update(self, data: dict[str, Any]) -> None:  # type: ignore[override]
            self._token = data.get("token")
            endpoint = data.get("endpoint")
            self._endpoint = endpoint
            if not endpoint:
                # Discord briefly sends endpoint=null during voice region handoffs.
                self._connected = False
                self._dispatch_ready.clear()
                return
            await self._try_dispatch_voice()

        async def connect(
            self,
            *,
            timeout: float,  # noqa: ASYNC109
            reconnect: bool,
            self_deaf: bool = True,
            self_mute: bool = False,
        ) -> None:
            del reconnect
            self._dispatch_ready.clear()
            await self.guild.change_voice_state(
                channel=self.channel,
                self_deaf=self_deaf,
                self_mute=self_mute,
            )
            try:
                await asyncio.wait_for(self._dispatch_ready.wait(), timeout=timeout)
            except TimeoutError:
                log.warning(
                    "Timed out waiting for Lavalink voice handshake in guild %s",
                    self.guild.id,
                )

        async def move_to(self, channel: Any) -> None:
            self.channel = channel
            self._dispatch_ready.clear()
            await self.guild.change_voice_state(channel=channel, self_deaf=True)
            if self._token and self._endpoint and self._session_id:
                await self._try_dispatch_voice()

        async def disconnect(self, *, force: bool = False) -> None:
            del force
            self._connected = False
            self._dispatch_ready.clear()
            with contextlib.suppress(Exception):
                await self.guild.change_voice_state(channel=None)
            manager = self._lavalink()
            if manager is not None:
                await manager.destroy_player(self.guild.id)
            self.cleanup()

else:  # pragma: no cover

    class LavalinkVoiceClient:  # type: ignore[no-redef]
        """Placeholder when discord.py is unavailable in headless test environments."""

        def __init__(self, *args: Any, **kwargs: Any) -> None:
            raise RuntimeError("discord.py is required to instantiate LavalinkVoiceClient.")
