"""Lavalink status and owner-only node management routes."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any

from aiohttp import web

from szeckbot.utils.permissions import is_bot_owner_async
from szeckbot.web.auth import WebSession
from szeckbot.web.route_helpers import _json_body

if TYPE_CHECKING:

    class _LavalinkHost:
        bot: Any
        sessions: Any

        def _require_session(
            self, request: web.Request, *, mutation: bool = False
        ) -> WebSession: ...


class LavalinkRoutesMixin:
    """Mixin implementing /api/lavalink endpoints for ApiRouter."""

    bot: Any

    if TYPE_CHECKING:

        def _require_session(
            self, request: web.Request, *, mutation: bool = False
        ) -> WebSession: ...

    async def _require_bot_owner(self, sess: WebSession) -> None:
        if not await is_bot_owner_async(self.bot, sess.user_id):
            raise web.HTTPForbidden(
                text=json.dumps(
                    {"error": "Bot application owner permission required for Lavalink controls."}
                ),
                content_type="application/json",
            )

    def _parse_node_name(self, request: web.Request) -> str:
        node_name = (request.match_info.get("node_name") or "").strip()
        if not node_name or len(node_name) > 128 or "\0" in node_name:
            raise web.HTTPBadRequest(
                text=json.dumps({"error": "Invalid Lavalink node name."}),
                content_type="application/json",
            )
        return node_name

    def _lavalink_payload(self, ll: Any, *, can_manage: bool) -> dict[str, Any]:
        if ll is None:
            return {
                "audioBackend": self.bot.config.audio_backend,
                "canManage": can_manage,
                "configured": False,
                "available": False,
                "healthy": False,
                "detail": "Lavalink manager not initialized.",
                "nodeCount": 0,
                "healthyNodes": 0,
                "failoverEvents": 0,
                "providerCooldowns": {},
                "nodes": [],
            }
        payload = dict(ll.snapshot())
        if not can_manage and isinstance(payload.get("nodes"), list):
            payload["nodes"] = [
                {
                    "name": node.get("name"),
                    "uri": "",
                    "connected": bool(node.get("connected")),
                    "draining": bool(node.get("draining")),
                    "resumed": bool(node.get("resumed")),
                    "version": node.get("version"),
                    "pingMs": node.get("pingMs"),
                    "players": 0,
                    "playingPlayers": 0,
                    "assignedGuilds": 0,
                    "plugins": list(node.get("plugins") or []),
                    "pluginFeatures": dict(node.get("pluginFeatures") or {}),
                    "lastError": None,
                }
                for node in payload["nodes"]
                if isinstance(node, dict)
            ]
        payload["audioBackend"] = self.bot.config.audio_backend
        payload["canManage"] = can_manage
        return payload

    async def lavalink_status(self, request: web.Request) -> web.Response:
        sess = self._require_session(request)
        ll = getattr(self.bot, "lavalink", None)
        can_manage = await is_bot_owner_async(self.bot, sess.user_id)
        return web.json_response(self._lavalink_payload(ll, can_manage=can_manage))

    async def lavalink_drain(self, request: web.Request) -> web.Response:
        sess = self._require_session(request, mutation=True)
        await self._require_bot_owner(sess)
        node_name = self._parse_node_name(request)
        ll = getattr(self.bot, "lavalink", None)
        if ll is None or not ll.configured:
            return web.json_response({"error": "Lavalink is not configured."}, status=404)
        body = await _json_body(request) if request.can_read_body else {}
        raw_draining = body.get("draining", True)
        if not isinstance(raw_draining, bool):
            return web.json_response({"error": "'draining' must be a boolean."}, status=400)
        raw_migrate = body.get("migrate", False)
        if not isinstance(raw_migrate, bool):
            return web.json_response({"error": "'migrate' must be a boolean."}, status=400)
        if not ll.set_draining(node_name, draining=raw_draining):
            return web.json_response({"error": f"Unknown Lavalink node: {node_name}"}, status=404)
        migration: dict[str, Any] | None = None
        if raw_draining and raw_migrate:
            migration = await ll.migrate_node_guilds(node_name, mark_draining=True)
        payload = self._lavalink_payload(ll, can_manage=True)
        payload["ok"] = True
        payload["node"] = node_name
        payload["draining"] = raw_draining
        if migration is not None:
            payload["migration"] = migration
        return web.json_response(payload)

    async def lavalink_migrate(self, request: web.Request) -> web.Response:
        sess = self._require_session(request, mutation=True)
        await self._require_bot_owner(sess)
        node_name = self._parse_node_name(request)
        ll = getattr(self.bot, "lavalink", None)
        if ll is None or not ll.configured:
            return web.json_response({"error": "Lavalink is not configured."}, status=404)
        result = await ll.migrate_node_guilds(node_name, mark_draining=False)
        if result.get("error") == "node_not_found":
            return web.json_response({"error": f"Unknown Lavalink node: {node_name}"}, status=404)
        status_code = 200 if result.get("migrated", 0) > 0 or result.get("skipped", 0) == 0 else 409
        payload = self._lavalink_payload(ll, can_manage=True)
        payload["ok"] = bool(result.get("ok"))
        payload["migration"] = result
        return web.json_response(payload, status=status_code)

    async def lavalink_reconnect(self, request: web.Request) -> web.Response:
        sess = self._require_session(request, mutation=True)
        await self._require_bot_owner(sess)
        node_name = self._parse_node_name(request)
        ll = getattr(self.bot, "lavalink", None)
        if ll is None or not ll.configured:
            return web.json_response({"error": "Lavalink is not configured."}, status=404)
        ok = await ll.reconnect_node(node_name)
        if not ok:
            return web.json_response({"error": f"Unknown Lavalink node: {node_name}"}, status=404)
        payload = self._lavalink_payload(ll, can_manage=True)
        payload["ok"] = True
        payload["node"] = node_name
        return web.json_response(payload)

    async def lavalink_clear_cooldowns(self, request: web.Request) -> web.Response:
        sess = self._require_session(request, mutation=True)
        await self._require_bot_owner(sess)
        ll = getattr(self.bot, "lavalink", None)
        if ll is None or not ll.configured:
            return web.json_response({"error": "Lavalink is not configured."}, status=404)
        body = await _json_body(request) if request.can_read_body else {}
        raw_provider = body.get("provider")
        provider: str | None = None
        if raw_provider is not None:
            if not isinstance(raw_provider, str) or len(raw_provider) > 64:
                return web.json_response(
                    {"error": "'provider' must be a short string."}, status=400
                )
            provider = raw_provider.strip() or None
        cleared = ll.clear_provider_cooldown(provider)
        payload = self._lavalink_payload(ll, can_manage=True)
        payload["ok"] = True
        payload["cleared"] = cleared
        return web.json_response(payload)
