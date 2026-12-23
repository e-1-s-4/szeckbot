"""Unit tests for voice audio smoothness, Opus encoder tuning, crossfade recovery, singleflight, and queue jump."""

from __future__ import annotations

import asyncio
import queue
import threading
from types import SimpleNamespace
from typing import Any

import discord
import pytest
from aiohttp.test_utils import TestClient, TestServer

from szeckbot.audio.crossfade import CrossfadeAudioSource
from szeckbot.audio.ffmpeg import _SILENCE_FRAME, ManagedFFmpegAudio, _get_aresample_spec
from szeckbot.audio.player import GuildPlayer
from szeckbot.audio.queue import QueuedTrack
from szeckbot.audio.state import PlayerState
from szeckbot.bot import Szeckbot
from szeckbot.config import BotConfig
from szeckbot.diagnostics import ensure_opus_loaded
from szeckbot.providers.models import TrackMetadata
from szeckbot.providers.ytdlp_provider import YtDlpProvider
from szeckbot.web.auth import SESSION_COOKIE_NAME, UserGuildClaim
from szeckbot.web.server import create_web_app


class _FakeEncoder:
    def __init__(self) -> None:
        self.bitrate: int | None = None
        self.fec: bool | None = None
        self.packet_loss: float | None = None
        self.bandwidth: Any = None
        self.signal_type: Any = None
        self.application: Any = None
        self.complexity: int | None = None

    def set_bitrate(self, kbps: int) -> None:
        self.bitrate = kbps

    def set_fec(self, enabled: bool) -> None:
        self.fec = enabled

    def set_expected_packet_loss_percent(self, pct: float) -> None:
        self.packet_loss = pct

    def set_bandwidth(self, bw: Any) -> None:
        if not isinstance(bw, str):
            raise TypeError("Expected string bandwidth")
        self.bandwidth = bw

    def set_signal_type(self, sig: Any) -> None:
        if not isinstance(sig, str):
            raise TypeError("Expected string signal type")
        self.signal_type = sig

    def set_application(self, app: Any) -> None:
        self.application = app

    def set_complexity(self, comp: int) -> None:
        self.complexity = comp


def test_target_opus_kbps_and_tune_voice_encoder() -> None:
    vc = SimpleNamespace(
        channel=SimpleNamespace(bitrate=384000),
        encoder=_FakeEncoder(),
    )
    assert GuildPlayer._target_opus_kbps(vc) == 384

    dummy_player = SimpleNamespace(_target_opus_kbps=GuildPlayer._target_opus_kbps)
    GuildPlayer._tune_voice_encoder(dummy_player, vc)  # type: ignore[arg-type]
    assert vc.encoder.bitrate == 384
    assert vc.encoder.fec is True
    assert vc.encoder.packet_loss == 0.02
    assert vc.encoder.bandwidth == "full"
    assert vc.encoder.signal_type == "music"
    assert vc.encoder.application == "audio"
    assert vc.encoder.complexity == 10


def test_real_discord_opus_encoder_tuning() -> None:
    ok, _msg = ensure_opus_loaded()
    if not ok:
        pytest.skip("libopus unavailable in test container")

    enc = discord.opus.Encoder()
    vc = SimpleNamespace(channel=SimpleNamespace(bitrate=256000), encoder=enc)
    dummy_player = SimpleNamespace(_target_opus_kbps=GuildPlayer._target_opus_kbps)
    GuildPlayer._tune_voice_encoder(dummy_player, vc)  # type: ignore[arg-type]

    assert enc._state is not None
    assert enc.application == 2049


