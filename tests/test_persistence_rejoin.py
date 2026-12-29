"""Offline unit tests for v2.7.0 persistence and auto-rejoin policy helpers."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from szeckbot.audio.persistence import (
    DebouncedSessionPersister,
    compute_reconnect_backoff,
    count_human_listeners,
    should_rejoin_session,
)


def test_compute_reconnect_backoff_is_bounded() -> None:
    assert compute_reconnect_backoff(0, base_seconds=2.0, cap_seconds=30.0) == 2.0
    assert compute_reconnect_backoff(1, base_seconds=2.0, cap_seconds=30.0) == 4.0
    assert compute_reconnect_backoff(2, base_seconds=2.0, cap_seconds=30.0) == 8.0
    assert compute_reconnect_backoff(10, base_seconds=2.0, cap_seconds=30.0) == 30.0


def test_count_human_listeners_excludes_bots() -> None:
    ch = SimpleNamespace(
        members=[
            SimpleNamespace(bot=True),
            SimpleNamespace(bot=False),
            SimpleNamespace(bot=False),
        ]
    )
    assert count_human_listeners(ch) == 2
    assert count_human_listeners(SimpleNamespace(members=[])) == 0


def test_should_rejoin_session_guards(monkeypatch: pytest.MonkeyPatch) -> None:
    import szeckbot.audio.persistence as mod

    class FakeVoiceChannel:
        def __init__(self, members: list[object]) -> None:
            self.members = members

        def permissions_for(self, _member: object) -> object:
            return SimpleNamespace(connect=True, speak=True)

    monkeypatch.setattr(mod.discord, "VoiceChannel", FakeVoiceChannel)
    monkeypatch.setattr(mod.discord, "StageChannel", FakeVoiceChannel)

    bot_member = object()
    sess_ok = SimpleNamespace(
        voice_channel_id=123, destroyed=False, was_kicked=False, stay_24_7=False
    )
    human_ch = FakeVoiceChannel([SimpleNamespace(bot=False)])
    empty_ch = FakeVoiceChannel([SimpleNamespace(bot=True)])

    assert should_rejoin_session(
        sess_ok, channel=human_ch, bot_member=bot_member, stay_24_7=False
    ) == (True, "ok")
    assert should_rejoin_session(
        sess_ok, channel=empty_ch, bot_member=bot_member, stay_24_7=False
    ) == (False, "no_humans_present")
    assert should_rejoin_session(
        sess_ok, channel=empty_ch, bot_member=bot_member, stay_24_7=True
    ) == (True, "ok")
    assert should_rejoin_session(
        sess_ok, channel=human_ch, bot_member=bot_member, stay_24_7=False, restore_enabled=False
    ) == (False, "restore_disabled")
    assert should_rejoin_session(
        SimpleNamespace(voice_channel_id=123, destroyed=True, was_kicked=False, stay_24_7=True),
        channel=human_ch,
        bot_member=bot_member,
        stay_24_7=True,
    ) == (False, "destroyed")
    assert should_rejoin_session(
        SimpleNamespace(voice_channel_id=123, destroyed=False, was_kicked=True, stay_24_7=True),
        channel=human_ch,
        bot_member=bot_member,
        stay_24_7=True,
    ) == (False, "was_kicked")


@pytest.mark.asyncio
async def test_debounced_session_persister_coalesces() -> None:
    calls = 0

    async def flush() -> None:
        nonlocal calls
        calls += 1

    persister = DebouncedSessionPersister(flush, debounce_seconds=0.05)
    persister.schedule()
    persister.schedule()
    persister.schedule()
    await asyncio.sleep(0.1)
    assert calls == 1
    await persister.flush_now()
    assert calls == 2
    persister.close()
