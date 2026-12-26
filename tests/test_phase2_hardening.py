"""Phase 2 regression & coverage hardening tests for audio, DB, SSRF, auth, WS, and deployment."""

from __future__ import annotations

import asyncio
import socket
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from aiohttp.test_utils import TestClient, TestServer

from szeckbot.audio.ffmpeg import ManagedFFmpegAudio, active_ffmpeg_count, set_ffmpeg_cap
from szeckbot.audio.player import GuildPlayer
from szeckbot.audio.queue import LoopMode, QueuedTrack
from szeckbot.db.database import DatabaseManager
from szeckbot.db.models import GuildSettings, PlaylistItemRecord, PlaylistRecord
from szeckbot.providers.models import TrackMetadata
from szeckbot.security.ssrf import (
    SafeIPResolver,
    SSRFError,
    is_disallowed_ip,
    safe_fetch_bytes,
    safe_fetch_json,
    sanitize_header_value,
    validate_http_url,
    validate_http_url_async,
    validate_thumbnail_url,
)
from szeckbot.web.auth import (
    SessionManager,
    SlidingWindowRateLimiter,
    UserGuildClaim,
    is_origin_allowed,
)
from szeckbot.web.server import create_web_app
from szeckbot.web.ws import serialize_player_state

ROOT = Path(__file__).resolve().parents[1]


# ---------------------------------------------------------------------------
# Deployment config consistency
# ---------------------------------------------------------------------------


def test_docker_compose_defaults_audio_backend_to_ffmpeg() -> None:
    compose = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    assert "SZECKBOT_AUDIO_BACKEND: ${SZECKBOT_AUDIO_BACKEND:-ffmpeg}" in compose
    assert "SZECKBOT_AUDIO_BACKEND: ${SZECKBOT_AUDIO_BACKEND:-auto}" not in compose


# ---------------------------------------------------------------------------
# SSRF hardening + coverage (security/ssrf.py)
# ---------------------------------------------------------------------------


def test_validate_thumbnail_url_blocks_noncanonical_ipv4_literals() -> None:
    assert validate_thumbnail_url("http://2130706433/cover.png") is None  # 127.0.0.1 decimal
    assert validate_thumbnail_url("http://0x7f000001/cover.png") is None  # 127.0.0.1 hex
    assert validate_thumbnail_url("http://127.1/cover.png") is None  # shorthand loopback
    assert validate_thumbnail_url("http://0177.0.0.1/cover.png") is None  # octal loopback
    assert validate_thumbnail_url("https://169.254.169.254/latest/meta-data/") is None
    assert validate_thumbnail_url("https://example.com/art.png") == "https://example.com/art.png"
    assert validate_thumbnail_url("ftp://example.com/art.png") is None
    assert validate_thumbnail_url(None) is None


def test_ssrf_is_disallowed_ip_and_helpers() -> None:
    assert is_disallowed_ip("not-an-ip") is True
    assert is_disallowed_ip("127.0.0.1") is True
    assert is_disallowed_ip("100.64.0.1") is True  # CGNAT
    assert is_disallowed_ip("::ffff:127.0.0.1") is True
    assert is_disallowed_ip("2002:7f00:0001::") is True  # 6to4 loopback
    assert is_disallowed_ip("2001:0000:4136:e378:8000:63bf:3fff:fdd2") is True  # Teredo
    assert is_disallowed_ip("93.184.216.34") is False
    assert sanitize_header_value('Mozilla/5.0 "evil";\\ \r\n') == "Mozilla/5.0 evil"

    with pytest.raises(SSRFError):
        validate_http_url("")
    with pytest.raises(SSRFError):
        validate_http_url("-https://example.com")
    with pytest.raises(SSRFError):
        validate_http_url("https://user:pass@example.com")
    with pytest.raises(SSRFError):
        validate_http_url("https://localhost/foo")
    with pytest.raises(SSRFError):
        validate_http_url("https://evil.com/foo", allowed_hosts={"example.com"})
    with pytest.raises(SSRFError):
        validate_http_url("https://example.com:99999/foo")
    with pytest.raises(SSRFError):
        validate_http_url("http://127.0.0.1/foo")


