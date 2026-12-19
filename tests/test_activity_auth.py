"""Tests for Discord Activity auth handshake, bound-guild isolation, and Activity CSP."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, patch

import discord
from aiohttp.test_utils import TestClient, TestServer

from szeckbot.bot import Szeckbot
from szeckbot.config import BotConfig
from szeckbot.web.auth import UserGuildClaim
from szeckbot.web.server import create_web_app


class _FakeMember(discord.Member):
    def __init__(self, uid: int, name: str) -> None:
        self._id = uid
        self._display_name = name
        self._roles: list[Any] = []
        self._perms = discord.Permissions(connect=True, speak=True)
        self._guild: Any = None

    @property
    def id(self) -> int:
        return self._id

    @property
    def display_name(self) -> str:
        return self._display_name

    @property
    def roles(self) -> list[Any]:
        return self._roles

    @property
    def bot(self) -> bool:
        return False

    @property
    def guild(self) -> Any:
        return self._guild

    @property
    def guild_permissions(self) -> discord.Permissions:
        return self._perms

    @property
    def voice(self) -> Any:
        return None


class _FakeGuild(discord.Guild):
    def __init__(self, gid: int, name: str, members: dict[int, _FakeMember]) -> None:
        self._id = gid
        self._name = name
        self._members = members
        self._vcs: list[Any] = []
        for m in members.values():
            m._guild = self

    @property
    def id(self) -> int:
        return self._id

    @property
    def name(self) -> str:
        return self._name

    @property
    def voice_channels(self) -> list[Any]:
        return self._vcs

    @property
    def voice_client(self) -> Any:
        return None

    def get_member(self, user_id: int, /) -> discord.Member | None:
        return self._members.get(user_id)


async def test_activity_code_exchange_and_bound_guild_isolation(bot_config: BotConfig) -> None:
    cfg = replace(
        bot_config,
        discord_client_id="1122334455",
        discord_client_secret="secret-xyz",
        session_secret="activity-test-secret",
    )
    bot = Szeckbot(cfg)
    await bot.db.connect()

    m1 = _FakeMember(5001, "Alice")
    g_bound = _FakeGuild(1111, "Guild A", {5001: m1})
    g_other = _FakeGuild(2222, "Guild B", {5001: m1})
    bot.get_guild = lambda gid: {1111: g_bound, 2222: g_other}.get(gid)  # type: ignore[method-assign]

    app, _, _ = create_web_app(bot)
    server = TestServer(app)
    client = TestClient(server)
    await client.start_server()
    try:
        fake_exchange = AsyncMock(
            return_value=(
                5001,
                "Alice",
                None,
                [
                    UserGuildClaim(
                        guild_id=1111, name="Guild A", permissions=0, owner=False, icon=None
                    ),
                    UserGuildClaim(
                        guild_id=2222, name="Guild B", permissions=0, owner=False, icon=None
                    ),
                ],
            )
        )
        with patch("szeckbot.web.routes.exchange_discord_oauth_code", fake_exchange):
            resp = await client.post(
                "/api/auth/activity",
                json={"code": "discord-sdk-code", "guildId": "1111"},
            )
            assert resp.status == 200
            data = await resp.json()
            assert data["authenticated"] is True
            token = data["token"]
            assert data["user"]["authType"] == "activity"

        headers = {"Authorization": f"Bearer {token}"}

        # /api/guilds must only return the bound Activity guild (1111)
        g_resp = await client.get("/api/guilds", headers=headers)
        assert g_resp.status == 200
        g_json = await g_resp.json()
        assert [g["id"] for g in g_json["guilds"]] == ["1111"]

        # Bound guild access succeeds
        ok_state = await client.get("/api/guilds/1111/state", headers=headers)
        assert ok_state.status == 200

        # Cross-guild access is blocked with 403
        blocked = await client.get("/api/guilds/2222/state", headers=headers)
        assert blocked.status == 403

        # Malformed or unauthorized explicit guildId hints must be rejected, not unscoped
        with patch("szeckbot.web.routes.exchange_discord_oauth_code", fake_exchange):
            bad_resp = await client.post(
                "/api/auth/activity",
                json={"code": "discord-sdk-code", "guildId": "not-a-number"},
            )
            assert bad_resp.status == 400
            unauth_resp = await client.post(
                "/api/auth/activity",
                json={"code": "discord-sdk-code", "guildId": "9999"},
            )
            assert unauth_resp.status == 403
    finally:
        await client.close()
        await bot.db.close()


def test_next_config_has_discord_activity_frame_ancestors() -> None:
    cfg = Path("next.config.ts").read_text(encoding="utf-8")
    assert "frame-ancestors https://discord.com https://*.discordsays.com" in cfg
    assert "/activity" in cfg
