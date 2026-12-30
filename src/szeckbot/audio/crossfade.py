"""Equal-power dual-deck PCM crossfade AudioSource for gapless FFmpeg transitions."""

from __future__ import annotations

import contextlib
import math
import sys
import warnings
from array import array
from typing import Any

import discord

with warnings.catch_warnings():
    warnings.simplefilter("ignore", DeprecationWarning)
    try:
        import audioop as _audioop_mod

        _AUDIOOP: Any = _audioop_mod
    except Exception:  # pragma: no cover - Python 3.13+ fallback without audioop
        _AUDIOOP = None

_FRAME_SIZE = discord.opus.Encoder.FRAME_SIZE
_FRAMES_PER_SECOND = 50  # 20ms PCM frames


def _mix_s16le_frames(
    outgoing: bytes,
    incoming: bytes,
    out_gain: float,
    in_gain: float,
) -> bytes:
    """Scale and sum two s16le stereo PCM frames with saturation clamping."""
    if not outgoing:
        if in_gain >= 0.999 or not incoming:
            return incoming
        if _AUDIOOP is not None:
            return bytes(_AUDIOOP.mul(incoming, 2, in_gain))
        s_in = array("h")
        s_in.frombytes(incoming)
        if sys.byteorder != "little":
            s_in.byteswap()
        for i in range(len(s_in)):
            s_in[i] = max(-32768, min(32767, int(s_in[i] * in_gain)))
        if sys.byteorder != "little":
            s_in.byteswap()
        return s_in.tobytes()

    if not incoming:
        if out_gain <= 0.001:
            return b""
        if _AUDIOOP is not None:
            return bytes(_AUDIOOP.mul(outgoing, 2, out_gain))
        s_out = array("h")
        s_out.frombytes(outgoing)
        if sys.byteorder != "little":
            s_out.byteswap()
        for i in range(len(s_out)):
            s_out[i] = max(-32768, min(32767, int(s_out[i] * out_gain)))
        if sys.byteorder != "little":
            s_out.byteswap()
        return s_out.tobytes()

    # Align both frames to the same even length (pad shorter frame with silence).
    target_len = max(len(outgoing), len(incoming))
    target_len -= target_len % 2
    if len(outgoing) < target_len:
        outgoing = outgoing + b"\x00" * (target_len - len(outgoing))
    elif len(outgoing) > target_len:
        outgoing = outgoing[:target_len]
    if len(incoming) < target_len:
        incoming = incoming + b"\x00" * (target_len - len(incoming))
    elif len(incoming) > target_len:
        incoming = incoming[:target_len]

    if _AUDIOOP is not None:
        scaled_out = _AUDIOOP.mul(outgoing, 2, out_gain)
        scaled_in = _AUDIOOP.mul(incoming, 2, in_gain)
        return bytes(_AUDIOOP.add(scaled_out, scaled_in, 2))

    s_out = array("h")
    s_in = array("h")
    s_out.frombytes(outgoing)
    s_in.frombytes(incoming)
    if sys.byteorder != "little":
        s_out.byteswap()
        s_in.byteswap()
    for i in range(len(s_out)):
        mixed = int(s_out[i] * out_gain + s_in[i] * in_gain)
        s_out[i] = max(-32768, min(32767, mixed))
    if sys.byteorder != "little":
        s_out.byteswap()
    return s_out.tobytes()


