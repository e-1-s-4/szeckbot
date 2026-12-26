"""aiohttp.web application factory, CORS/security middleware, and lifecycle manager."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from aiohttp import web
from aiohttp.typedefs import Handler

from szeckbot.web.auth import SessionManager, is_origin_allowed
from szeckbot.web.routes import ApiRouter
from szeckbot.web.ws import WebSocketHub

if TYPE_CHECKING:
    from szeckbot.bot import Szeckbot

logger = logging.getLogger(__name__)


def _allowed_origins_set(bot: Szeckbot) -> set[str]:
    origins = {
        "http://localhost:3000",
        "http://127.0.0.1:3000",
        bot.config.public_url.rstrip("/"),
    }
    for origin in bot.config.cors_origins:
        origins.add(origin.rstrip("/"))
    return {o for o in origins if o}


def _origin_is_allowed(origin: str, allowed: set[str], *, has_client_id: bool) -> bool:
    return is_origin_allowed(origin, allowed, has_client_id=has_client_id)


def create_web_app(
    bot: Szeckbot,
    *,
    sessions: SessionManager | None = None,
    ws_hub: WebSocketHub | None = None,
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
    return app, sess_mgr, hub


class WebServerManager:
    """Manages the embedded aiohttp.web AppRunner and TCPSite on Szeckbot's event loop."""

    def __init__(self, bot: Szeckbot) -> None:
        self.bot = bot
        self.app, self.sessions, self.ws_hub = create_web_app(bot)
        self._runner: web.AppRunner | None = None
        self._site: web.TCPSite | None = None
        self.bound_port: int | None = None

    async def start(self) -> None:
        if self._runner is not None:
            return
        if not self.bot.config.session_secret and self.bot.config.public_url.startswith("https://"):
            logger.warning(
                "SZECKBOT_SESSION_SECRET is unset; using an ephemeral secret that invalidates sessions on restart."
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
        logger.info(
            "Szeckbot Web/Activity API listening on http://%s:%s",
            self.bot.config.api_host,
            self.bound_port or self.bot.config.api_port,
        )

    async def stop(self) -> None:
        await self.ws_hub.close_all()
        if hasattr(self.sessions, "flush"):
            await self.sessions.flush()
        if self._runner is not None:
            await self._runner.cleanup()
            self._runner = None
            self._site = None
            self.bound_port = None
