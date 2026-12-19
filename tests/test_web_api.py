"""Tests for Szeckbot aiohttp.web API, auth, CSRF, RBAC parity, stream compliance, and WebSocket."""

from __future__ import annotations

import io
from typing import Any

import discord
from aiohttp.test_utils import TestClient, TestServer

from szeckbot.audio.queue import QueuedTrack
from szeckbot.audio.state import PlayerState
from szeckbot.bot import Szeckbot
from szeckbot.config import BotConfig
from szeckbot.providers.models import TrackMetadata
from szeckbot.web.auth import SESSION_COOKIE_NAME, UserGuildClaim
from szeckbot.web.server import create_web_app


class _FakeChannel:
    def __init__(self, cid: int, name: str = "General Music") -> None:
        self.id = cid
        self.name = name
        self.members: list[Any] = []


class _FakeVC(discord.VoiceClient):
    def __init__(self, ch: _FakeChannel) -> None:
        self._ch = ch
        self._playing = True
        self._paused = False

    @property
    def channel(self) -> Any:
        return self._ch

    def is_connected(self) -> bool:
        return True

    def is_playing(self) -> bool:
        return self._playing and not self._paused

    def is_paused(self) -> bool:
        return self._paused

    def play(self, source: Any, after: Any = None, **kwargs: Any) -> None:
        self._playing = True
        self._paused = False

    def pause(self) -> None:
        self._paused = True

    def resume(self) -> None:
        self._paused = False

    def stop(self) -> None:
        self._playing = False
        self._paused = False

    async def disconnect(self, *, force: bool = False) -> None:
        self._playing = False


class _FakeMember(discord.Member):
    def __init__(
        self,
        uid: int,
        name: str,
        *,
        admin: bool = False,
        role_ids: tuple[int, ...] = (),
        vc_channel: _FakeChannel | None = None,
    ) -> None:
        self._uid = uid
        self._name = name
        self._admin = admin
        self._role_ids = role_ids
        self._vc_channel = vc_channel

    @property
    def id(self) -> int:
        return self._uid

    @property
    def bot(self) -> bool:
        return False

    @property
    def display_name(self) -> str:
        return self._name

    @property
    def display_avatar(self) -> Any:
        return type(
            "Av", (), {"url": f"https://cdn.discordapp.com/embed/avatars/{self._uid % 5}.png"}
        )()

    @property
    def guild_permissions(self) -> Any:
        return type("P", (), {"administrator": self._admin, "manage_guild": self._admin})()

    @property
    def roles(self) -> list[Any]:
        return [type("R", (), {"id": rid})() for rid in self._role_ids]

    @property
    def voice(self) -> Any:
        if self._vc_channel is None:
            return None
        return type("VS", (), {"channel": self._vc_channel, "deaf": False, "self_deaf": False})()


class _FakeGuild:
    def __init__(self, gid: int, name: str, members: dict[int, _FakeMember], vc: _FakeVC) -> None:
        self.id = gid
        self.name = name
        self._members = members
        self.voice_client = vc
        self.voice_channels = [vc.channel]

    def get_member(self, uid: int) -> _FakeMember | None:
        return self._members.get(uid)


async def _make_test_env(bot_config: BotConfig) -> tuple[Szeckbot, TestClient, Any, Any]:
    bot = Szeckbot(bot_config)
    await bot.db.connect()

    class _FakeResolver:
        async def ensure_stream_ready(self, meta: TrackMetadata) -> TrackMetadata:
            meta.stream_url = "pipe:0"
            meta.needs_stream_refresh = False
            return meta

    bot._media_resolver = _FakeResolver()  # type: ignore[assignment]
    app, sessions, ws_hub = create_web_app(bot)

    ch = _FakeChannel(555, "Lounge")
    listener = _FakeMember(1001, "Listener", admin=False, vc_channel=ch)
    listener_two = _FakeMember(1003, "ListenerTwo", admin=False, vc_channel=ch)
    admin = _FakeMember(1002, "AdminDJ", admin=True, vc_channel=ch)
    ch.members = [listener, listener_two, admin]
    guild = _FakeGuild(
        4200, "Szeck Guild", {1001: listener, 1002: admin, 1003: listener_two}, _FakeVC(ch)
    )
    bot.get_guild = lambda gid: guild if gid == 4200 else None  # type: ignore[method-assign]

    server = TestServer(app)
    client = TestClient(server)
    await client.start_server()
    return bot, client, sessions, ws_hub