def test_build_vc_play_kwargs_respects_signature() -> None:
    dummy = SimpleNamespace(_target_opus_kbps=GuildPlayer._target_opus_kbps)

    class _MinimalVC:
        channel = SimpleNamespace(bitrate=128000)

        def play(self, source: Any, after: Any = None) -> None:
            del source, after

    class _FullVC:
        channel = SimpleNamespace(bitrate=256000)

        def play(self, source: Any, *, after: Any = None, **kwargs: Any) -> None:
            del source, after, kwargs

    def _cb(exc: Exception | None) -> None:
        del exc

    min_kw = GuildPlayer._build_vc_play_kwargs(dummy, _MinimalVC(), after=_cb)  # type: ignore[arg-type]
    assert min_kw == {"after": _cb}

    full_kw = GuildPlayer._build_vc_play_kwargs(dummy, _FullVC(), after=_cb)  # type: ignore[arg-type]
    assert full_kw["bitrate"] == 256
    assert full_kw["bandwidth"] == "full"
    assert full_kw["signal_type"] == "music"
    assert full_kw["fec"] is True


def test_aresample_spec_preserves_drift_guard_prefix() -> None:
    spec = _get_aresample_spec()
    assert "aresample=48000:async=1:first_pts=0" in spec


def test_ffmpeg_underrun_recovery_applies_clickless_head_ramp() -> None:
    src = object.__new__(ManagedFFmpegAudio)
    src._pcm_queue = queue.Queue(maxsize=32)
    src._pcm_stop = threading.Event()
    src._pcm_prefill_done = threading.Event()
    src._pcm_prefill_done.set()
    src._pcm_prefilled = True
    src._pcm_reader_thread = None
    src._pcm_eof = False
    src._pcm_check_done = False
    src._pcm_frames_read = 10
    src._pcm_peak_seen = 12000
    src._consecutive_underruns = 0
    src._underrun_count = 0
    src._last_rms = 0.0
    src._last_peak = 0.0
    src._last_real_frame = None
    src._had_recent_underrun = False
    src._stderr_buffer = SimpleNamespace(summary=lambda: "")
    src._slot_held = False
    src._process = SimpleNamespace(
        poll=lambda: None, terminate=lambda: None, wait=lambda timeout=1.0: 0
    )
    src._stdout = None

    sample_frame = b"\x00\x20" * (discord.opus.Encoder.FRAME_SIZE // 2)

    class _FakeThread:
        def is_alive(self) -> bool:
            return True

    src._pcm_reader_thread = _FakeThread()  # type: ignore[assignment]

    # Empty queue triggers non-blocking silence frame and sets _had_recent_underrun
    underrun_frame = src._read_buffered_frame()
    assert underrun_frame == _SILENCE_FRAME
    assert src._underrun_count == 1
    assert src._had_recent_underrun is True

    # Real resumption after underrun applies clickless ramp-in (first sample attenuated vs raw frame)
    src._pcm_queue.put(sample_frame)
    recovered = src._read_buffered_frame()
    assert len(recovered) == discord.opus.Encoder.FRAME_SIZE
    assert src._had_recent_underrun is False
    assert recovered != sample_frame
    assert recovered[96 * 2 :] == sample_frame[96 * 2 :]

    # Prevent AudioSource.__del__ from failing during GC
    src._pcm_stop.set()
    src._pcm_reader_thread = None


def test_crossfade_smooth_recovery_on_early_outgoing_eof() -> None:
    frame_len = discord.opus.Encoder.FRAME_SIZE
    loud_pcm = b"\x00\x40" * (frame_len // 2)

    class _Deck(discord.AudioSource):
        def __init__(self, count: int) -> None:
            self.rem = count
            self.cleaned = False

        def is_opus(self) -> bool:
            return False

        def read(self) -> bytes:
            if self.rem <= 0:
                return b""
            self.rem -= 1
            return loud_pcm

        def cleanup(self) -> None:
            self.cleaned = True

    out_deck = _Deck(1)
    in_deck = _Deck(30)
    xfade = CrossfadeAudioSource(out_deck, in_deck, crossfade_seconds=2.0)

    f1 = xfade.read()
    assert len(f1) == frame_len
    f2 = xfade.read()
    assert len(f2) == frame_len
    assert out_deck.cleaned is True
    assert xfade._early_eof_recovery is True

    gains: list[float] = []
    for _ in range(15):
        _ = xfade.read()
        gains.append(xfade._last_in_gain)
    assert gains[0] < gains[3] < 1.0
    assert gains[-1] == 1.0


async def test_ytdlp_singleflight_dedupes_concurrent_extractions() -> None:
    provider = YtDlpProvider(max_concurrent=4)
    extract_calls = 0

    async def fake_run_extract(
        target: str, opts: dict[str, Any], *, provider_key: str = "ytdlp"
    ) -> dict[str, Any]:
        nonlocal extract_calls
        del target, opts, provider_key
        extract_calls += 1
        await asyncio.sleep(0.03)
        return {
            "entries": [
                {
                    "id": "vid-1",
                    "title": "Crystal Track",
                    "uploader": "Artist",
                    "webpage_url": "https://www.youtube.com/watch?v=vid1",
                    "duration": 180,
                }
            ]
        }

    provider._run_extract = fake_run_extract  # type: ignore[method-assign]
    r1, r2 = await asyncio.gather(
        provider.search("crystal track", limit=3, source="youtube"),
        provider.search("crystal track", limit=3, source="youtube"),
    )
    assert extract_calls == 1
    assert len(r1) == 1 and len(r2) == 1
    assert r1[0].title == "Crystal Track"


async def test_web_api_queue_jump_endpoint(bot_config: BotConfig) -> None:
    bot = Szeckbot(bot_config)
    await bot.db.connect()
    app, sessions, _ws_hub = create_web_app(bot)

    admin_member = SimpleNamespace(
        id=1002,
        bot=False,
        display_name="AdminDJ",
        display_avatar=SimpleNamespace(url="https://cdn.discordapp.com/embed/avatars/0.png"),
        guild_permissions=SimpleNamespace(administrator=True, manage_guild=True),
        roles=[],
        voice=SimpleNamespace(
            channel=SimpleNamespace(id=555, name="Lounge", members=[]),
            deaf=False,
            self_deaf=False,
        ),
    )
    ch = SimpleNamespace(id=555, name="Lounge", members=[admin_member])
    guild = SimpleNamespace(
        id=4200,
        name="Szeck Guild",
        voice_channels=[ch],
        voice_client=SimpleNamespace(
            channel=ch,
            is_connected=lambda: True,
            is_playing=lambda: True,
            is_paused=lambda: False,
        ),
        get_member=lambda uid: admin_member if uid == 1002 else None,
    )
    bot.get_guild = lambda gid: guild if gid == 4200 else None  # type: ignore[method-assign]

    server = TestServer(app)
    client = TestClient(server)
    await client.start_server()
    try:
        sess_admin, tok_admin = sessions.create_session(
            user_id=1002,
            username="AdminDJ",
            avatar_url=None,
            guilds=[UserGuildClaim(4200, "Szeck Guild", None, 8, True)],
        )
        player = bot.players.get(4200)
        player.state = PlayerState.PLAYING
        player.current = QueuedTrack(
            metadata=TrackMetadata(
                track_id="t1",
                title="Current",
                artist="A",
                webpage_url="https://example.com/1",
                provider="direct",
                duration=120,
            ),
            requester_id=1002,
            requester_name="AdminDJ",
            request_channel_id=1,
        )
        player.queue.add(
            QueuedTrack(
                metadata=TrackMetadata(
                    track_id="t2",
                    title="JumpTarget",
                    artist="B",
                    webpage_url="https://example.com/2",
                    provider="direct",
                    duration=150,
                ),
                requester_id=1002,
                requester_name="AdminDJ",
                request_channel_id=1,
            )
        )

        jumped_positions: list[int] = []

        async def fake_jump(position: int) -> QueuedTrack | None:
            jumped_positions.append(position)
            return player.queue.items[position - 1]

        player.jump = fake_jump  # type: ignore[method-assign]

        r_jump = await client.post(
            "/api/guilds/4200/queue/jump",
            json={"position": 1},
            cookies={SESSION_COOKIE_NAME: tok_admin},
            headers={"X-CSRF-Token": sess_admin.csrf_token},
        )
        assert r_jump.status == 200
        payload = await r_jump.json()
        assert payload["ok"] is True
        assert payload["jumpedTitle"] == "JumpTarget"
        assert jumped_positions == [1]

        r_bad = await client.post(
            "/api/guilds/4200/queue/jump",
            json={"position": 0},
            cookies={SESSION_COOKIE_NAME: tok_admin},
            headers={"X-CSRF-Token": sess_admin.csrf_token},
        )
        assert r_bad.status == 400
    finally:
        await client.close()
        await bot.close()


def test_ffmpeg_rebuffer_hysteresis_and_max_wait_cap() -> None:
    from szeckbot.audio.ffmpeg import (
        _PCM_REBUFFER_MAX_FRAMES,
        _PCM_REBUFFER_TARGET,
        _PCM_REBUFFER_TRIGGER,
        build_ffmpeg_options,
    )

    opts = build_ffmpeg_options("https://cdn.example.com/audio.webm")
    assert "-reconnect_delay_max 2" in opts["before_options"]
    assert "precision=28" not in _get_aresample_spec()

    src = object.__new__(ManagedFFmpegAudio)
    src._pcm_queue = queue.Queue(maxsize=64)
    src._pcm_stop = threading.Event()
    src._pcm_prefilled = True
    src._pcm_eof = False
    src._pcm_check_done = True
    src._pcm_frames_read = 20
    src._pcm_peak_seen = 12000
    src._consecutive_underruns = 0
    src._underrun_count = 0
    src._rebuffering = False
    src._rebuffer_waited = 0
    src._last_rms = 0.0
    src._last_peak = 0.0
    src._last_real_frame = None
    src._had_recent_underrun = False
    src._stderr_buffer = SimpleNamespace(summary=lambda: "")
    src._slot_held = False
    src._process = SimpleNamespace(
        poll=lambda: None, terminate=lambda: None, wait=lambda timeout=1.0: 0
    )
    src._stdout = None

    class _AliveThread:
        def is_alive(self) -> bool:
            return True

    src._pcm_reader_thread = _AliveThread()  # type: ignore[assignment]
    sample = b"\x00\x20" * (discord.opus.Encoder.FRAME_SIZE // 2)

    # 3 consecutive empty reads enter re-buffer hysteresis mode.
    for _ in range(_PCM_REBUFFER_TRIGGER):
        assert src._read_buffered_frame() == _SILENCE_FRAME
    assert src._rebuffering is True

    # A single trickled frame stays buffered (silence) instead of chopping back and forth.
    src._pcm_queue.put(sample)
    assert src._read_buffered_frame() == _SILENCE_FRAME
    assert src._rebuffering is True

    # Once cushion hits _PCM_REBUFFER_TARGET, playback resumes immediately with clickless ramp-in.
    for _ in range(_PCM_REBUFFER_TARGET - 1):
        src._pcm_queue.put(sample)
    resumed = src._read_buffered_frame()
    assert resumed != _SILENCE_FRAME
    assert resumed != sample
    assert resumed[96 * 2 :] == sample[96 * 2 :]
    assert src._rebuffering is False
    assert src._consecutive_underruns == 0

    # Max wait cap forces resumption even when only a single frame is available.
    src._rebuffering = True
    src._rebuffer_waited = _PCM_REBUFFER_MAX_FRAMES
    src._had_recent_underrun = True
    while not src._pcm_queue.empty():
        src._pcm_queue.get_nowait()
    src._pcm_queue.put(sample)
    capped_resume = src._read_buffered_frame()
    assert capped_resume != _SILENCE_FRAME
    assert src._rebuffering is False

    src._pcm_stop.set()
    src._pcm_reader_thread = None


def test_lavalink_configs_use_expanded_frame_buffer() -> None:
    from pathlib import Path

    root = Path(__file__).resolve().parents[1] / "lavalink"
    for name in ("application.yml", "application.docker.yml"):
        text = (root / name).read_text(encoding="utf-8")
        assert "nonAllocatingFrameBuffer: false" in text
        assert "bufferDurationMs: 800" in text
        assert "frameBufferDurationMs: 10000" in text
