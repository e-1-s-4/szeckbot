"""REST API route handlers for Szeckbot Web Dashboard and Discord Activity."""

from __future__ import annotations

import asyncio
import hmac
import html
import ipaddress
import json
import logging
import re
import time
from collections import OrderedDict
from typing import TYPE_CHECKING, Any, cast
from urllib.parse import urljoin

import aiohttp
import discord
from aiohttp import web

from szeckbot.audio.filters import (
    FILTER_PRESETS,
    FilterProfile,
    clamp_extended_values,
    clamp_filter_values,
    normalize_eq_bands,
)
from szeckbot.audio.queue import LoopMode, QueuedTrack
from szeckbot.audio.state import PlayerState
from szeckbot.db.repositories import TrackInput
from szeckbot.orchestra import OrchestraBusyError
from szeckbot.providers.metadata_resolver import is_metadata_only_url
from szeckbot.providers.models import PlaylistResolution, ProviderError
from szeckbot.providers.radio_provider import CURATED_STATIONS
from szeckbot.providers.resolver import is_http_url
from szeckbot.providers.smart_dj import plan_smart_dj
from szeckbot.providers.spotify import SpotifyAPIError
from szeckbot.security.moderation import (
    check_blocked_content,
    log_audit_event,
)
from szeckbot.security.oauth_state import verify_oauth_state
from szeckbot.security.ssrf import (
    SSRFError,
    _verify_response_peer_ip,
    safe_fetch_bytes,
    validate_http_url_async,
)
from szeckbot.utils.permissions import (
    can_control_track,
    compute_vote_skip_threshold,
    is_bot_owner_async,
    is_dj_or_admin,
    prune_vote_skips,
)
from szeckbot.web.auth import (
    OAUTH_STATE_COOKIE_NAME,
    SESSION_COOKIE_NAME,
    SessionManager,
    UserGuildClaim,
    WebSession,
    authorize_guild_member_async,
    build_discord_authorize_url,
    exchange_discord_oauth_code,
    is_origin_allowed,
    resolve_guild_member,
    resolve_member_role,
)
from szeckbot.web.route_helpers import (
    _client_ip,
    _extract_token,
    _json_body,
    _parse_int_param,
    _safe_float,
    _safe_int,
)
from szeckbot.web.routes_lavalink import LavalinkRoutesMixin
from szeckbot.web.routes_settings_quiz import SettingsQuizRoutesMixin
from szeckbot.web.ws import (
    WebSocketHub,
    is_browser_playable,
    serialize_player_state,
    serialize_track,
)

if TYPE_CHECKING:
    from szeckbot.bot import Szeckbot

logger = logging.getLogger(__name__)

_MAX_STREAMS_PER_USER = 4
_ARTWORK_MAX_BYTES = 5 * 1024 * 1024
_ARTWORK_CACHE_MAX_BYTES = 2 * 1024 * 1024
_ARTWORK_CACHE_MAX_ENTRIES = 64
_ARTWORK_CACHE_TTL_SECONDS = 600.0
_ALLOWED_ARTWORK_TYPES = frozenset(
    {"image/jpeg", "image/png", "image/webp", "image/gif", "image/avif"}
)


def _bot_index_param(request: web.Request, body: dict[str, Any] | None = None) -> int:
    raw: Any = request.query.get("bot_index")
    if raw is None and body is not None:
        raw = body.get("botIndex", body.get("bot_index"))
    if raw is None or isinstance(raw, (bool, float)):
        return 0
    try:
        idx = int(raw)
        return max(0, min(9, idx))
    except (TypeError, ValueError):
        return 0


