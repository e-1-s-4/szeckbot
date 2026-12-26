"""Phase 3 tests: persistent web sessions, SQLite backup/restore CLI, health metrics, and SSRF/WS/server coverage."""

from __future__ import annotations

import asyncio
import sqlite3
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest
from aiohttp.test_utils import TestClient, TestServer

from szeckbot.__main__ import backup_sqlite_db, restore_sqlite_db
from szeckbot.audio.player import GuildPlayer
from szeckbot.db.database import DatabaseManager
from szeckbot.db.models import GuildSettings
from szeckbot.security.ssrf import SafeIPResolver, SSRFError, safe_fetch_bytes
from szeckbot.web.auth import SessionManager, UserGuildClaim
from szeckbot.web.server import WebServerManager, create_web_app
from szeckbot.web.ws import MAX_SUBS_PER_USER


def _fake_bot(
    *,
    db: DatabaseManager | None = None,
    session_secret: str = "unit-test-key",  # noqa: S107
    guild_id: int = 200,
    user_id: int = 77,
    api_port: int = 0,
) -> tuple[Any, Any, Any, GuildPlayer]:
    member = SimpleNamespace(
        id=user_id,
        display_name="OpsTester",
        display_avatar=SimpleNamespace(url="https://cdn.example.com/a.png"),
        guild_permissions=SimpleNamespace(administrator=True, manage_guild=True),
        roles=[],
        voice=SimpleNamespace(deaf=False, self_deaf=False),
    )
    vc_chan = SimpleNamespace(id=888, name="Main", members=[member])
    guild = SimpleNamespace(
        id=guild_id,
        name="Ops Guild",
        get_member=lambda uid: member if uid == user_id else None,
        get_channel=lambda cid: vc_chan if cid == 888 else None,
        voice_client=None,
    )
    settings_state = GuildSettings(guild_id=guild_id)
    player = GuildPlayer(SimpleNamespace(get_guild=lambda gid: guild), guild_id=guild_id)  # type: ignore[arg-type]
    bot = SimpleNamespace(
        config=SimpleNamespace(
            version="2.5.1",
            session_secret=session_secret,
            public_url="http://localhost:3000",
            cors_origins=(),
            discord_client_id="123456",
            discord_client_secret="sec",
            api_host="127.0.0.1",
            api_port=api_port,
            audio_backend="ffmpeg",
        ),
        db=db,
        started_at=time.monotonic() - 12.5,
        is_ready=lambda: True,
        user=SimpleNamespace(id=999),
        get_guild=lambda gid: guild if gid == guild_id else None,
        guilds=[guild],
        settings_repo=SimpleNamespace(
            get_settings=AsyncMock(return_value=settings_state),
        ),
        players=SimpleNamespace(
            get=lambda gid, bot_index=0: player,
            active_count=lambda: 1,
        ),
        orchestrator=SimpleNamespace(
            status_list=lambda guild_id=None: [],
            voice_client_for=lambda guild_id, bot_index=0: None,
        ),
        lavalink=None,
        is_owner=AsyncMock(return_value=False),
        application_info=AsyncMock(return_value=SimpleNamespace(owner=SimpleNamespace(id=1))),
    )
    player.bot = bot
    return bot, guild, member, player


# ---------------------------------------------------------------------------
# Persistent web sessions (survive restart)
# ---------------------------------------------------------------------------


async def test_web_sessions_survive_restart_with_stable_secret(tmp_path: Path) -> None:
    db = DatabaseManager(tmp_path / "sessions.db")
    await db.connect()
    try:
        bot1, *_ = _fake_bot(db=db, session_secret="stable-secret-xyz")
        mgr1 = WebServerManager(bot1)
        await mgr1.start()
        assert mgr1.bound_port is not None
        assert mgr1.sessions.persistent is True

        sess, token = mgr1.sessions.create_session(
            user_id=77,
            username="OpsTester",
            avatar_url="https://cdn.example.com/a.png",
            guilds=[
                UserGuildClaim(
                    guild_id=200,
                    name="Ops Guild",
                    icon=None,
                    permissions=8,
                    owner=True,
                )
            ],
            ttl_seconds=3600,
        )
        await mgr1.stop()

        # Simulate process restart with brand-new WebServerManager + SessionManager.
        bot2, *_ = _fake_bot(db=db, session_secret="stable-secret-xyz")
        mgr2 = WebServerManager(bot2)
        await mgr2.start()
        restored = mgr2.sessions.get_session_from_token(token)
        assert restored is not None
        assert restored.sid == sess.sid
        assert restored.user_id == 77
        assert 200 in restored.guilds
        assert restored.csrf_token == sess.csrf_token

        # Revoking deletes persisted row too.
        mgr2.sessions.revoke_token(token)
        await mgr2.stop()

        bot3, *_ = _fake_bot(db=db, session_secret="stable-secret-xyz")
        mgr3 = WebServerManager(bot3)
        await mgr3.start()
        assert mgr3.sessions.get_session_from_token(token) is None
        await mgr3.stop()
    finally:
        await db.close()


