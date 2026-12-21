"""Tests for Lavalink operator controls, draining, migration, reconnect, and owner RBAC."""

from __future__ import annotations

import time
from types import SimpleNamespace
from typing import Any

from aiohttp.test_utils import TestClient, TestServer

from szeckbot.audio.lavalink import (
    LavalinkManager,
    LavalinkNode,
    LavalinkNodeSpec,
    _CachedPlayerState,
)
from szeckbot.bot import Szeckbot
from szeckbot.config import BotConfig
from szeckbot.utils.permissions import is_bot_owner_async
from szeckbot.web.auth import SESSION_COOKIE_NAME, UserGuildClaim
from szeckbot.web.server import create_web_app


async def test_is_bot_owner_async_supports_owner_id_teams_and_lazy_lookup() -> None:
    bot_single = SimpleNamespace(owner_id=42, owner_ids=None)
    assert await is_bot_owner_async(bot_single, 42) is True
    assert await is_bot_owner_async(bot_single, 99) is False

    bot_team = SimpleNamespace(owner_id=None, owner_ids={10, 20})
    assert await is_bot_owner_async(bot_team, 20) is True
    assert await is_bot_owner_async(bot_team, 30) is False

    async def _app_info_team() -> Any:
        return SimpleNamespace(
            team=SimpleNamespace(members=[SimpleNamespace(id=777), SimpleNamespace(id=888)]),
            owner=SimpleNamespace(id=111),
        )

    bot_lazy = SimpleNamespace(owner_id=None, owner_ids=None, application_info=_app_info_team)
    assert await is_bot_owner_async(bot_lazy, 888) is True
    assert bot_lazy.owner_ids == {777, 888}
    assert await is_bot_owner_async(bot_lazy, 111) is False


async def test_lavalink_migrate_reconnect_cooldown_and_assigned_counts() -> None:
    spec_a = LavalinkNodeSpec(name="node-a", uri="http://127.0.0.1:2333", password="pw")
    spec_b = LavalinkNodeSpec(name="node-b", uri="http://127.0.0.1:2334", password="pw")
    mgr = LavalinkManager(raw_nodes=("http://127.0.0.1:2333:pw", "http://127.0.0.1:2334:pw"))

    node_a = LavalinkNode(spec_a, user_id=1)
    node_b = LavalinkNode(spec_b, user_id=1)
    node_a.connected = True
    node_a.session_id = "sess-a"
    node_b.connected = True
    node_b.session_id = "sess-b"

    destroyed: list[tuple[str, int]] = []
    updated: list[tuple[str, int, dict[str, Any]]] = []

    async def _fake_update_b(guild_id: int, **kwargs: Any) -> dict[str, Any]:
        updated.append(("node-b", guild_id, kwargs))
        return {}

    async def _fake_destroy_a(guild_id: int) -> None:
        destroyed.append(("node-a", guild_id))

    node_b.update_player = _fake_update_b  # type: ignore[method-assign]
    node_a.destroy_player = _fake_destroy_a  # type: ignore[method-assign]

    mgr.nodes = [node_a, node_b]
    mgr._guild_nodes[500] = node_a
    mgr._cached_players[500] = _CachedPlayerState(
        guild_id=500,
        voice_token="tok",
        voice_endpoint="us-east.discord.media",
        voice_session_id="v-sess",
        channel_id=1234,
        encoded_track="enc-track",
        position_ms=10_000,
        volume=75,
        paused=False,
        filters={"timescale": {"speed": 1.5}},
        updated_at=time.monotonic() - 2.0,
    )

    snap_before = mgr.snapshot()
    by_name = {n["name"]: n for n in snap_before["nodes"]}
    assert by_name["node-a"]["assignedGuilds"] == 1
    assert by_name["node-b"]["assignedGuilds"] == 0

    res = await mgr.migrate_node_guilds("node-a", mark_draining=True)
    assert res["ok"] is True
    assert node_a.draining is True
    assert res["migrated"] == 1
    assert res["targets"] == ["node-b"]
    assert mgr._guild_nodes[500] is node_b
    assert destroyed == [("node-a", 500)]
    assert len(updated) == 1
    assert updated[0][2]["position_ms"] >= 12_500

    # No peer left when node-a is offline and node-b is the only node.
    node_a.connected = False
    res_skip = await mgr.migrate_node_guilds("node-b", mark_draining=False)
    assert res_skip["ok"] is False
    assert res_skip["skipped"] == 1
    assert mgr._guild_nodes[500] is node_b

    # Reconnect resets backoff, closes active ws, keeps _closed False, and restarts loop.
    ws_closed = False
    started = False

    class _FakeWS:
        async def close(self) -> None:
            nonlocal ws_closed
            ws_closed = True

    async def _fake_start() -> None:
        nonlocal started
        started = True

    node_a._ws = _FakeWS()
    node_a._reconnect_attempt = 5
    node_a._closed = True
    node_a.start = _fake_start  # type: ignore[method-assign]
    assert await mgr.reconnect_node("node-a") is True
    assert ws_closed is True
    assert started is True
    assert node_a._closed is False
    assert node_a._reconnect_attempt == 0
    assert await mgr.reconnect_node("missing") is False

    # Provider cooldown clear (single & all).
    mgr.record_provider_failure("youtube", "all clients failed")
    mgr.record_provider_failure("soundcloud", "all clients failed")
    assert set(mgr.provider_cooldowns().keys()) == {"youtube", "soundcloud"}
    assert mgr.clear_provider_cooldown("youtube") == ["youtube"]
    assert set(mgr.provider_cooldowns().keys()) == {"soundcloud"}
    assert mgr.clear_provider_cooldown() == ["soundcloud"]
    assert mgr.provider_cooldowns() == {}