class ApiRouter(LavalinkRoutesMixin, SettingsQuizRoutesMixin):
    """Binds authenticated REST endpoints to an aiohttp.web Application."""

    def __init__(self, bot: Szeckbot, sessions: SessionManager, ws_hub: WebSocketHub) -> None:
        self.bot = bot
        self.sessions = sessions
        self.ws_hub = ws_hub
        self._active_streams: dict[int, int] = {}
        self._artwork_cache: OrderedDict[str, tuple[float, str, bytes]] = OrderedDict()
        self._used_spotify_states: OrderedDict[str, float] = OrderedDict()
        self._used_lastfm_states: OrderedDict[str, float] = OrderedDict()

    def _allowed_origin(self, origin: str) -> bool:
        clean = origin.strip().rstrip("/")
        if not clean:
            return True
        allowed = {
            "http://localhost:3000",
            "http://127.0.0.1:3000",
            self.bot.config.public_url.rstrip("/"),
            *(o.rstrip("/") for o in self.bot.config.cors_origins if o.strip()),
        }
        web_port = getattr(self.bot.config, "web_port", None)
        if isinstance(web_port, int) and not isinstance(web_port, bool) and 1 <= web_port <= 65535:
            allowed.add(f"http://localhost:{web_port}")
            allowed.add(f"http://127.0.0.1:{web_port}")
        return is_origin_allowed(
            clean, allowed, has_client_id=bool(self.bot.config.discord_client_id)
        )

    def _default_search_source_for_guild(self, settings: Any) -> str:
        preferred = str(getattr(self.bot.config, "default_search_source", "youtube") or "youtube")
        if getattr(self.bot.config, "disable_youtube", False) and preferred == "youtube":
            preferred = "soundcloud"
        registry = getattr(self.bot, "provider_registry", None)
        if registry is None:
            return (
                preferred
                if preferred in {"youtube", "soundcloud", "bandcamp", "radio"}
                else "youtube"
            )
        enabled_csv = str(getattr(settings, "enabled_sources", "") or "")
        disabled_csv = str(getattr(settings, "disabled_sources", "") or "")
        for cand in (preferred, "soundcloud", "youtube", "bandcamp", "radio"):
            if registry.is_source_allowed(
                cand, enabled_sources_csv=enabled_csv, disabled_sources_csv=disabled_csv
            ):
                return cand
        return preferred

    def register(self, app: web.Application) -> None:
        app.router.add_get("/live", self.live_probe)
        app.router.add_get("/health", self.health)
        app.router.add_get("/ready", self.ready_probe)
        app.router.add_get("/metrics", self.metrics_exposition)
        app.router.add_get("/api/health", self.health)
        app.router.add_get("/api/now-playing", self.public_now_playing)
        app.router.add_get("/api/top-songs", self.public_top_songs)
        app.router.add_get("/api/top-requesters", self.public_top_requesters)
        app.router.add_get("/api/artwork", self.artwork_proxy)
        app.router.add_get("/api/auth/login", self.auth_login)
        app.router.add_get("/api/auth/callback", self.auth_callback)
        app.router.add_post("/api/auth/logout", self.auth_logout)
        app.router.add_get("/api/auth/me", self.auth_me)
        app.router.add_post("/api/auth/activity", self.auth_activity)
        app.router.add_get("/api/auth/spotify/callback", self.auth_spotify_callback)
        app.router.add_get("/api/auth/lastfm/callback", self.auth_lastfm_callback)

        app.router.add_get("/api/guilds", self.list_guilds)
        app.router.add_get("/api/guilds/{guild_id}/players", self.guild_players)
        app.router.add_get("/api/guilds/{guild_id}/state", self.guild_state)
        app.router.add_get("/api/guilds/{guild_id}/stream", self.guild_stream)
        app.router.add_get("/api/guilds/{guild_id}/search", self.guild_search)
        app.router.add_get("/api/guilds/{guild_id}/lyrics", self.guild_lyrics)

        app.router.add_post("/api/guilds/{guild_id}/play", self.guild_play)
        app.router.add_post("/api/guilds/{guild_id}/player/pause", self.player_pause)
        app.router.add_post("/api/guilds/{guild_id}/player/resume", self.player_resume)
        app.router.add_post("/api/guilds/{guild_id}/player/skip", self.player_skip)
        app.router.add_post("/api/guilds/{guild_id}/player/previous", self.player_previous)
        app.router.add_post("/api/guilds/{guild_id}/player/stop", self.player_stop)
        app.router.add_post("/api/guilds/{guild_id}/player/seek", self.player_seek)
        app.router.add_post("/api/guilds/{guild_id}/player/volume", self.player_volume)
        app.router.add_post("/api/guilds/{guild_id}/player/loop", self.player_loop)
        app.router.add_post("/api/guilds/{guild_id}/player/autoplay", self.player_autoplay)
        app.router.add_post("/api/guilds/{guild_id}/player/dislike", self.player_dislike)
        app.router.add_get("/api/guilds/{guild_id}/autoplay/dislikes", self.autoplay_dislikes_list)
        app.router.add_delete(
            "/api/guilds/{guild_id}/autoplay/dislikes", self.autoplay_dislikes_remove
        )
        app.router.add_post("/api/guilds/{guild_id}/player/filter", self.player_filter)

        app.router.add_post("/api/guilds/{guild_id}/queue/reorder", self.queue_reorder)
        app.router.add_post("/api/guilds/{guild_id}/queue/jump", self.queue_jump)
        app.router.add_post("/api/guilds/{guild_id}/queue/vote", self.queue_vote)
        app.router.add_post("/api/guilds/{guild_id}/queue/shuffle", self.queue_shuffle)
        app.router.add_post("/api/guilds/{guild_id}/queue/reverse", self.queue_reverse)
        app.router.add_post("/api/guilds/{guild_id}/queue/dedupe", self.queue_dedupe)
        app.router.add_post("/api/guilds/{guild_id}/queue/bulk", self.queue_bulk)
        app.router.add_post("/api/guilds/{guild_id}/queue/undo", self.queue_undo)
        app.router.add_post("/api/guilds/{guild_id}/queue/clear", self.queue_clear)
        app.router.add_delete("/api/guilds/{guild_id}/queue/{pos}", self.queue_remove)

        app.router.add_get("/api/guilds/{guild_id}/stats", self.guild_stats)

        app.router.add_get("/api/guilds/{guild_id}/playlists", self.playlists_list)
        app.router.add_post("/api/guilds/{guild_id}/playlists", self.playlists_create)
        app.router.add_post("/api/guilds/{guild_id}/playlists/clone", self.playlists_clone)
        app.router.add_post("/api/guilds/{guild_id}/playlists/import", self.playlists_import)
        app.router.add_get("/api/guilds/{guild_id}/playlists/{name}", self.playlists_detail)
        app.router.add_get("/api/guilds/{guild_id}/playlists/{name}/export", self.playlists_export)
        app.router.add_patch("/api/guilds/{guild_id}/playlists/{name}", self.playlists_update)
        app.router.add_post("/api/guilds/{guild_id}/playlists/{name}/play", self.playlists_play)
        app.router.add_post("/api/guilds/{guild_id}/playlists/{name}/share", self.playlists_share)
        app.router.add_post(
            "/api/guilds/{guild_id}/playlists/{name}/items", self.playlists_add_item
        )
        app.router.add_post(
            "/api/guilds/{guild_id}/playlists/{name}/items/reorder", self.playlists_reorder_item
        )
        app.router.add_delete(
            "/api/guilds/{guild_id}/playlists/{name}/items/{pos}", self.playlists_remove_item
        )
        app.router.add_delete("/api/guilds/{guild_id}/playlists/{name}", self.playlists_delete)

        app.router.add_get("/api/favorites", self.favorites_list)
        app.router.add_post("/api/favorites/toggle", self.favorites_toggle)
        app.router.add_post("/api/guilds/{guild_id}/favorites/play", self.favorites_play)

        app.router.add_get("/api/filter-presets", self.filter_presets_list)
        app.router.add_post("/api/filter-presets", self.filter_presets_save)
        app.router.add_delete("/api/filter-presets/{name}", self.filter_presets_delete)

        app.router.add_get("/api/guilds/{guild_id}/quiz", self.quiz_get)
        app.router.add_post("/api/guilds/{guild_id}/quiz/start", self.quiz_start)
        app.router.add_post("/api/guilds/{guild_id}/quiz/answer", self.quiz_answer)

        app.router.add_get("/api/sources", self.sources_list)
        app.router.add_get("/api/radio/stations", self.radio_stations_list)
        app.router.add_get("/api/lavalink", self.lavalink_status)
        app.router.add_post("/api/lavalink/nodes/{node_name}/drain", self.lavalink_drain)
        app.router.add_post("/api/lavalink/nodes/{node_name}/migrate", self.lavalink_migrate)
        app.router.add_post("/api/lavalink/nodes/{node_name}/reconnect", self.lavalink_reconnect)
        app.router.add_post("/api/lavalink/cooldowns/clear", self.lavalink_clear_cooldowns)
        app.router.add_get("/api/guilds/{guild_id}/settings", self.settings_get)
        app.router.add_patch("/api/guilds/{guild_id}/settings", self.settings_patch)
        app.router.add_post("/api/guilds/{guild_id}/dj", self.guild_dj)

    async def artwork_proxy(self, request: web.Request) -> web.Response:
        """Authenticated SSRF-safe image proxy so external album art renders under Discord Activity CSP."""
        _ = self._require_session(request)
        raw_url = (request.query.get("url") or "").strip()
        if not raw_url:
            return web.json_response({"error": "Missing url query parameter."}, status=400)

        try:
            validated_url = await validate_http_url_async(raw_url)
        except SSRFError as exc:
            return web.json_response({"error": str(exc)}, status=403)

        now = time.monotonic()
        cached = self._artwork_cache.get(validated_url)
        if cached is not None:
            expires_at, cached_ctype, cached_bytes = cached
            if expires_at > now:
                self._artwork_cache.move_to_end(validated_url)
                return web.Response(
                    body=cached_bytes,
                    content_type=cached_ctype,
                    headers={
                        "Cache-Control": "private, max-age=600",
                        "Content-Disposition": "inline",
                        "X-Content-Type-Options": "nosniff",
                    },
                )
            self._artwork_cache.pop(validated_url, None)

        try:
            status, resp_headers, body = await safe_fetch_bytes(
                self.bot.http_session,
                validated_url,
                headers={
                    "Accept": "image/avif,image/webp,image/png,image/jpeg,image/gif,*/*;q=0.5"
                },
                timeout_seconds=8.0,
                max_bytes=_ARTWORK_MAX_BYTES,
                max_redirects=4,
            )
        except SSRFError as exc:
            return web.json_response({"error": str(exc)}, status=403)
        except ValueError as exc:
            return web.json_response({"error": str(exc)}, status=502)
        except Exception:
            return web.json_response({"error": "Could not fetch artwork."}, status=502)

        if status >= 400 or not body:
            return web.json_response(
                {"error": f"Upstream artwork returned HTTP {status}."},
                status=502,
            )

        lowered_headers = {k.lower(): v for k, v in resp_headers.items()}
        content_type = lowered_headers.get("content-type", "").split(";")[0].strip().lower()
        if content_type == "image/jpg":
            content_type = "image/jpeg"
        if content_type not in _ALLOWED_ARTWORK_TYPES:
            return web.json_response(
                {"error": "Unsupported artwork media type."},
                status=415,
            )

        if len(body) <= _ARTWORK_CACHE_MAX_BYTES:
            self._artwork_cache[validated_url] = (
                now + _ARTWORK_CACHE_TTL_SECONDS,
                content_type,
                body,
            )
            self._artwork_cache.move_to_end(validated_url)
            while len(self._artwork_cache) > _ARTWORK_CACHE_MAX_ENTRIES:
                self._artwork_cache.popitem(last=False)

        return web.Response(
            body=body,
            content_type=content_type,
            headers={
                "Cache-Control": "private, max-age=600",
                "Content-Disposition": "inline",
                "X-Content-Type-Options": "nosniff",
            },
        )

    async def sources_list(self, request: web.Request) -> web.Response:
        _ = self._require_session(request)
        return web.json_response({"sources": self.bot.provider_registry.health_snapshot()})

    def _check_limit(self, key: str, *, limit: int, window: float) -> None:
        allowed, retry = self.sessions.rate_limiter.check(key, limit=limit, window_seconds=window)
        if not allowed:
            raise web.HTTPTooManyRequests(
                text=json.dumps({"error": "rate_limited", "retryAfter": round(retry, 1)}),
                content_type="application/json",
                headers={"Retry-After": str(max(1, int(retry)))},
            )

    def _require_session(self, request: web.Request, *, mutation: bool = False) -> WebSession:
        token, is_bearer = _extract_token(request)
        sess = self.sessions.get_session_from_token(token)
        if sess is None:
            raise web.HTTPUnauthorized(
                text=json.dumps({"error": "Authentication required."}),
                content_type="application/json",
            )
        if mutation and not is_bearer:
            origin = request.headers.get("Origin", "").strip()
            if origin and not self._allowed_origin(origin):
                raise web.HTTPForbidden(
                    text=json.dumps({"error": "Cross-origin mutation denied."}),
                    content_type="application/json",
                )
            csrf = request.headers.get("X-CSRF-Token", "").strip()
            if not csrf or not hmac.compare_digest(csrf, sess.csrf_token):
                raise web.HTTPForbidden(
                    text=json.dumps({"error": "Invalid or missing CSRF token."}),
                    content_type="application/json",
                )
        ip = _client_ip(request)
        self._check_limit(
            f"{'m' if mutation else 'r'}:{sess.user_id}:{ip}",
            limit=40 if mutation else 90,
            window=15.0,
        )
        return sess

    def _oauth_redirect_uri(self) -> str:
        return f"{self.bot.config.public_url}/api/bot/auth/callback"

    async def _require_loopback_or_owner(self, request: web.Request) -> None:
        """Allow direct local Prometheus scraping on loopback; remote callers must be the bot owner."""
        remote = (request.remote or "").strip().lower()
        forwarded = any(
            request.headers.get(h)
            for h in ("X-Forwarded-For", "X-Real-IP", "Forwarded", "X-Szeckbot-Proxy-Token")
        )
        if remote in {"127.0.0.1", "::1", "::ffff:127.0.0.1"} and not forwarded:
            return
        sess = self._require_session(request)
        if not await is_bot_owner_async(self.bot, sess.user_id):
            raise web.HTTPForbidden(
                text=json.dumps(
                    {"error": "Bot application owner permission required for metrics."}
                ),
                content_type="application/json",
            )

    async def _authorized_claim_guild_ids(
        self, sess: WebSession, candidate_ids: set[int]
    ) -> set[int]:
        """Intersect OAuth guild claims with live membership for this session."""
        claimed = set(sess.guilds)
        if sess.bound_guild_id is not None:
            claimed &= {sess.bound_guild_id}
        authorized: set[int] = set()
        get_guild = getattr(self.bot, "get_guild", None)
        if not callable(get_guild):
            return authorized
        for gid in candidate_ids & claimed:
            guild = get_guild(gid)
            if guild is None:
                continue
            member = await resolve_guild_member(guild, sess.user_id)
            if member is not None:
                authorized.add(gid)
        return authorized

    async def live_probe(self, request: web.Request) -> web.Response:
        return web.json_response({"ok": True, "status": "alive"})

    async def ready_probe(self, request: web.Request) -> web.Response:
        ready = bool(self.bot.is_ready())
        db_ok = True
        db = getattr(self.bot, "db", None)
        conn = getattr(db, "conn", None) if db is not None else None
        if conn is not None:
            try:
                cur = await conn.execute("SELECT 1")
                await cur.fetchone()
            except Exception:
                db_ok = False
        ll = getattr(self.bot, "lavalink", None)
        lavalink_healthy: bool | None = None
        if ll is not None and getattr(ll, "configured", False):
            try:
                snap = ll.snapshot()
                lavalink_healthy = bool(snap.get("healthy", False))
            except Exception:
                lavalink_healthy = False
        started = time.perf_counter()
        await asyncio.sleep(0)
        loop_lag_ms = round(max(0.0, (time.perf_counter() - started) * 1000.0), 2)
        overall_ok = ready and db_ok
        payload: dict[str, Any] = {
            "ok": overall_ok,
            "status": "ready" if overall_ok else ("db_unhealthy" if not db_ok else "starting"),
            "dbOk": db_ok,
            "loopLagMs": loop_lag_ms,
        }
        if lavalink_healthy is not None:
            payload["lavalinkHealthy"] = lavalink_healthy
        return web.json_response(payload, status=200 if overall_ok else 503)

    async def metrics_exposition(self, request: web.Request) -> web.Response:
        await self._require_loopback_or_owner(request)
        metrics = getattr(self.bot, "metrics", None)
        players_mgr = getattr(self.bot, "players", None)
        active_players = 0
        if players_mgr is not None and callable(getattr(players_mgr, "active_count", None)):
            active_players = int(players_mgr.active_count())
        elif players_mgr is not None and callable(getattr(players_mgr, "all_players", None)):
            active_players = len(players_mgr.all_players())
        started_at = getattr(self.bot, "started_at", None)
        uptime_s = (
            round(max(0.0, time.monotonic() - float(started_at)), 1)
            if isinstance(started_at, (int, float))
            else 0.0
        )
        from szeckbot.audio.ffmpeg import active_ffmpeg_count

        lines = [
            "# HELP szeckbot_ready Whether the Discord bot gateway is ready (1 or 0).",
            "# TYPE szeckbot_ready gauge",
            f"szeckbot_ready {1 if self.bot.is_ready() else 0}",
            "# HELP szeckbot_active_players Active guild players.",
            "# TYPE szeckbot_active_players gauge",
            f"szeckbot_active_players {active_players}",
            "# HELP szeckbot_active_ffmpeg Active FFmpeg subprocesses.",
            "# TYPE szeckbot_active_ffmpeg gauge",
            f"szeckbot_active_ffmpeg {active_ffmpeg_count()}",
            "# HELP szeckbot_uptime_seconds Process uptime in seconds.",
            "# TYPE szeckbot_uptime_seconds gauge",
            f"szeckbot_uptime_seconds {uptime_s}",
            "# HELP szeckbot_tracks_played_total Total tracks played since start.",
            "# TYPE szeckbot_tracks_played_total counter",
            f"szeckbot_tracks_played_total {int(getattr(metrics, 'tracks_played', 0) or 0)}",
            "# HELP szeckbot_extraction_failures_total Extraction failures since start.",
            "# TYPE szeckbot_extraction_failures_total counter",
            f"szeckbot_extraction_failures_total {int(getattr(metrics, 'extraction_failures', 0) or 0)}",
            "# HELP szeckbot_playback_failures_total Playback failures since start.",
            "# TYPE szeckbot_playback_failures_total counter",
            f"szeckbot_playback_failures_total {int(getattr(metrics, 'playback_failures', 0) or 0)}",
            "# HELP szeckbot_ffmpeg_failures_total FFmpeg playback failures since start.",
            "# TYPE szeckbot_ffmpeg_failures_total counter",
            f"szeckbot_ffmpeg_failures_total {int(getattr(metrics, 'ffmpeg_failures', 0) or 0)}",
            "# HELP szeckbot_voice_connection_failures_total Voice connection failures since start.",
            "# TYPE szeckbot_voice_connection_failures_total counter",
            f"szeckbot_voice_connection_failures_total {int(getattr(metrics, 'voice_connection_failures', 0) or 0)}",
            "# HELP szeckbot_api_errors_total Web/Activity API errors since start.",
            "# TYPE szeckbot_api_errors_total counter",
            f"szeckbot_api_errors_total {int(getattr(metrics, 'api_errors', 0) or 0)}",
            "# HELP szeckbot_stream_recoveries_total Mid-stream recoveries since start.",
            "# TYPE szeckbot_stream_recoveries_total counter",
            f"szeckbot_stream_recoveries_total {int(getattr(metrics, 'stream_recoveries', 0) or 0)}",
            "# HELP szeckbot_sponsorblock_skips_total SponsorBlock segments skipped.",
            "# TYPE szeckbot_sponsorblock_skips_total counter",
            f"szeckbot_sponsorblock_skips_total {int(getattr(metrics, 'sponsorblock_skips', 0) or 0)}",
            "# HELP szeckbot_cache_hits_total Audio/stream cache hits since start.",
            "# TYPE szeckbot_cache_hits_total counter",
            f"szeckbot_cache_hits_total {int(getattr(metrics, 'cache_hits', 0) or 0)}",
            "# HELP szeckbot_cache_misses_total Audio/stream cache misses since start.",
            "# TYPE szeckbot_cache_misses_total counter",
            f"szeckbot_cache_misses_total {int(getattr(metrics, 'cache_misses', 0) or 0)}",
            "",
        ]
        return web.Response(
            text="\n".join(lines),
            content_type="text/plain; version=0.0.4; charset=utf-8",
            headers={"Cache-Control": "no-store"},
        )

    async def public_now_playing(self, request: web.Request) -> web.Response:
        """Authenticated read-only JSON feed of active tracks in the caller's guilds."""
        sess = self._require_session(request)
        players_mgr = getattr(self.bot, "players", None)
        all_players = (
            players_mgr.all_players()
            if players_mgr is not None and callable(getattr(players_mgr, "all_players", None))
            else []
        )
        candidate_guild_ids = {int(getattr(player, "guild_id", 0) or 0) for player in all_players}
        authorized_guild_ids = await self._authorized_claim_guild_ids(sess, candidate_guild_ids)
        sessions: list[dict[str, Any]] = []
        for player in all_players:
            guild_id = int(getattr(player, "guild_id", 0) or 0)
            if guild_id not in authorized_guild_ids:
                continue
            cur = player.current
            if cur is None:
                continue
            meta = cur.metadata
            sessions.append(
                {
                    "guildId": str(guild_id),
                    "state": player.state.value,
                    "title": meta.title,
                    "artist": meta.artist,
                    "provider": meta.provider,
                    "duration": meta.duration,
                    "positionSeconds": round(float(player.playback_position()), 1),
                    "requesterName": cur.requester_name,
                }
            )
        return web.json_response({"ok": True, "active": len(sessions), "sessions": sessions})

    async def public_top_songs(self, request: web.Request) -> web.Response:
        """Authenticated read-only JSON feed of top played songs in the caller's guilds."""
        sess = self._require_session(request)
        limit = max(1, min(50, _safe_int(request.query.get("limit"), "limit", default=10)))
        db = getattr(self.bot, "db", None)
        items: list[dict[str, Any]] = []
        claimed = set(sess.guilds)
        if sess.bound_guild_id is not None:
            claimed &= {sess.bound_guild_id}
        if db is not None and getattr(db, "conn", None) is not None and claimed:
            try:
                cur = await db.conn.execute(
                    "SELECT DISTINCT guild_id FROM play_history "
                    "WHERE guild_id IN (SELECT value FROM json_each(?))",
                    (json.dumps(sorted(claimed)),),
                )
                candidate_ids = {int(r[0]) for r in await cur.fetchall()}
                authorized = await self._authorized_claim_guild_ids(sess, candidate_ids)
                if authorized:
                    cur = await db.conn.execute(
                        "SELECT title, artist, provider, COUNT(*) AS plays "
                        "FROM play_history "
                        "WHERE guild_id IN (SELECT value FROM json_each(?)) "
                        "GROUP BY track_key, title, artist, provider "
                        "ORDER BY plays DESC LIMIT ?",
                        (json.dumps(sorted(authorized)), limit),
                    )
                    rows = await cur.fetchall()
                    items = [
                        {
                            "title": str(r[0]),
                            "artist": str(r[1]),
                            "provider": str(r[2]),
                            "plays": int(r[3]),
                        }
                        for r in rows
                    ]
            except Exception as exc:
                logger.warning("public_top_songs query failed: %s", exc)
        return web.json_response({"ok": True, "songs": items})

    async def public_top_requesters(self, request: web.Request) -> web.Response:
        """Authenticated read-only JSON feed of top requesters in the caller's guilds."""
        sess = self._require_session(request)
        limit = max(1, min(50, _safe_int(request.query.get("limit"), "limit", default=10)))
        db = getattr(self.bot, "db", None)
        items: list[dict[str, Any]] = []
        claimed = set(sess.guilds)
        if sess.bound_guild_id is not None:
            claimed &= {sess.bound_guild_id}
        if db is not None and getattr(db, "conn", None) is not None and claimed:
            try:
                cur = await db.conn.execute(
                    "SELECT DISTINCT guild_id FROM play_history "
                    "WHERE guild_id IN (SELECT value FROM json_each(?))",
                    (json.dumps(sorted(claimed)),),
                )
                candidate_ids = {int(r[0]) for r in await cur.fetchall()}
                authorized = await self._authorized_claim_guild_ids(sess, candidate_ids)
                if authorized:
                    cur = await db.conn.execute(
                        "SELECT user_id, COUNT(*) AS plays "
                        "FROM play_history "
                        "WHERE user_id > 0 "
                        "AND guild_id IN (SELECT value FROM json_each(?)) "
                        "GROUP BY user_id ORDER BY plays DESC LIMIT ?",
                        (json.dumps(sorted(authorized)), limit),
                    )
                    rows = await cur.fetchall()
                    items = [{"requesterId": str(r[0]), "plays": int(r[1])} for r in rows]
            except Exception as exc:
                logger.warning("public_top_requesters query failed: %s", exc)
        return web.json_response({"ok": True, "requesters": items})

    async def health(self, request: web.Request) -> web.Response:
        ll = getattr(self.bot, "lavalink", None)
        ll_ready = bool(ll is not None and getattr(ll, "available", False))
        ll_nodes = len(getattr(ll, "specs", ()) or ()) if ll is not None else 0
        started_at = getattr(self.bot, "started_at", None)
        uptime_s = (
            round(max(0.0, time.monotonic() - float(started_at)), 1)
            if isinstance(started_at, (int, float))
            else None
        )
        players_mgr = getattr(self.bot, "players", None)
        active_players = 0
        if players_mgr is not None and callable(getattr(players_mgr, "active_count", None)):
            active_players = int(players_mgr.active_count())
        elif players_mgr is not None and callable(getattr(players_mgr, "all_players", None)):
            active_players = len(players_mgr.all_players())
        return web.json_response(
            {
                "ok": True,
                "version": self.bot.config.version,
                "botReady": self.bot.is_ready(),
                "audioBackend": self.bot.config.audio_backend,
                "lavalinkReady": ll_ready,
                "lavalinkNodes": ll_nodes,
                "activePlayers": active_players,
                **({"uptimeSeconds": uptime_s} if uptime_s is not None else {}),
            }
        )

    async def auth_login(self, request: web.Request) -> web.Response:
        self._check_limit(f"auth:{_client_ip(request)}", limit=15, window=60.0)
        client_id = self.bot.config.discord_client_id
        if not client_id or not self.bot.config.discord_client_secret:
            return web.json_response(
                {
                    "error": "oauth_not_configured",
                    "message": "Set DISCORD_CLIENT_ID and DISCORD_CLIENT_SECRET in .env to enable Discord OAuth2 sign-in.",
                },
                status=503,
            )
        state = self.sessions.issue_oauth_state()
        url = build_discord_authorize_url(
            client_id=client_id,
            redirect_uri=self._oauth_redirect_uri(),
            state=state,
        )
        if request.query.get("format") == "json":
            resp = web.json_response({"url": url})
            secure_cookie = self.bot.config.public_url.startswith("https://")
            resp.set_cookie(
                OAUTH_STATE_COOKIE_NAME,
                state,
                max_age=600,
                httponly=True,
                samesite="Lax",
                secure=secure_cookie,
                path="/",
            )
            return resp
        redirect_resp = web.HTTPFound(location=url)
        secure_cookie = self.bot.config.public_url.startswith("https://")
        redirect_resp.set_cookie(
            OAUTH_STATE_COOKIE_NAME,
            state,
            max_age=600,
            httponly=True,
            samesite="Lax",
            secure=secure_cookie,
            path="/",
        )
        raise redirect_resp

    async def auth_callback(self, request: web.Request) -> web.Response:
        self._check_limit(f"auth_cb:{_client_ip(request)}", limit=15, window=60.0)
        code = request.query.get("code", "").strip()
        state = request.query.get("state", "").strip()
        cookie_state = request.cookies.get(OAUTH_STATE_COOKIE_NAME)
        if not code or not self.sessions.consume_oauth_state(state, cookie_state):
            raise web.HTTPBadRequest(
                text=json.dumps({"error": "Invalid or expired OAuth state."}),
                content_type="application/json",
            )
        try:
            uid, username, avatar_url, guilds = await exchange_discord_oauth_code(
                self.bot.http_session,
                client_id=self.bot.config.discord_client_id,
                client_secret=self.bot.config.discord_client_secret,
                code=code,
                redirect_uri=self._oauth_redirect_uri(),
            )
        except PermissionError as exc:
            raise web.HTTPUnauthorized(
                text=json.dumps({"error": str(exc)}),
                content_type="application/json",
            ) from exc

        _, signed = self.sessions.create_session(
            user_id=uid,
            username=username,
            avatar_url=avatar_url,
            guilds=guilds,
            auth_type="oauth",
        )
        redirect_to = f"{self.bot.config.public_url}/"
        resp = web.HTTPFound(location=redirect_to)
        secure_cookie = self.bot.config.public_url.startswith("https://")
        resp.del_cookie(
            OAUTH_STATE_COOKIE_NAME,
            path="/",
            httponly=True,
            samesite="Lax",
            secure=secure_cookie,
        )
        resp.set_cookie(
            SESSION_COOKIE_NAME,
            signed,
            max_age=86_400 * 3,
            httponly=True,
            samesite="Lax",
            secure=secure_cookie,
            path="/",
        )
        raise resp

    async def auth_logout(self, request: web.Request) -> web.Response:
        token, is_bearer = _extract_token(request)
        sess = self.sessions.get_session_from_token(token)
        if sess is not None and not is_bearer:
            origin = request.headers.get("Origin", "")
            if origin and not self._allowed_origin(origin):
                raise web.HTTPForbidden(
                    text=json.dumps({"error": "Origin not allowed."}),
                    content_type="application/json",
                )
            csrf = request.headers.get("X-CSRF-Token", "").strip()
            if not csrf or not hmac.compare_digest(csrf, sess.csrf_token):
                raise web.HTTPForbidden(
                    text=json.dumps({"error": "Invalid CSRF token."}),
                    content_type="application/json",
                )
        self.sessions.revoke_token(token)
        resp = web.json_response({"ok": True})
        secure_cookie = self.bot.config.public_url.startswith("https://")
        resp.del_cookie(
            SESSION_COOKIE_NAME,
            path="/",
            secure=secure_cookie,
            samesite="Lax",
            httponly=True,
        )
        return resp

    async def auth_me(self, request: web.Request) -> web.Response:
        token, _ = _extract_token(request)
        sess = self.sessions.get_session_from_token(token)
        oauth_ready = bool(
            self.bot.config.discord_client_id and self.bot.config.discord_client_secret
        )
        if self.bot.config.public_ws_url:
            ws_url = self.bot.config.public_ws_url
        else:
            api_host = (self.bot.config.api_host or "").strip()

            def _is_wildcard(host: str) -> bool:
                bare = host.strip("[]")
                if not bare:
                    return True
                try:
                    return ipaddress.ip_address(bare).is_unspecified
                except ValueError:
                    return False

            if _is_wildcard(api_host):
                req_host = (
                    (request.headers.get("X-Forwarded-Host") or request.host or "")
                    .split(",")[0]
                    .strip()
                )
                host_only = req_host.rsplit(":", 1)[0].strip("[]") if req_host else ""
                api_host = host_only if host_only and not _is_wildcard(host_only) else "127.0.0.1"
            ws_scheme = "wss" if self.bot.config.public_url.startswith("https://") else "ws"
            ws_url = f"{ws_scheme}://{api_host}:{self.bot.config.api_port}/ws"
        if sess is None:
            return web.json_response(
                {
                    "authenticated": False,
                    "oauthConfigured": oauth_ready,
                    "discordClientId": self.bot.config.discord_client_id or None,
                    "wsUrl": ws_url,
                }
            )
        is_owner = await is_bot_owner_async(self.bot, sess.user_id)
        return web.json_response(
            {
                "authenticated": True,
                "oauthConfigured": oauth_ready,
                "discordClientId": self.bot.config.discord_client_id or None,
                "wsUrl": ws_url,
                "csrfToken": sess.csrf_token,
                "user": {
                    "id": str(sess.user_id),
                    "username": sess.username,
                    "avatarUrl": sess.avatar_url,
                    "authType": sess.auth_type,
                    "isBotOwner": is_owner,
                },
            }
        )

    async def auth_activity(self, request: web.Request) -> web.Response:
        self._check_limit(f"act_auth:{_client_ip(request)}", limit=20, window=60.0)
        body = await _json_body(request)
        code = str(body.get("code") or "").strip()
        if not code:
            raise web.HTTPBadRequest(
                text=json.dumps({"error": "Missing authorization code."}),
                content_type="application/json",
            )
        client_id = self.bot.config.discord_client_id
        client_secret = self.bot.config.discord_client_secret
        if not client_id or not client_secret:
            return web.json_response(
                {"error": "Discord OAuth client credentials are not configured on the server."},
                status=503,
            )
        try:
            uid, username, avatar_url, guilds = await exchange_discord_oauth_code(
                self.bot.http_session,
                client_id=client_id,
                client_secret=client_secret,
                code=code,
                redirect_uri=None,
            )
        except PermissionError as exc:
            raise web.HTTPUnauthorized(
                text=json.dumps({"error": str(exc)}),
                content_type="application/json",
            ) from exc

        # Optional guild hint ONLY accepted after verifying bot presence and user membership.
        raw_gid = str(body.get("guildId") or body.get("guild_id") or "").strip()
        bound_gid: int | None = None
        if raw_gid:
            if not raw_gid.isdigit():
                raise web.HTTPBadRequest(
                    text=json.dumps({"error": "Invalid guildId format."}),
                    content_type="application/json",
                )
            candidate_gid = int(raw_gid)
            g = self.bot.get_guild(candidate_gid)
            oauth_guild_ids = {claim.guild_id for claim in guilds}
            member: discord.Member | None = None
            if g is not None:
                if candidate_gid in oauth_guild_ids:
                    member = await resolve_guild_member(g, uid)
                else:
                    member = g.get_member(uid)
            if g is None or member is None:
                raise web.HTTPForbidden(
                    text=json.dumps(
                        {"error": "Bot or user is not a member of the requested guild."}
                    ),
                    content_type="application/json",
                )
            if candidate_gid not in oauth_guild_ids:
                perms = getattr(member, "guild_permissions", None)
                perms_value = int(getattr(perms, "value", 0) or 0)
                guilds = [
                    *guilds,
                    UserGuildClaim(
                        guild_id=candidate_gid,
                        name=str(getattr(g, "name", f"Server {candidate_gid}")),
                        icon=None,
                        permissions=perms_value,
                        owner=(getattr(g, "owner_id", None) == uid),
                    ),
                ]
            bound_gid = candidate_gid

        sess, signed = self.sessions.create_session(
            user_id=uid,
            username=username,
            avatar_url=avatar_url,
            guilds=guilds,
            auth_type="activity",
            bound_guild_id=bound_gid,
        )
        return web.json_response(
            {
                "authenticated": True,
                "token": signed,
                "csrfToken": sess.csrf_token,
                "user": {
                    "id": str(sess.user_id),
                    "username": sess.username,
                    "avatarUrl": sess.avatar_url,
                    "authType": "activity",
                },
            }
        )

    def _spotify_html_response(self, title: str, body: str, *, status: int = 200) -> web.Response:
        safe_title = html.escape(title, quote=True)
        safe_body = html.escape(body, quote=True)
        page = (
            '<!doctype html><html lang="en"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1">'
            f"<title>{safe_title} — Szeckbot</title></head>"
            '<body style="font-family:system-ui,sans-serif;max-width:36rem;margin:3rem auto;'
            'padding:0 1rem;line-height:1.5;color:#111;background:#fff">'
            f"<h1>{safe_title}</h1><p>{safe_body}</p></body></html>"
        )
        return web.Response(
            text=page,
            status=status,
            content_type="text/html",
            headers={
                "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'",
                "Cache-Control": "no-store",
            },
        )

    def _pending_links_store(self) -> Any:
        from szeckbot.security.pending_links import PendingLinkStore

        store = getattr(self.bot, "pending_links", None)
        if store is None:
            store = PendingLinkStore()
            self.bot.pending_links = store
        return store

    def _oauth_code_html_response(
        self, title: str, intro: str, code: str, command_hint: str
    ) -> web.Response:
        safe_title = html.escape(title, quote=True)
        safe_intro = html.escape(intro, quote=True)
        safe_code = html.escape(code, quote=True)
        safe_hint = html.escape(command_hint, quote=True)
        page = (
            '<!doctype html><html lang="en"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1">'
            f"<title>{safe_title} \u2014 Szeckbot</title></head>"
            '<body style="font-family:system-ui,sans-serif;max-width:36rem;margin:3rem auto;'
            'padding:0 1rem;line-height:1.5;color:#111;background:#fff">'
            f"<h1>{safe_title}</h1><p>{safe_intro}</p>"
            '<div style="font-family:ui-monospace,monospace;font-size:1.75rem;font-weight:700;'
            "letter-spacing:0.12em;padding:0.9rem 1.2rem;margin:1.25rem 0;border:2px solid #222;"
            f'border-radius:8px;text-align:center;user-select:all">{safe_code}</div>'
            f"<p>{safe_hint}</p>"
            '<p style="color:#555;font-size:0.9rem">If you did not start this link in Discord, '
            "do not share this code and close this tab.</p></body></html>"
        )
        return web.Response(
            text=page,
            status=200,
            content_type="text/html",
            headers={
                "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'",
                "Cache-Control": "no-store",
            },
        )

    async def auth_spotify_callback(self, request: web.Request) -> web.Response:
        """OAuth2 redirect endpoint holding Spotify tokens behind a one-time confirmation code."""
        self._check_limit(f"spotify_cb:{_client_ip(request)}", limit=20, window=60.0)
        error = (request.query.get("error") or "").strip()
        if error:
            return self._spotify_html_response(
                "Spotify Link Cancelled",
                "Spotify authorization was cancelled or denied. You can close this tab and try "
                "`/spotify link` again in Discord.",
                status=400,
            )
        code = (request.query.get("code") or "").strip()
        state = (request.query.get("state") or "").strip()
        secret = self.bot.config.session_secret or self.bot.config.discord_token
        verified = verify_oauth_state(secret, state)
        if verified is None:
            return self._spotify_html_response(
                "Invalid Link",
                "This Spotify link is invalid or has expired. Run `/spotify link` again in Discord.",
                status=400,
            )
        user_id, nonce = verified
        now = time.time()
        while self._used_spotify_states:
            oldest_key, oldest_exp = next(iter(self._used_spotify_states.items()))
            if oldest_exp < now or len(self._used_spotify_states) > 2000:
                self._used_spotify_states.pop(oldest_key, None)
            else:
                break
        if nonce in self._used_spotify_states:
            return self._spotify_html_response(
                "Link Already Used",
                "This Spotify link was already processed. Run `/spotify link` again if needed.",
                status=400,
            )
        self._used_spotify_states[nonce] = now + 900.0
        client = getattr(self.bot, "spotify_client", None)
        repo = getattr(self.bot, "spotify_repo", None)
        if (
            not code
            or client is None
            or repo is None
            or not getattr(client, "configured", False)
            or not getattr(repo, "can_store", False)
        ):
            return self._spotify_html_response(
                "Spotify Not Configured",
                "Spotify linking is not configured on this Szeckbot instance.",
                status=503,
            )
        try:
            token, spotify_user = await client.exchange_code(
                self.bot.http_session, code=code, redirect_uri=client.redirect_uri
            )
        except SpotifyAPIError as exc:
            logger.warning("Spotify OAuth callback failed: %s", exc)
            return self._spotify_html_response(
                "Spotify Link Failed",
                f"Spotify authorization could not be completed ({exc}). Run `/spotify link` again.",
                status=502,
            )
        except ValueError as exc:
            return self._spotify_html_response("Spotify Link Failed", str(exc), status=400)
        pending_code = self._pending_links_store().put(
            user_id=user_id,
            provider="spotify",
            payload={
                "spotify_user_id": spotify_user.id,
                "display_name": spotify_user.display_name,
                "access_token": token.access_token,
                "refresh_token": token.refresh_token,
                "expires_at": token.expires_at,
                "scope": token.scope,
            },
        )
        return self._oauth_code_html_response(
            "Confirm Spotify Link in Discord",
            f"Authorized Spotify account: {spotify_user.display_name}. "
            "No link has been saved yet. Enter this one-time confirmation code in Discord:",
            pending_code,
            f"Run: /spotify link code:{pending_code} (expires in 10 minutes).",
        )

    async def auth_lastfm_callback(self, request: web.Request) -> web.Response:
        """Callback endpoint holding a Last.fm session behind a one-time confirmation code."""
        self._check_limit(f"lastfm_cb:{_client_ip(request)}", limit=20, window=60.0)
        token = (request.query.get("token") or "").strip()
        state = (request.query.get("state") or "").strip()
        secret = self.bot.config.session_secret or self.bot.config.discord_token
        verified = verify_oauth_state(secret, state)
        if verified is None:
            return self._spotify_html_response(
                "Invalid Link",
                "This Last.fm link is invalid or has expired. Run `/lastfm link` again in Discord.",
                status=400,
            )
        user_id, nonce = verified
        now = time.time()
        while self._used_lastfm_states:
            oldest_key, oldest_exp = next(iter(self._used_lastfm_states.items()))
            if oldest_exp < now or len(self._used_lastfm_states) > 2000:
                self._used_lastfm_states.pop(oldest_key, None)
            else:
                break
        if nonce in self._used_lastfm_states:
            return self._spotify_html_response(
                "Link Already Used",
                "This Last.fm link was already processed. Run `/lastfm link` again if needed.",
                status=400,
            )
        self._used_lastfm_states[nonce] = now + 900.0
        client = getattr(self.bot, "lastfm_client", None)
        repo = getattr(self.bot, "lastfm_repo", None)
        if (
            not token
            or client is None
            or repo is None
            or not getattr(client, "configured", False)
            or not getattr(repo, "can_store", False)
        ):
            return self._spotify_html_response(
                "Last.fm Not Configured",
                "Last.fm linking is not configured on this Szeckbot instance.",
                status=503,
            )
        result = await client.get_session(self.bot.http_session, token=token)
        if not result.ok:
            return self._spotify_html_response(
                "Last.fm Link Failed",
                f"Last.fm authorization could not be completed ({result.message}). "
                "Run `/lastfm link` again.",
                status=502,
            )
        pending_code = self._pending_links_store().put(
            user_id=user_id,
            provider="lastfm",
            payload={
                "username": result.username,
                "session_key": result.session_key,
            },
        )
        return self._oauth_code_html_response(
            "Confirm Last.fm Link in Discord",
            f"Authorized Last.fm account: {result.username}. "
            "No link has been saved yet. Enter this one-time confirmation code in Discord:",
            pending_code,
            f"Run: /lastfm link code:{pending_code} (expires in 10 minutes).",
        )

    async def list_guilds(self, request: web.Request) -> web.Response:
        sess = self._require_session(request)
        items: list[dict[str, Any]] = []
        for gid, claim in sess.guilds.items():
            if sess.bound_guild_id is not None and gid != sess.bound_guild_id:
                continue
            guild = self.bot.get_guild(gid)
            if guild is None:
                continue
            member = await resolve_guild_member(guild, sess.user_id)
            if member is None:
                continue
            settings = await self.bot.settings_repo.get_settings(gid)
            role = resolve_member_role(member, settings)
            active_bots = sum(
                1 for p in self.bot.players.all_for_guild(gid) if p.current is not None
            )
            from szeckbot.audio.persistence import is_accessible_guild_channel

            bot_member = getattr(guild, "me", None)
            visible_vcs = [
                {"id": str(vc.id), "name": vc.name}
                for vc in getattr(guild, "voice_channels", [])
                if is_accessible_guild_channel(vc, bot_member)
            ][:30]
            items.append(
                {
                    "id": str(gid),
                    "name": getattr(guild, "name", claim.name),
                    "iconUrl": claim.icon,
                    "role": role,
                    "activePlayers": active_bots,
                    "voiceChannels": visible_vcs,
                }
            )
        return web.json_response({"guilds": items})

    async def guild_players(self, request: web.Request) -> web.Response:
        sess = self._require_session(request)
        gid = _parse_int_param(request.match_info["guild_id"], "guild_id")
        try:
            settings = await self.bot.settings_repo.get_settings(gid)
            _, member, _, _ = await authorize_guild_member_async(
                self.bot, sess, gid, settings=settings
            )
        except PermissionError as exc:
            raise web.HTTPForbidden(
                text=json.dumps({"error": str(exc)}), content_type="application/json"
            ) from exc
        except LookupError as exc:
            raise web.HTTPNotFound(
                text=json.dumps({"error": str(exc)}), content_type="application/json"
            ) from exc

        players = [
            await serialize_player_state(self.bot, gid, bot_index=idx, member=member)
            for idx in range(self.bot.orchestrator.instance_count)
        ]
        return web.json_response({"players": players})

    async def guild_state(self, request: web.Request) -> web.Response:
        sess = self._require_session(request)
        gid = _parse_int_param(request.match_info["guild_id"], "guild_id")
        bidx = _bot_index_param(request)
        try:
            settings = await self.bot.settings_repo.get_settings(gid)
            _, member, _, _ = await authorize_guild_member_async(
                self.bot, sess, gid, settings=settings
            )
        except PermissionError as exc:
            raise web.HTTPForbidden(
                text=json.dumps({"error": str(exc)}), content_type="application/json"
            ) from exc
        except LookupError as exc:
            raise web.HTTPNotFound(
                text=json.dumps({"error": str(exc)}), content_type="application/json"
            ) from exc

        state = await serialize_player_state(self.bot, gid, bot_index=bidx, member=member)
        return web.json_response(state)

    async def guild_stream(self, request: web.Request) -> web.StreamResponse:
        """Strictly compliant open-source stream proxy for Activity synced listen-along."""
        token, _ = _extract_token(request)
        if not token:
            q_tok = request.query.get("token", "").strip()
            sess = self.sessions.get_session_from_token(q_tok) if q_tok else None
            if sess is None:
                raise web.HTTPUnauthorized(
                    text=json.dumps({"error": "Authentication required."}),
                    content_type="application/json",
                )
            self._check_limit(f"r:{sess.user_id}:{_client_ip(request)}", limit=90, window=15.0)
        else:
            sess = self._require_session(request)
        gid = _parse_int_param(request.match_info["guild_id"], "guild_id")
        bidx = _bot_index_param(request)
        try:
            settings = await self.bot.settings_repo.get_settings(gid)
            await authorize_guild_member_async(self.bot, sess, gid, settings=settings)
        except PermissionError as exc:
            raise web.HTTPForbidden(
                text=json.dumps({"error": str(exc)}), content_type="application/json"
            ) from exc
        except LookupError as exc:
            raise web.HTTPNotFound(
                text=json.dumps({"error": str(exc)}), content_type="application/json"
            ) from exc

        player = self.bot.players.get(gid, bot_index=bidx)
        if player.current is None:
            return web.json_response({"error": "No track currently playing."}, status=404)

        meta = player.current.metadata
        if not is_browser_playable(meta):
            return web.json_response(
                {
                    "error": "source_restricted",
                    "message": (
                        "Synced browser listen-along is disabled for third-party/yt-dlp sources "
                        "and strictly allowed only for open Radio, Direct URL, and Discord attachment streams."
                    ),
                },
                status=403,
            )

        stream_url = meta.stream_url or meta.webpage_url
        try:
            current_url = await validate_http_url_async(stream_url)
        except SSRFError as exc:
            return web.json_response({"error": str(exc)}, status=403)

        upstream_headers: dict[str, str] = {}
        raw_range = request.headers.get("Range", "").strip()
        if raw_range and re.fullmatch(r"bytes=\d*-\d*", raw_range) and raw_range != "bytes=-":
            upstream_headers["Range"] = raw_range

        active_for_user = self._active_streams.get(sess.user_id, 0)
        if active_for_user >= _MAX_STREAMS_PER_USER:
            return web.json_response(
                {"error": "Too many concurrent listen-along streams for this account."},
                status=429,
            )

        resp_stream: web.StreamResponse | None = None
        prepared = False
        self._active_streams[sess.user_id] = active_for_user + 1
        try:
            timeout = aiohttp.ClientTimeout(total=None, connect=10.0, sock_read=20.0)
            for _ in range(4):
                async with self.bot.http_session.get(
                    current_url,
                    headers=upstream_headers or None,
                    allow_redirects=False,
                    timeout=timeout,
                ) as upstream:
                    _verify_response_peer_ip(upstream)
                    if upstream.status in {301, 302, 303, 307, 308}:
                        location = upstream.headers.get("Location")
                        if not location:
                            return web.json_response(
                                {"error": "Upstream redirect missing Location header."},
                                status=502,
                            )
                        current_url = await validate_http_url_async(urljoin(current_url, location))
                        continue
                    if upstream.status == 416:
                        return web.Response(status=416)
                    if upstream.status >= 400:
                        return web.json_response(
                            {"error": f"Upstream stream returned HTTP {upstream.status}."},
                            status=502,
                        )
                    raw_ctype = (
                        upstream.headers.get("Content-Type", "audio/mpeg")
                        .split(";")[0]
                        .strip()
                        .lower()
                    )
                    allowed_audio_types = {
                        "application/ogg",
                        "application/vnd.apple.mpegurl",
                        "application/x-mpegurl",
                        "audio/mpegurl",
                    }
                    safe_ctype = (
                        raw_ctype
                        if raw_ctype.startswith("audio/") or raw_ctype in allowed_audio_types
                        else "audio/mpeg"
                    )
                    stream_status = 206 if upstream.status == 206 else 200
                    resp_stream = web.StreamResponse(status=stream_status)
                    resp_stream.content_type = safe_ctype
                    resp_stream.headers["X-Content-Type-Options"] = "nosniff"
                    resp_stream.headers["Cache-Control"] = "no-store"
                    accept_ranges = upstream.headers.get("Accept-Ranges", "").strip()
                    if accept_ranges in {"bytes", "none"}:
                        resp_stream.headers["Accept-Ranges"] = accept_ranges
                    elif stream_status == 206:
                        resp_stream.headers["Accept-Ranges"] = "bytes"
                    content_range = upstream.headers.get("Content-Range", "").strip()
                    if content_range and re.fullmatch(
                        r"bytes\s+(\d+-\d+|\*)/(\d+|\*)", content_range
                    ):
                        resp_stream.headers["Content-Range"] = content_range
                    content_length = upstream.headers.get("Content-Length", "").strip()
                    if content_length.isdigit():
                        resp_stream.headers["Content-Length"] = content_length
                    await resp_stream.prepare(request)
                    prepared = True
                    async for chunk in upstream.content.iter_chunked(16384):
                        await resp_stream.write(chunk)
                    await resp_stream.write_eof()
                    return resp_stream
            return web.json_response({"error": "Too many upstream redirects."}, status=502)
        except SSRFError as exc:
            if not prepared or resp_stream is None:
                return web.json_response({"error": str(exc)}, status=403)
            return resp_stream
        except Exception as exc:
            logger.debug("Stream proxy error for guild %s: %s", gid, exc)
            if not prepared or resp_stream is None:
                return web.json_response(
                    {"error": "Upstream audio stream unavailable."}, status=502
                )
            return resp_stream
        finally:
            remaining = self._active_streams.get(sess.user_id, 1) - 1
            if remaining <= 0:
                self._active_streams.pop(sess.user_id, None)
            else:
                self._active_streams[sess.user_id] = remaining

    async def guild_search(self, request: web.Request) -> web.Response:
        sess = self._require_session(request)
        gid = _parse_int_param(request.match_info["guild_id"], "guild_id")
        try:
            settings = await self.bot.settings_repo.get_settings(gid)
            await authorize_guild_member_async(self.bot, sess, gid, settings=settings)
        except PermissionError as exc:
            raise web.HTTPForbidden(
                text=json.dumps({"error": str(exc)}), content_type="application/json"
            ) from exc
        except LookupError as exc:
            raise web.HTTPNotFound(
                text=json.dumps({"error": str(exc)}), content_type="application/json"
            ) from exc

        query = request.query.get("q", "").strip()[:1000]
        if not query:
            return web.json_response({"results": []})
        try:
            check_blocked_content(query, settings)
        except ValueError as exc:
            return web.json_response({"error": str(exc)}, status=400)

        # Resolve links and radio exactly like /play (Spotify, Apple Music, Deezer,
        # Tidal, YouTube playlists, direct audio, radio stations, attachments).
        if is_http_url(query) or query.lower().startswith("radio:"):
            try:
                if is_http_url(query) and is_metadata_only_url(query):
                    resolved = await self.bot.media_resolver.preview_metadata_link(
                        query,
                        max_items=100,
                    )
                else:
                    resolved = await self.bot.media_resolver.resolve_query(
                        query,
                        max_playlist_items=100,
                        guild_id=gid,
                        enabled_sources_csv=settings.enabled_sources,
                        disabled_sources_csv=settings.disabled_sources,
                    )
            except (ProviderError, SSRFError, ValueError) as exc:
                return web.json_response({"error": str(exc)}, status=400)
            if isinstance(resolved, PlaylistResolution):
                return web.json_response(
                    {
                        "results": [serialize_track(t) for t in resolved.tracks],
                        "playlist": {
                            "title": resolved.title,
                            "url": resolved.webpage_url,
                            "count": len(resolved.tracks),
                            "truncated": resolved.truncated,
                        },
                    }
                )
            return web.json_response({"results": [serialize_track(resolved)]})

        default_source = self._default_search_source_for_guild(settings)
        source = request.query.get("source", default_source).strip().lower()
        if source not in {"youtube", "soundcloud", "bandcamp", "radio"}:
            source = default_source
        try:
            results = await self.bot.media_resolver.search_tracks(
                query,
                limit=8,
                source=source,
                guild_id=gid,
                enabled_sources_csv=settings.enabled_sources,
                disabled_sources_csv=settings.disabled_sources,
            )
        except ProviderError as exc:
            return web.json_response({"error": str(exc)}, status=400)
        return web.json_response({"results": [serialize_track(t) for t in results]})

    async def guild_lyrics(self, request: web.Request) -> web.Response:
        sess = self._require_session(request)
        gid = _parse_int_param(request.match_info["guild_id"], "guild_id")
        bidx = _bot_index_param(request)
        try:
            settings = await self.bot.settings_repo.get_settings(gid)
            await authorize_guild_member_async(self.bot, sess, gid, settings=settings)
        except PermissionError as exc:
            raise web.HTTPForbidden(
                text=json.dumps({"error": str(exc)}), content_type="application/json"
            ) from exc
        except LookupError as exc:
            raise web.HTTPNotFound(
                text=json.dumps({"error": str(exc)}), content_type="application/json"
            ) from exc

        player = self.bot.players.get(gid, bot_index=bidx)
        q = request.query.get("q", "").strip()[:200]
        artist = request.query.get("artist", "").strip()[:120] or None
        duration: int | None = None
        if not q:
            if player.current is None:
                return web.json_response(
                    {"lyrics": None, "message": "Nothing is currently playing."}
                )
            q = player.current.metadata.title
            artist = player.current.metadata.artist
            duration = player.current.metadata.duration

        res = await self.bot.lyrics_client.get_lyrics(
            self.bot.http_session, query=q, artist=artist, duration=duration
        )
        if res is None:
            return web.json_response({"lyrics": None})
        return web.json_response(
            {
                "lyrics": {
                    "title": res.track_name,
                    "artist": res.artist_name,
                    "album": res.album_name,
                    "plainLyrics": res.plain_lyrics,
                    "syncedLines": [
                        {"time": ln.timestamp_seconds, "text": ln.text} for ln in res.synced_lyrics
                    ],
                    "source": res.source,
                }
            }
        )

    def _resolve_target_voice_channel(
        self,
        guild: discord.Guild,
        member: discord.Member,
        body: dict[str, Any],
        bot_index: int,
    ) -> discord.VoiceChannel | discord.StageChannel:
        player = self.bot.players.get(guild.id, bot_index=bot_index)
        vc = player.get_voice_client()
        if (
            vc is not None
            and getattr(vc, "is_connected", lambda: False)()
            and vc.channel is not None
        ):
            return cast(discord.VoiceChannel | discord.StageChannel, vc.channel)

        member_voice = getattr(member, "voice", None)
        if member_voice is not None and member_voice.channel is not None:
            return cast(discord.VoiceChannel | discord.StageChannel, member_voice.channel)

        raw_vc_id = str(body.get("voiceChannelId") or body.get("voice_channel_id") or "").strip()
        if raw_vc_id.isdigit():
            from szeckbot.audio.persistence import is_accessible_guild_channel

            chan = guild.get_channel(int(raw_vc_id))
            if isinstance(chan, (discord.VoiceChannel, discord.StageChannel)):
                if not is_accessible_guild_channel(chan, getattr(guild, "me", None)):
                    raise ValueError(
                        "That voice channel is not accessible to Szeckbot (check View Channel permission)."
                    )
                return chan

        raise ValueError("Join a voice channel in Discord or select a target voice channel first.")

    def _select_player_for_vc(
        self,
        guild: discord.Guild,
        member: discord.Member,
        body: dict[str, Any],
        guild_id: int,
        bot_index: int,
    ) -> tuple[discord.VoiceChannel | discord.StageChannel, Any]:
        vc_channel = self._resolve_target_voice_channel(guild, member, body, bot_index)
        if "botIndex" in body or "bot_index" in body:
            orchestrator = getattr(self.bot, "orchestrator", None)
            if orchestrator is not None and orchestrator._is_bot_busy_elsewhere(
                guild_id, bot_index, vc_channel.id
            ):
                raise OrchestraBusyError(
                    "The selected Szeckbot instance is already active in another voice channel."
                )
            player = self.bot.players.get(guild_id, bot_index=bot_index)
        else:
            player = self.bot.players.for_voice(guild_id, vc_channel.id)
        return vc_channel, player

    async def guild_play(self, request: web.Request) -> web.Response:
        sess = self._require_session(request, mutation=True)
        gid = _parse_int_param(request.match_info["guild_id"], "guild_id")
        body = await _json_body(request)
        bidx = _bot_index_param(request, body)
        query = str(body.get("query") or "").strip()[:1000]
        if not query:
            raise web.HTTPBadRequest(
                text=json.dumps({"error": "Provide a song title or supported URL."}),
                content_type="application/json",
            )
        play_next = bool(body.get("playNext") or body.get("play_next") or False)

        try:
            settings = await self.bot.settings_repo.get_settings(gid)
            guild, member, _, _ = await authorize_guild_member_async(
                self.bot, sess, gid, settings=settings
            )
        except PermissionError as exc:
            raise web.HTTPForbidden(
                text=json.dumps({"error": str(exc)}), content_type="application/json"
            ) from exc
        except LookupError as exc:
            raise web.HTTPNotFound(
                text=json.dumps({"error": str(exc)}), content_type="application/json"
            ) from exc

        is_dj = is_dj_or_admin(member, settings)
        if settings.dj_only_queue and not is_dj:
            return web.json_response(
                {"error": "This server currently restricts queueing to DJs and admins."},
                status=403,
            )
        try:
            check_blocked_content(query, settings)
        except ValueError as exc:
            return web.json_response({"error": str(exc)}, status=400)
        try:
            vc_channel, player = self._select_player_for_vc(guild, member, body, gid, bidx)
        except (ValueError, OrchestraBusyError) as exc:
            return web.json_response({"error": str(exc)}, status=400)
        if getattr(player, "is_locked_down", False) and not is_dj:
            mins = max(1, (int(getattr(player, "lockdown_remaining_seconds", 60)) + 59) // 60)
            return web.json_response(
                {
                    "error": (
                        "Queueing is temporarily restricted to DJs and managers "
                        f"for {mins} more minute(s)."
                    )
                },
                status=403,
            )

        try:
            resolved = await self.bot.media_resolver.resolve_query(
                query,
                max_playlist_items=25 if not is_dj else 100,
                guild_id=gid,
                enabled_sources_csv=settings.enabled_sources,
                disabled_sources_csv=settings.disabled_sources,
            )
        except (ProviderError, SSRFError, ValueError) as exc:
            return web.json_response({"error": str(exc)}, status=400)

        metas = resolved.tracks if isinstance(resolved, PlaylistResolution) else [resolved]
        queued: list[QueuedTrack] = []
        existing_user_count = player.queue.count_for_requester(member.id)
        for meta in metas:
            candidate_text = f"{meta.title} {meta.artist} {meta.webpage_url}".strip()
            try:
                check_blocked_content(candidate_text, settings)
            except ValueError as exc:
                if len(metas) == 1:
                    return web.json_response({"error": str(exc)}, status=400)
                continue
            if (
                not is_dj
                and settings.max_track_duration > 0
                and meta.duration
                and meta.duration > settings.max_track_duration
            ):
                continue
            if not is_dj and len(player.queue) + len(queued) >= settings.max_queue_size:
                break
            if (
                not is_dj
                and settings.max_user_queue_items > 0
                and existing_user_count + len(queued) >= settings.max_user_queue_items
            ):
                break
            queued.append(
                QueuedTrack(
                    metadata=meta,
                    requester_id=member.id,
                    requester_name=member.display_name,
                    request_channel_id=player.last_text_channel_id or 0,
                )
            )
        if not queued:
            return web.json_response(
                {"error": "No tracks fit the server duration, blocklist, or queue limits."},
                status=400,
            )

        started_now, positions = await player.enqueue_and_play(
            queued, vc_channel, play_next=play_next
        )
        await self.ws_hub.broadcast_state(gid, bot_index=player.bot_index)
        return web.json_response(
            {
                "ok": True,
                "botIndex": player.bot_index,
                "startedNow": started_now,
                "queuedCount": len(queued),
                "positions": positions,
                "state": await serialize_player_state(
                    self.bot, gid, bot_index=player.bot_index, member=member
                ),
            }
        )

    async def _control_guard(
        self, request: web.Request, *, require_dj_only: bool = False
    ) -> tuple[WebSession, int, int, discord.Member, Any, Any]:
        sess = self._require_session(request, mutation=True)
        gid = _parse_int_param(request.match_info["guild_id"], "guild_id")
        body = await _json_body(request)
        bidx = _bot_index_param(request, body)
        try:
            settings = await self.bot.settings_repo.get_settings(gid)
            player = self.bot.players.get(gid, bot_index=bidx)
            _, member, _, _ = await authorize_guild_member_async(
                self.bot, sess, gid, player=player, settings=settings
            )
        except PermissionError as exc:
            raise web.HTTPForbidden(
                text=json.dumps({"error": str(exc)}), content_type="application/json"
            ) from exc
        except LookupError as exc:
            raise web.HTTPNotFound(
                text=json.dumps({"error": str(exc)}), content_type="application/json"
            ) from exc

        allowed = (
            is_dj_or_admin(member, settings)
            if require_dj_only
            else can_control_track(member, player, settings)
        )
        if not allowed:
            raise web.HTTPForbidden(
                text=json.dumps(
                    {"error": "DJ role or active track requester permission required."}
                ),
                content_type="application/json",
            )
        return sess, gid, bidx, member, player, body

    async def player_pause(self, request: web.Request) -> web.Response:
        _, gid, bidx, member, player, _ = await self._control_guard(request)
        changed = await player.pause()
        await self.ws_hub.broadcast_state(gid, bot_index=bidx)
        return web.json_response(
            {
                "ok": changed,
                "state": await serialize_player_state(self.bot, gid, bot_index=bidx, member=member),
            }
        )

    async def player_resume(self, request: web.Request) -> web.Response:
        _, gid, bidx, member, player, _ = await self._control_guard(request)
        changed = await player.resume()
        await self.ws_hub.broadcast_state(gid, bot_index=bidx)
        return web.json_response(
            {
                "ok": changed,
                "state": await serialize_player_state(self.bot, gid, bot_index=bidx, member=member),
            }
        )

    async def player_skip(self, request: web.Request) -> web.Response:
        sess = self._require_session(request, mutation=True)
        gid = _parse_int_param(request.match_info["guild_id"], "guild_id")
        body = await _json_body(request)
        bidx = _bot_index_param(request, body)
        try:
            settings = await self.bot.settings_repo.get_settings(gid)
            player = self.bot.players.get(gid, bot_index=bidx)
            _, member, _, _ = await authorize_guild_member_async(
                self.bot, sess, gid, player=player, settings=settings
            )
        except PermissionError as exc:
            raise web.HTTPForbidden(
                text=json.dumps({"error": str(exc)}), content_type="application/json"
            ) from exc
        except LookupError as exc:
            raise web.HTTPNotFound(
                text=json.dumps({"error": str(exc)}), content_type="application/json"
            ) from exc

        if player.current is None:
            return web.json_response({"ok": False, "error": "Nothing is playing."}, status=400)

        if can_control_track(member, player, settings):
            await player.skip()
            await self.ws_hub.broadcast_state(gid, bot_index=bidx)
            return web.json_response(
                {
                    "ok": True,
                    "skipped": True,
                    "state": await serialize_player_state(
                        self.bot, gid, bot_index=bidx, member=member
                    ),
                }
            )

        # Democratic vote-skip for listeners (must be in the same voice channel)
        vc = player.get_voice_client()
        vc_chan = getattr(vc, "channel", None) if vc is not None else None
        member_voice = getattr(member, "voice", None)
        member_chan = getattr(member_voice, "channel", None) if member_voice is not None else None
        if vc_chan is not None and (member_chan is None or member_chan.id != vc_chan.id):
            raise web.HTTPForbidden(
                text=json.dumps({"error": "Join the bot's voice channel to cast a vote-skip."}),
                content_type="application/json",
            )
        threshold = compute_vote_skip_threshold(vc_chan, settings.vote_skip_ratio)
        prune_vote_skips(player, vc_chan)
        player.vote_skips.add(member.id)
        if len(player.vote_skips) >= threshold:
            await player.skip()
            skipped = True
        else:
            skipped = False
        await self.ws_hub.broadcast_state(gid, bot_index=bidx)
        return web.json_response(
            {
                "ok": True,
                "skipped": skipped,
                "votes": len(player.vote_skips),
                "threshold": threshold,
                "state": await serialize_player_state(self.bot, gid, bot_index=bidx, member=member),
            }
        )

    async def player_previous(self, request: web.Request) -> web.Response:
        _, gid, bidx, member, player, _ = await self._control_guard(request)
        prev = await player.previous()
        await self.ws_hub.broadcast_state(gid, bot_index=bidx)
        return web.json_response(
            {
                "ok": prev is not None,
                "state": await serialize_player_state(self.bot, gid, bot_index=bidx, member=member),
            }
        )

    async def player_stop(self, request: web.Request) -> web.Response:
        _, gid, bidx, member, player, body = await self._control_guard(request)
        disconnect = bool(body.get("disconnect", False))
        await player.stop(disconnect=disconnect)
        await log_audit_event(
            self.bot,
            gid,
            "Web/Activity Playback Stopped",
            f"Playback stopped (`disconnect={disconnect}`) from Companion/Activity.",
            actor_id=member.id,
        )
        await self.ws_hub.broadcast_state(gid, bot_index=bidx)
        return web.json_response(
            {
                "ok": True,
                "state": await serialize_player_state(self.bot, gid, bot_index=bidx, member=member),
            }
        )

    async def player_seek(self, request: web.Request) -> web.Response:
        _, gid, bidx, member, player, body = await self._control_guard(request)
        if "position" in body:
            raw_pos = body.get("position")
        elif "seconds" in body:
            raw_pos = body.get("seconds")
        else:
            raise web.HTTPBadRequest(
                text=json.dumps({"error": "Missing seek position."}),
                content_type="application/json",
            )
        pos = _safe_float(raw_pos, "seek position")
        if player.current is None:
            return web.json_response({"error": "Nothing is playing."}, status=400)
        try:
            await player.seek(max(0.0, pos))
        except ValueError as exc:
            return web.json_response({"error": str(exc)}, status=400)
        await self.ws_hub.broadcast_state(gid, bot_index=bidx)
        return web.json_response(
            {
                "ok": True,
                "state": await serialize_player_state(self.bot, gid, bot_index=bidx, member=member),
            }
        )

    async def player_volume(self, request: web.Request) -> web.Response:
        _, gid, bidx, member, player, body = await self._control_guard(request)
        vol = _safe_int(body.get("volume", 80), "volume")
        await player.set_volume(max(0, min(200, vol)))
        await self.ws_hub.broadcast_state(gid, bot_index=bidx)
        return web.json_response(
            {
                "ok": True,
                "state": await serialize_player_state(self.bot, gid, bot_index=bidx, member=member),
            }
        )

    async def player_loop(self, request: web.Request) -> web.Response:
        _, gid, bidx, member, player, body = await self._control_guard(request)
        raw_mode = str(body.get("mode") or "off").strip().lower()
        try:
            mode = LoopMode(raw_mode)
        except ValueError as exc:
            raise web.HTTPBadRequest(
                text=json.dumps({"error": "Loop mode must be off, track, or queue."}),
                content_type="application/json",
            ) from exc
        await player.set_loop_mode(mode)
        await self.ws_hub.broadcast_state(gid, bot_index=bidx)
        return web.json_response(
            {
                "ok": True,
                "state": await serialize_player_state(self.bot, gid, bot_index=bidx, member=member),
            }
        )

    async def player_autoplay(self, request: web.Request) -> web.Response:
        _, gid, bidx, member, player, body = await self._control_guard(request)
        mode_present = "mode" in body
        raw_mode = ""
        if mode_present:
            raw_mode = str(body.get("mode") or "").strip().lower()
            if raw_mode not in {"balanced", "discovery", "artist", "chill"}:
                return web.json_response(
                    {"error": "mode must be one of: balanced, discovery, artist, chill."},
                    status=400,
                )
            perms = member.guild_permissions
            if not (perms.administrator or perms.manage_guild):
                return web.json_response(
                    {
                        "error": "Manage Server or Administrator permission is required to change the server autoplay mode."
                    },
                    status=403,
                )
        if "enabled" in body:
            await player.set_autoplay(bool(body["enabled"]))
        elif not mode_present:
            await player.set_autoplay(not player.autoplay)
        if mode_present:
            await self.bot.settings_repo.update_settings(gid, autoplay_mode=raw_mode)
        await self.ws_hub.broadcast_state(gid, bot_index=bidx)
        return web.json_response(
            {
                "ok": True,
                "state": await serialize_player_state(self.bot, gid, bot_index=bidx, member=member),
            }
        )

    async def autoplay_dislikes_list(self, request: web.Request) -> web.Response:
        sess = self._require_session(request)
        gid = _parse_int_param(request.match_info["guild_id"], "guild_id")
        try:
            settings = await self.bot.settings_repo.get_settings(gid)
            await authorize_guild_member_async(self.bot, sess, gid, settings=settings)
        except PermissionError as exc:
            raise web.HTTPForbidden(
                text=json.dumps({"error": str(exc)}), content_type="application/json"
            ) from exc
        except LookupError as exc:
            raise web.HTTPNotFound(
                text=json.dumps({"error": str(exc)}), content_type="application/json"
            ) from exc

        skip_repo = getattr(self.bot, "skip_signal_repo", None)
        if skip_repo is None:
            return web.json_response({"dislikes": []})
        list_fn = getattr(skip_repo, "list_dislikes", None)
        dislikes = await list_fn(gid, limit=50) if callable(list_fn) else []
        return web.json_response({"dislikes": dislikes})

    async def autoplay_dislikes_remove(self, request: web.Request) -> web.Response:
        sess = self._require_session(request, mutation=True)
        gid = _parse_int_param(request.match_info["guild_id"], "guild_id")
        body = await _json_body(request)
        try:
            settings = await self.bot.settings_repo.get_settings(gid)
            _, member, _, _ = await authorize_guild_member_async(
                self.bot, sess, gid, settings=settings
            )
        except PermissionError as exc:
            raise web.HTTPForbidden(
                text=json.dumps({"error": str(exc)}), content_type="application/json"
            ) from exc
        except LookupError as exc:
            raise web.HTTPNotFound(
                text=json.dumps({"error": str(exc)}), content_type="application/json"
            ) from exc

        if not is_dj_or_admin(member, settings):
            return web.json_response(
                {"error": "Only DJs or admins can manage server autoplay dislikes."},
                status=403,
            )

        skip_repo = getattr(self.bot, "skip_signal_repo", None)
        if skip_repo is None:
            return web.json_response({"error": "Dislike tracking unavailable."}, status=503)

        if bool(body.get("clearAll", False)):
            clear_fn = getattr(skip_repo, "clear_dislikes", None)
            cleared = await clear_fn(gid) if callable(clear_fn) else 0
            return web.json_response({"ok": True, "cleared": cleared, "dislikes": []})

        track_key = str(body.get("trackKey") or request.query.get("trackKey") or "").strip()
        if not track_key:
            return web.json_response({"error": "Missing trackKey."}, status=400)
        removed = await skip_repo.remove_dislike(guild_id=gid, track_key=track_key)
        list_fn = getattr(skip_repo, "list_dislikes", None)
        dislikes = await list_fn(gid, limit=50) if callable(list_fn) else []
        return web.json_response({"ok": True, "removed": removed, "dislikes": dislikes})

    async def player_dislike(self, request: web.Request) -> web.Response:
        _, gid, bidx, member, player, body = await self._control_guard(request)
        if player.current is None:
            return web.json_response({"error": "No track is currently playing."}, status=400)
        meta = player.current.metadata
        skip_repo = getattr(self.bot, "skip_signal_repo", None)
        if skip_repo is None:
            return web.json_response({"error": "Dislike tracking unavailable."}, status=503)
        undo = bool(body.get("undo", False))
        if undo:
            removed = await skip_repo.remove_dislike(guild_id=gid, track_key=meta.webpage_url)
            await self.ws_hub.broadcast_state(gid, bot_index=bidx)
            return web.json_response(
                {
                    "ok": True,
                    "disliked": False,
                    "removed": removed,
                    "state": await serialize_player_state(
                        self.bot, gid, bot_index=bidx, member=member
                    ),
                }
            )
        added = await skip_repo.record_dislike(
            guild_id=gid, track_key=meta.webpage_url, artist=meta.artist or ""
        )
        should_skip = bool(body.get("skip", False))
        if should_skip:
            await player.skip()
        await self.ws_hub.broadcast_state(gid, bot_index=bidx)
        return web.json_response(
            {
                "ok": True,
                "disliked": True,
                "added": added,
                "state": await serialize_player_state(self.bot, gid, bot_index=bidx, member=member),
            }
        )

    async def player_filter(self, request: web.Request) -> web.Response:
        _, gid, bidx, member, player, body = await self._control_guard(request)
        preset_key = str(body.get("preset") or "").strip().lower()
        if preset_key:
            profile = FILTER_PRESETS.get(preset_key)
            if profile is None:
                return web.json_response(
                    {"error": f"Unknown audio filter preset: {preset_key}."}, status=400
                )
        else:
            s, p, b, t = clamp_filter_values(
                speed=_safe_float(body.get("speed"), "speed", default=1.0),
                pitch=_safe_float(body.get("pitch"), "pitch", default=1.0),
                bass=_safe_float(body.get("bass"), "bass", default=0.0),
                treble=_safe_float(body.get("treble"), "treble", default=0.0),
            )
            sw, rev = clamp_extended_values(
                stereo_width=_safe_float(body.get("stereoWidth"), "stereoWidth", default=1.0),
                reverb=_safe_float(body.get("reverb"), "reverb", default=0.0),
            )
            eq_raw = body.get("eqBands")
            eq = normalize_eq_bands(eq_raw if isinstance(eq_raw, list) else None)
            profile = FilterProfile(
                key=str(body.get("key") or "custom")[:32],
                label=str(body.get("label") or "Custom Studio")[:64],
                speed=s,
                pitch=p,
                bass=b,
                treble=t,
                loudnorm=bool(body.get("loudnorm", False)),
                compressor=bool(body.get("compressor", False)),
                stereo_width=sw,
                mono=bool(body.get("mono", False)),
                vocal_boost=bool(body.get("vocalBoost", False)),
                reverb=rev,
                echo=bool(body.get("echo", False)),
                eq_bands=eq,
            )

        if player.state in {PlayerState.PLAYING, PlayerState.PAUSED}:
            await player.apply_filter(profile)
        else:
            async with player.lock:
                player.filter_profile = profile
        await self.ws_hub.broadcast_state(gid, bot_index=bidx)
        return web.json_response(
            {
                "ok": True,
                "state": await serialize_player_state(self.bot, gid, bot_index=bidx, member=member),
            }
        )

    async def queue_reorder(self, request: web.Request) -> web.Response:
        _, gid, bidx, member, player, body = await self._control_guard(request)
        from_pos = _safe_int(body.get("fromPos", body.get("from_pos", 0)), "fromPos")
        to_pos = _safe_int(body.get("toPos", body.get("to_pos", 0)), "toPos")
        async with player.lock:
            try:
                player.queue.move(from_pos, to_pos)
                player.schedule_preresolve()
            except IndexError as exc:
                return web.json_response({"error": str(exc)}, status=400)
        await self.ws_hub.broadcast_state(gid, bot_index=bidx)
        return web.json_response(
            {
                "ok": True,
                "state": await serialize_player_state(self.bot, gid, bot_index=bidx, member=member),
            }
        )

    async def queue_jump(self, request: web.Request) -> web.Response:
        _, gid, bidx, member, player, body = await self._control_guard(request)
        pos = _safe_int(body.get("position", body.get("pos", 0)), "queue position")
        if pos < 1:
            return web.json_response({"error": "Queue position must be >= 1."}, status=400)
        try:
            jumped = await player.jump(pos)
        except IndexError as exc:
            return web.json_response({"error": str(exc)}, status=400)
        await self.ws_hub.broadcast_state(gid, bot_index=bidx)
        return web.json_response(
            {
                "ok": True,
                "jumpedTitle": jumped.metadata.title,
                "state": await serialize_player_state(self.bot, gid, bot_index=bidx, member=member),
            }
        )

    async def queue_vote(self, request: web.Request) -> web.Response:
        sess = self._require_session(request, mutation=True)
        gid = _parse_int_param(request.match_info["guild_id"], "guild_id")
        body = await _json_body(request)
        bidx = _bot_index_param(request, body)
        pos = _safe_int(body.get("position", body.get("pos", 0)), "queue position")
        if pos < 1:
            return web.json_response({"error": "Queue position must be >= 1."}, status=400)
        try:
            settings = await self.bot.settings_repo.get_settings(gid)
            player = self.bot.players.get(gid, bot_index=bidx)
            _, member, _, _ = await authorize_guild_member_async(
                self.bot, sess, gid, player=player, settings=settings
            )
        except PermissionError as exc:
            raise web.HTTPForbidden(
                text=json.dumps({"error": str(exc)}), content_type="application/json"
            ) from exc
        except LookupError as exc:
            raise web.HTTPNotFound(
                text=json.dumps({"error": str(exc)}), content_type="application/json"
            ) from exc

        # Listeners must be in the bot's active voice channel to vote tracks up.
        vc = player.get_voice_client()
        vc_chan = getattr(vc, "channel", None) if vc is not None else None
        if vc_chan is not None and not can_control_track(member, player, settings):
            member_voice = getattr(member, "voice", None)
            member_chan = getattr(member_voice, "channel", None) if member_voice else None
            if member_chan is None or member_chan.id != vc_chan.id:
                raise web.HTTPForbidden(
                    text=json.dumps(
                        {"error": "Join the bot's voice channel to upvote queued tracks."}
                    ),
                    content_type="application/json",
                )

        async with player.lock:
            try:
                track, upvoted, new_pos = player.queue.toggle_upvote(pos, member.id)
                if new_pos != pos:
                    player.schedule_preresolve()
            except IndexError as exc:
                return web.json_response({"error": str(exc)}, status=400)
        await self.ws_hub.broadcast_state(gid, bot_index=bidx)
        return web.json_response(
            {
                "ok": True,
                "upvoted": upvoted,
                "votes": len(track.upvotes),
                "newPosition": new_pos,
                "title": track.metadata.title,
                "state": await serialize_player_state(self.bot, gid, bot_index=bidx, member=member),
            }
        )

    async def guild_stats(self, request: web.Request) -> web.Response:
        sess = self._require_session(request, mutation=False)
        gid = _parse_int_param(request.match_info["guild_id"], "guild_id")
        raw_days = (request.query.get("days") or "30").strip().lower()
        days_map: dict[str, int | None] = {"7": 7, "30": 30, "90": 90, "365": 365, "all": None}
        if raw_days not in days_map:
            raw_days = "30"
        days = days_map[raw_days]
        try:
            settings = await self.bot.settings_repo.get_settings(gid)
            player = self.bot.players.get(gid, bot_index=0)
            guild, member, _, _ = await authorize_guild_member_async(
                self.bot, sess, gid, player=player, settings=settings
            )
        except PermissionError as exc:
            raise web.HTTPForbidden(
                text=json.dumps({"error": str(exc)}), content_type="application/json"
            ) from exc
        except LookupError as exc:
            raise web.HTTPNotFound(
                text=json.dumps({"error": str(exc)}), content_type="application/json"
            ) from exc

        guild_wrapped, guild_top_provider = await self.bot.history_repo.get_wrapped_summary(
            guild_id=gid, days=days, top_n=8
        )
        user_wrapped, user_top_provider = await self.bot.history_repo.get_wrapped_summary(
            guild_id=gid, user_id=member.id, days=days, top_n=5
        )
        user_streak_days = await self.bot.history_repo.get_user_streak_days(member.id, guild_id=gid)
        listener_rows = await self.bot.history_repo.get_guild_leaderboard(gid, limit=10)
        quiz_rows = await self.bot.quiz_repo.get_leaderboard(gid, limit=10)

        def _resolve_name(uid: int) -> str:
            m = guild.get_member(uid)
            return (
                str(getattr(m, "display_name", uid)) if m is not None else f"User {str(uid)[-4:]}"
            )

        return web.json_response(
            {
                "guildId": str(gid),
                "period": raw_days,
                "guild": {
                    "totalPlays": guild_wrapped.total_plays,
                    "totalDurationSeconds": guild_wrapped.total_duration_seconds,
                    "topProvider": guild_top_provider,
                    "topTracks": [
                        {"label": e.label, "count": e.count} for e in guild_wrapped.top_tracks
                    ],
                    "topArtists": [
                        {"label": e.label, "count": e.count} for e in guild_wrapped.top_artists
                    ],
                },
                "personal": {
                    "totalPlays": user_wrapped.total_plays,
                    "totalDurationSeconds": user_wrapped.total_duration_seconds,
                    "topProvider": user_top_provider,
                    "streakDays": user_streak_days,
                    "topTracks": [
                        {"label": e.label, "count": e.count} for e in user_wrapped.top_tracks
                    ],
                    "topArtists": [
                        {"label": e.label, "count": e.count} for e in user_wrapped.top_artists
                    ],
                },
                "listeners": [
                    {
                        "rank": idx,
                        "userId": str(uid),
                        "name": _resolve_name(uid),
                        "plays": plays,
                        "durationSeconds": dur,
                    }
                    for idx, (uid, plays, dur) in enumerate(listener_rows, start=1)
                ],
                "quizLeaderboard": [
                    {
                        "rank": idx,
                        "userId": str(rec.user_id),
                        "name": _resolve_name(rec.user_id),
                        "points": rec.points,
                        "wins": rec.wins,
                        "gamesPlayed": rec.games_played,
                    }
                    for idx, rec in enumerate(quiz_rows, start=1)
                ],
            }
        )

    async def queue_shuffle(self, request: web.Request) -> web.Response:
        _, gid, bidx, member, player, body = await self._control_guard(request)
        smart = bool(body.get("smart", False))
        recent = (
            await self.bot.history_repo.get_recent_track_urls(gid, limit=25) if smart else set()
        )
        async with player.lock:
            if smart:
                player.queue.smart_shuffle(recent_urls=recent)
            else:
                player.queue.shuffle()
            player.schedule_preresolve()
        await self.ws_hub.broadcast_state(gid, bot_index=bidx)
        return web.json_response(
            {
                "ok": True,
                "state": await serialize_player_state(self.bot, gid, bot_index=bidx, member=member),
            }
        )

    async def queue_reverse(self, request: web.Request) -> web.Response:
        _, gid, bidx, member, player, _ = await self._control_guard(request)
        async with player.lock:
            count = player.queue.reverse()
            player.schedule_preresolve()
        await self.ws_hub.broadcast_state(gid, bot_index=bidx)
        return web.json_response(
            {
                "ok": True,
                "count": count,
                "state": await serialize_player_state(self.bot, gid, bot_index=bidx, member=member),
            }
        )

    async def queue_dedupe(self, request: web.Request) -> web.Response:
        _, gid, bidx, member, player, _ = await self._control_guard(request)
        async with player.lock:
            removed = player.queue.dedupe()
            player.schedule_preresolve()
        await self.ws_hub.broadcast_state(gid, bot_index=bidx)
        return web.json_response(
            {
                "ok": True,
                "removed": removed,
                "state": await serialize_player_state(self.bot, gid, bot_index=bidx, member=member),
            }
        )

    async def queue_undo(self, request: web.Request) -> web.Response:
        _, gid, bidx, member, player, _ = await self._control_guard(request)
        async with player.lock:
            result = player.queue.undo()
            if result is not None:
                player.schedule_preresolve()
        if result is None:
            return web.json_response({"error": "Nothing to undo in the queue."}, status=400)
        label, count = result
        await self.ws_hub.broadcast_state(gid, bot_index=bidx)
        return web.json_response(
            {
                "ok": True,
                "label": label,
                "count": count,
                "state": await serialize_player_state(self.bot, gid, bot_index=bidx, member=member),
            }
        )

    async def queue_bulk(self, request: web.Request) -> web.Response:
        sess = self._require_session(request, mutation=True)
        gid = _parse_int_param(request.match_info["guild_id"], "guild_id")
        body = await _json_body(request)
        bidx = _bot_index_param(request, body)
        try:
            settings = await self.bot.settings_repo.get_settings(gid)
            player = self.bot.players.get(gid, bot_index=bidx)
            _, member, _, _ = await authorize_guild_member_async(
                self.bot, sess, gid, player=player, settings=settings
            )
        except PermissionError as exc:
            raise web.HTTPForbidden(
                text=json.dumps({"error": str(exc)}), content_type="application/json"
            ) from exc
        except LookupError as exc:
            raise web.HTTPNotFound(
                text=json.dumps({"error": str(exc)}), content_type="application/json"
            ) from exc

        action = str(body.get("action") or "").strip().lower()
        raw_positions = body.get("positions")
        if action not in {"remove", "move_top"}:
            return web.json_response(
                {"error": "action must be 'remove' or 'move_top'."}, status=400
            )
        if not isinstance(raw_positions, list) or not raw_positions:
            return web.json_response({"error": "positions must be a non-empty array."}, status=400)

        pos_set: set[int] = set()
        for raw_p in raw_positions[:200]:
            pos_val = _safe_int(raw_p, "positions")
            if pos_val >= 1:
                pos_set.add(pos_val)
        if not pos_set:
            return web.json_response({"error": "No valid queue positions supplied."}, status=400)

        is_dj = is_dj_or_admin(member, settings)
        if action == "move_top" and not can_control_track(member, player, settings):
            return web.json_response(
                {"error": "Only a DJ or active requester can reorder the queue."}, status=403
            )

        async with player.lock:
            valid = {p for p in pos_set if 1 <= p <= len(player.queue)}
            if not valid:
                return web.json_response(
                    {"error": "Selected positions are out of range."}, status=400
                )
            if action == "remove":
                if not is_dj:
                    for p in valid:
                        if player.queue.items[p - 1].requester_id != member.id:
                            return web.json_response(
                                {
                                    "error": "You can only bulk-remove tracks you requested unless you are a DJ."
                                },
                                status=403,
                            )
                removed = player.queue.remove_positions(valid)
                affected = len(removed)
            else:
                affected = player.queue.move_positions_to_top(valid)
            player.schedule_preresolve()

        await self.ws_hub.broadcast_state(gid, bot_index=bidx)
        return web.json_response(
            {
                "ok": True,
                "action": action,
                "affected": affected,
                "state": await serialize_player_state(self.bot, gid, bot_index=bidx, member=member),
            }
        )

    async def queue_clear(self, request: web.Request) -> web.Response:
        _, gid, bidx, member, player, _ = await self._control_guard(request)
        async with player.lock:
            cleared = player.queue.clear()
        await log_audit_event(
            self.bot,
            gid,
            "Web/Activity Queue Cleared",
            f"Cleared **{cleared}** queued track(s) from Companion/Activity.",
            actor_id=member.id,
        )
        await self.ws_hub.broadcast_state(gid, bot_index=bidx)
        return web.json_response(
            {
                "ok": True,
                "cleared": cleared,
                "state": await serialize_player_state(self.bot, gid, bot_index=bidx, member=member),
            }
        )

    async def queue_remove(self, request: web.Request) -> web.Response:
        sess = self._require_session(request, mutation=True)
        gid = _parse_int_param(request.match_info["guild_id"], "guild_id")
        pos = _parse_int_param(request.match_info["pos"], "pos")
        bidx = _bot_index_param(request)
        try:
            settings = await self.bot.settings_repo.get_settings(gid)
            player = self.bot.players.get(gid, bot_index=bidx)
            _, member, _, _ = await authorize_guild_member_async(
                self.bot, sess, gid, player=player, settings=settings
            )
        except PermissionError as exc:
            raise web.HTTPForbidden(
                text=json.dumps({"error": str(exc)}), content_type="application/json"
            ) from exc
        except LookupError as exc:
            raise web.HTTPNotFound(
                text=json.dumps({"error": str(exc)}), content_type="application/json"
            ) from exc

        is_dj = is_dj_or_admin(member, settings)
        async with player.lock:
            if pos < 1 or pos > len(player.queue):
                return web.json_response({"error": "Position out of range."}, status=400)
            target = player.queue.items[pos - 1]
            if not is_dj and target.requester_id != member.id:
                return web.json_response(
                    {"error": "You can only remove tracks you requested unless you are a DJ."},
                    status=403,
                )
            removed = player.queue.remove(pos)
            player.schedule_preresolve()
        await self.ws_hub.broadcast_state(gid, bot_index=bidx)
        return web.json_response(
            {
                "ok": True,
                "removedTitle": removed.metadata.title,
                "state": await serialize_player_state(self.bot, gid, bot_index=bidx, member=member),
            }
        )

    async def playlists_list(self, request: web.Request) -> web.Response:
        sess = self._require_session(request)
        gid = _parse_int_param(request.match_info["guild_id"], "guild_id")
        try:
            settings = await self.bot.settings_repo.get_settings(gid)
            await authorize_guild_member_async(self.bot, sess, gid, settings=settings)
        except PermissionError as exc:
            raise web.HTTPForbidden(
                text=json.dumps({"error": str(exc)}), content_type="application/json"
            ) from exc
        except LookupError as exc:
            raise web.HTTPNotFound(
                text=json.dumps({"error": str(exc)}), content_type="application/json"
            ) from exc

        pls = await self.bot.playlist_repo.list_accessible_playlists(gid, sess.user_id)
        return web.json_response(
            {
                "playlists": [
                    {
                        "id": pl.id,
                        "name": pl.name,
                        "ownerId": str(pl.owner_id),
                        "isOwner": pl.owner_id == sess.user_id,
                        "visibility": pl.visibility,
                        "itemCount": pl.item_count,
                        "voteScore": pl.vote_score,
                        "shareCode": pl.share_code,
                    }
                    for pl in pls
                ]
            }
        )

    async def playlists_create(self, request: web.Request) -> web.Response:
        sess = self._require_session(request, mutation=True)
        gid = _parse_int_param(request.match_info["guild_id"], "guild_id")
        body = await _json_body(request)
        try:
            settings = await self.bot.settings_repo.get_settings(gid)
            await authorize_guild_member_async(self.bot, sess, gid, settings=settings)
        except PermissionError as exc:
            raise web.HTTPForbidden(
                text=json.dumps({"error": str(exc)}), content_type="application/json"
            ) from exc
        except LookupError as exc:
            raise web.HTTPNotFound(
                text=json.dumps({"error": str(exc)}), content_type="application/json"
            ) from exc

        name = str(body.get("name") or "").strip()[:60]
        vis = "shared" if body.get("visibility") == "shared" else "private"
        from_queue = bool(body.get("fromQueue", False))
        bidx = _bot_index_param(request, body)
        try:
            pl = await self.bot.playlist_repo.create_playlist(
                gid, sess.user_id, name, visibility=vis
            )
            if from_queue:
                player = self.bot.players.get(gid, bot_index=bidx)
                async with player.lock:
                    q_tracks = ([player.current] if player.current else []) + list(
                        player.queue.items
                    )
                if q_tracks:
                    await self.bot.playlist_repo.add_items(
                        pl.id,
                        sess.user_id,
                        [
                            TrackInput(
                                title=t.metadata.title,
                                url=t.metadata.webpage_url,
                                artist=t.metadata.artist,
                                duration=t.metadata.duration,
                                thumbnail_url=t.metadata.thumbnail_url,
                                provider=t.metadata.provider,
                            )
                            for t in q_tracks
                        ],
                    )
            await self.ws_hub.broadcast_guild_event(
                gid,
                {
                    "type": "playlist_updated",
                    "guildId": str(gid),
                    "action": "create",
                    "name": pl.name,
                },
            )
            return web.json_response({"ok": True, "name": pl.name, "visibility": pl.visibility})
        except ValueError as exc:
            return web.json_response({"error": str(exc)}, status=400)

    async def playlists_play(self, request: web.Request) -> web.Response:
        sess = self._require_session(request, mutation=True)
        gid = _parse_int_param(request.match_info["guild_id"], "guild_id")
        name = request.match_info["name"]
        body = await _json_body(request)
        bidx = _bot_index_param(request, body)
        try:
            settings = await self.bot.settings_repo.get_settings(gid)
            guild, member, _, _ = await authorize_guild_member_async(
                self.bot, sess, gid, settings=settings
            )
        except PermissionError as exc:
            raise web.HTTPForbidden(
                text=json.dumps({"error": str(exc)}), content_type="application/json"
            ) from exc
        except LookupError as exc:
            raise web.HTTPNotFound(
                text=json.dumps({"error": str(exc)}), content_type="application/json"
            ) from exc

        is_dj = is_dj_or_admin(member, settings)
        if settings.dj_only_queue and not is_dj:
            return web.json_response(
                {"error": "This server currently restricts queueing to DJs and admins."},
                status=403,
            )

        pl = await self.bot.playlist_repo.get_accessible_playlist(gid, sess.user_id, name)
        if pl is None:
            return web.json_response({"error": f"Playlist '{name}' not found."}, status=404)
        items = await self.bot.playlist_repo.get_items(pl.id)
        if not items:
            return web.json_response({"error": "Playlist is empty."}, status=400)
        try:
            vc_channel, player = self._select_player_for_vc(guild, member, body, gid, bidx)
        except (ValueError, OrchestraBusyError) as exc:
            return web.json_response({"error": str(exc)}, status=400)
        if getattr(player, "is_locked_down", False) and not is_dj:
            mins = max(1, (int(getattr(player, "lockdown_remaining_seconds", 60)) + 59) // 60)
            return web.json_response(
                {
                    "error": (
                        "Queueing is temporarily restricted to DJs and managers "
                        f"for {mins} more minute(s)."
                    )
                },
                status=403,
            )

        from szeckbot.providers.models import TrackMetadata

        queued: list[QueuedTrack] = []
        skipped_count = 0
        existing_user_count = player.queue.count_for_requester(member.id)
        registry = getattr(self.bot, "provider_registry", None)
        for it in items:
            if registry is not None and not registry.is_source_allowed(
                it.provider,
                enabled_sources_csv=settings.enabled_sources,
                disabled_sources_csv=settings.disabled_sources,
            ):
                skipped_count += 1
                continue
            try:
                check_blocked_content(f"{it.title} {it.artist} {it.url}".strip(), settings)
            except ValueError:
                continue
            if (
                not is_dj
                and settings.max_track_duration > 0
                and it.duration
                and it.duration > settings.max_track_duration
            ):
                continue
            if not is_dj and len(player.queue) + len(queued) >= settings.max_queue_size:
                break
            if (
                not is_dj
                and settings.max_user_queue_items > 0
                and existing_user_count + len(queued) >= settings.max_user_queue_items
            ):
                break
            queued.append(
                QueuedTrack(
                    metadata=TrackMetadata(
                        track_id=it.url,
                        title=it.title,
                        artist=it.artist,
                        webpage_url=it.url,
                        provider=it.provider,
                        duration=it.duration,
                        thumbnail_url=it.thumbnail_url,
                        needs_stream_refresh=True,
                    ),
                    requester_id=member.id,
                    requester_name=member.display_name,
                    request_channel_id=player.last_text_channel_id or 0,
                )
            )
        if not queued:
            return web.json_response(
                {"error": "No playlist tracks fit the server duration, source, or queue limits."},
                status=400,
            )
        await player.enqueue_and_play(queued, vc_channel)
        await self.ws_hub.broadcast_state(gid, bot_index=player.bot_index)
        skipped_count = len(items) - len(queued)
        return web.json_response(
            {"ok": True, "queuedCount": len(queued), "skippedCount": skipped_count}
        )

    async def playlists_delete(self, request: web.Request) -> web.Response:
        sess = self._require_session(request, mutation=True)
        gid = _parse_int_param(request.match_info["guild_id"], "guild_id")
        name = request.match_info["name"]
        try:
            settings = await self.bot.settings_repo.get_settings(gid)
            await authorize_guild_member_async(self.bot, sess, gid, settings=settings)
        except PermissionError as exc:
            raise web.HTTPForbidden(
                text=json.dumps({"error": str(exc)}), content_type="application/json"
            ) from exc
        except LookupError as exc:
            raise web.HTTPNotFound(
                text=json.dumps({"error": str(exc)}), content_type="application/json"
            ) from exc

        deleted = await self.bot.playlist_repo.delete_playlist(gid, sess.user_id, name)
        if not deleted:
            return web.json_response(
                {"error": "Playlist not found or not owned by you."}, status=404
            )
        await self.ws_hub.broadcast_guild_event(
            gid, {"type": "playlist_updated", "guildId": str(gid), "action": "delete", "name": name}
        )
        return web.json_response({"ok": True})

    async def _playlist_auth(
        self, request: web.Request, *, mutation: bool = False
    ) -> tuple[WebSession, int]:
        sess = self._require_session(request, mutation=mutation)
        gid = _parse_int_param(request.match_info["guild_id"], "guild_id")
        try:
            settings = await self.bot.settings_repo.get_settings(gid)
            await authorize_guild_member_async(self.bot, sess, gid, settings=settings)
        except PermissionError as exc:
            raise web.HTTPForbidden(
                text=json.dumps({"error": str(exc)}), content_type="application/json"
            ) from exc
        except LookupError as exc:
            raise web.HTTPNotFound(
                text=json.dumps({"error": str(exc)}), content_type="application/json"
            ) from exc
        return sess, gid

    async def playlists_detail(self, request: web.Request) -> web.Response:
        sess, gid = await self._playlist_auth(request, mutation=False)
        name = request.match_info["name"]
        pl = await self.bot.playlist_repo.get_accessible_playlist(gid, sess.user_id, name)
        if pl is None:
            return web.json_response({"error": f"Playlist '{name}' not found."}, status=404)
        items = await self.bot.playlist_repo.get_items(pl.id)
        return web.json_response(
            {
                "playlist": {
                    "id": pl.id,
                    "name": pl.name,
                    "ownerId": str(pl.owner_id),
                    "isOwner": pl.owner_id == sess.user_id,
                    "visibility": pl.visibility,
                    "itemCount": len(items),
                    "voteScore": pl.vote_score,
                    "shareCode": pl.share_code,
                },
                "items": [
                    {
                        "position": it.position,
                        "title": it.title,
                        "artist": it.artist,
                        "url": it.url,
                        "duration": it.duration,
                        "provider": it.provider,
                        "thumbnailUrl": it.thumbnail_url,
                    }
                    for it in items
                ],
            }
        )

    async def playlists_update(self, request: web.Request) -> web.Response:
        sess, gid = await self._playlist_auth(request, mutation=True)
        name = request.match_info["name"]
        body = await _json_body(request)
        current_name = name
        updated = None
        try:
            if "newName" in body:
                new_name = str(body["newName"] or "").strip()[:60]
                updated = await self.bot.playlist_repo.rename_playlist(
                    gid, sess.user_id, current_name, new_name
                )
                current_name = updated.name
            if "visibility" in body:
                vis = str(body["visibility"] or "").strip().lower()
                updated = await self.bot.playlist_repo.set_visibility(
                    gid, sess.user_id, current_name, vis
                )
        except ValueError as exc:
            return web.json_response({"error": str(exc)}, status=400)
        if updated is None:
            return web.json_response({"error": "No valid playlist updates provided."}, status=400)
        await self.ws_hub.broadcast_guild_event(
            gid,
            {
                "type": "playlist_updated",
                "guildId": str(gid),
                "action": "update",
                "name": updated.name,
            },
        )
        return web.json_response(
            {
                "ok": True,
                "playlist": {
                    "id": updated.id,
                    "name": updated.name,
                    "ownerId": str(updated.owner_id),
                    "isOwner": True,
                    "visibility": updated.visibility,
                    "itemCount": updated.item_count,
                    "voteScore": updated.vote_score,
                    "shareCode": updated.share_code,
                },
            }
        )

    async def playlists_add_item(self, request: web.Request) -> web.Response:
        sess, gid = await self._playlist_auth(request, mutation=True)
        name = request.match_info["name"]
        body = await _json_body(request)
        pl = await self.bot.playlist_repo.get_accessible_playlist(gid, sess.user_id, name)
        if pl is None or pl.owner_id != sess.user_id:
            return web.json_response(
                {"error": "Playlist not found or not owned by you."}, status=404
            )
        track_in: TrackInput | None = None
        if bool(body.get("fromCurrent", False)):
            bidx = _bot_index_param(request, body)
            player = self.bot.players.get(gid, bot_index=bidx)
            if player.current is None:
                return web.json_response({"error": "No track is currently playing."}, status=400)
            m = player.current.metadata
            track_in = TrackInput(
                title=m.title,
                url=m.webpage_url,
                artist=m.artist,
                duration=m.duration,
                thumbnail_url=m.thumbnail_url,
                provider=m.provider,
            )
        else:
            raw_url = str(body.get("url") or "").strip()[:500]
            raw_title = str(body.get("title") or "").strip()[:160]
            if not raw_url or not raw_title:
                return web.json_response({"error": "Both url and title are required."}, status=400)
            from urllib.parse import urlsplit

            parsed = urlsplit(raw_url)
            if parsed.scheme.lower() not in {"http", "https"} or not parsed.netloc:
                return web.json_response({"error": "Track URL must be http or https."}, status=400)
            try:
                safe_url = await validate_http_url_async(raw_url)
            except SSRFError as exc:
                return web.json_response({"error": f"Track URL rejected: {exc}"}, status=400)
            raw_dur = body.get("duration")
            duration_val = _safe_int(raw_dur, "duration") if raw_dur is not None else None
            track_in = TrackInput(
                title=raw_title,
                url=safe_url,
                artist=str(body.get("artist") or "Unknown").strip()[:120],
                duration=duration_val if duration_val and duration_val > 0 else None,
                thumbnail_url=None,
                provider=str(body.get("provider") or "direct").strip()[:32],
            )
        added = await self.bot.playlist_repo.add_items(pl.id, sess.user_id, [track_in])
        items = await self.bot.playlist_repo.get_items(pl.id)
        await self.ws_hub.broadcast_guild_event(
            gid,
            {
                "type": "playlist_updated",
                "guildId": str(gid),
                "action": "add_item",
                "name": pl.name,
            },
        )
        return web.json_response(
            {
                "ok": True,
                "added": added,
                "items": [
                    {
                        "position": it.position,
                        "title": it.title,
                        "artist": it.artist,
                        "url": it.url,
                        "duration": it.duration,
                        "provider": it.provider,
                        "thumbnailUrl": it.thumbnail_url,
                    }
                    for it in items
                ],
            }
        )

    async def playlists_remove_item(self, request: web.Request) -> web.Response:
        sess, gid = await self._playlist_auth(request, mutation=True)
        name = request.match_info["name"]
        pos = _parse_int_param(request.match_info["pos"], "pos")
        pl = await self.bot.playlist_repo.get_accessible_playlist(gid, sess.user_id, name)
        if pl is None or pl.owner_id != sess.user_id:
            return web.json_response(
                {"error": "Playlist not found or not owned by you."}, status=404
            )
        removed = await self.bot.playlist_repo.remove_item(pl.id, pos)
        if removed is None:
            return web.json_response({"error": "Playlist item position not found."}, status=404)
        items = await self.bot.playlist_repo.get_items(pl.id)
        await self.ws_hub.broadcast_guild_event(
            gid,
            {
                "type": "playlist_updated",
                "guildId": str(gid),
                "action": "remove_item",
                "name": pl.name,
            },
        )
        return web.json_response(
            {
                "ok": True,
                "removedTitle": removed.title,
                "items": [
                    {
                        "position": it.position,
                        "title": it.title,
                        "artist": it.artist,
                        "url": it.url,
                        "duration": it.duration,
                        "provider": it.provider,
                        "thumbnailUrl": it.thumbnail_url,
                    }
                    for it in items
                ],
            }
        )

    async def playlists_reorder_item(self, request: web.Request) -> web.Response:
        sess, gid = await self._playlist_auth(request, mutation=True)
        name = request.match_info["name"]
        body = await _json_body(request)
        from_pos = _safe_int(body.get("fromPos"), "fromPos")
        to_pos = _safe_int(body.get("toPos"), "toPos")
        pl = await self.bot.playlist_repo.get_accessible_playlist(gid, sess.user_id, name)
        if pl is None or pl.owner_id != sess.user_id:
            return web.json_response(
                {"error": "Playlist not found or not owned by you."}, status=404
            )
        ok = await self.bot.playlist_repo.move_item(pl.id, from_pos, to_pos)
        if not ok:
            return web.json_response({"error": "Position out of range."}, status=400)
        items = await self.bot.playlist_repo.get_items(pl.id)
        await self.ws_hub.broadcast_guild_event(
            gid,
            {"type": "playlist_updated", "guildId": str(gid), "action": "reorder", "name": pl.name},
        )
        return web.json_response(
            {
                "ok": True,
                "items": [
                    {
                        "position": it.position,
                        "title": it.title,
                        "artist": it.artist,
                        "url": it.url,
                        "duration": it.duration,
                        "provider": it.provider,
                        "thumbnailUrl": it.thumbnail_url,
                    }
                    for it in items
                ],
            }
        )

    async def playlists_share(self, request: web.Request) -> web.Response:
        sess, gid = await self._playlist_auth(request, mutation=True)
        name = request.match_info["name"]
        try:
            code = await self.bot.playlist_repo.generate_share_code(gid, sess.user_id, name)
            return web.json_response({"ok": True, "shareCode": code})
        except ValueError as exc:
            return web.json_response({"error": str(exc)}, status=404)

    async def playlists_clone(self, request: web.Request) -> web.Response:
        sess, gid = await self._playlist_auth(request, mutation=True)
        body = await _json_body(request)
        code = str(body.get("shareCode") or "").strip().upper()
        if not code:
            return web.json_response({"error": "Missing shareCode."}, status=400)
        try:
            cloned = await self.bot.playlist_repo.clone_by_share_code(
                code, target_guild_id=gid, new_owner_id=sess.user_id
            )
            return web.json_response(
                {
                    "ok": True,
                    "playlist": {
                        "id": cloned.id,
                        "name": cloned.name,
                        "ownerId": str(cloned.owner_id),
                        "isOwner": True,
                        "visibility": cloned.visibility,
                        "itemCount": cloned.item_count,
                        "voteScore": cloned.vote_score,
                        "shareCode": cloned.share_code,
                    },
                }
            )
        except ValueError as exc:
            return web.json_response({"error": str(exc)}, status=400)

    async def playlists_export(self, request: web.Request) -> web.Response:
        sess, gid = await self._playlist_auth(request, mutation=False)
        name = request.match_info["name"]
        fmt = (request.query.get("format") or "json").strip().lower()
        pl = await self.bot.playlist_repo.get_accessible_playlist(gid, sess.user_id, name)
        if pl is None:
            return web.json_response({"error": f"Playlist '{name}' not found."}, status=404)
        data = await self.bot.playlist_repo.export_playlist_data(pl.id)
        if data is None:
            return web.json_response({"error": "Playlist data could not be loaded."}, status=404)
        safe_slug = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in pl.name).strip("_")
        if fmt in {"txt", "text"}:
            from szeckbot.playlists_io import format_playlist_export_text

            body_text = format_playlist_export_text(data.get("items", []))
            return web.Response(
                text=body_text,
                content_type="text/plain",
                headers={
                    "Content-Disposition": f'attachment; filename="szeckbot-playlist-{safe_slug or pl.id}.txt"',
                    "X-Content-Type-Options": "nosniff",
                },
            )
        return web.Response(
            text=json.dumps(data, indent=2, ensure_ascii=False),
            content_type="application/json",
            headers={
                "Content-Disposition": f'attachment; filename="szeckbot-playlist-{safe_slug or pl.id}.json"',
                "X-Content-Type-Options": "nosniff",
            },
        )

    async def playlists_import(self, request: web.Request) -> web.Response:
        sess, gid = await self._playlist_auth(request, mutation=True)
        body = await _json_body(request)
        raw_content = str(body.get("content") or "").strip()
        if not raw_content:
            return web.json_response({"error": "Missing playlist import content."}, status=400)
        if len(raw_content.encode("utf-8")) > 2 * 1024 * 1024:
            return web.json_response({"error": "Playlist payload exceeds 2 MiB limit."}, status=413)
        from szeckbot.playlists_io import parse_playlist_import_payload

        settings = await self.bot.settings_repo.get_settings(gid)
        max_items = getattr(self.bot.playlist_repo, "max_items_per_playlist", 100)
        try:
            suggested_name, parsed_items = parse_playlist_import_payload(
                raw_content.encode("utf-8"), max_items=max_items
            )
        except ValueError as exc:
            return web.json_response({"error": str(exc)}, status=400)

        target_name = str(body.get("name") or suggested_name or "").strip()[:60]
        if not target_name:
            return web.json_response({"error": "Playlist name is required."}, status=400)
        vis = "shared" if body.get("visibility") == "shared" else "private"
        registry = getattr(self.bot, "provider_registry", None)
        inputs: list[TrackInput] = []
        skipped = 0
        for row in parsed_items:
            try:
                safe_url = await validate_http_url_async(str(row["url"]))
            except SSRFError:
                skipped += 1
                continue
            if registry is not None and not registry.is_source_allowed(
                str(row["provider"]),
                enabled_sources_csv=settings.enabled_sources,
                disabled_sources_csv=settings.disabled_sources,
            ):
                skipped += 1
                continue
            try:
                check_blocked_content(f"{row['title']} {row['artist']} {safe_url}", settings)
            except ValueError:
                skipped += 1
                continue
            inputs.append(
                TrackInput(
                    title=str(row["title"]),
                    url=safe_url,
                    artist=str(row["artist"]),
                    duration=row["duration"],
                    thumbnail_url=None,
                    provider=str(row["provider"]),
                )
            )
        if not inputs:
            return web.json_response(
                {"error": "No imported tracks passed SSRF, source policy, or moderation checks."},
                status=400,
            )
        try:
            pl = await self.bot.playlist_repo.create_playlist(
                gid, sess.user_id, target_name, visibility=vis
            )
            added = await self.bot.playlist_repo.add_items(pl.id, sess.user_id, inputs)
        except ValueError as exc:
            return web.json_response({"error": str(exc)}, status=400)
        await self.ws_hub.broadcast_guild_event(
            gid,
            {"type": "playlist_updated", "guildId": str(gid), "action": "import", "name": pl.name},
        )
        return web.json_response(
            {"ok": True, "name": pl.name, "importedCount": added, "skippedCount": skipped}
        )

    async def favorites_list(self, request: web.Request) -> web.Response:
        sess = self._require_session(request)
        favs = await self.bot.favorites_repo.list_favorites(sess.user_id, limit=50)
        return web.json_response(
            {
                "favorites": [
                    {
                        "title": f.title,
                        "artist": f.artist,
                        "url": f.url,
                        "duration": f.duration,
                        "provider": f.provider,
                        "thumbnailUrl": f.thumbnail_url,
                    }
                    for f in favs
                ]
            }
        )

    async def favorites_toggle(self, request: web.Request) -> web.Response:
        sess = self._require_session(request, mutation=True)
        body = await _json_body(request)
        gid_raw = str(body.get("guildId") or body.get("guild_id") or "")
        bidx = _bot_index_param(request, body)

        url = str(body.get("url") or "").strip()[:500]
        title = str(body.get("title") or "").strip()[:200]
        artist = str(body.get("artist") or "Unknown").strip()[:120]
        provider = str(body.get("provider") or "youtube").strip()[:40]
        dur = body.get("duration")
        thumb = str(body.get("thumbnailUrl") or "").strip()[:500] or None

        if not url and gid_raw.isdigit():
            gid = int(gid_raw)
            try:
                settings = await self.bot.settings_repo.get_settings(gid)
                await authorize_guild_member_async(self.bot, sess, gid, settings=settings)
            except PermissionError as exc:
                raise web.HTTPForbidden(
                    text=json.dumps({"error": str(exc)}), content_type="application/json"
                ) from exc
            except LookupError as exc:
                raise web.HTTPNotFound(
                    text=json.dumps({"error": str(exc)}), content_type="application/json"
                ) from exc
            player = self.bot.players.get(gid, bot_index=bidx)
            if player.current is not None:
                m = player.current.metadata
                url = m.webpage_url
                title = m.title
                artist = m.artist
                provider = m.provider
                dur = m.duration
                thumb = m.thumbnail_url

        if not url or not title:
            raise web.HTTPBadRequest(
                text=json.dumps({"error": "No track specified to favorite."}),
                content_type="application/json",
            )
        try:
            url = await validate_http_url_async(url)
        except SSRFError as exc:
            raise web.HTTPBadRequest(
                text=json.dumps({"error": f"Favorite track URL rejected: {exc}"}),
                content_type="application/json",
            ) from exc
        if thumb:
            try:
                thumb = await validate_http_url_async(thumb)
            except SSRFError:
                thumb = None
        parsed_dur = (
            dur if isinstance(dur, int) and not isinstance(dur, bool) and dur >= 0 else None
        )
        added = await self.bot.favorites_repo.toggle_favorite(
            sess.user_id,
            TrackInput(
                title=title,
                url=url,
                artist=artist,
                duration=parsed_dur,
                thumbnail_url=thumb,
                provider=provider,
            ),
        )
        return web.json_response({"ok": True, "favorited": added})

    async def favorites_play(self, request: web.Request) -> web.Response:
        sess = self._require_session(request, mutation=True)
        gid = _parse_int_param(request.match_info["guild_id"], "guild_id")
        body = await _json_body(request)
        bidx = _bot_index_param(request, body)
        try:
            settings = await self.bot.settings_repo.get_settings(gid)
            guild, member, _, _ = await authorize_guild_member_async(
                self.bot, sess, gid, settings=settings
            )
        except PermissionError as exc:
            raise web.HTTPForbidden(
                text=json.dumps({"error": str(exc)}), content_type="application/json"
            ) from exc
        except LookupError as exc:
            raise web.HTTPNotFound(
                text=json.dumps({"error": str(exc)}), content_type="application/json"
            ) from exc

        is_dj = is_dj_or_admin(member, settings)
        if settings.dj_only_queue and not is_dj:
            return web.json_response(
                {"error": "This server currently restricts queueing to DJs and admins."},
                status=403,
            )

        favs = await self.bot.favorites_repo.list_favorites(sess.user_id, limit=50)
        if not favs:
            return web.json_response({"error": "No favorite tracks saved."}, status=400)
        try:
            vc_channel, player = self._select_player_for_vc(guild, member, body, gid, bidx)
        except (ValueError, OrchestraBusyError) as exc:
            return web.json_response({"error": str(exc)}, status=400)
        if getattr(player, "is_locked_down", False) and not is_dj:
            mins = max(1, (int(getattr(player, "lockdown_remaining_seconds", 60)) + 59) // 60)
            return web.json_response(
                {
                    "error": (
                        "Queueing is temporarily restricted to DJs and managers "
                        f"for {mins} more minute(s)."
                    )
                },
                status=403,
            )

        from szeckbot.providers.models import TrackMetadata

        queued: list[QueuedTrack] = []
        skipped_count = 0
        existing_user_count = player.queue.count_for_requester(member.id)
        registry = getattr(self.bot, "provider_registry", None)
        for f in favs:
            if registry is not None and not registry.is_source_allowed(
                f.provider,
                enabled_sources_csv=settings.enabled_sources,
                disabled_sources_csv=settings.disabled_sources,
            ):
                skipped_count += 1
                continue
            try:
                check_blocked_content(f"{f.title} {f.artist} {f.url}".strip(), settings)
            except ValueError:
                continue
            if (
                not is_dj
                and settings.max_track_duration > 0
                and f.duration
                and f.duration > settings.max_track_duration
            ):
                continue
            if not is_dj and len(player.queue) + len(queued) >= settings.max_queue_size:
                break
            if (
                not is_dj
                and settings.max_user_queue_items > 0
                and existing_user_count + len(queued) >= settings.max_user_queue_items
            ):
                break
            queued.append(
                QueuedTrack(
                    metadata=TrackMetadata(
                        track_id=f.url,
                        title=f.title,
                        artist=f.artist,
                        webpage_url=f.url,
                        provider=f.provider,
                        duration=f.duration,
                        thumbnail_url=f.thumbnail_url,
                        needs_stream_refresh=True,
                    ),
                    requester_id=member.id,
                    requester_name=member.display_name,
                    request_channel_id=player.last_text_channel_id or 0,
                )
            )
        if not queued:
            return web.json_response(
                {"error": "No favorite tracks fit the server duration, source, or queue limits."},
                status=400,
            )
        await player.enqueue_and_play(queued, vc_channel)
        await self.ws_hub.broadcast_state(gid, bot_index=player.bot_index)
        skipped_count = len(favs) - len(queued)
        return web.json_response(
            {"ok": True, "queuedCount": len(queued), "skippedCount": skipped_count}
        )

    async def radio_stations_list(self, request: web.Request) -> web.Response:
        _ = self._require_session(request)
        return web.json_response(
            {
                "stations": [
                    {
                        "key": st.key,
                        "name": st.name,
                        "genre": st.genre,
                        "streamUrl": st.stream_url,
                        "homepageUrl": st.homepage_url,
                        "bitrate": st.bitrate,
                    }
                    for st in CURATED_STATIONS.values()
                ]
            }
        )

    async def guild_dj(self, request: web.Request) -> web.Response:
        sess = self._require_session(request, mutation=True)
        gid = _parse_int_param(request.match_info["guild_id"], "guild_id")
        body = await _json_body(request)
        bidx = _bot_index_param(request, body)
        prompt = str(body.get("prompt") or "").strip()[:300]
        apply_filter = bool(body.get("applyFilter") or body.get("apply_filter") or False)
        if not prompt:
            raise web.HTTPBadRequest(
                text=json.dumps({"error": "Describe a vibe, genre, or mood for Smart DJ."}),
                content_type="application/json",
            )

        try:
            settings = await self.bot.settings_repo.get_settings(gid)
            guild, member, _, _ = await authorize_guild_member_async(
                self.bot, sess, gid, settings=settings
            )
        except PermissionError as exc:
            raise web.HTTPForbidden(
                text=json.dumps({"error": str(exc)}), content_type="application/json"
            ) from exc
        except LookupError as exc:
            raise web.HTTPNotFound(
                text=json.dumps({"error": str(exc)}), content_type="application/json"
            ) from exc

        is_dj = is_dj_or_admin(member, settings)
        if settings.dj_only_queue and not is_dj:
            return web.json_response(
                {"error": "This server currently restricts queueing to DJs and admins."},
                status=403,
            )
        try:
            check_blocked_content(prompt, settings)
        except ValueError as exc:
            return web.json_response({"error": str(exc)}, status=400)

        try:
            vc_channel, player = self._select_player_for_vc(guild, member, body, gid, bidx)
        except (ValueError, OrchestraBusyError) as exc:
            return web.json_response({"error": str(exc)}, status=400)
        if getattr(player, "is_locked_down", False) and not is_dj:
            mins = max(1, (int(getattr(player, "lockdown_remaining_seconds", 60)) + 59) // 60)
            return web.json_response(
                {
                    "error": (
                        "Queueing is temporarily restricted to DJs and managers "
                        f"for {mins} more minute(s)."
                    )
                },
                status=403,
            )

        plan = await plan_smart_dj(
            prompt,
            session=self.bot.http_session,
            endpoint=self.bot.config.dj_llm_endpoint,
            api_key=self.bot.config.dj_llm_api_key,
            model=self.bot.config.dj_llm_model,
        )

        user_queued = player.queue.count_for_requester(member.id)
        chosen: list[QueuedTrack] = []
        seen_urls: set[str] = set()
        for q in plan.search_queries:
            if not is_dj and len(player.queue) + len(chosen) >= settings.max_queue_size:
                break
            if (
                not is_dj
                and settings.max_user_queue_items > 0
                and user_queued + len(chosen) >= settings.max_user_queue_items
            ):
                break
            try:
                hits = await self.bot.media_resolver.search_tracks(
                    q,
                    limit=3,
                    source=self._default_search_source_for_guild(settings),
                    guild_id=gid,
                    enabled_sources_csv=settings.enabled_sources,
                    disabled_sources_csv=settings.disabled_sources,
                )
            except ProviderError:
                continue
            for meta in hits:
                if meta.webpage_url in seen_urls:
                    continue
                if (
                    not is_dj
                    and settings.max_track_duration > 0
                    and meta.duration
                    and meta.duration > settings.max_track_duration
                ):
                    continue
                try:
                    check_blocked_content(
                        f"{meta.title} {meta.artist} {meta.webpage_url}", settings
                    )
                except ValueError:
                    continue
                seen_urls.add(meta.webpage_url)
                chosen.append(
                    QueuedTrack(
                        metadata=meta,
                        requester_id=member.id,
                        requester_name=member.display_name,
                        request_channel_id=player.last_text_channel_id or 0,
                    )
                )
                break
            if len(chosen) >= 4:
                break

        if not chosen:
            return web.json_response(
                {"error": "Could not find playable tracks matching that Smart DJ prompt."},
                status=400,
            )

        started_now, positions = await player.enqueue_and_play(chosen, vc_channel)
        filter_applied = False
        if (
            apply_filter
            and plan.suggested_filter in FILTER_PRESETS
            and can_control_track(member, player, settings)
        ):
            await player.apply_filter(FILTER_PRESETS[plan.suggested_filter])
            filter_applied = True

        await self.ws_hub.broadcast_state(gid, bot_index=player.bot_index)
        return web.json_response(
            {
                "ok": True,
                "moodLabel": plan.mood_label,
                "suggestedFilter": plan.suggested_filter,
                "filterApplied": filter_applied,
                "startedNow": started_now,
                "queuedCount": len(chosen),
                "positions": positions,
                "state": await serialize_player_state(
                    self.bot, gid, bot_index=player.bot_index, member=member
                ),
            }
        )
