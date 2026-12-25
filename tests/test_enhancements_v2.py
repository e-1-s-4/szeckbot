"""Regression tests covering audio player, UI views, alert webhook, and web API enhancements."""

from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import replace
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import discord
import pytest
from aiohttp.test_utils import TestClient, TestServer

from szeckbot.audio.filters import FILTER_PRESETS
from szeckbot.audio.player import GuildPlayer
from szeckbot.audio.queue import QueuedTrack
from szeckbot.audio.state import PlayerState
from szeckbot.bot import Szeckbot
from szeckbot.config import BotConfig
from szeckbot.db import DatabaseManager, HistoryRepository, SettingsRepository
from szeckbot.db.repositories import TrackInput
from szeckbot.diagnostics import OperationalMetrics
from szeckbot.providers.models import TrackMetadata
from szeckbot.ui.views import NowPlayingView, SearchSelectView
from szeckbot.web.auth import UserGuildClaim
from szeckbot.web.server import create_web_app


def _make_track(track_id: str, url: str | None = None, **overrides: Any) -> QueuedTrack:
    defaults: dict[str, Any] = {
        "track_id": track_id,
        "title": f"Track {track_id}",
        "artist": "Test Artist",
        "webpage_url": url or f"https://example.com/{track_id}",
        "provider": "youtube",
        "duration": 180,
        "stream_url": f"https://cdn.example.com/{track_id}.opus",
        "needs_stream_refresh": False,
    }
    defaults.update(overrides)
    return QueuedTrack(
        metadata=TrackMetadata(**defaults),
        requester_id=1001,
        requester_name="Listener",
        request_channel_id=10,
    )


async def test_now_playing_filter_select_has_25_valid_presets(bot_config: BotConfig) -> None:
    bot = Szeckbot(bot_config)
    try:
        view = NowPlayingView(bot)
        options = view.filter_select.options
        assert len(options) == 25
        values = [opt.value for opt in options]
        assert len(values) == len(set(values))
        for val in values:
            assert val in FILTER_PRESETS, f"Unknown filter preset in select: {val}"
    finally:
        await bot.close()


async def test_send_alert_ssrf_and_cooldown(bot_config: BotConfig) -> None:
    cfg = replace(
        bot_config,
        discord_token="secret-token-value",
        alert_webhook_url="http://127.0.0.1/webhook",
    )
    bot = Szeckbot(cfg)
    try:
        # Loopback URL must be rejected by SSRF validation.
        sent = await bot.send_alert("Test", "Detail", key="k1")
        assert sent is False

        # Valid public webhook succeeds once, then cooldown suppresses repeat.
        bot.config = replace(
            bot_config,
            discord_token="secret-token-value",
            alert_webhook_url="https://hooks.example.com/alerts",
        )
        captured: list[dict[str, Any]] = []

        class _Resp:
            status = 204

            async def __aenter__(self) -> _Resp:
                return self

            async def __aexit__(self, *args: Any) -> None:
                return None

        def _fake_post(
            url: str,
            json: dict[str, Any],
            timeout: Any = None,
            allow_redirects: bool = True,
        ) -> _Resp:
            assert allow_redirects is False
            captured.append({"url": url, "json": json})
            return _Resp()

        with (
            patch("szeckbot.bot.time.monotonic", return_value=10.0),
            patch(
                "szeckbot.bot.validate_http_url_async",
                new=AsyncMock(return_value="https://hooks.example.com/alerts"),
            ),
            patch.object(bot.http_session, "post", side_effect=_fake_post),
        ):
            first = await bot.send_alert(
                "Outage",
                "Leaked secret-token-value here",
                key="outage",
                cooldown_seconds=60.0,
            )
            second = await bot.send_alert(
                "Outage",
                "Duplicate alert",
                key="outage",
                cooldown_seconds=60.0,
            )

        assert first is True
        assert second is False
        assert len(captured) == 1
        assert "secret-token-value" not in captured[0]["json"]["content"]
    finally:
        await bot.close()