async def test_ssrf_async_resolver_and_safe_fetch() -> None:
    with pytest.raises(SSRFError):
        await validate_http_url_async("https://example.com", resolver=AsyncMock(return_value=[]))
    with pytest.raises(SSRFError):
        await validate_http_url_async(
            "https://example.com", resolver=AsyncMock(side_effect=OSError("dns down"))
        )
    with pytest.raises(SSRFError):
        await validate_http_url_async(
            "https://example.com", resolver=AsyncMock(return_value=["10.0.0.5"])
        )
    assert (
        await validate_http_url_async(
            "https://example.com/ok", resolver=AsyncMock(return_value=["93.184.216.34"])
        )
        == "https://example.com/ok"
    )

    resolver = SafeIPResolver(allowed_hosts={"example.com"})
    with pytest.raises(SSRFError):
        await resolver.resolve("", 80)
    with pytest.raises(SSRFError):
        await resolver.resolve("localhost", 80)
    with pytest.raises(SSRFError):
        await resolver.resolve("evil.org", 80)

    ip_resolver = SafeIPResolver()
    with pytest.raises(SSRFError):
        await ip_resolver.resolve("127.0.0.1", 80)
    pub = await ip_resolver.resolve("93.184.216.34", 443)
    assert pub[0]["host"] == "93.184.216.34"
    assert pub[0]["family"] == socket.AF_INET

    class _FakeResp:
        def __init__(
            self,
            status: int,
            headers: dict[str, str],
            chunks: list[bytes],
            peer_ip: str = "93.184.216.34",
        ) -> None:
            self.status = status
            self.headers = headers
            self._chunks = chunks
            self.connection = SimpleNamespace(
                transport=SimpleNamespace(get_extra_info=lambda k: (peer_ip, 443))
            )

        async def __aenter__(self) -> _FakeResp:
            return self

        async def __aexit__(self, *args: object) -> None:
            return None

        @property
        def content(self) -> Any:
            async def _gen() -> Any:
                for c in self._chunks:
                    yield c

            return SimpleNamespace(iter_chunked=lambda _n: _gen())

    # Cross-origin redirect strips Authorization/Cookie headers
    seen_headers: list[dict[str, str] | None] = []
    responses = [
        _FakeResp(302, {"Location": "https://cdn.example.net/song.json"}, []),
        _FakeResp(200, {"Content-Type": "application/json"}, [b'{"ok": true}']),
    ]

    def _fake_get(url: str, *, headers: dict[str, str] | None = None, **kwargs: object) -> Any:
        seen_headers.append(headers)
        return responses.pop(0)

    fake_session = SimpleNamespace(get=_fake_get)
    status, data = await safe_fetch_json(
        fake_session,  # type: ignore[arg-type]
        "https://example.com/start",
        headers={"Authorization": "Bearer secret", "Cookie": "sid=1", "Accept": "application/json"},
        resolver=AsyncMock(return_value=["93.184.216.34"]),
    )
    assert status == 200
    assert data == {"ok": True}
    assert seen_headers[1] is not None
    assert "Authorization" not in seen_headers[1]
    assert "Cookie" not in seen_headers[1]
    assert seen_headers[1]["Accept"] == "application/json"

    # Peer IP DNS-rebinding guard blocks private connected IP
    rebound_session = SimpleNamespace(
        get=lambda *a, **k: _FakeResp(200, {}, [b"x"], peer_ip="127.0.0.1")
    )
    with pytest.raises(SSRFError):
        await safe_fetch_bytes(
            rebound_session,  # type: ignore[arg-type]
            "https://example.com/rebind",
            resolver=AsyncMock(return_value=["93.184.216.34"]),
        )

    # Max bytes guard
    big_session = SimpleNamespace(get=lambda *a, **k: _FakeResp(200, {}, [b"a" * 100]))
    with pytest.raises(ValueError, match="bytes limit"):
        await safe_fetch_bytes(
            big_session,  # type: ignore[arg-type]
            "https://example.com/big",
            max_bytes=16,
            resolver=AsyncMock(return_value=["93.184.216.34"]),
        )

    await resolver.close()


# ---------------------------------------------------------------------------
# Rate limiter & SessionManager security invariants (web/auth.py)
# ---------------------------------------------------------------------------


def test_rate_limiter_respects_per_bucket_windows_and_bounds_cardinality() -> None:
    limiter = SlidingWindowRateLimiter()
    # Record a long-window auth attempt.
    ok, _ = limiter.check("login:1.2.3.4", limit=1, window_seconds=300.0)
    assert ok is True

    # Flood >4000 active keys using a short window; active long-window bucket must survive.
    for i in range(4200):
        limiter.check(f"react:{i}", limit=10, window_seconds=5.0)

    assert len(limiter.buckets) <= 4000
    ok_again, _ = limiter.check("login:1.2.3.4", limit=1, window_seconds=300.0)
    assert ok_again is False


