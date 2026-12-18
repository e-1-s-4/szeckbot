"""Explicit GuildPlayer state machine definitions."""

from __future__ import annotations

from enum import StrEnum


class PlayerState(StrEnum):
    IDLE = "idle"
    LOADING = "loading"
    PLAYING = "playing"
    PAUSED = "paused"
    STOPPING = "stopping"


ALLOWED_TRANSITIONS: dict[PlayerState, frozenset[PlayerState]] = {
    PlayerState.IDLE: frozenset({PlayerState.LOADING, PlayerState.STOPPING, PlayerState.IDLE}),
    PlayerState.LOADING: frozenset(
        {PlayerState.PLAYING, PlayerState.STOPPING, PlayerState.IDLE, PlayerState.LOADING}
    ),
    PlayerState.PLAYING: frozenset(
        {PlayerState.PAUSED, PlayerState.LOADING, PlayerState.STOPPING, PlayerState.IDLE}
    ),
    PlayerState.PAUSED: frozenset(
        {PlayerState.PLAYING, PlayerState.LOADING, PlayerState.STOPPING, PlayerState.IDLE}
    ),
    PlayerState.STOPPING: frozenset({PlayerState.IDLE, PlayerState.LOADING}),
}


class PlayerStateError(RuntimeError):
    """Raised when an invalid player state transition is attempted."""