async def test_ensure_voice_connected_rejects_missing_worker_guild(bot_config: BotConfig) -> None:
    db = DatabaseManager(bot_config.db_path)
    await db.connect()
    try:
        settings_repo = SettingsRepository(db)
        history_repo = HistoryRepository(db)
        fake_bot = SimpleNamespace(
            config=bot_config,
            settings_repo=settings_repo,
            history_repo=history_repo,
            media_resolver=SimpleNamespace(),
            metrics=OperationalMetrics(),
            orchestrator=SimpleNamespace(get_guild=lambda gid, idx: None),
            loop=None,
            refresh_now_playing_panel=AsyncMock(),
        )
        player = GuildPlayer(fake_bot, guild_id=999, bot_index=1)  # type: ignore[arg-type]
        fake_primary_guild = SimpleNamespace(id=999, voice_client=MagicMock())
        fake_channel = SimpleNamespace(id=555, guild=fake_primary_guild, members=[])

        with pytest.raises(RuntimeError, match="Orchestra worker"):
            await player.ensure_voice_connected(fake_channel)  # type: ignore[arg-type]
    finally:
        await db.close()


async def test_soundboard_while_paused_preserves_resume_state(bot_config: BotConfig) -> None:
    db = DatabaseManager(bot_config.db_path)
    await db.connect()
    try:
        settings_repo = SettingsRepository(db)
        history_repo = HistoryRepository(db)
        fake_bot = SimpleNamespace(
            config=bot_config,
            settings_repo=settings_repo,
            history_repo=history_repo,
            media_resolver=SimpleNamespace(),
            metrics=OperationalMetrics(),
            orchestrator=None,
            loop=None,
            refresh_now_playing_panel=AsyncMock(),
            get_guild=lambda _gid: None,
            track_task=lambda coro, name=None: coro.close(),
        )
        player = GuildPlayer(fake_bot, guild_id=100)  # type: ignore[arg-type]
        player.current = _make_track("paused-1")
        player.state = PlayerState.PAUSED
        player._base_position = 42.5
        player._started_monotonic = None
        player._pending_filter_reapply = False

        vc = MagicMock()
        vc.is_connected.return_value = True
        vc.is_playing.return_value = False
        vc.is_paused.return_value = True

        def _fake_play(source: Any, after: Any = None) -> None:
            if after is not None:
                after(None)

        vc.play.side_effect = _fake_play
        player.ensure_voice_connected = AsyncMock(return_value=vc)  # type: ignore[method-assign]
        fake_clip = MagicMock()
        fake_clip.terminate_process = MagicMock()
        fake_voice_channel = SimpleNamespace(id=555, guild=SimpleNamespace(id=100))

        async def _fake_wait_for(coro: Any, timeout: float | None = None) -> None:  # noqa: ASYNC109
            coro.close()

        with (
            patch("szeckbot.audio.player.ManagedFFmpegAudio", return_value=fake_clip),
            patch("szeckbot.audio.player.discord.PCMVolumeTransformer", return_value=MagicMock()),
            patch("szeckbot.audio.player.asyncio.wait_for", side_effect=_fake_wait_for),
        ):
            await player.play_soundboard_clip(
                "https://cdn.example.com/horn.mp3", fake_voice_channel
            )  # type: ignore[arg-type]

        assert player.state == PlayerState.PAUSED
        assert player._base_position == pytest.approx(42.5)
        assert player._started_monotonic is None
        assert player._pending_filter_reapply is True
        fake_clip.terminate_process.assert_called_once()
    finally:
        await db.close()