def test_verify_token_checks_hmac_before_evicting_session() -> None:
    mgr = SessionManager("test-secret")
    sess, token = mgr.create_session(
        user_id=1, username="u", avatar_url=None, guilds=[], ttl_seconds=60
    )
    # Forge an expired token with a bogus signature for the same sid.
    forged = f"{sess.sid}.1.bogussig"
    assert mgr.verify_token(forged) is None
    # Legitimate session must remain untouched.
    assert mgr.get_session_from_token(token) is sess


# ---------------------------------------------------------------------------
# FFmpeg init cleanup & DB close locking
# ---------------------------------------------------------------------------


def test_managed_ffmpeg_cleans_up_subprocess_if_thread_start_fails() -> None:
    set_ffmpeg_cap(8)
    before_slots = active_ffmpeg_count()
    cleaned_up = {"called": False}

    def _fake_super_init(self: Any, *args: object, **kwargs: object) -> None:
        self._process = MagicMock()
        self._process.poll.return_value = None
        self._stdout = MagicMock()
        self._stderr = MagicMock()

    def _fake_cleanup(self: Any) -> None:
        cleaned_up["called"] = True

    with (
        patch("discord.FFmpegPCMAudio.__init__", _fake_super_init),
        patch("szeckbot.audio.ffmpeg.ManagedFFmpegAudio.cleanup", _fake_cleanup),
        patch("threading.Thread.start", side_effect=RuntimeError("can't start new thread")),
        pytest.raises(RuntimeError, match="can't start new thread"),
    ):
        ManagedFFmpegAudio("https://example.com/audio.opus")

    assert cleaned_up["called"] is True
    assert active_ffmpeg_count() == before_slots


async def test_database_close_acquires_lock(tmp_path: Path) -> None:
    db = DatabaseManager(tmp_path / "locktest.db")
    await db.connect()
    assert db.lock.locked() is False

    entered = asyncio.Event()
    release = asyncio.Event()

    async def _hold_lock() -> None:
        async with db.lock:
            entered.set()
            await release.wait()

    holder = asyncio.create_task(_hold_lock())
    await entered.wait()
    closer = asyncio.create_task(db.close())
    await asyncio.sleep(0.05)
    # close() must wait for active query lock holder rather than closing underneath it.
    assert not closer.done()
    release.set()
    await asyncio.gather(holder, closer)


# ---------------------------------------------------------------------------
# Playback recovery reset on loop & idle fallback source policy (audio/player.py)
# ---------------------------------------------------------------------------


async def test_normal_track_end_resets_recovery_counters_for_loop() -> None:
    meta = TrackMetadata(
        track_id="t1",
        title="Loop Track",
        artist="Artist",
        webpage_url="https://example.com/t1",
        provider="direct",
        duration=120,
    )
    bot = SimpleNamespace(
        settings_repo=SimpleNamespace(
            get_settings=AsyncMock(return_value=GuildSettings(guild_id=1))
        ),
        history_repo=SimpleNamespace(get_recent_track_urls=AsyncMock(return_value=set())),
        track_task=lambda coro, name=None: asyncio.create_task(coro),
    )
    player = GuildPlayer(bot, guild_id=1)  # type: ignore[arg-type]
    track = QueuedTrack(
        metadata=meta,
        requester_id=10,
        requester_name="User",
        request_channel_id=20,
        retry_count=1,
        recovery_attempts=2,
    )
    player.current = track
    player.loop_mode = LoopMode.TRACK
    player._active_backend = "ffmpeg"
    player._track_wall_started = time.monotonic() - 60.0
    player._advance_locked = AsyncMock()  # type: ignore[method-assign]

    await player.handle_track_end(player._generation, had_error=False)
    assert track.retry_count == 0
    assert track.recovery_attempts == 0