async def test_web_api_auth_csrf_idor_and_rbac_parity(bot_config: BotConfig) -> None:
    bot, client, sessions, _ = await _make_test_env(bot_config)
    try:
        # 1. Unauthenticated requests fail with 401.
        r0 = await client.get("/api/guilds")
        assert r0.status == 401
        r_health = await client.get("/api/health")
        assert r_health.status == 200

        # Create listener session & admin session.
        claim_4200 = UserGuildClaim(4200, "Szeck Guild", None, 0, False)
        claim_other = UserGuildClaim(9999, "Other Guild", None, 0, False)
        sess_listener, tok_listener = sessions.create_session(
            user_id=1001,
            username="Listener",
            avatar_url=None,
            guilds=[claim_4200, claim_other],
        )
        sess_admin, tok_admin = sessions.create_session(
            user_id=1002,
            username="AdminDJ",
            avatar_url=None,
            guilds=[claim_4200],
        )

        # Put active track requested by AdminDJ into guild 4200 player.
        player = bot.players.get(4200)
        player.state = PlayerState.PLAYING
        player._volume_loaded = True
        player._transformer = discord.PCMVolumeTransformer(
            discord.PCMAudio(io.BytesIO(b"\x00" * 3840)),
            volume=0.8,
        )
        player.current = QueuedTrack(
            metadata=TrackMetadata(
                track_id="yt1",
                title="Test Song",
                artist="Artist",
                webpage_url="https://www.youtube.com/watch?v=dQw4w9WgXcQ",
                stream_url="https://example.com/audio.webm",
                provider="youtube",
                duration=180,
                needs_stream_refresh=False,
            ),
            requester_id=1002,
            requester_name="AdminDJ",
            request_channel_id=1,
        )
        player.queue.add(
            QueuedTrack(
                metadata=TrackMetadata(
                    track_id="t2",
                    title="Second Song",
                    artist="B",
                    webpage_url="https://example.com/2",
                    provider="direct",
                    duration=120,
                ),
                requester_id=1002,
                requester_name="AdminDJ",
                request_channel_id=1,
            )
        )

        # 2. Cookie mutation without CSRF fails with 403.
        r_nocsrf = await client.post(
            "/api/guilds/4200/player/volume",
            json={"volume": 50},
            cookies={SESSION_COOKIE_NAME: tok_admin},
        )
        assert r_nocsrf.status == 403

        # 3. IDOR check for guild bot isn't in -> 404; guild user isn't claimed in -> 403.
        r_not_in_bot = await client.get(
            "/api/guilds/9999/state",
            cookies={SESSION_COOKIE_NAME: tok_listener},
        )
        assert r_not_in_bot.status == 404
        r_not_member = await client.get(
            "/api/guilds/4200/state",
            headers={
                "Authorization": f"Bearer {sessions.create_session(user_id=777, username='X', avatar_url=None, guilds=[])[1]}"
            },
        )
        assert r_not_member.status == 403

        # 4. Listener RBAC: cannot force volume or pause (403), CAN vote-skip!
        r_vol_denied = await client.post(
            "/api/guilds/4200/player/volume",
            json={"volume": 40},
            cookies={SESSION_COOKIE_NAME: tok_listener},
            headers={"X-CSRF-Token": sess_listener.csrf_token},
        )
        assert r_vol_denied.status == 403

        r_vote = await client.post(
            "/api/guilds/4200/player/skip",
            json={},
            cookies={SESSION_COOKIE_NAME: tok_listener},
            headers={"X-CSRF-Token": sess_listener.csrf_token},
        )
        assert r_vote.status == 200
        vote_data = await r_vote.json()
        assert vote_data["skipped"] is False
        assert vote_data["votes"] == 1
        assert vote_data["threshold"] == 2

        # 5. AdminDJ CAN adjust volume, apply Filter Studio config, and edit guild settings!
        r_vol_ok = await client.post(
            "/api/guilds/4200/player/volume",
            json={"volume": 65},
            cookies={SESSION_COOKIE_NAME: tok_admin},
            headers={"X-CSRF-Token": sess_admin.csrf_token},
        )
        assert r_vol_ok.status == 200
        assert (await r_vol_ok.json())["state"]["volume"] == 65

        r_filter = await client.post(
            "/api/guilds/4200/player/filter",
            json={"bass": 6.0, "eqBands": [4, 2, 0, 0, 0, 0, 0, 0, 1, 2], "label": "Studio"},
            cookies={SESSION_COOKIE_NAME: tok_admin},
            headers={"X-CSRF-Token": sess_admin.csrf_token},
        )
        assert r_filter.status == 200
        assert (await r_filter.json())["state"]["filterProfile"]["bass"] == 6.0

        # 6. Admin saves a personal preset + guild playlist + favorite.
        r_preset = await client.post(
            "/api/filter-presets",
            json={"name": "Night Mix", "bass": 5.0, "eqBands": [3, 2, 0, 0, 0, 0, 0, 0, 0, 0]},
            cookies={SESSION_COOKIE_NAME: tok_admin},
            headers={"X-CSRF-Token": sess_admin.csrf_token},
        )
        assert r_preset.status == 200
        r_presets_list = await client.get(
            "/api/filter-presets",
            cookies={SESSION_COOKIE_NAME: tok_admin},
        )
        assert (await r_presets_list.json())["presets"][0]["name"] == "Night Mix"

        # 7. Settings PATCH blocked for listener (403) and allowed for admin (200).
        r_set_denied = await client.patch(
            "/api/guilds/4200/settings",
            json={"crossfadeSeconds": 3},
            cookies={SESSION_COOKIE_NAME: tok_listener},
            headers={"X-CSRF-Token": sess_listener.csrf_token},
        )
        assert r_set_denied.status == 403
        r_set_ok = await client.patch(
            "/api/guilds/4200/settings",
            json={"crossfadeSeconds": 3, "stay24_7": True},
            cookies={SESSION_COOKIE_NAME: tok_admin},
            headers={"X-CSRF-Token": sess_admin.csrf_token},
        )
        assert r_set_ok.status == 200
        assert (await r_set_ok.json())["settings"]["crossfadeSeconds"] == 3
    finally:
        await client.close()
        await bot.close()