async def test_search_select_view_enforces_guild_policies(bot_config: BotConfig) -> None:
    bot = Szeckbot(bot_config)
    await bot.db.connect()
    try:
        guild_id = 5500
        await bot.settings_repo.update_settings(
            guild_id,
            dj_only_queue=False,
            max_queue_size=1,
            max_user_queue_items=1,
            max_track_duration=200,
            blocked_words_json='["bannedword"]',
            disabled_sources="soundcloud",
        )
        results = [
            TrackMetadata(
                track_id="1",
                title="bannedword song",
                artist="A",
                webpage_url="https://example.com/1",
                provider="youtube",
                duration=120,
            ),
            TrackMetadata(
                track_id="2",
                title="SoundCloud Track",
                artist="B",
                webpage_url="https://soundcloud.com/b/2",
                provider="soundcloud",
                duration=120,
            ),
            TrackMetadata(
                track_id="3",
                title="Too Long",
                artist="C",
                webpage_url="https://example.com/3",
                provider="youtube",
                duration=999,
            ),
            TrackMetadata(
                track_id="4",
                title="Allowed One",
                artist="D",
                webpage_url="https://example.com/4",
                provider="youtube",
                duration=120,
            ),
            TrackMetadata(
                track_id="5",
                title="Over Cap",
                artist="E",
                webpage_url="https://example.com/5",
                provider="youtube",
                duration=120,
            ),
        ]
        view = SearchSelectView(bot, results=results, user_id=777, guild_id=guild_id, channel_id=10)

        player = bot.players.get(guild_id)
        player.enqueue_and_play = AsyncMock(return_value=(True, [1]))  # type: ignore[method-assign]

        member = MagicMock(spec=discord.Member)
        member.id = 777
        member.display_name = "Listener"
        member.roles = []
        member.guild_permissions = SimpleNamespace(administrator=False, manage_guild=False)
        interaction = SimpleNamespace(
            user=member,
            guild=SimpleNamespace(id=guild_id),
            response=SimpleNamespace(defer=AsyncMock(), send_message=AsyncMock()),
            followup=SimpleNamespace(send=AsyncMock()),
            edit_original_response=AsyncMock(),
        )
        fake_vc = MagicMock()
        with patch("szeckbot.ui.views.ensure_same_voice", new=AsyncMock(return_value=fake_vc)):
            await view.handle_selection(interaction, ["0", "1", "2", "3", "4"])  # type: ignore[arg-type]

        player.enqueue_and_play.assert_awaited_once()
        queued_tracks = player.enqueue_and_play.call_args.args[0]
        assert [t.metadata.track_id for t in queued_tracks] == ["4"]
        edited_embed = interaction.edit_original_response.call_args.kwargs["embed"]
        assert "blocked by server filter" in (edited_embed.description or "")
        assert "source disabled" in (edited_embed.description or "")
        assert "exceeds max duration" in (edited_embed.description or "")
        assert "queue full" in (edited_embed.description or "")

        # DJ-only mode blocks non-DJ selections immediately.
        await bot.settings_repo.update_settings(guild_id, dj_only_queue=True)
        view2 = SearchSelectView(
            bot, results=results, user_id=777, guild_id=guild_id, channel_id=10
        )
        player.enqueue_and_play.reset_mock()
        interaction2 = SimpleNamespace(
            user=member,
            guild=SimpleNamespace(id=guild_id),
            response=SimpleNamespace(defer=AsyncMock(), send_message=AsyncMock()),
            followup=SimpleNamespace(send=AsyncMock()),
            edit_original_response=AsyncMock(),
        )
        with patch("szeckbot.ui.views.ensure_same_voice", new=AsyncMock(return_value=fake_vc)):
            await view2.handle_selection(interaction2, ["3"])  # type: ignore[arg-type]
        player.enqueue_and_play.assert_not_awaited()
        dj_embed = interaction2.edit_original_response.call_args.kwargs["embed"]
        assert dj_embed.title == "DJ Mode Active"
    finally:
        await bot.close()


class _FakeChannel:
    def __init__(self, cid: int, name: str = "Lounge") -> None:
        self.id = cid
        self.name = name
        self.members: list[Any] = []