async def test_idle_fallback_playlist_enforces_source_policy() -> None:
    settings = GuildSettings(
        guild_id=7,
        idle_fallback_type="playlist",
        idle_fallback_value="chill",
        disabled_sources="youtube",
    )
    pl = PlaylistRecord(
        id=1,
        guild_id=7,
        owner_id=0,
        name="chill",
        visibility="shared",
        share_code=None,
        created_at="2026-01-01T00:00:00",
        updated_at="2026-01-01T00:00:00",
    )
    items = [
        PlaylistItemRecord(
            id=1,
            playlist_id=1,
            position=1,
            title="Blocked YT",
            url="https://youtube.com/watch?v=abc",
            artist="A",
            duration=100,
            thumbnail_url=None,
            provider="youtube",
            added_by=1,
            created_at="2026-01-01T00:00:00",
        ),
        PlaylistItemRecord(
            id=2,
            playlist_id=1,
            position=2,
            title="Allowed SC",
            url="https://soundcloud.com/a/b",
            artist="B",
            duration=120,
            thumbnail_url=None,
            provider="soundcloud",
            added_by=1,
            created_at="2026-01-01T00:00:00",
        ),
    ]
    registry = SimpleNamespace(
        is_source_allowed=lambda prov, **kw: prov != "youtube",
    )
    bot = SimpleNamespace(
        user=SimpleNamespace(id=999),
        playlist_repo=SimpleNamespace(
            get_playlist_by_id=AsyncMock(return_value=pl),
            get_accessible_playlist=AsyncMock(return_value=pl),
            get_items=AsyncMock(return_value=items),
        ),
        provider_registry=registry,
    )
    player = GuildPlayer(bot, guild_id=7)  # type: ignore[arg-type]
    first = await player._resolve_idle_fallback_locked(settings)
    assert first is not None
    assert first.metadata.provider == "soundcloud"
    assert len(player.queue) == 0


# ---------------------------------------------------------------------------
# Web server, settings SSRF, queue rule parity & WebSocket hub coverage
# ---------------------------------------------------------------------------


def _make_fake_bot(guild_id: int = 100, user_id: int = 42) -> Any:
    member = SimpleNamespace(
        id=user_id,
        display_name="Tester",
        display_avatar=None,
        guild_permissions=SimpleNamespace(administrator=True, manage_guild=True),
        roles=[],
        voice=None,
    )
    vc_chan = SimpleNamespace(id=555, name="Lounge", members=[member])
    guild = SimpleNamespace(
        id=guild_id,
        name="Test Guild",
        get_member=lambda uid: member if uid == user_id else None,
        get_channel=lambda cid: vc_chan if cid == 555 else None,
        voice_client=None,
    )
    settings_state = GuildSettings(guild_id=guild_id)

    async def _update_settings(gid: int, **kwargs: Any) -> GuildSettings:
        nonlocal settings_state
        for k, v in kwargs.items():
            setattr(settings_state, k, v)
        return settings_state

    player = GuildPlayer(SimpleNamespace(get_guild=lambda gid: guild), guild_id=guild_id)  # type: ignore[arg-type]
    assert hasattr(player, "queue")
    bot = SimpleNamespace(
        config=SimpleNamespace(
            session_secret="super-secret-value",
            public_url="http://localhost:3000",
            cors_origins=("https://panel.example.com",),
            discord_client_id="123456789",
            discord_client_secret="sec",
            api_host="127.0.0.1",
            api_port=0,
            audio_backend="ffmpeg",
        ),
        user=SimpleNamespace(id=999),
        get_guild=lambda gid: guild if gid == guild_id else None,
        guilds=[guild],
        settings_repo=SimpleNamespace(
            get_settings=AsyncMock(side_effect=lambda gid: settings_state),
            update_settings=AsyncMock(side_effect=_update_settings),
        ),
        favorites_repo=SimpleNamespace(
            list_favorites=AsyncMock(return_value=[]),
        ),
        playlist_repo=SimpleNamespace(
            get_accessible_playlist=AsyncMock(return_value=None),
            get_items=AsyncMock(return_value=[]),
        ),
        players=SimpleNamespace(get=lambda gid, bot_index=0: player),
        orchestrator=SimpleNamespace(
            status_list=lambda guild_id=None: [],
            voice_client_for=lambda guild_id, bot_index=0: None,
        ),
        provider_registry=SimpleNamespace(
            is_source_allowed=lambda prov, **kw: True,
            health_snapshot=lambda: [],
        ),
        refresh_now_playing_panel=AsyncMock(),
        is_owner=AsyncMock(return_value=False),
        application_info=AsyncMock(return_value=SimpleNamespace(owner=SimpleNamespace(id=1))),
    )
    player.bot = bot
    return bot, guild, member, player, settings_state


