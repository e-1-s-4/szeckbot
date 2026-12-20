"""Tests for audio pipeline anti-stutter optimizations, settings cache, moderation, and shared Trivia API."""

from __future__ import annotations

import queue
import struct
import threading
import time
from types import SimpleNamespace
from typing import Any

import discord
import pytest
from aiohttp.test_utils import TestClient, TestServer

from szeckbot.audio.ffmpeg import (
    ManagedFFmpegAudio,
    _pcm_frame_peak,
    build_ffmpeg_options,
)
from szeckbot.audio.player import FastPCMVolumeTransformer
from szeckbot.bot import Szeckbot
from szeckbot.cogs.playback import PlaybackCog
from szeckbot.config import BotConfig
from szeckbot.db import DatabaseManager
from szeckbot.db.repositories import SettingsRepository
from szeckbot.providers.models import TrackMetadata
from szeckbot.web.auth import SESSION_COOKIE_NAME, UserGuildClaim
from szeckbot.web.server import create_web_app


def test_ffmpeg_options_and_pcm_peak() -> None:
    opts_http = build_ffmpeg_options("https://cdn.example.com/audio.webm")
    assert "-reconnect_on_network_error 1" in opts_http["before_options"]
    assert "-fflags +discardcorrupt" in opts_http["before_options"]
    assert "-thread_queue_size" not in opts_http["before_options"]
    # Fast-start probing keeps first-audio latency low without re-analyzing the stream
    assert "-probesize 65536" in opts_http["before_options"]
    assert "-analyzeduration 300000" in opts_http["before_options"]

    silence = b"\x00\x00" * 10
    assert _pcm_frame_peak(silence) == 0

    loud_frame = struct.pack("<hhhh", 120, -4500, 980, -320)
    assert _pcm_frame_peak(loud_frame) == 4500


