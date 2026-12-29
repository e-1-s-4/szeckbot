"""Hysteresis-protected voice-activity volume ducking controller."""

from __future__ import annotations

import time
from dataclasses import dataclass


@dataclass(slots=True)
class VoiceDuckingState:
    enabled: bool = False
    duck_pct: int = 20
    hold_seconds: float = 0.85
    attack_seconds: float = 0.12
    release_seconds: float = 0.45
    active_speakers: int = 0
    _ducking_since: float | None = None
    _last_voice_at: float = 0.0
    _current_multiplier: float = 1.0
    _release_start_multiplier: float | None = None


def supports_dave_voice_receive() -> bool:
    """Return True only if a DAVE-capable voice receive extension is installed.

    Stock discord.py 2.7.x does not ship DAVE-verified voice receive, so automatic
    speaker-detection ducking stays dormant until a compatible sink feeds
    ``GuildPlayer.notify_speakers()``.
    """
    import importlib.util

    try:
        return importlib.util.find_spec("discord.ext.voice_recv") is not None
    except (ImportError, ValueError):
        return False


class VoiceDuckingController:
    """Computes smooth, non-choppy playback gain multipliers during voice activity.

    Wired into ``GuildPlayer`` via ``notify_speakers()`` so any DAVE-verified
    voice-receive sink can drive real-time volume ducking with hysteresis.
    """

    def __init__(
        self,
        *,
        enabled: bool = False,
        duck_pct: int = 20,
        hold_seconds: float = 0.85,
    ) -> None:
        self._state = VoiceDuckingState(
            enabled=enabled,
            duck_pct=max(0, min(100, int(duck_pct))),
            hold_seconds=max(0.1, float(hold_seconds)),
        )

    @property
    def enabled(self) -> bool:
        return self._state.enabled

    @property
    def duck_pct(self) -> int:
        return self._state.duck_pct

    @property
    def is_ducked(self) -> bool:
        return self._state.enabled and self._state._current_multiplier < 0.99

    def configure(self, *, enabled: bool, duck_pct: int | None = None) -> None:
        self._state.enabled = bool(enabled)
        if duck_pct is not None:
            self._state.duck_pct = max(0, min(100, int(duck_pct)))
        if not self._state.enabled:
            self._state.active_speakers = 0
            self._state._ducking_since = None
            self._state._current_multiplier = 1.0
            self._state._release_start_multiplier = None

    def update_speakers(self, speaker_count: int, *, now: float | None = None) -> float:
        """Update active speaker count and return the smoothed gain multiplier [0.0..1.0]."""
        ts = time.monotonic() if now is None else float(now)
        count = max(0, int(speaker_count))
        self._state.active_speakers = count
        if not self._state.enabled:
            self._state._current_multiplier = 1.0
            return 1.0

        target_low = self._state.duck_pct / 100.0
        if count > 0:
            self._state._last_voice_at = ts
            self._state._release_start_multiplier = None
            if self._state._ducking_since is None:
                self._state._ducking_since = ts
            elapsed = max(0.0, ts - self._state._ducking_since)
            t = min(1.0, elapsed / self._state.attack_seconds)
            self._state._current_multiplier = 1.0 - (1.0 - target_low) * t
            return round(self._state._current_multiplier, 4)

        if self._state._last_voice_at == 0.0:
            self._state._ducking_since = None
            self._state._release_start_multiplier = None
            self._state._current_multiplier = 1.0
            return 1.0

        since_voice = max(0.0, ts - self._state._last_voice_at)
        if since_voice < self._state.hold_seconds:
            return round(self._state._current_multiplier, 4)

        self._state._ducking_since = None
        if self._state._release_start_multiplier is None:
            self._state._release_start_multiplier = self._state._current_multiplier
        release_start = self._state._release_start_multiplier
        release_elapsed = max(0.0, since_voice - self._state.hold_seconds)
        t = min(1.0, release_elapsed / self._state.release_seconds)
        self._state._current_multiplier = release_start + (1.0 - release_start) * t
        if t >= 1.0:
            self._state._release_start_multiplier = None
        return round(self._state._current_multiplier, 4)

    def effective_volume(self, base_volume: int, *, now: float | None = None) -> int:
        """Return effective integer volume (0..200) after ducking attenuation."""
        mult = self.update_speakers(self._state.active_speakers, now=now)
        return max(0, min(200, round(max(0, min(200, int(base_volume))) * mult)))