async def test_ephemeral_session_manager_does_not_persist(tmp_path: Path) -> None:
    db = DatabaseManager(tmp_path / "ephemeral.db")
    await db.connect()
    try:
        mgr = SessionManager("")
        assert mgr.persistent is False
        mgr.attach_db(db)
        _sess, _token = mgr.create_session(
            user_id=1, username="Temp", avatar_url=None, guilds=[], ttl_seconds=300
        )
        await mgr.flush()
        loaded = await mgr.load_from_db(db)
        assert loaded == 0
    finally:
        await db.close()


# ---------------------------------------------------------------------------
# Atomic SQLite backup & restore helpers
# ---------------------------------------------------------------------------


async def test_sqlite_backup_and_restore_roundtrip_and_corruption_guard(tmp_path: Path) -> None:
    db_path = tmp_path / "szeckbot.db"
    db = DatabaseManager(db_path)
    await db.connect()
    async with db.lock:
        await db.conn.execute(
            "INSERT INTO user_preferences (user_id, preferred_source) VALUES (?, ?)",
            (1234, "soundcloud"),
        )
        await db.conn.commit()
    await db.close()

    backup_path = tmp_path / "backups" / "szeckbot.bak"
    backup_sqlite_db(db_path, backup_path)
    assert backup_path.exists()

    # Mutate live DB, then restore from backup.
    conn = sqlite3.connect(str(db_path))
    conn.execute("UPDATE user_preferences SET preferred_source = 'bandcamp' WHERE user_id = 1234")
    conn.commit()
    conn.close()

    restore_sqlite_db(backup_path, db_path)
    safety = db_path.with_name("szeckbot.db.pre-restore.bak")
    assert safety.exists()

    conn2 = sqlite3.connect(str(db_path))
    row = conn2.execute(
        "SELECT preferred_source FROM user_preferences WHERE user_id = 1234"
    ).fetchone()
    conn2.close()
    assert row == ("soundcloud",)

    # Corrupt backup must be rejected without touching live DB.
    bad = tmp_path / "corrupt.db"
    bad.write_bytes(b"not a valid sqlite file")
    with pytest.raises((sqlite3.DatabaseError, ValueError)):
        restore_sqlite_db(bad, db_path)

    with pytest.raises(FileNotFoundError):
        backup_sqlite_db(tmp_path / "missing.db", tmp_path / "out.bak")


# ---------------------------------------------------------------------------
# /api/health operational metrics
# ---------------------------------------------------------------------------


async def test_health_endpoint_reports_non_sensitive_metrics() -> None:
    bot, *_ = _fake_bot()
    app, _sess_mgr, _hub = create_web_app(bot)
    async with TestClient(TestServer(app)) as client:
        resp = await client.get("/api/health")
        assert resp.status == 200
        body = await resp.json()
        assert body["ok"] is True
        assert body["botReady"] is True
        assert body["activePlayers"] == 1
        assert body["uptimeSeconds"] >= 10.0
        assert "sessions" not in body
        assert "guilds" not in body


# ---------------------------------------------------------------------------
# Extra WebSocketHub & SSRF coverage
# ---------------------------------------------------------------------------


