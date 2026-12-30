"""aiohttp.web application factory, CORS/security middleware, and lifecycle manager."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import secrets
import shutil
import subprocess
from pathlib import Path
from typing import TYPE_CHECKING

import aiohttp
from aiohttp import web
from aiohttp.typedefs import Handler
from multidict import CIMultiDict

from szeckbot.web.auth import SessionManager, is_origin_allowed
from szeckbot.web.route_helpers import _client_ip
from szeckbot.web.routes import ApiRouter
from szeckbot.web.ws import WebSocketHub

if TYPE_CHECKING:
    from szeckbot.bot import Szeckbot

logger = logging.getLogger(__name__)


_WEB_UPSTREAM_KEY = web.AppKey("web_upstream", dict[str, int | str | None])

_PROXY_SKIP_REQ_HEADERS = frozenset(
    {
        "connection",
        "keep-alive",
        "proxy-authenticate",
        "proxy-authorization",
        "te",
        "trailers",
        "transfer-encoding",
        "upgrade",
        "host",
        "x-szeckbot-proxy-token",
    }
)
_PROXY_SKIP_RESP_HEADERS = frozenset(
    {
        "connection",
        "keep-alive",
        "proxy-authenticate",
        "proxy-authorization",
        "te",
        "trailers",
        "transfer-encoding",
        "upgrade",
        "content-encoding",
        "content-length",
    }
)


def _allowed_origins_set(bot: Szeckbot) -> set[str]:
    origins = {
        "http://localhost:3000",
        "http://127.0.0.1:3000",
        bot.config.public_url.rstrip("/"),
    }
    web_port = getattr(bot.config, "web_port", 3000)
    if web_port:
        origins.add(f"http://localhost:{web_port}")
        origins.add(f"http://127.0.0.1:{web_port}")
    for origin in bot.config.cors_origins:
        origins.add(origin.rstrip("/"))
    return {o for o in origins if o}


def _origin_is_allowed(origin: str, allowed: set[str], *, has_client_id: bool) -> bool:
    return is_origin_allowed(origin, allowed, has_client_id=has_client_id)


def _resolve_web_server_script(web_dist: Path | None) -> Path | None:
    if web_dist is None:
        return None
    server_js = web_dist / "server.js"
    return server_js if server_js.is_file() else None


def create_web_app(
    bot: Szeckbot,
    *,
    sessions: SessionManager | None = None,
    ws_hub: WebSocketHub | None = None,
    web_upstream_port: int | None = None,
    proxy_token: str | None = None,
) -> tuple[web.Application, SessionManager, WebSocketHub]:
    sess_mgr = sessions or SessionManager(bot.config.session_secret)
    hub = ws_hub or WebSocketHub(bot=bot, sessions=sess_mgr)
    allowed_origins = _allowed_origins_set(bot)
    has_client_id = bool(bot.config.discord_client_id)

    def _apply_security_headers(resp: web.StreamResponse, *, origin: str, origin_ok: bool) -> None:
        if origin_ok:
            resp.headers["Access-Control-Allow-Origin"] = origin
            resp.headers["Vary"] = "Origin"
            resp.headers["Access-Control-Allow-Credentials"] = "true"
            resp.headers["Access-Control-Allow-Headers"] = (
                "Authorization, Content-Type, X-CSRF-Token"
            )
            resp.headers["Access-Control-Allow-Methods"] = "GET, POST, PUT, PATCH, DELETE, OPTIONS"
            resp.headers["Access-Control-Max-Age"] = "600"
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers.setdefault("Referrer-Policy", "no-referrer")

    @web.middleware
    async def security_middleware(request: web.Request, handler: Handler) -> web.StreamResponse:
        origin = request.headers.get("Origin", "")
        origin_ok = _origin_is_allowed(origin, allowed_origins, has_client_id=has_client_id)

        if request.method == "OPTIONS":
            resp: web.StreamResponse = web.Response(status=204)
            _apply_security_headers(resp, origin=origin, origin_ok=origin_ok)
            return resp

        try:
            resp = await handler(request)
        except web.HTTPException as exc:
            _apply_security_headers(exc, origin=origin, origin_ok=origin_ok)
            raise

        _apply_security_headers(resp, origin=origin, origin_ok=origin_ok)
        return resp

    app = web.Application(
        middlewares=[security_middleware],
        client_max_size=1024 * 1024,
    )
    router = ApiRouter(bot=bot, sessions=sess_mgr, ws_hub=hub)
    router.register(app)
    app.router.add_get("/ws", hub.handle_ws)

    app[_WEB_UPSTREAM_KEY] = {"port": web_upstream_port, "proxy_token": proxy_token}

    async def _proxy_to_next(request: web.Request) -> web.StreamResponse:
        upstream_port = request.app[_WEB_UPSTREAM_KEY].get("port")
        if not upstream_port:
            raise web.HTTPNotFound()
        # Prevent recursive forwarding onto embedded Python API routes.
        if request.path.startswith(
            ("/api/health", "/api/v1/", "/live", "/ready", "/metrics", "/ws")
        ):
            raise web.HTTPNotFound()
        if request.path.startswith("/api/") and not (
            request.path.startswith("/api/bot/") or request.path == "/api/status"
        ):
            raise web.HTTPNotFound()
        raw_path = request.raw_path if request.raw_path.startswith("/") else f"/{request.raw_path}"
        if raw_path.startswith("//"):
            raw_path = "/" + raw_path.lstrip("/")
        target_url = f"http://127.0.0.1:{int(upstream_port)}{raw_path}"
        fwd_headers = {
            k: v for k, v in request.headers.items() if k.lower() not in _PROXY_SKIP_REQ_HEADERS
        }
        fwd_headers["X-Forwarded-Host"] = request.headers.get("Host", "")
        fwd_headers["X-Forwarded-For"] = _client_ip(request)
        token = request.app[_WEB_UPSTREAM_KEY].get("proxy_token")
        if isinstance(token, str) and token:
            fwd_headers["X-Szeckbot-Proxy-Token"] = token
        body = await request.read() if request.can_read_body else None
        timeout = aiohttp.ClientTimeout(total=30.0)
        try:
            async with (
                aiohttp.ClientSession(timeout=timeout) as client,
                client.request(
                    request.method,
                    target_url,
                    headers=fwd_headers,
                    data=body or None,
                    allow_redirects=False,
                ) as upstream,
            ):
                payload = await upstream.read()
                resp_headers = CIMultiDict(
                    (k, v)
                    for k, v in upstream.headers.items()
                    if k.lower() not in _PROXY_SKIP_RESP_HEADERS
                )
                return web.Response(status=upstream.status, body=payload, headers=resp_headers)
        except (aiohttp.ClientError, TimeoutError):
            return web.json_response(
                {"error": "web_console_starting", "message": "Web console is starting up."},
                status=503,
            )

    app.router.add_route("GET", "/{tail:.*}", _proxy_to_next)
    app.router.add_route("HEAD", "/{tail:.*}", _proxy_to_next)
    app.router.add_route("POST", "/api/bot/{tail:.*}", _proxy_to_next)
    app.router.add_route("PATCH", "/api/bot/{tail:.*}", _proxy_to_next)
    app.router.add_route("PUT", "/api/bot/{tail:.*}", _proxy_to_next)
    app.router.add_route("DELETE", "/api/bot/{tail:.*}", _proxy_to_next)
    return app, sess_mgr, hub


class WebServerManager:
    """Manages the embedded aiohttp.web server and optional supervised Next.js standalone console."""

    def __init__(self, bot: Szeckbot) -> None:
        self.bot = bot
        self._proxy_token = secrets.token_urlsafe(24)
        self.app, self.sessions, self.ws_hub = create_web_app(bot, proxy_token=self._proxy_token)
        self._runner: web.AppRunner | None = None
        self._site: web.TCPSite | None = None
        self._web_proc: subprocess.Popen[bytes] | None = None
        self.bound_port: int | None = None
        self.web_port: int | None = None

    def _start_web_console(self, api_port: int) -> None:
        cfg = self.bot.config
        if not getattr(cfg, "web_enabled", True):
            return
        server_js = _resolve_web_server_script(getattr(cfg, "web_dist", None))
        if server_js is None:
            return
        node_bin = shutil.which("node")
        if not node_bin:
            logger.warning(
                "SZECKBOT_WEB_DIST is set to %s, but 'node' is not on PATH; web console will not start.",
                server_js.parent,
            )
            return
        web_host = str(getattr(cfg, "web_host", "127.0.0.1") or "127.0.0.1")
        web_port = int(getattr(cfg, "web_port", 3000) or 3000)
        if web_port == api_port:
            logger.warning(
                "SZECKBOT_WEB_PORT (%d) matches SZECKBOT_API_PORT; skipping duplicate web console bind.",
                web_port,
            )
            return

        env = os.environ.copy()
        env["NODE_ENV"] = "production"
        env["HOSTNAME"] = web_host
        env["PORT"] = str(web_port)
        env["SZECKBOT_API_INTERNAL_URL"] = f"http://127.0.0.1:{api_port}"
        env["SZECKBOT_INTERNAL_PROXY_TOKEN"] = self._proxy_token
        env.setdefault("MOCK_MODE", "false")
        env.setdefault("SZECKBOT_MOCK_MODE", "false")
        try:
            self._web_proc = subprocess.Popen(  # noqa: S603
                [node_bin, str(server_js)],
                cwd=str(server_js.parent),
                env=env,
                start_new_session=True,
            )
            self.web_port = web_port
            self.app[_WEB_UPSTREAM_KEY]["port"] = web_port
            logger.info(
                "Szeckbot Web Console/Activity started on http://%s:%d (pid=%d)",
                web_host,
                web_port,
                self._web_proc.pid,
            )
        except OSError as exc:
            logger.error("Failed to start Next.js web console (%s): %s", server_js, exc)
            self._web_proc = None
            self.web_port = None
            self.app[_WEB_UPSTREAM_KEY]["port"] = None

    async def _stop_web_console(self) -> None:
        proc = self._web_proc
        self._web_proc = None
        self.web_port = None
        self.app[_WEB_UPSTREAM_KEY]["port"] = None
        if proc is None or proc.poll() is not None:
            return
        with contextlib.suppress(ProcessLookupError, OSError):
            proc.terminate()
        try:
            await asyncio.to_thread(proc.wait, timeout=5.0)
        except subprocess.TimeoutExpired:
            with contextlib.suppress(ProcessLookupError, OSError):
                proc.kill()
            with contextlib.suppress(subprocess.TimeoutExpired, OSError):
                await asyncio.to_thread(proc.wait, timeout=2.0)

    async def start(self) -> None:
        if self._runner is not None:
            return
        raw_secret = (self.bot.config.session_secret or "").strip()
        weak_placeholders = {"changeme", "secret", "password", "default", "youshallnotpass", "test"}
        if not raw_secret and (
            self.bot.config.public_url.startswith("https://")
            or bool(self.bot.config.discord_client_id)
        ):
            logger.warning(
                "SZECKBOT_SESSION_SECRET is unset; using an ephemeral secret that invalidates sessions on restart."
            )
        elif raw_secret and (len(raw_secret) < 32 or raw_secret.lower() in weak_placeholders):
            logger.warning(
                'SZECKBOT_SESSION_SECRET is weak or shorter than 32 characters; generate one with `python -c "import secrets; print(secrets.token_urlsafe(32))"`.'
            )
        db = getattr(self.bot, "db", None)
        if db is not None and getattr(self.sessions, "persistent", False):
            try:
                restored = await self.sessions.load_from_db(db)
                if restored:
                    logger.info("Restored %d persistent web session(s) from SQLite.", restored)
            except Exception as exc:
                logger.warning("Could not restore persisted web sessions: %s", exc)
        self._runner = web.AppRunner(self.app, access_log=None)
        await self._runner.setup()
        self._site = web.TCPSite(
            self._runner,
            host=self.bot.config.api_host,
            port=self.bot.config.api_port,
        )
        await self._site.start()
        sockets = self._runner.addresses
        if sockets:
            addr = sockets[0]
            if isinstance(addr, tuple) and len(addr) >= 2:
                self.bound_port = int(addr[1])
        effective_api_port = self.bound_port or self.bot.config.api_port
        self._start_web_console(effective_api_port)
        logger.info(
            "Szeckbot Web/Activity API listening on http://%s:%s",
            self.bot.config.api_host,
            effective_api_port,
        )

    async def stop(self) -> None:
        await self._stop_web_console()
        await self.ws_hub.close_all()
        if hasattr(self.sessions, "flush"):
            await self.sessions.flush()
        if self._runner is not None:
            await self._runner.cleanup()
            self._runner = None
            self._site = None
            self.bound_port = None
