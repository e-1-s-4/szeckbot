"""Embedded aiohttp.web API, Discord OAuth2 / Activity auth, and live WebSocket hub."""

from szeckbot.web.auth import (
    SessionManager,
    UserGuildClaim,
    WebSession,
    resolve_member_role,
)
from szeckbot.web.server import WebServerManager
from szeckbot.web.ws import WebSocketHub, serialize_player_state

__all__ = [
    "SessionManager",
    "UserGuildClaim",
    "WebServerManager",
    "WebSession",
    "WebSocketHub",
    "resolve_member_role",
    "serialize_player_state",
]