async def test_websocket_hub_events_limits_and_revocation() -> None:
    bot, guild, _member, _player = _fake_bot()
    app, sess_mgr, hub = create_web_app(bot)
    _sess, token = sess_mgr.create_session(
        user_id=77,
        username="OpsTester",
        avatar_url=None,
        guilds=[
            UserGuildClaim(
                guild_id=200,
                name="Ops Guild",
                icon=None,
                permissions=8,
                owner=True,
            )
        ],
    )

    # No-op broadcast with no subscribers
    await hub.broadcast_state(200, bot_index=0)
    await hub.broadcast_guild_event(200, {"type": "notice", "msg": "hi"})

    async with TestClient(TestServer(app)) as client:
        ws = await client.ws_connect(f"/ws?token={token}&guild_id=200&bot_index=0")
        first = await ws.receive_json()
        assert first["type"] == "state_update"

        # Malformed/non-dict JSON payloads ignored safely
        await ws.send_str("not-json{")
        await ws.send_json(["list", "payload"])
        await ws.send_json({"type": "subscribe", "guildId": "not-digits"})
        await ws.send_json({"type": "subscribe", "guildId": "200", "botIndex": "1"})
        switched = await ws.receive_json()
        assert switched["type"] == "state_update"
        assert switched["data"]["botIndex"] == 1

        # Guild-wide event reaches subscriber regardless of botIndex
        await hub.broadcast_guild_event(200, {"type": "toast", "message": "hello"})
        evt = await ws.receive_json()
        assert evt == {"type": "toast", "message": "hello"}

        # Enforce MAX_SUBS_PER_USER
        extra_ws = []
        for _ in range(MAX_SUBS_PER_USER - 1):
            extra_ws.append(await client.ws_connect(f"/ws?token={token}"))
        over = await client.ws_connect(f"/ws?token={token}")
        over_msg = await over.receive_json()
        assert over_msg == {"type": "error", "error": "too_many_connections"}
        await over.close()
        for w in extra_ws:
            await w.close()

        # Permission loss during broadcast unsubscribes and notifies client
        guild.get_member = lambda _uid: None
        await hub.broadcast_state(200, bot_index=1)
        perm_err = await ws.receive_json()
        assert perm_err["type"] == "error"
        assert hub.has_subscribers(200, 1) is False

        await ws.close()
    await hub.close_all()


async def test_ssrf_resolver_and_redirect_edge_cases() -> None:
    resolver = SafeIPResolver()
    with (
        patch.object(
            asyncio.get_running_loop(),
            "getaddrinfo",
            new=AsyncMock(return_value=[(2, 1, 6, "", ("93.184.216.34", 443))]),
        ),
    ):
        hosts = await resolver.resolve("example.com", 443)
        assert hosts[0]["host"] == "93.184.216.34"

    with (
        patch.object(
            asyncio.get_running_loop(),
            "getaddrinfo",
            new=AsyncMock(return_value=[(2, 1, 6, "", ("127.0.0.1", 80))]),
        ),
        pytest.raises(SSRFError),
    ):
        await resolver.resolve("rebind.example.com", 80)

    class _FakeResp:
        def __init__(self, status: int, headers: dict[str, str]) -> None:
            self.status = status
            self.headers = headers
            self.connection = SimpleNamespace(
                transport=SimpleNamespace(get_extra_info=lambda _k: ("93.184.216.34", 443))
            )

        async def __aenter__(self) -> _FakeResp:
            return self

        async def __aexit__(self, *args: object) -> None:
            return None

        @property
        def content(self) -> Any:
            async def _gen() -> Any:
                if False:
                    yield b""

            return SimpleNamespace(iter_chunked=lambda _n: _gen())

    # Reject non-HTTP redirect scheme
    bad_scheme = SimpleNamespace(
        get=lambda *a, **k: _FakeResp(302, {"Location": "file:///etc/passwd"})
    )
    with pytest.raises(SSRFError):
        await safe_fetch_bytes(
            bad_scheme,  # type: ignore[arg-type]
            "https://example.com/a",
            resolver=AsyncMock(return_value=["93.184.216.34"]),
        )

    # Reject too many redirects
    loop_session = SimpleNamespace(get=lambda *a, **k: _FakeResp(302, {"Location": "/next"}))
    with pytest.raises(SSRFError):
        await safe_fetch_bytes(
            loop_session,  # type: ignore[arg-type]
            "https://example.com/start",
            max_redirects=2,
            resolver=AsyncMock(return_value=["93.184.216.34"]),
        )

    # Reject oversized Content-Length before streaming
    huge_session = SimpleNamespace(
        get=lambda *a, **k: _FakeResp(200, {"Content-Length": "9999999"})
    )
    with pytest.raises(ValueError, match="bytes limit"):
        await safe_fetch_bytes(
            huge_session,  # type: ignore[arg-type]
            "https://example.com/huge",
            max_bytes=1024,
            resolver=AsyncMock(return_value=["93.184.216.34"]),
        )

    await resolver.close()
