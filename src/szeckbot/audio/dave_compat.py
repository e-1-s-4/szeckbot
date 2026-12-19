"""Compatibility patch bridging discord.py 2.7.x with davey 0.2.x DAVE E2EE transitions.

In davey >= 0.2.0, ``DaveSession.process_commit`` and ``DaveSession.process_welcome``
no longer swap active encryption keys automatically; callers must invoke
``prepare_transition(transition_id, protocol_version)`` followed by
``execute_transition(transition_id)`` (see Rapptz/discord.py#10557). Without this,
``dave_session.status`` reaches ``SessionStatus.active`` while ``ready`` and
``can_encrypt`` remain ``False``, causing Discord to drop all outgoing audio packets.
"""

from __future__ import annotations

import inspect
import logging
import struct
from typing import Any

logger = logging.getLogger(__name__)

_PATCH_ATTR = "_szeckbot_davey_02_patched"


def _source_contains(obj: Any, needle: str) -> bool:
    try:
        return needle in inspect.getsource(obj)
    except Exception:
        return False


def _session_needs_transition_patch(davey_mod: Any) -> bool:
    session_cls = getattr(davey_mod, "DaveSession", None)
    if session_cls is None:
        return False
    return callable(getattr(session_cls, "prepare_transition", None)) and callable(
        getattr(session_cls, "execute_transition", None)
    )


def apply_dave_transition(
    session: Any,
    transition_id: int,
    protocol_version: int,
    *,
    execute_now: bool = False,
) -> None:
    """Prepare (and optionally execute) a DAVE transition on a davey 0.2+ session."""
    if session is None:
        return
    prepare = getattr(session, "prepare_transition", None)
    if callable(prepare):
        prepare(transition_id, protocol_version)
    if execute_now:
        execute = getattr(session, "execute_transition", None)
        if callable(execute):
            execute(transition_id)


def install_davey_compat_patch() -> bool:
    """Idempotently patch discord.py VoiceConnectionState/DiscordVoiceWebSocket for davey 0.2+.

    Returns ``True`` if the patch was installed (or already installed), ``False`` when not
    needed (e.g. davey missing, davey 0.1.x, or upstream discord.py already patched).
    """
    try:
        import davey  # type: ignore[import-not-found]
        from discord.gateway import DiscordVoiceWebSocket
        from discord.voice_state import VoiceConnectionState
    except Exception as exc:
        logger.debug("Skipping davey compatibility patch: %s", exc)
        return False

    if getattr(VoiceConnectionState, _PATCH_ATTR, False):
        return True

    if not _session_needs_transition_patch(davey):
        return False

    exec_has_patch = _source_contains(
        VoiceConnectionState._execute_transition, "execute_transition("
    )
    bin_has_patch = _source_contains(
        DiscordVoiceWebSocket.received_binary_message, "prepare_transition("
    )
    if exec_has_patch and bin_has_patch:
        logger.debug("discord.py already invokes davey prepare/execute_transition; skipping patch.")
        return False

    orig_received_message = DiscordVoiceWebSocket.received_message
    orig_received_binary_message = DiscordVoiceWebSocket.received_binary_message

    async def _patched_execute_transition(self: Any, transition_id: int) -> None:
        if transition_id not in self.dave_pending_transitions:
            logger.warning(
                "Received DAVE execute_transition for unknown transition id %d", transition_id
            )
            return
        old_version = self.dave_protocol_version
        self.dave_protocol_version = self.dave_pending_transitions.pop(transition_id)
        if self.dave_session is not None and callable(
            getattr(self.dave_session, "execute_transition", None)
        ):
            self.dave_session.execute_transition(transition_id)
        if old_version != self.dave_protocol_version and self.dave_protocol_version == 0:
            self.dave_downgraded = True
            logger.debug("DAVE session downgraded to protocol version 0")
        elif transition_id > 0 and self.dave_downgraded:
            self.dave_downgraded = False
            if self.dave_session is not None:
                self.dave_session.set_passthrough_mode(True, 10)
            logger.debug("DAVE session upgraded from downgrade")
        logger.info(
            "DAVE transition executed: id=%d protocol_version=%d ready=%s can_encrypt=%s epoch=%s status=%s",
            transition_id,
            self.dave_protocol_version,
            getattr(self.dave_session, "ready", None),
            getattr(self, "can_encrypt", None),
            getattr(self.dave_session, "epoch", None),
            getattr(self.dave_session, "status", None),
        )

    async def _patched_received_message(self: Any, msg: dict[str, Any]) -> None:
        state = getattr(self, "_connection", None)
        op = msg.get("op")
        data = msg.get("d")
        if (
            op == self.DAVE_PREPARE_TRANSITION
            and state is not None
            and getattr(state, "dave_session", None) is not None
            and isinstance(data, dict)
            and "transition_id" in data
            and "protocol_version" in data
        ):
            tid = int(data["transition_id"])
            ver = int(data["protocol_version"])
            apply_dave_transition(state.dave_session, tid, ver, execute_now=False)
        await orig_received_message(self, msg)

    async def _patched_received_binary_message(self: Any, msg: bytes) -> None:
        if len(msg) >= 3:
            op = msg[2]
            state = getattr(self, "_connection", None)
            if (
                state is not None
                and getattr(state, "dave_session", None) is not None
                and op in (self.MLS_ANNOUNCE_COMMIT_TRANSITION, self.MLS_WELCOME)
                and len(msg) >= 5
            ):
                self.seq_ack = struct.unpack_from(">H", msg, 0)[0]
                transition_id = struct.unpack_from(">H", msg, 3)[0]
                payload = msg[5:]
                is_welcome = op == self.MLS_WELCOME
                label = "welcome" if is_welcome else "commit"
                try:
                    if is_welcome:
                        state.dave_session.process_welcome(payload)
                    else:
                        state.dave_session.process_commit(payload)

                    apply_dave_transition(
                        state.dave_session,
                        transition_id,
                        state.dave_protocol_version,
                        execute_now=(transition_id == 0),
                    )
                    if transition_id != 0:
                        state.dave_pending_transitions[transition_id] = state.dave_protocol_version
                        await self.send_transition_ready(transition_id)
                    logger.info(
                        "DAVE MLS %s applied: id=%d ready=%s can_encrypt=%s epoch=%s status=%s",
                        label,
                        transition_id,
                        getattr(state.dave_session, "ready", None),
                        getattr(state, "can_encrypt", None),
                        getattr(state.dave_session, "epoch", None),
                        getattr(state.dave_session, "status", None),
                    )
                except Exception as exc:
                    logger.warning(
                        "Failed processing DAVE MLS %s (id=%d): %s; recovering",
                        label,
                        transition_id,
                        exc,
                    )
                    await state._recover_from_invalid_commit(transition_id)
                return
        await orig_received_binary_message(self, msg)

    VoiceConnectionState._execute_transition = _patched_execute_transition  # type: ignore[method-assign]
    DiscordVoiceWebSocket.received_message = _patched_received_message  # type: ignore[method-assign]
    DiscordVoiceWebSocket.received_binary_message = _patched_received_binary_message  # type: ignore[method-assign]
    setattr(VoiceConnectionState, _PATCH_ATTR, True)
    logger.info(
        "Installed DAVE E2EE compatibility patch for davey %s (prepare/execute_transition)",
        getattr(davey, "__version__", "unknown"),
    )
    return True