async def test_settings_patch_rejects_ssrf_radio_idle_fallback() -> None:
    bot, _guild, _member, _player, _settings = _make_fake_bot()
    app, sess_mgr, _hub = create_web_app(bot)
    sess, token = sess_mgr.create_session(
        user_id=42,
        username="Tester",
        avatar_url=None,
        guilds=[
            UserGuildClaim(guild_id=100, name="Test Guild", icon=None, permissions=8, owner=True)
        ],
    )
    async with TestClient(TestServer(app)) as client:
        resp = await client.patch(
            "/api/guilds/100/settings",
            json={"idleFallbackType": "radio", "idleFallbackValue": "http://127.0.0.1:8080/secret"},
            headers={"Authorization": f"Bearer {token}", "X-CSRF-Token": sess.csrf_token},
        )
        assert resp.status == 400
        body = await resp.json()
        assert "error" in body


async def test_web_server_cors_options_and_http_exception_headers() -> None:
    bot, _guild, _member, _player, _settings = _make_fake_bot()
    app, _sess_mgr, _hub = create_web_app(bot)
    async with TestClient(TestServer(app)) as client:
        preflight = await client.options(
            "/api/health",
            headers={"Origin": "https://panel.example.com"},
        )
        assert preflight.status == 204
        assert preflight.headers["Access-Control-Allow-Origin"] == "https://panel.example.com"
        assert preflight.headers["X-Content-Type-Options"] == "nosniff"
        assert preflight.headers["Referrer-Policy"] == "no-referrer"

        unauth = await client.get(
            "/api/guilds",
            headers={"Origin": "https://panel.example.com"},
        )
        assert unauth.status == 401
        assert unauth.headers["Access-Control-Allow-Origin"] == "https://panel.example.com"

        evil = await client.options("/api/health", headers={"Origin": "https://evil.example.net"})
        assert evil.status == 204
        assert "Access-Control-Allow-Origin" not in evil.headers


async def test_websocket_hub_auth_subscribe_broadcast_reaction_and_expiry() -> None:
    bot, _guild, member, player, _settings = _make_fake_bot()
    app, sess_mgr, hub = create_web_app(bot)
    _sess, token = sess_mgr.create_session(
        user_id=42,
        username="Tester",
        avatar_url=None,
        guilds=[
            UserGuildClaim(guild_id=100, name="Test Guild", icon=None, permissions=8, owner=True)
        ],
    )
    assert is_origin_allowed("https://12345.discordsays.com", set(), has_client_id=True) is True

    async with TestClient(TestServer(app)) as client:
        # Disallowed origin rejected before upgrade
        bad_origin = await client.get("/ws", headers={"Origin": "https://evil.example.org"})
        assert bad_origin.status == 403

        # Unauthorized socket closed with 4401
        ws_bad = await client.ws_connect("/ws")
        err_msg = await ws_bad.receive_json()
        assert err_msg == {"type": "error", "error": "unauthorized"}
        await ws_bad.close()

        # Authorized socket subscribes, receives state, pong, sanitized reaction, and broadcasts
        ws = await client.ws_connect(f"/ws?token={token}&guild_id=100&bot_index=0")
        first = await ws.receive_json()
        assert first["type"] == "state_update"
        assert first["data"]["guildId"] == "100"
        assert hub.has_subscribers(100, 0) is True

        await ws.send_json({"type": "ping"})
        pong = await ws.receive_json()
        assert pong["type"] == "pong"

        # Non-string reaction object is ignored (must not stringify dict into emoji)
        await ws.send_json({"type": "reaction", "emoji": {"bad": "dict"}})
        await ws.send_json({"type": "reaction", "emoji": "🔥"})
        react = await ws.receive_json()
        assert react["type"] == "reaction"
        assert react["emoji"] == "🔥"

        # Cross-guild subscribe denied cleanly
        await ws.send_json({"type": "subscribe", "guildId": "999999"})
        cross = await ws.receive_json()
        assert cross["type"] == "error"

        # Broadcast pushes updated state with incremented seq
        player.volume = 55
        await hub.broadcast_state(100, bot_index=0)
        upd = await ws.receive_json()
        assert upd["type"] == "state_update"
        assert upd["data"]["volume"] == 55
        assert upd["seq"] >= 1

        # Revoking session closes socket on next message
        sess_mgr.revoke_token(token)
        await ws.send_json({"type": "ping"})
        exp = await ws.receive_json()
        assert exp["error"] == "session_expired"
        await ws.close()

    # Serializer smoke check
    snap = await serialize_player_state(bot, 100, bot_index=0, member=member)
    assert snap["permissions"]["isAdmin"] is True

    await hub.close_all()