class CrossfadeAudioSource(discord.AudioSource):
    """Equal-power crossfade mixer blending an outgoing deck into an incoming deck.

    Once the crossfade completes (or the outgoing deck reaches EOF), the outgoing
    source is cleaned up immediately and reads pass straight through from ``incoming``.
    """

    def __init__(
        self,
        outgoing: discord.AudioSource,
        incoming: discord.AudioSource,
        *,
        crossfade_seconds: float,
    ) -> None:
        self._outgoing: discord.AudioSource | None = outgoing
        self._incoming = incoming
        try:
            raw_duration = float(crossfade_seconds)
        except (TypeError, ValueError):
            raw_duration = 0.1
        if not math.isfinite(raw_duration):
            raw_duration = 0.1
        duration = max(0.1, min(8.0, raw_duration))
        self._total_frames = max(5, round(duration * _FRAMES_PER_SECOND))
        self._frame_idx = 0
        self._last_in_gain = 1.0
        self._early_eof_recovery = False
        self._cleaned = False

    def is_opus(self) -> bool:
        return False

    @property
    def active_source(self) -> discord.AudioSource:
        """Primary incoming deck (for PCM stats / audio-level telemetry)."""
        return self._incoming

    @property
    def pcm_stats(self) -> tuple[int, int]:
        fn = getattr(self._incoming, "pcm_stats", None)
        return fn if isinstance(fn, tuple) and len(fn) == 2 else (0, 0)

    @property
    def pcm_buffer_stats(self) -> tuple[int, int]:
        fn = getattr(self._incoming, "pcm_buffer_stats", None)
        return fn if isinstance(fn, tuple) and len(fn) == 2 else (0, 0)

    @property
    def audio_level(self) -> tuple[float, float]:
        fn = getattr(self._incoming, "audio_level", None)
        return fn if isinstance(fn, tuple) and len(fn) == 2 else (0.0, 0.0)

    @property
    def returncode(self) -> int | None:
        return getattr(self._incoming, "returncode", None)

    @property
    def stderr_summary(self) -> str:
        summary = getattr(self._incoming, "stderr_summary", "")
        return summary if isinstance(summary, str) else ""

    @property
    def is_crossfading(self) -> bool:
        return self._outgoing is not None and self._frame_idx < self._total_frames

    def ensure_prefilled(self) -> None:
        prefill = getattr(self._incoming, "ensure_prefilled", None)
        if callable(prefill):
            prefill()

    def _release_outgoing(self) -> None:
        out = self._outgoing
        self._outgoing = None
        if out is not None:
            with contextlib.suppress(Exception):
                out.cleanup()

    def read(self) -> bytes:
        if self._cleaned:
            return b""
        out = self._outgoing
        if out is None or self._frame_idx >= self._total_frames:
            if out is not None:
                self._release_outgoing()
            in_frame = self._incoming.read()
            if not in_frame:
                return b""
            if self._early_eof_recovery and self._last_in_gain < 0.995:
                self._last_in_gain = min(1.0, self._last_in_gain + 0.08)
                return _mix_s16le_frames(b"", in_frame, 0.0, self._last_in_gain)
            self._early_eof_recovery = False
            return in_frame

        progress = (self._frame_idx + 1) / self._total_frames
        angle = progress * (math.pi * 0.5)
        out_gain = math.cos(angle)
        in_gain = math.sin(angle)
        self._frame_idx += 1

        out_frame = out.read()
        if not out_frame:
            self._release_outgoing()
            in_frame = self._incoming.read()
            if not in_frame:
                return b""
            self._early_eof_recovery = in_gain < 0.95
            self._last_in_gain = in_gain
            return _mix_s16le_frames(b"", in_frame, 0.0, in_gain)

        in_frame = self._incoming.read()
        if self._frame_idx >= self._total_frames:
            self._release_outgoing()
        self._last_in_gain = in_gain
        if not in_frame:
            return _mix_s16le_frames(out_frame, b"", out_gain, in_gain)
        return _mix_s16le_frames(out_frame, in_frame, out_gain, in_gain)

    def terminate_process(self) -> None:
        self._cleaned = True
        out = self._outgoing
        self._outgoing = None
        for deck in (out, self._incoming):
            if deck is None:
                continue
            term = getattr(deck, "terminate_process", None)
            if callable(term):
                with contextlib.suppress(Exception):
                    term()

    def cleanup(self) -> None:
        if self._cleaned:
            return
        self._cleaned = True
        self._release_outgoing()
        with contextlib.suppress(Exception):
            self._incoming.cleanup()
