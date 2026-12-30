"""Regression tests for reproduced mission bugs (timers, undo, voting, public API auth)."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from helpers import FakeChannel, FakeGuild, FakeVoiceClient
from szeckbot.audio.queue import GuildQueue, LoopMode, QueuedTrack
from szeckbot.audio.state import PlayerState
from szeckbot.db.models import GuildSettings
from szeckbot.providers.models import TrackMetadata
from szeckbot.web.auth import SESSION_COOKIE_NAME, UserGuildClaim


def _qt(tid: str, title: str = "Song", *, requester: int = 100) -> QueuedTrack:
    return QueuedTrack(
        metadata=TrackMetadata(
            track_id=tid,
            title=title,
            artist="Artist",
            webpage_url=f"https://example.com/{tid}",
            provider="youtube",
            duration=200,
        ),
        requester_id=requester,
        requester_name=f"User{requester}",
        request_channel_id=1,
    )


_REAL_ASYNCIO = asyncio


class _ImmediateAsyncio:
    """Asyncio proxy whose sleep yields once so timer workers run immediately."""

    CancelledError = asyncio.CancelledError
    current_task = staticmethod(asyncio.current_task)

    def __init__(self, *, block_at_least: float | None = None) -> None:
        self._block_at_least = block_at_least

    async def sleep(self, delay: float) -> None:
        if self._block_at_least is not None and delay >= self._block_at_least:
            await _REAL_ASYNCIO.Event().wait()
            return
        await _REAL_ASYNCIO.sleep(0)

    def __getattr__(self, name: str):
        return getattr(_REAL_ASYNCIO, name)


def _make_timer_player(
    monkeypatch: pytest.MonkeyPatch,
    *,
    guild_id: int = 77,
    block_at_least: float | None = None,
):
    voice_channel = FakeChannel(555, "Voice")
    voice_channel.members = [SimpleNamespace(id=100, bot=False)]
    vc = FakeVoiceClient(voice_channel)
    vc._playing = True
    text_channel = FakeChannel(999, "Text")
    guild = FakeGuild(guild_id, "Timer Guild", voice_client=vc)
    guild.text_channels = [text_channel]

    settings = GuildSettings(guild_id=guild_id, inactivity_timeout=30)
    bot = SimpleNamespace(
        settings_repo=SimpleNamespace(get_settings=AsyncMock(return_value=settings)),
        session_repo=SimpleNamespace(delete_session=AsyncMock()),
        voice_status=None,
        metrics=None,
        config=SimpleNamespace(audio_backend="ffmpeg", sponsorblock_enabled=False),
        user=SimpleNamespace(id=1),
        get_guild=lambda gid: guild if gid == guild_id else None,
        get_channel=lambda cid: text_channel if cid == text_channel.id else None,
        refresh_now_playing_panel=AsyncMock(),
        track_task=lambda coro, **kw: asyncio.create_task(coro),
    )
    import szeckbot.audio.player as player_module
    from szeckbot.audio.player import GuildPlayer

    monkeypatch.setattr(player_module, "asyncio", _ImmediateAsyncio(block_at_least=block_at_least))
    player = GuildPlayer(bot, guild_id)  # type: ignore[arg-type]
    player.current = _qt("cur", "Current")
    player.state = PlayerState.PLAYING
    player._base_position = 12.5
    player.last_text_channel_id = text_channel.id
    player.queue.add(_qt("q1", "Queued"))
    return player, vc, text_channel, settings, bot


async def test_sleep_timer_worker_disconnects_and_notifies(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    player, vc, text_channel, _settings, _bot = _make_timer_player(monkeypatch)
    player.loop_mode = LoopMode.QUEUE
    await player.set_sleep_timer(minutes=1)
    timer_task = player._sleep_task
    assert timer_task is not None
    await timer_task

    assert vc.is_connected() is False
    assert player.current is None
    assert len(player.queue) == 0
    assert player.loop_mode == LoopMode.OFF
    assert player.sleep_deadline is None
    assert player._sleep_task is None
    assert text_channel.sent, "sleep timer must send a disconnect notice"
    assert text_channel.sent[-1]["embed"].title == "Sleep Timer"


async def test_inactivity_disconnect_clears_loop_mode_and_cancels_sleep_timer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    player, vc, text_channel, settings, _bot = _make_timer_player(monkeypatch, block_at_least=1000)
    vc.channel.members = []  # empty voice channel
    player.loop_mode = LoopMode.TRACK
    player.vote_skips.add(42)

    # Start a long sleep timer, then let the inactivity worker fire immediately.
    await player.set_sleep_timer(minutes=30)
    sleep_task = player._sleep_task
    assert sleep_task is not None and not sleep_task.done()
    player._schedule_inactivity_check_locked(settings)
    inactivity_task = player._inactivity_task
    assert inactivity_task is not None
    await inactivity_task

    assert sleep_task.done()
    await sleep_task  # CancelledError is swallowed by the worker and it exits cleanly.
    assert player._sleep_task is None
    assert player.sleep_deadline is None
    assert player.sleep_after_current is False
    assert player.loop_mode == LoopMode.OFF
    assert player.current is None
    assert len(player.queue) == 0
    assert not player.vote_skips
    assert vc.is_connected() is False
    assert text_channel.sent
    assert text_channel.sent[-1]["embed"].title == "Left Voice Channel"


async def test_cancel_task_helpers_never_cancel_the_running_task() -> None:
    bot = SimpleNamespace(
        settings_repo=SimpleNamespace(
            get_settings=AsyncMock(return_value=GuildSettings(guild_id=1))
        ),
        refresh_now_playing_panel=AsyncMock(),
        get_guild=lambda _gid: None,
    )
    from szeckbot.audio.player import GuildPlayer

    player = GuildPlayer(bot, 1)  # type: ignore[arg-type]
    helpers = [
        ("_sleep_task", player._cancel_sleep_task),
        ("_inactivity_task", player._cancel_inactivity_task),
        ("_panel_task", player._cancel_panel_task),
        ("_sponsor_task", player._cancel_sponsor_task),
        ("_lavalink_watchdog_task", player._cancel_lavalink_watchdog_task),
    ]
    for attr, canceller in helpers:
        completed = asyncio.Event()

        async def worker(cancel_fn=canceller, done=completed) -> None:
            cancel_fn()
            await asyncio.sleep(0)
            done.set()

        task = asyncio.create_task(worker())
        setattr(player, attr, task)
        await asyncio.wait_for(completed.wait(), timeout=1.0)
        assert not task.cancelled()
        await task


# ---------------------------------------------------------------------------
# Queue undo / voting precedence
# ---------------------------------------------------------------------------


def test_undo_remove_keeps_later_additions() -> None:
    q = GuildQueue()
    a, b, c, d = (_qt(x, x.upper()) for x in ("a", "b", "c", "d"))
    q.add(a)
    q.add(b)
    q.add(c)
    q.remove(2)
    q.add(d)
    assert [t.metadata.track_id for t in q.items] == ["a", "c", "d"]
    result = q.undo()
    assert result is not None
    assert result[0] == "remove #2"
    assert [t.metadata.track_id for t in q.items] == ["a", "b", "c", "d"]


def test_undo_shuffle_does_not_resurrect_played_track(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    q = GuildQueue()
    for tid in ("a", "b", "c"):
        q.add(_qt(tid, tid.upper()))
    a, b, c = q.items
    monkeypatch.setattr("szeckbot.audio.queue.random.shuffle", lambda items: items.reverse())
    q.shuffle()
    assert [t.metadata.track_id for t in q.items] == ["c", "b", "a"]
    played = q.pop_next(None, LoopMode.OFF)
    assert played is c
    q.add(_qt("d", "D"))
    assert [t.metadata.track_id for t in q.items] == ["b", "a", "d"]
    result = q.undo()
    assert result is not None and result[0] == "shuffle"
    # c already started playing and must not come back; d added later stays.
    assert q.items == [a, b, q.items[2]]
    assert [t.metadata.track_id for t in q.items] == ["a", "b", "d"]


def test_undo_move_restores_position_without_dropping_new_tracks() -> None:
    q = GuildQueue()
    tracks = [_qt(tid, tid.upper()) for tid in ("a", "b", "c")]
    for track in tracks:
        q.add(track)
    q.move(1, 3)  # b c a
    q.add(_qt("d", "D"))
    assert [t.metadata.track_id for t in q.items] == ["b", "c", "a", "d"]
    result = q.undo()
    assert result is not None and result[0] == "move #1→#3"
    assert [t.metadata.track_id for t in q.items] == ["a", "b", "c", "d"]


def test_vote_never_moves_play_next_track() -> None:
    q = GuildQueue()
    first = _qt("n1", "Normal One")
    second = _qt("n2", "Normal Two")
    urgent = _qt("p1", "Urgent")
    q.add(first)
    q.add(second)
    q.add(urgent, play_next=True)
    assert q.items[0] is urgent

    q.toggle_upvote(2, user_id=1)  # upvote Normal One at position 2
    assert q.items[0] is urgent
    # Voting the play-next track records the vote but does not reorder the lane.
    _, upvoted, new_pos = q.toggle_upvote(1, user_id=2)
    assert upvoted is True
    assert new_pos == 1
    assert q.items[0] is urgent
    # New play-next additions stay ahead (newest first).
    urgent2 = _qt("p2", "More Urgent")
    q.add(urgent2, play_next=True)
    assert [t.metadata.track_id for t in q.items[:2]] == ["p2", "p1"]


def test_vote_does_not_reorder_unrelated_tracks() -> None:
    q = GuildQueue()
    tracks = [_qt(tid, tid.upper()) for tid in ("a", "b", "c", "d")]
    for track in tracks:
        q.add(track)
    # Manually place d first, then upvote b at position 3.
    q.move(4, 1)
    assert [t.metadata.track_id for t in q.items] == ["d", "a", "b", "c"]
    q.toggle_upvote(3, user_id=1)
    # Only b may bubble; relative order of all other tracks stays d, a, c.
    others = [t.metadata.track_id for t in q.items if t.metadata.track_id != "b"]
    assert others == ["d", "a", "c"]


def test_vote_preserves_fair_queue_balance() -> None:
    q = GuildQueue()
    for idx in range(3):
        q.add(_qt(f"t10-{idx}", f"Ten {idx}", requester=10), fair_queue=True)
    for idx in range(2):
        q.add(_qt(f"t20-{idx}", f"Twenty {idx}", requester=20), fair_queue=True)
    assert [t.requester_id for t in q.items] == [10, 20, 10, 20, 10]
    # Upvoting the first requester's second track must not make them consecutive.
    q.toggle_upvote(3, user_id=1)
    assert [t.requester_id for t in q.items] == [10, 20, 10, 20, 10]
    q.toggle_upvote(3, user_id=1)  # remove that vote again
    # Upvoting a later track of requester 20 may move it up while fairness stays intact.
    q.toggle_upvote(4, user_id=2)
    requesters = [t.requester_id for t in q.items]
    assert requesters == [20, 10, 20, 10, 10]


# ---------------------------------------------------------------------------
# Public API auth + now-playing data
# ---------------------------------------------------------------------------


async def test_public_feeds_require_auth_and_scope_to_session_guilds(
    bot_config,
) -> None:
    from aiohttp.test_utils import TestClient, TestServer

    from szeckbot.audio.state import PlayerState as State
    from szeckbot.bot import Szeckbot
    from szeckbot.web.server import create_web_app
    from test_web_api import _FakeChannel, _FakeGuild, _FakeMember, _FakeVC

    bot = Szeckbot(bot_config)
    await bot.db.connect()
    try:
        app, sessions, _hub = create_web_app(bot)
        ch = _FakeChannel(555, "Lounge")
        listener = _FakeMember(1001, "Listener", admin=False, vc_channel=ch)
        ch.members = [listener]
        vc = _FakeVC(ch)
        guild_4200 = _FakeGuild(4200, "Own Guild", {1001: listener}, vc)
        other_member = _FakeMember(2002, "Other", admin=True, vc_channel=ch)
        guild_9999 = _FakeGuild(9999, "Other Guild", {2002: other_member}, vc)
        bot.get_guild = lambda gid: {4200: guild_4200, 9999: guild_9999}.get(gid)  # type: ignore[method-assign]

        p_own = bot.players.get(4200)
        p_own.current = _qt("own", "Own Song")
        p_own.state = State.PLAYING
        p_own._base_position = 17.5
        p_own._started_monotonic = None
        p_other = bot.players.get(9999)
        p_other.current = _qt("other", "Secret Song")
        p_other.state = State.PLAYING

        await bot.history_repo.record_play(
            guild_id=4200,
            user_id=1001,
            track_key="own",
            title="Own Song",
            url="https://example.com/own",
            artist="Artist",
            duration=200,
            provider="youtube",
        )
        await bot.history_repo.record_play(
            guild_id=9999,
            user_id=2002,
            track_key="other",
            title="Secret Song",
            url="https://example.com/other",
            artist="Artist",
            duration=200,
            provider="youtube",
        )
        sess, tok = sessions.create_session(
            user_id=1001,
            username="Listener",
            avatar_url=None,
            guilds=[UserGuildClaim(4200, "Own Guild", None, 0, False)],
        )

        server = TestServer(app)
        client = TestClient(server)
        await client.start_server()
        try:
            # Even from loopback (the Next.js proxy), unauthenticated reads are denied.
            for path in ("/api/now-playing", "/api/top-songs", "/api/top-requesters"):
                resp = await client.get(path)
                assert resp.status == 401, path

            headers = {"Cookie": f"{SESSION_COOKIE_NAME}={tok}"}
            np_resp = await client.get("/api/now-playing", headers=headers)
            assert np_resp.status == 200
            data = await np_resp.json()
            assert data["active"] == 1
            session = data["sessions"][0]
            assert session["guildId"] == "4200"
            assert session["title"] == "Own Song"
            assert session["artist"] == "Artist"
            assert session["provider"] == "youtube"
            assert session["duration"] == 200
            assert session["positionSeconds"] == pytest.approx(17.5)

            songs = await (await client.get("/api/top-songs", headers=headers)).json()
            assert [s["title"] for s in songs["songs"]] == ["Own Song"]
            requesters = await (await client.get("/api/top-requesters", headers=headers)).json()
            assert [r["requesterId"] for r in requesters["requesters"]] == ["1001"]

            # CSRF token is not needed for multipart test above, but session exists.
            assert sess.csrf_token
        finally:
            await client.close()
    finally:
        await bot.close()
