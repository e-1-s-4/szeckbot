"""Tests for multi-instance Bot Orchestra routing, isolation, fault handling, and /instances."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

import discord
import pytest

from szeckbot.bot import Szeckbot
from szeckbot.config import BotConfig
from szeckbot.orchestra import OrchestraBusyError
from szeckbot.utils.permissions import ensure_same_voice


class _FakeChannel:
    def __init__(self, cid: int, name: str = "Music") -> None:
        self.id = cid
        self.name = name
        self.mention = f"<#{cid}>"
        self.bitrate = 96_000


class _FakeVC(discord.VoiceClient):
    def __init__(self, channel: _FakeChannel) -> None:
        self._ch = channel
        self._connected = True

    @property
    def channel(self) -> Any:
        return self._ch

    def is_connected(self) -> bool:
        return self._connected

    def is_playing(self) -> bool:
        return False

    def is_paused(self) -> bool:
        return False

    def stop(self) -> None:
        return None

    async def disconnect(self, *, force: bool = False) -> None:
        self._connected = False


class _FakeGuild:
    def __init__(self, gid: int, vc: _FakeVC | None = None) -> None:
        self.id = gid
        self.name = f"Guild-{gid}"
        self.voice_client = vc


class _FakeResponse:
    def __init__(self) -> None:
        self.sent: list[tuple[Any, bool]] = []
        self._done = False

    def is_done(self) -> bool:
        return self._done

    async def send_message(
        self, *, embed: Any = None, ephemeral: bool = False, **kwargs: Any
    ) -> None:
        self._done = True
        self.sent.append((embed, ephemeral))


class _FakeFollowup:
    async def send(self, *, embed: Any = None, ephemeral: bool = False, **kwargs: Any) -> None:
        return None


class _DummyMember(discord.Member):
    def __init__(self, uid: int, channel: _FakeChannel | None, guild_obj: Any) -> None:
        self._uid = uid
        self._ch = channel
        self._guild = guild_obj

    @property
    def id(self) -> int:
        return self._uid

    @property
    def voice(self) -> Any:
        return type("VS", (), {"channel": self._ch})() if self._ch is not None else None

    @property
    def guild(self) -> Any:
        return self._guild

    @property
    def guild_permissions(self) -> Any:
        return type("P", (), {"administrator": False, "manage_guild": False})()

    @property
    def roles(self) -> list[Any]:
        return []


async def test_orchestra_routing_and_concurrent_channel_isolation(bot_config: BotConfig) -> None:
    cfg = replace(bot_config, worker_tokens=("worker-token-1",))
    bot = Szeckbot(cfg)
    await bot.db.connect()
    try:
        guild_id = 5001
        ch_a = _FakeChannel(101, "Lobby A")
        ch_b = _FakeChannel(102, "Lobby B")

        primary_guild = _FakeGuild(guild_id, vc=None)
        worker_guild = _FakeGuild(guild_id, vc=None)

        # Fake instance guild/readiness hooks without network login.
        bot.get_guild = lambda gid: primary_guild if gid == guild_id else None  # type: ignore[method-assign]
        w1 = bot.orchestrator.workers[0]
        w1.status_text = "online"
        w1.is_ready = lambda: True  # type: ignore[method-assign]
        w1.get_guild = lambda gid: worker_guild if gid == guild_id else None  # type: ignore[method-assign]

        # 1. Idle Worker #1 should be chosen before Primary so Primary stays free when possible.
        p1 = bot.players.for_voice(guild_id, ch_a.id)
        assert p1.bot_index == 1
        worker_guild.voice_client = _FakeVC(ch_a)

        # 2. Request for channel B routes cleanly to Primary (index 0) with isolated state.
        p0 = bot.players.for_voice(guild_id, ch_b.id)
        assert p0.bot_index == 0
        assert p0 is not p1
        assert p0.queue is not p1.queue
        p0.volume = 42
        assert p1.volume != 42
        primary_guild.voice_client = _FakeVC(ch_b)

        # 3. Re-routing for ch_a reuses Worker #1; ch_b reuses Primary.
        assert bot.players.for_voice(guild_id, ch_a.id) is p1
        assert bot.players.for_voice(guild_id, ch_b.id) is p0

        # 4. A third channel raises OrchestraBusyError with actionable /instances message.
        with pytest.raises(OrchestraBusyError, match="/instances"):
            bot.players.for_voice(guild_id, 103)

        # 5. for_interaction matches member's voice channel to Worker #1 vs Primary.
        inter_a = type(
            "I",
            (),
            {
                "guild": primary_guild,
                "user": _DummyMember(99, ch_a, primary_guild),
                "client": bot,
            },
        )()
        inter_b = type(
            "I",
            (),
            {
                "guild": primary_guild,
                "user": _DummyMember(99, ch_b, primary_guild),
                "client": bot,
            },
        )()
        assert bot.players.for_interaction(inter_a) is p1  # type: ignore[arg-type]
        assert bot.players.for_interaction(inter_b) is p0  # type: ignore[arg-type]

        # 6. ensure_same_voice accepts members in ch_a (Worker #1) and ch_b (Primary).
        resp_a = _FakeResponse()
        inter_a.response = resp_a  # type: ignore[attr-defined]
        inter_a.followup = _FakeFollowup()  # type: ignore[attr-defined]
        assert await ensure_same_voice(inter_a, require_bot_connected=True) is ch_a  # type: ignore[arg-type]

        # Member in ch_c when all bots are busy fails cleanly with message.
        resp_c = _FakeResponse()
        inter_c = type(
            "I",
            (),
            {
                "guild": primary_guild,
                "user": _DummyMember(77, _FakeChannel(103), primary_guild),
                "client": bot,
                "response": resp_c,
                "followup": _FakeFollowup(),
            },
        )()
        assert await ensure_same_voice(inter_c, require_bot_connected=False) is None  # type: ignore[arg-type]
        assert resp_c.sent[0][1] is True
        assert "/instances" in resp_c.sent[0][0].description
    finally:
        await bot.close()


async def test_single_bot_busy_raises_orchestra_error(bot_config: BotConfig) -> None:
    cfg = replace(bot_config, worker_tokens=())
    bot = Szeckbot(cfg)
    await bot.db.connect()
    try:
        guild_id = 6001
        ch_a = _FakeChannel(201)
        primary_guild = _FakeGuild(guild_id, vc=_FakeVC(ch_a))
        bot.get_guild = lambda gid: primary_guild if gid == guild_id else None  # type: ignore[method-assign]

        assert bot.players.for_voice(guild_id, ch_a.id).bot_index == 0
        with pytest.raises(OrchestraBusyError, match="SZECKBOT_WORKER_TOKENS"):
            bot.players.for_voice(guild_id, 202)
    finally:
        await bot.close()


async def test_worker_failure_and_guild_remove_isolated(bot_config: BotConfig) -> None:
    cfg = replace(bot_config, worker_tokens=("bad-token-1", "good-token-2"))
    bot = Szeckbot(cfg)
    await bot.db.connect()
    try:
        w1, w2 = bot.orchestrator.workers

        async def _fail_login(*args: Any, **kwargs: Any) -> None:
            raise discord.LoginFailure("Improper token")

        w1.start = _fail_login  # type: ignore[method-assign]
        await bot.orchestrator._run_worker(w1)
        assert w1.status_text == "failed"
        assert w1.failed_reason == "Invalid Discord token"
        assert not bot.is_closed()

        # Worker #2 crash via RuntimeError also stays isolated.
        async def _fail_runtime(*args: Any, **kwargs: Any) -> None:
            raise RuntimeError("Gateway burst")

        w2.start = _fail_runtime  # type: ignore[method-assign]
        await bot.orchestrator._run_worker(w2)
        assert w2.status_text == "failed"
        assert "Gateway burst" in (w2.failed_reason or "")

        # Removing worker 1 from guild only cleans up bot_index=1 player.
        p0 = bot.players.get(7001, bot_index=0)
        _ = bot.players.get(7001, bot_index=1)
        await w1.on_guild_remove(_FakeGuild(7001))  # type: ignore[arg-type]
        assert bot.players.get_existing(7001, bot_index=1) is None
        assert bot.players.get_existing(7001, bot_index=0) is p0

        # Status report & /instances embed formatting.
        statuses = bot.orchestrator.status_list(guild_id=7001)
        assert len(statuses) == 3
        assert statuses[0].bot_index == 0
        assert statuses[1].status == "failed"
        assert statuses[1].error == "Invalid Discord token"
    finally:
        await bot.close()


async def test_play_command_routes_second_voice_channel_to_free_worker(
    bot_config: BotConfig,
) -> None:
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    from helpers import FakeChannel, FakeGuild, FakeInteraction, FakeMember, FakeVoiceClient
    from szeckbot.cogs.playback import PlaybackCog
    from szeckbot.providers.models import TrackMetadata

    cfg = replace(bot_config, worker_tokens=("worker-token-routing",))
    bot = Szeckbot(cfg)
    await bot.db.connect()
    try:
        guild_id = 5100
        ch_a = FakeChannel(301, "Lobby A")
        ch_b = FakeChannel(302, "Lobby B")
        primary_guild = FakeGuild(guild_id, "Orchestra Guild", voice_client=FakeVoiceClient(ch_a))
        primary_guild.voice_channels = [ch_a, ch_b]
        worker_guild = FakeGuild(guild_id, "Orchestra Guild")
        worker_guild.voice_channels = [ch_a, ch_b]

        bot.get_guild = lambda gid: primary_guild if gid == guild_id else None  # type: ignore[method-assign]
        worker = bot.orchestrator.workers[0]
        worker.status_text = "online"
        worker.is_ready = lambda: True  # type: ignore[method-assign]
        worker.get_guild = lambda gid: worker_guild if gid == guild_id else None  # type: ignore[method-assign]

        track = TrackMetadata(
            track_id="orch-track",
            title="Second Channel Song",
            artist="Artist",
            webpage_url="https://example.com/orch",
            provider="youtube",
            duration=120,
        )
        bot._media_resolver = SimpleNamespace(resolve_query=AsyncMock(return_value=track))  # type: ignore[assignment]
        bot.refresh_now_playing_panel = AsyncMock()  # type: ignore[method-assign]
        bot.send_now_playing_panel = AsyncMock()  # type: ignore[method-assign]

        worker_player = bot.players.get(guild_id, bot_index=1)
        worker_player.enqueue_and_play = AsyncMock(return_value=(True, []))  # type: ignore[method-assign]

        listener = FakeMember(77, "Listener", guild_obj=primary_guild, voice_channel=ch_b)
        interaction = FakeInteraction(user=listener, guild=primary_guild, channel=ch_b, client=bot)
        cog = PlaybackCog(bot)  # type: ignore[arg-type]
        await cog.play_cmd.callback(cog, interaction, "second channel song")  # type: ignore[arg-type]

        assert interaction.response.deferred
        assert worker_player.enqueue_and_play.await_count == 1
        queued, target_vc = worker_player.enqueue_and_play.await_args.args
        assert queued[0].metadata.title == "Second Channel Song"
        assert target_vc.id == ch_b.id
        assert bot.players.get_existing(guild_id, bot_index=0) is None
        bot.refresh_now_playing_panel.assert_awaited_once_with(guild_id, bot_index=1)
        assert interaction.followup.sent
    finally:
        await bot.close()
