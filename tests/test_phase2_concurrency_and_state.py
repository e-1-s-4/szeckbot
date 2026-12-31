"""Phase 2 regression tests for concurrency races, sleep timer safety, and state transitions."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

from szeckbot.audio.player import GuildPlayer
from szeckbot.audio.queue import QueuedTrack
from szeckbot.audio.state import PlayerState
from szeckbot.db.models import GuildSettings
from szeckbot.providers.models import TrackMetadata


def _make_track(tid: str, title: str, requester_id: int = 100) -> QueuedTrack:
    return QueuedTrack(
        metadata=TrackMetadata(
            track_id=tid,
            title=title,
            artist="Artist",
            duration=180,
            webpage_url=f"https://example.com/{tid}",
            stream_url=f"https://cdn.example.com/{tid}.opus",
            provider="direct",
        ),
        requester_id=requester_id,
        requester_name=f"User {requester_id}",
        request_channel_id=10,
    )


def _make_player() -> GuildPlayer:
    bot = MagicMock()
    bot.settings_repo.get_settings = AsyncMock(return_value=GuildSettings(guild_id=1))
    bot.history_repo.mark_status = AsyncMock()
    bot.skip_signal_repo = None
    bot.session_repo = None
    bot.disk_cache = None
    bot.refresh_now_playing_panel = AsyncMock()
    bot.track_task = lambda coro, name=None: asyncio.create_task(coro)
    player = GuildPlayer(bot, guild_id=1)
    vc = MagicMock()
    vc.is_connected.return_value = True
    vc.is_playing.return_value = True
    vc.is_paused.return_value = False
    vc.channel = SimpleNamespace(
        id=99,
        members=[
            SimpleNamespace(id=1, bot=False),
            SimpleNamespace(id=2, bot=False),
            SimpleNamespace(id=3, bot=False),
            SimpleNamespace(id=999, bot=True),
        ],
    )
    vc.disconnect = AsyncMock()
    player.get_voice_client = lambda: vc  # type: ignore[method-assign]
    player._refresh_panel_soon = AsyncMock()  # type: ignore[method-assign]
    return player


async def test_vote_skip_is_atomic_and_never_double_skips() -> None:
    player = _make_player()
    t1 = _make_track("t1", "Track 1", requester_id=10)
    t2 = _make_track("t2", "Track 2", requester_id=10)
    t3 = _make_track("t3", "Track 3", requester_id=10)
    player.current = t1
    player.queue.add(t2)
    player.queue.add(t3)
    player.state = PlayerState.PLAYING

    async def fake_advance(*, reason: str = "end") -> None:
        await asyncio.sleep(0.02)
        nxt = player.queue.pop_next(player.loop_mode, None)
        player.current = nxt
        player._generation += 1
        player.vote_skips.clear()

    player._advance_locked = fake_advance  # type: ignore[method-assign]
    vc_chan = player.get_voice_client().channel  # type: ignore[union-attr]

    # 3 human listeners -> ratio 0.5 -> threshold = 2
    r1, r2 = await asyncio.gather(
        player.vote_skip(1, vc_chan, 0.5, expected_track_gen=player._generation),
        player.vote_skip(2, vc_chan, 0.5, expected_track_gen=player._generation),
    )
    assert sum(1 for r in (r1, r2) if r[0]) == 1
    assert player.current is not None and player.current.metadata.track_id == "t2"


async def test_cancelled_sleep_timer_worker_does_not_disconnect() -> None:
    player = _make_player()
    player.current = _make_track("t1", "Track 1")
    player.state = PlayerState.PLAYING
    stopped = False

    async def spy_stop(*, disconnect: bool = False, preserve_session: bool = False) -> None:
        nonlocal stopped
        stopped = True

    player.stop = spy_stop  # type: ignore[method-assign]

    # Hold player.lock while worker wakes, then cancel before releasing lock.
    async with player.lock:
        player._sleep_generation += 1  # type: ignore[attr-defined]
        gen = player._sleep_generation  # type: ignore[attr-defined]
        player.sleep_deadline = 999999.0
        worker = asyncio.create_task(player._sleep_timer_worker(0.01, gen))  # type: ignore[call-arg]
        player._sleep_task = worker
        await asyncio.sleep(0.03)
        player._sleep_generation += 1  # type: ignore[attr-defined]
        player.sleep_deadline = None
    await worker
    assert stopped is False


async def test_stop_without_disconnect_clears_preresolved_and_history_state() -> None:
    player = _make_player()
    player.current = _make_track("t1", "Track 1")
    player.state = PlayerState.PLAYING
    player._preresolved_bridge_encoded["t1"] = ("https://example.com/a", "encoded")
    player._current_history_id = 42

    await player.stop(disconnect=False)

    assert player._preresolved_bridge_encoded == {}
    assert player._current_history_id is None


async def test_resume_preserves_pending_filter_reapply_when_start_fails() -> None:
    player = _make_player()
    player.current = _make_track("t1", "Track 1")
    player.state = PlayerState.PAUSED
    player._pending_filter_reapply = True
    player._base_position = 42.0
    player._start_track_locked = AsyncMock(return_value=False)  # type: ignore[method-assign]

    ok = await player.resume()

    assert ok is False
    assert player._pending_filter_reapply is True