class _FakeVC(discord.VoiceClient):
    def __init__(self, ch: _FakeChannel) -> None:
        self._ch = ch

    @property
    def channel(self) -> Any:
        return self._ch

    def is_connected(self) -> bool:
        return True

    def is_playing(self) -> bool:
        return True

    def is_paused(self) -> bool:
        return False

    def play(self, source: Any, after: Any = None, **kwargs: Any) -> None:
        pass

    def pause(self) -> None:
        pass

    def resume(self) -> None:
        pass

    def stop(self) -> None:
        pass

    async def disconnect(self, *, force: bool = False) -> None:
        pass


class _FakeMember(discord.Member):
    def __init__(
        self, uid: int, name: str, *, admin: bool = False, vc_channel: _FakeChannel | None = None
    ) -> None:
        self._uid = uid
        self._name = name
        self._admin = admin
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
        return SimpleNamespace(url="https://cdn.discordapp.com/embed/avatars/0.png")

    @property
    def guild_permissions(self) -> Any:
        return SimpleNamespace(administrator=self._admin, manage_guild=self._admin)

    @property
    def roles(self) -> list[Any]:
        return []

    @property
    def voice(self) -> Any:
        if self._vc_channel is None:
            return None
        return SimpleNamespace(channel=self._vc_channel, deaf=False, self_deaf=False)


class _FakeGuild:
    def __init__(self, gid: int, members: dict[int, _FakeMember], vc: _FakeVC) -> None:
        self.id = gid
        self.name = "Test Guild"
        self._members = members
        self.voice_client = vc
        self.voice_channels = [vc.channel]

    def get_member(self, uid: int) -> _FakeMember | None:
        return self._members.get(uid)