async def test_web_stream_compliance_and_websocket_updates(bot_config: BotConfig) -> None:
    bot, client, sessions, ws_hub = await _make_test_env(bot_config)
    try:
        _sess, tok = sessions.create_session(
            user_id=1002,
            username="AdminDJ",
            avatar_url=None,
            guilds=[UserGuildClaim(4200, "Szeck Guild", None, 8, True)],
            auth_type="activity",
            bound_guild_id=4200,
        )
        player = bot.players.get(4200)
        player.state = PlayerState.PLAYING
        player.current = QueuedTrack(
            metadata=TrackMetadata(
                track_id="yt_blocked",
                title="YouTube Track",
                artist="Creator",
                webpage_url="https://www.youtube.com/watch?v=dQw4w9WgXcQ",
                provider="youtube",
                duration=200,
            ),
            requester_id=1002,
            requester_name="AdminDJ",
            request_channel_id=1,
        )

        # YouTube/yt-dlp track MUST be rejected for browser listen-along (403 source_restricted).
        r_state = await client.get(
            "/api/guilds/4200/state",
            headers={"Authorization": f"Bearer {tok}"},
        )
        st_json = await r_state.json()
        assert st_json["current"]["browserPlayable"] is False

        r_stream = await client.get(
            "/api/guilds/4200/stream",
            headers={"Authorization": f"Bearer {tok}"},
        )
        assert r_stream.status == 403
        assert (await r_stream.json())["error"] == "source_restricted"

        # Radio / direct SSRF-safe tracks report browserPlayable=True (SSRF localhost still blocked!).
        player.current = QueuedTrack(
            metadata=TrackMetadata(
                track_id="rad1",
                title="SomaFM Groove",
                artist="Radio",
                webpage_url="http://127.0.0.1/local.mp3",
                stream_url="http://127.0.0.1/local.mp3",
                provider="radio",
                is_live=True,
            ),
            requester_id=1002,
            requester_name="AdminDJ",
            request_channel_id=1,
        )
        r_state_rad = await client.get(
            "/api/guilds/4200/state",
            headers={"Authorization": f"Bearer {tok}"},
        )
        assert (await r_state_rad.json())["current"]["browserPlayable"] is True
        # Loopback stream target still blocked by SSRF guard!
        r_stream_ssrf = await client.get(
            "/api/guilds/4200/stream",
            headers={"Authorization": f"Bearer {tok}"},
        )
        assert r_stream_ssrf.status == 403

        # WebSocket connects with token and receives state_update push on broadcast.
        async with client.ws_connect(f"/ws?token={tok}&guild_id=4200&bot_index=0") as ws:
            msg1 = await ws.receive_json(timeout=2.0)
            assert msg1["type"] == "state_update"
            assert msg1["data"]["current"]["title"] == "SomaFM Groove"

            player.volume = 55
            await ws_hub.broadcast_state(4200, bot_index=0)
            msg2 = await ws.receive_json(timeout=2.0)
            assert msg2["type"] == "state_update"
            assert msg2["data"]["volume"] == 55
    finally:
        await client.close()
        await bot.close()
