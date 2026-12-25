"""Regression tests for discord.py 2.7.x <-> davey 0.2.x DAVE transition compatibility patch."""

from __future__ import annotations

import struct
import sys
import types
from collections.abc import Iterator
from typing import Any

import pytest
from discord.gateway import DiscordVoiceWebSocket
from discord.voice_state import VoiceConnectionState

from szeckbot.audio.dave_compat import (
    _PATCH_ATTR,
    apply_dave_transition,
    install_davey_compat_patch,
)


class FakeDaveSession:
    def __init__(self, *, fail_commit: bool = False) -> None:
        self.calls: list[tuple[str, Any]] = []
        self.ready = False
        self.epoch = 1
        self.status = "active"
        self._fail_commit = fail_commit

    def process_welcome(self, payload: bytes) -> None:
        self.calls.append(("process_welcome", payload))

    def process_commit(self, payload: bytes) -> None:
        self.calls.append(("process_commit", payload))
        if self._fail_commit:
            raise RuntimeError("invalid commit")

    def prepare_transition(self, transition_id: int, protocol_version: int) -> None:
        self.calls.append(("prepare_transition", (transition_id, protocol_version)))

    def execute_transition(self, transition_id: int) -> bool:
        self.calls.append(("execute_transition", transition_id))
        self.ready = True
        return True

    def set_passthrough_mode(self, enabled: bool, expiry: int = 10) -> None:
        self.calls.append(("set_passthrough_mode", (enabled, expiry)))


class FakeVoiceState:
    def __init__(self, session: FakeDaveSession) -> None:
        self.dave_session = session
        self.dave_protocol_version = 1
        self.dave_pending_transitions: dict[int, int] = {}
        self.dave_downgraded = False
        self.recovered: list[int] = []

    @property
    def can_encrypt(self) -> bool:
        return self.dave_protocol_version > 0 and self.dave_session.ready

    async def _recover_from_invalid_commit(self, transition_id: int) -> None:
        self.recovered.append(transition_id)


def _make_ws(state: FakeVoiceState) -> tuple[Any, list[int]]:
    ready_sent: list[int] = []

    async def send_transition_ready(transition_id: int) -> None:
        ready_sent.append(transition_id)

    ws = type(
        "FakeWS",
        (),
        {
            "_connection": state,
            "seq_ack": 0,
            "READY": DiscordVoiceWebSocket.READY,
            "HEARTBEAT_ACK": DiscordVoiceWebSocket.HEARTBEAT_ACK,
            "RESUMED": DiscordVoiceWebSocket.RESUMED,
            "SESSION_DESCRIPTION": DiscordVoiceWebSocket.SESSION_DESCRIPTION,
            "HELLO": DiscordVoiceWebSocket.HELLO,
            "DAVE_PREPARE_EPOCH": DiscordVoiceWebSocket.DAVE_PREPARE_EPOCH,
            "DAVE_PREPARE_TRANSITION": DiscordVoiceWebSocket.DAVE_PREPARE_TRANSITION,
            "DAVE_EXECUTE_TRANSITION": DiscordVoiceWebSocket.DAVE_EXECUTE_TRANSITION,
            "MLS_ANNOUNCE_COMMIT_TRANSITION": DiscordVoiceWebSocket.MLS_ANNOUNCE_COMMIT_TRANSITION,
            "MLS_WELCOME": DiscordVoiceWebSocket.MLS_WELCOME,
            "send_transition_ready": staticmethod(send_transition_ready),
            "_hook": staticmethod(lambda *args, **kwargs: _noop()),
        },
    )()
    return ws, ready_sent


async def _noop() -> None:
    return None


@pytest.fixture
def fake_davey_02() -> Iterator[None]:
    orig_exec = VoiceConnectionState._execute_transition
    orig_msg = DiscordVoiceWebSocket.received_message
    orig_bin = DiscordVoiceWebSocket.received_binary_message
    prev_attr = getattr(VoiceConnectionState, _PATCH_ATTR, None)
    prev_mod = sys.modules.get("davey")

    fake_mod = types.ModuleType("davey")
    fake_mod.__version__ = "0.2.1"  # type: ignore[attr-defined]
    fake_mod.DaveSession = FakeDaveSession  # type: ignore[attr-defined]
    sys.modules["davey"] = fake_mod
    if hasattr(VoiceConnectionState, _PATCH_ATTR):
        delattr(VoiceConnectionState, _PATCH_ATTR)
    try:
        yield
    finally:
        VoiceConnectionState._execute_transition = orig_exec  # type: ignore[method-assign]
        DiscordVoiceWebSocket.received_message = orig_msg  # type: ignore[method-assign]
        DiscordVoiceWebSocket.received_binary_message = orig_bin  # type: ignore[method-assign]
        if prev_attr is None:
            if hasattr(VoiceConnectionState, _PATCH_ATTR):
                delattr(VoiceConnectionState, _PATCH_ATTR)
        else:
            setattr(VoiceConnectionState, _PATCH_ATTR, prev_attr)
        if prev_mod is None:
            sys.modules.pop("davey", None)
        else:
            sys.modules["davey"] = prev_mod