async def test_web_api_dedupe_auth_policies_and_range_stream(bot_config: BotConfig) -> None:
    bot = Szeckbot(bot_config)
    await bot.db.connect()
    app, sessions, _ = create_web_app(bot)

    ch = _FakeChannel(555, "Lounge")
    listener = _FakeMember(1001, "Listener", admin=False, vc_channel=ch)
    admin = _FakeMember(1002, "Admin", admin=True, vc_channel=ch)
    ch.members = [listener, admin]
    guild = _FakeGuild(4200, {1001: listener, 1002: admin}, _FakeVC(ch))
    bot.get_guild = lambda gid: guild if gid == 4200 else None  # type: ignore[method-assign]

    server = TestServer(app)
    client = TestClient(server)
    await client.start_server()
    try:
        claim_4200 = UserGuildClaim(4200, "Test Guild", None, 0, False)
        _, tok_listener = sessions.create_session(
            user_id=1001,
            username="Listener",
            avatar_url=None,
            auth_type="activity",
            guilds=[claim_4200],
        )
        _, tok_outsider = sessions.create_session(
            user_id=9999,
            username="Outsider",
            avatar_url=None,
            auth_type="activity",
            guilds=[],
        )
        _, tok_admin = sessions.create_session(
            user_id=1002,
            username="Admin",
            avatar_url=None,
            auth_type="activity",
            guilds=[claim_4200],
        )

        # 1. Queue dedupe endpoint removes duplicates.
        player = bot.players.get(4200)
        player.current = _make_track("cur", "https://example.com/cur")
        player.queue.add_many(
            [
                _make_track("a1", "https://example.com/dup"),
                _make_track("a2", "https://example.com/dup"),
                _make_track("b1", "https://example.com/unique"),
            ]
        )
        r_dedupe = await client.post(
            "/api/guilds/4200/queue/dedupe",
            headers={"Authorization": f"Bearer {tok_admin}"},
        )
        assert r_dedupe.status == 200
        d_json = await r_dedupe.json()
        assert d_json["removed"] == 1
        assert len(player.queue) == 2

        # 2. favorites/toggle without explicit URL requires guild membership.
        r_fav_idor = await client.post(
            "/api/favorites/toggle",
            headers={"Authorization": f"Bearer {tok_outsider}"},
            json={"guildId": "4200"},
        )
        assert r_fav_idor.status == 403

        # 3. playlists_play and favorites_play enforce DJ-only mode & limits.
        pl = await bot.playlist_repo.create_playlist(4200, 1001, "Mix", visibility="shared")
        await bot.playlist_repo.add_items(
            pl.id,
            1001,
            [
                TrackInput(
                    title="Short",
                    url="https://example.com/s",
                    artist="A",
                    duration=120,
                    thumbnail_url=None,
                    provider="youtube",
                ),
                TrackInput(
                    title="Too Long",
                    url="https://example.com/l",
                    artist="A",
                    duration=999,
                    thumbnail_url=None,
                    provider="youtube",
                ),
            ],
        )
        await bot.favorites_repo.add_favorite(
            1001,
            TrackInput(
                title="Fav Short",
                url="https://example.com/fs",
                artist="A",
                duration=120,
                thumbnail_url=None,
                provider="youtube",
            ),
        )
        await bot.settings_repo.update_settings(4200, dj_only_queue=True, max_track_duration=200)
        r_pl_dj = await client.post(
            "/api/guilds/4200/playlists/Mix/play",
            headers={"Authorization": f"Bearer {tok_listener}"},
            json={},
        )
        assert r_pl_dj.status == 403
        r_fav_dj = await client.post(
            "/api/guilds/4200/favorites/play",
            headers={"Authorization": f"Bearer {tok_listener}"},
            json={},
        )
        assert r_fav_dj.status == 403

        await bot.settings_repo.update_settings(4200, dj_only_queue=False, max_track_duration=200)
        player.enqueue_and_play = AsyncMock(return_value=(False, [3]))  # type: ignore[method-assign]
        r_pl_ok = await client.post(
            "/api/guilds/4200/playlists/Mix/play",
            headers={"Authorization": f"Bearer {tok_listener}"},
            json={},
        )
        assert r_pl_ok.status == 200
        pl_json = await r_pl_ok.json()
        assert pl_json["queuedCount"] == 1
        assert pl_json["skippedCount"] == 1

        # 4. guild_stream forwards safe Range header and returns 206 Partial Content.
        player.current = _make_track(
            "dir1",
            "https://media.example.com/song.mp3",
            provider="direct",
            stream_url="https://media.example.com/song.mp3",
        )
        seen_headers: dict[str, Any] = {}

        class _FakeContent:
            async def iter_chunked(self, size: int) -> AsyncIterator[bytes]:
                yield b"0123456789"

        class _FakeUpstream:
            def __init__(self) -> None:
                self.status = 206
                self.headers = {
                    "Content-Type": "audio/mpeg",
                    "Accept-Ranges": "bytes",
                    "Content-Range": "bytes 0-9/100",
                    "Content-Length": "10",
                }
                self.content = _FakeContent()

            async def __aenter__(self) -> _FakeUpstream:
                return self

            async def __aexit__(self, *args: Any) -> None:
                return None

        def _fake_get(
            url: str, headers: dict[str, str] | None = None, **kwargs: Any
        ) -> _FakeUpstream:
            seen_headers["headers"] = headers
            return _FakeUpstream()

        with (
            patch(
                "szeckbot.web.routes.validate_http_url_async",
                new=AsyncMock(return_value="https://media.example.com/song.mp3"),
            ),
            patch("szeckbot.web.routes._verify_response_peer_ip", new=MagicMock()),
            patch.object(bot.http_session, "get", side_effect=_fake_get),
        ):
            r_range = await client.get(
                "/api/guilds/4200/stream",
                headers={
                    "Authorization": f"Bearer {tok_listener}",
                    "Range": "bytes=0-9",
                },
            )
            body = await r_range.read()

        assert r_range.status == 206
        assert body == b"0123456789"
        assert r_range.headers.get("Accept-Ranges") == "bytes"
        assert r_range.headers.get("Content-Range") == "bytes 0-9/100"
        assert r_range.headers.get("Content-Length") == "10"
        assert seen_headers["headers"] == {"Range": "bytes=0-9"}
    finally:
        await client.close()
        await bot.close()