async def test_lavalink_ops_web_api_owner_rbac_and_csrf(bot_config: BotConfig) -> None:
    bot = Szeckbot(bot_config)
    await bot.db.connect()
    bot.owner_id = 9001

    mgr = LavalinkManager(raw_nodes=("http://127.0.0.1:2333:pw", "http://127.0.0.1:2334:pw"))
    node_a = LavalinkNode(
        LavalinkNodeSpec(name="primary", uri="http://127.0.0.1:2333", password="pw"), user_id=1
    )
    node_b = LavalinkNode(
        LavalinkNodeSpec(name="backup", uri="http://127.0.0.1:2334", password="pw"), user_id=1
    )
    node_a.connected = True
    node_a.session_id = "sa"
    node_b.connected = True
    node_b.session_id = "sb"

    async def _noop_update(*args: Any, **kwargs: Any) -> dict[str, Any]:
        return {}

    async def _noop_destroy(*args: Any, **kwargs: Any) -> None:
        return None

    async def _noop_start() -> None:
        return None

    node_a.update_player = _noop_update  # type: ignore[method-assign]
    node_b.update_player = _noop_update  # type: ignore[method-assign]
    node_a.destroy_player = _noop_destroy  # type: ignore[method-assign]
    node_a.start = _noop_start  # type: ignore[method-assign]
    mgr.nodes = [node_a, node_b]
    mgr._guild_nodes[42] = node_a
    mgr.record_provider_failure("youtube", "all clients failed")
    bot.lavalink = mgr  # type: ignore[assignment]

    app, sessions, _ = create_web_app(bot)
    server = TestServer(app)
    client = TestClient(server)
    await client.start_server()
    try:
        claim = UserGuildClaim(42, "Test", None, 8, True)
        sess_non_owner, tok_non_owner = sessions.create_session(
            user_id=2002, username="GuildAdmin", avatar_url=None, guilds=[claim]
        )
        sess_owner, tok_owner = sessions.create_session(
            user_id=9001, username="BotOwner", avatar_url=None, guilds=[claim]
        )

        # Unauthenticated rejected.
        assert (await client.post("/api/lavalink/nodes/primary/drain")).status == 401

        # Non-owner guild admin sees canManage=False and gets 403 on mutations.
        admin_headers = {
            "Cookie": f"{SESSION_COOKIE_NAME}={tok_non_owner}",
            "X-CSRF-Token": sess_non_owner.csrf_token,
        }
        r_status_admin = await client.get("/api/lavalink", headers=admin_headers)
        assert r_status_admin.status == 200
        assert (await r_status_admin.json())["canManage"] is False
        r_me_admin = await client.get("/api/auth/me", headers=admin_headers)
        assert (await r_me_admin.json())["user"]["isBotOwner"] is False

        assert (
            await client.post(
                "/api/lavalink/nodes/primary/drain",
                json={"draining": True},
                headers=admin_headers,
            )
        ).status == 403
        assert (
            await client.post("/api/lavalink/cooldowns/clear", json={}, headers=admin_headers)
        ).status == 403

        # Missing CSRF rejected even for owner cookie session.
        owner_no_csrf = {"Cookie": f"{SESSION_COOKIE_NAME}={tok_owner}"}
        assert (
            await client.post(
                "/api/lavalink/nodes/primary/drain",
                json={"draining": True},
                headers=owner_no_csrf,
            )
        ).status == 403

        owner_headers = {
            "Cookie": f"{SESSION_COOKIE_NAME}={tok_owner}",
            "X-CSRF-Token": sess_owner.csrf_token,
        }
        r_me_owner = await client.get("/api/auth/me", headers=owner_headers)
        assert (await r_me_owner.json())["user"]["isBotOwner"] is True

        # Unknown node returns 404.
        assert (
            await client.post(
                "/api/lavalink/nodes/nope/drain",
                json={"draining": True},
                headers=owner_headers,
            )
        ).status == 404

        # Owner drain + migrate succeeds.
        r_drain = await client.post(
            "/api/lavalink/nodes/primary/drain",
            json={"draining": True, "migrate": True},
            headers=owner_headers,
        )
        assert r_drain.status == 200
        d_json = await r_drain.json()
        assert d_json["canManage"] is True
        assert d_json["ok"] is True
        assert d_json["migration"]["migrated"] == 1
        assert mgr._guild_nodes[42] is node_b

        # Migrate returns 409 when no peer is available.
        node_a.connected = False
        r_mig_fail = await client.post(
            "/api/lavalink/nodes/backup/migrate", json={}, headers=owner_headers
        )
        assert r_mig_fail.status == 409

        # Reconnect and cooldown clear succeed.
        r_rec = await client.post(
            "/api/lavalink/nodes/primary/reconnect", json={}, headers=owner_headers
        )
        assert r_rec.status == 200
        assert (await r_rec.json())["ok"] is True

        r_cd = await client.post(
            "/api/lavalink/cooldowns/clear",
            json={"provider": "youtube"},
            headers=owner_headers,
        )
        assert r_cd.status == 200
        cd_json = await r_cd.json()
        assert cd_json["cleared"] == ["youtube"]
        assert cd_json["providerCooldowns"] == {}
    finally:
        await client.close()
        await bot.db.close()