def test_install_davey_compat_patch_skipped_on_pinned_017() -> None:
    import davey  # type: ignore[import-not-found]

    version = str(getattr(davey, "__version__", ""))
    assert version.startswith("0.1."), f"Expected pinned davey 0.1.x, got {version!r}"
    assert install_davey_compat_patch() is False


def test_install_davey_compat_patch_idempotent(fake_davey_02: None) -> None:
    assert install_davey_compat_patch() is True
    first_exec = VoiceConnectionState._execute_transition
    first_bin = DiscordVoiceWebSocket.received_binary_message
    assert install_davey_compat_patch() is True
    assert VoiceConnectionState._execute_transition is first_exec
    assert DiscordVoiceWebSocket.received_binary_message is first_bin


def test_apply_dave_transition_noop_for_legacy_session() -> None:
    legacy = type("LegacyDaveSession", (), {})()
    apply_dave_transition(legacy, 0, 1, execute_now=True)
    apply_dave_transition(None, 0, 1, execute_now=True)


async def test_mls_welcome_transition_zero_prepares_and_executes_immediately(
    fake_davey_02: None,
) -> None:
    assert install_davey_compat_patch() is True
    session = FakeDaveSession()
    state = FakeVoiceState(session)
    ws, ready_sent = _make_ws(state)

    msg = struct.pack(">HBH", 10, DiscordVoiceWebSocket.MLS_WELCOME, 0) + b"welcome-bytes"
    await DiscordVoiceWebSocket.received_binary_message(ws, msg)

    assert session.calls == [
        ("process_welcome", b"welcome-bytes"),
        ("prepare_transition", (0, 1)),
        ("execute_transition", 0),
    ]
    assert session.ready is True
    assert state.can_encrypt is True
    assert ready_sent == []


async def test_mls_welcome_nonzero_prepares_then_executes_on_gateway_command(
    fake_davey_02: None,
) -> None:
    assert install_davey_compat_patch() is True
    session = FakeDaveSession()
    state = FakeVoiceState(session)
    ws, ready_sent = _make_ws(state)

    msg = struct.pack(">HBH", 11, DiscordVoiceWebSocket.MLS_WELCOME, 7) + b"welcome-7"
    await DiscordVoiceWebSocket.received_binary_message(ws, msg)

    assert session.calls == [
        ("process_welcome", b"welcome-7"),
        ("prepare_transition", (7, 1)),
    ]
    assert ready_sent == [7]
    assert state.dave_pending_transitions == {7: 1}
    assert session.ready is False

    await VoiceConnectionState._execute_transition(state, 7)  # type: ignore[arg-type]
    assert session.calls[-1] == ("execute_transition", 7)
    assert session.ready is True
    assert state.can_encrypt is True
    assert state.dave_pending_transitions == {}


async def test_mls_commit_nonzero_and_error_recovery(fake_davey_02: None) -> None:
    assert install_davey_compat_patch() is True
    session = FakeDaveSession()
    state = FakeVoiceState(session)
    ws, ready_sent = _make_ws(state)

    msg = struct.pack(">HBH", 12, DiscordVoiceWebSocket.MLS_ANNOUNCE_COMMIT_TRANSITION, 9) + b"c9"
    await DiscordVoiceWebSocket.received_binary_message(ws, msg)
    assert session.calls == [
        ("process_commit", b"c9"),
        ("prepare_transition", (9, 1)),
    ]
    assert ready_sent == [9]

    # Invalid commit triggers recovery instead of prepare/execute
    bad_session = FakeDaveSession(fail_commit=True)
    bad_state = FakeVoiceState(bad_session)
    bad_ws, bad_ready = _make_ws(bad_state)
    bad_msg = (
        struct.pack(">HBH", 13, DiscordVoiceWebSocket.MLS_ANNOUNCE_COMMIT_TRANSITION, 10) + b"bad"
    )
    await DiscordVoiceWebSocket.received_binary_message(bad_ws, bad_msg)
    assert bad_state.recovered == [10]
    assert bad_ready == []


async def test_dave_prepare_transition_op_calls_prepare_and_unknown_execute_is_safe(
    fake_davey_02: None,
) -> None:
    assert install_davey_compat_patch() is True
    session = FakeDaveSession()
    state = FakeVoiceState(session)
    state._execute_transition = lambda tid: VoiceConnectionState._execute_transition(state, tid)  # type: ignore[attr-defined]
    ws, _ = _make_ws(state)
    ws.seq_ack = 0

    await DiscordVoiceWebSocket.received_message(
        ws,
        {
            "op": DiscordVoiceWebSocket.DAVE_PREPARE_TRANSITION,
            "d": {"transition_id": 0, "protocol_version": 1},
        },
    )
    assert ("prepare_transition", (0, 1)) in session.calls
    assert ("execute_transition", 0) in session.calls
    assert session.ready is True

    # Unknown transition id does not raise KeyError
    await VoiceConnectionState._execute_transition(state, 999)  # type: ignore[arg-type]