def test_managed_ffmpeg_prefill_and_nonblocking_underrun_silence() -> None:
    src = ManagedFFmpegAudio.__new__(ManagedFFmpegAudio)
    src._stderr_buffer = None  # type: ignore[assignment]
    src._stderr_tail = None  # type: ignore[assignment]
    src._slot_held = False
    src._pcm_frames_read = 0
    src._pcm_peak_seen = 0
    src._pcm_check_done = False
    src._pcm_prefilled = False
    src._consecutive_underruns = 0
    src._pcm_queue = queue.Queue(maxsize=40)
    src._pcm_stop = threading.Event()
    src._pcm_eof = False
    src._process = discord.utils.MISSING
    src._stdout = None  # type: ignore[assignment]
    src._stopped = False

    # Simulate live producer that pushes 1 real non-silent frame then stalls briefly
    stall_gate = threading.Event()
    real_frame = b"\x10\x00" * (discord.opus.Encoder.FRAME_SIZE // 2)

    def _producer() -> None:
        src._pcm_queue.put(real_frame)
        stall_gate.wait(timeout=0.5)
        src._pcm_queue.put(b"")  # EOF sentinel

    t = threading.Thread(target=_producer, daemon=True)
    t.start()
    src._pcm_reader_thread = t

    try:
        # First read gets real frame; second read returns 20ms silence padding instead of blocking 100ms
        first = src.read()
        assert first == real_frame

        t0 = time.monotonic()
        second = src.read()
        elapsed = time.monotonic() - t0
        assert len(second) == discord.opus.Encoder.FRAME_SIZE
        assert second == b"\x00" * discord.opus.Encoder.FRAME_SIZE
        assert elapsed < 0.09
    finally:
        stall_gate.set()
        t.join(timeout=1.0)

    # Now EOF sentinel is in queue and reader thread exited
    eof = src.read()
    assert eof == b""


def test_fast_volume_transformer_passthrough_at_full_volume() -> None:
    frame = b"\x01\x02" * (discord.opus.Encoder.FRAME_SIZE // 2)

    class _Src(discord.AudioSource):
        def read(self) -> bytes:
            return frame

    xf = FastPCMVolumeTransformer(_Src(), volume=1.0)
    assert xf.read() is frame

    xf.volume = 0.5
    attenuated = xf.read()
    assert attenuated != frame
    assert len(attenuated) == len(frame)


async def test_settings_repo_cache_hit_and_invalidation(db_manager: DatabaseManager) -> None:
    repo = SettingsRepository(db_manager)
    s1 = await repo.get_settings(7777)
    assert s1.default_volume == 80
    # Second read returns cached instance
    s2 = await repo.get_settings(7777)
    assert s2 is s1

    updated = await repo.update_settings(7777, default_volume=55, blocked_words_json='["spamword"]')
    assert updated.default_volume == 55
    s3 = await repo.get_settings(7777)
    assert s3.default_volume == 55
    assert "spamword" in s3.blocked_words_json


async def test_blocked_words_enforced_in_playback_enqueue(bot_config: BotConfig) -> None:
    bot = Szeckbot(bot_config)
    await bot.db.connect()
    try:
        await bot.settings_repo.update_settings(8888, blocked_words_json='["forbidden"]')
        player = bot.players.get(8888)

        enqueued_calls: list[int] = []

        async def _fake_enqueue(items: Any, vc: Any, **kwargs: Any) -> None:
            enqueued_calls.append(len(items))

        player.enqueue_and_play = _fake_enqueue  # type: ignore[method-assign]

        class _FakeResolver:
            async def resolve_query(self, query: str, **kwargs: Any) -> TrackMetadata:
                return TrackMetadata(
                    track_id="bad1",
                    title="Forbidden Remix",
                    artist="Somebody",
                    webpage_url="https://example.com/bad",
                    provider="direct",
                    duration=60,
                )

        bot._media_resolver = _FakeResolver()  # type: ignore[assignment]
        cog = PlaybackCog(bot)
        guild = SimpleNamespace(id=8888, name="Test Guild")
        member = SimpleNamespace(
            id=1,
            display_name="User",
            roles=[],
            guild_permissions=SimpleNamespace(administrator=False, manage_guild=False),
        )
        vc = SimpleNamespace(id=10, name="Music")

        with pytest.raises(ValueError, match="blocked"):
            await cog._enqueue_from_source(
                guild=guild,  # type: ignore[arg-type]
                member=member,  # type: ignore[arg-type]
                voice_channel=vc,  # type: ignore[arg-type]
                channel_id=10,
                query="https://example.com/safe",
                attachment=None,
            )
        assert not enqueued_calls
    finally:
        await bot.close()


async def test_quiz_api_lifecycle_and_duplicate_answer_guard(bot_config: BotConfig) -> None:
    class _FakeChan:
        def __init__(self, cid: int) -> None:
            self.id = cid
            self.name = "Stage"
            self.members: list[Any] = []

    ch = _FakeChan(555)
    member = SimpleNamespace(
        id=1001,
        bot=False,
        display_name="TriviaPlayer",
        display_avatar=SimpleNamespace(url="https://cdn.discordapp.com/embed/avatars/1.png"),
        guild_permissions=SimpleNamespace(administrator=False, manage_guild=False),
        roles=[],
        voice=SimpleNamespace(channel=ch, deaf=False, self_deaf=False),
    )
    ch.members = [member]
    fake_guild = SimpleNamespace(
        id=4200,
        name="Trivia Guild",
        voice_client=None,
        voice_channels=[ch],
        get_member=lambda uid: member if uid == 1001 else None,
    )

    bot = Szeckbot(bot_config)
    await bot.db.connect()
    bot.get_guild = lambda gid: fake_guild if gid == 4200 else None  # type: ignore[method-assign]
    app, sessions, _ = create_web_app(bot)
    server = TestServer(app)
    client = TestClient(server)
    await client.start_server()

    try:
        sess, tok = sessions.create_session(
            user_id=1001,
            username="TriviaPlayer",
            avatar_url=None,
            guilds=[UserGuildClaim(4200, "Trivia Guild", None, 0, False)],
        )

        # Idle snapshot works
        r_idle = await client.get(
            "/api/guilds/4200/quiz",
            cookies={SESSION_COOKIE_NAME: tok},
        )
        assert r_idle.status == 200
        idle_data = await r_idle.json()
        assert idle_data["quiz"]["active"] is False

        # Start missing CSRF fails 403
        r_csrf = await client.post(
            "/api/guilds/4200/quiz/start",
            json={"rounds": 2},
            cookies={SESSION_COOKIE_NAME: tok},
        )
        assert r_csrf.status == 403

        # Start quiz succeeds
        r_start = await client.post(
            "/api/guilds/4200/quiz/start",
            json={"rounds": 2},
            cookies={SESSION_COOKIE_NAME: tok},
            headers={"X-CSRF-Token": sess.csrf_token},
        )
        assert r_start.status == 200
        start_data = await r_start.json()
        assert start_data["quiz"]["active"] is True
        assert start_data["quiz"]["round"] == 1
        assert len(start_data["quiz"]["options"]) >= 2

        # Duplicate start while active returns 409
        r_dup_start = await client.post(
            "/api/guilds/4200/quiz/start",
            json={"rounds": 2},
            cookies={SESSION_COOKIE_NAME: tok},
            headers={"X-CSRF-Token": sess.csrf_token},
        )
        assert r_dup_start.status == 409

        # Submit answer succeeds and rejects duplicate answer in same round
        active_sess = bot.quiz_manager.get_active_session(4200)
        assert active_sess is not None
        correct_idx = active_sess.game.questions[0].correct_index

        r_ans = await client.post(
            "/api/guilds/4200/quiz/answer",
            json={"optionIndex": correct_idx},
            cookies={SESSION_COOKIE_NAME: tok},
            headers={"X-CSRF-Token": sess.csrf_token},
        )
        assert r_ans.status == 200
        ans_data = await r_ans.json()
        assert ans_data["correct"] is True
        assert ans_data["pointsAwarded"] == 100
        assert ans_data["totalPoints"] == 100

        r_dup_ans = await client.post(
            "/api/guilds/4200/quiz/answer",
            json={"optionIndex": correct_idx},
            cookies={SESSION_COOKIE_NAME: tok},
            headers={"X-CSRF-Token": sess.csrf_token},
        )
        assert r_dup_ans.status == 400
    finally:
        if (sess_obj := bot.quiz_manager.get_active_session(4200)) and sess_obj.task:
            sess_obj.task.cancel()
        await client.close()
        await bot.close()


async def test_sync_slash_commands_preserves_entry_point_on_50240(bot_config: BotConfig) -> None:
    bot = Szeckbot(bot_config)
    await bot.db.connect()
    try:
        from discord import app_commands

        @app_commands.command(name="pingtest", description="Test ping")
        async def _ping(interaction: discord.Interaction) -> None:
            return None

        bot.tree.add_command(_ping)

        async def _raise_50240(*args: Any, **kwargs: Any) -> list[Any]:
            resp = SimpleNamespace(status=400, reason="Bad Request")
            raise discord.HTTPException(
                resp,  # type: ignore[arg-type]
                {"code": 50240, "message": "You cannot remove this app's Entry Point command"},
            )

        captured_payloads: list[list[dict[str, Any]]] = []

        async def _get_global(app_id: int) -> list[dict[str, Any]]:
            return [
                {
                    "id": "999",
                    "application_id": str(app_id),
                    "name": "launch",
                    "description": "",
                    "type": 4,
                    "handler": 2,
                    "contexts": [0, 1, 2],
                    "integration_types": [0, 1],
                }
            ]

        async def _bulk_upsert(
            app_id: int, *, payload: list[dict[str, Any]]
        ) -> list[dict[str, Any]]:
            captured_payloads.append(payload)
            return payload

        bot._connection.application_id = 123456789  # type: ignore[attr-defined]
        bot.tree.sync = _raise_50240  # type: ignore[method-assign]
        bot.http.get_global_commands = _get_global  # type: ignore[method-assign]
        bot.http.bulk_upsert_global_commands = _bulk_upsert  # type: ignore[method-assign]

        await bot._sync_slash_commands()
        assert bot._commands_synced is True
        assert len(captured_payloads) == 1
        names_and_types = {(item["name"], item.get("type", 1)) for item in captured_payloads[0]}
        assert ("pingtest", 1) in names_and_types
        assert ("launch", 4) in names_and_types
    finally:
        await bot.close()
