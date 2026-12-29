"""FFmpeg options builder, global process cap, and managed subprocess audio source."""

from __future__ import annotations

import atexit
import contextlib
import ctypes
import logging
import math
import queue
import re
import shutil
import subprocess
import sys
import threading
import time
import warnings
from array import array
from collections import deque
from typing import Any, cast

import discord

from szeckbot.audio.filters import FilterProfile, build_ffmpeg_filtergraph
from szeckbot.security.ssrf import sanitize_header_value

logger = logging.getLogger(__name__)
_WIN_TIMER_LOCK = threading.Lock()
_WIN_TIMER_ENABLED = False


def ensure_windows_high_res_timer() -> None:
    """Request 1ms Windows multimedia timer granularity so 20ms voice frames stay jitter-free."""
    global _WIN_TIMER_ENABLED
    if sys.platform != "win32":
        return
    with _WIN_TIMER_LOCK:
        if _WIN_TIMER_ENABLED:
            return
        try:
            winmm = getattr(ctypes, "windll", None)
            if winmm is None:
                return
            if winmm.winmm.timeBeginPeriod(1) == 0:
                _WIN_TIMER_ENABLED = True
                atexit.register(lambda: winmm.winmm.timeEndPeriod(1))
        except Exception:
            logger.debug("Unable to enable 1ms Windows timer resolution", exc_info=True)


with warnings.catch_warnings():
    warnings.simplefilter("ignore", DeprecationWarning)
    try:
        import audioop as _audioop_mod

        _AUDIOOP: Any = _audioop_mod
    except Exception:  # pragma: no cover - fallback for Python 3.13+ without audioop
        _AUDIOOP = None

_FFMPEG_CAP_LOCK = threading.Lock()
_FFMPEG_CAP = 32
_ACTIVE_FFMPEG = 0
_PCM_CHECK_FRAME_LIMIT = 750
_PCM_SILENCE_WARN_FRAMES = frozenset({50, 250, 500})
_PCM_BUFFER_FRAMES = 750  # 15.0s of 20ms 48kHz stereo s16le frames (~2.88 MB)
_PCM_PREFILL_FRAMES = 75  # 1.5s startup cushion before voice thread starts reading
_PCM_PREFILL_MAX_WAIT_SECONDS = 2.5  # Wait for slow YouTube TLS handshakes before vc.play()
_PCM_PREFILL_QUIET_SECONDS = 0.22  # Bridge normal TLS burst gaps before starting playback
_PCM_UNDERRUN_LIMIT = 250  # Max 5.0s of consecutive silence padding on network stall
_PCM_REBUFFER_TRIGGER = 3  # Enter re-buffer hysteresis after 60ms empty stall
_PCM_REBUFFER_TARGET = 15  # Accumulate 300ms cushion before resuming after a stall
_PCM_REBUFFER_MAX_FRAMES = 20  # Never hold silence more than 400ms waiting to refill


_SILENCE_FRAME = b"\x00" * discord.opus.Encoder.FRAME_SIZE
_ARESAMPLE_SPEC_LOCK = threading.Lock()
_ARESAMPLE_SPEC_CACHE: str | None = None


def _get_aresample_spec() -> str:
    """Return highest-quality aresample filter spec supported by the local FFmpeg binary."""
    global _ARESAMPLE_SPEC_CACHE
    with _ARESAMPLE_SPEC_LOCK:
        if _ARESAMPLE_SPEC_CACHE is not None:
            return _ARESAMPLE_SPEC_CACHE
        spec = "aresample=48000:async=1:first_pts=0"
        ffmpeg_bin = shutil.which("ffmpeg")
        if ffmpeg_bin:
            with contextlib.suppress(Exception):
                res = subprocess.run(  # noqa: S603
                    [ffmpeg_bin, "-hide_banner", "-h", "filter=aresample"],
                    capture_output=True,
                    text=True,
                    timeout=2.0,
                    check=False,
                )
                if res.returncode == 0 and "soxr" in (res.stdout or "").lower():
                    spec = "aresample=48000:async=1:first_pts=0:resampler=soxr:precision=20"
        _ARESAMPLE_SPEC_CACHE = spec
        return spec


def _fade_in_pcm_head(frame: bytes, ramp_samples: int = 96) -> bytes:
    """Apply a 1ms micro-ramp to frame onset after an underrun so resumption is clickless."""
    usable = len(frame) - (len(frame) % 2)
    if usable <= 4:
        return frame
    samples = array("h")
    total_samples = usable // 2
    n = min(ramp_samples, total_samples)
    if n <= 1:
        return frame
    samples.frombytes(frame[: n * 2])
    if sys.byteorder != "little":
        samples.byteswap()
    denom = float(n)
    for i in range(n):
        # Stereo pairs share gain so L/R image stays centered during ramp-in.
        gain = ((i // 2) * 2 + 1) / denom
        samples[i] = int(samples[i] * gain)
    if sys.byteorder != "little":
        samples.byteswap()
    return samples.tobytes() + frame[n * 2 :]


def _pcm_frame_peak(frame: bytes) -> int:
    """Return peak absolute amplitude for s16le PCM bytes using C audioop when available."""
    if not frame:
        return 0
    usable = len(frame) - (len(frame) % 2)
    if usable <= 0:
        return 0
    if _AUDIOOP is not None:
        return int(_AUDIOOP.max(frame[:usable], 2))
    samples = array("h")
    samples.frombytes(frame[:usable])
    if sys.byteorder != "little":
        samples.byteswap()
    if not samples:
        return 0
    hi = max(samples)
    lo = min(samples)
    return max(abs(hi), abs(lo))


def _pcm_frame_levels(frame: bytes) -> tuple[float, float]:
    """Return normalized (rms, peak) levels in [0.0, 1.0] for a 20ms s16le PCM frame."""
    if not frame:
        return 0.0, 0.0
    usable = len(frame) - (len(frame) % 2)
    if usable <= 0:
        return 0.0, 0.0
    if _AUDIOOP is not None:
        span = frame if usable == len(frame) else frame[:usable]
        rms_val = int(_AUDIOOP.rms(span, 2))
        peak_val = int(_AUDIOOP.max(span, 2))
        return min(1.0, rms_val / 32767.0), min(1.0, peak_val / 32767.0)
    peak_val = _pcm_frame_peak(frame)
    # Fast fallback estimate without full Python float loop on 1,920 samples.
    return min(1.0, (peak_val * 0.55) / 32767.0), min(1.0, peak_val / 32767.0)


class _StderrRingBuffer:
    """File-like byte sink passed to discord.FFmpegPCMAudio (which ignores subprocess.PIPE)."""

    def __init__(self, maxlen: int = 12) -> None:
        self._lock = threading.Lock()
        self._partial = ""
        self._lines: deque[str] = deque(maxlen=maxlen)

    def write(self, data: bytes | str) -> int:
        if not data:
            return 0
        text = data.decode("utf-8", errors="replace") if isinstance(data, bytes) else str(data)
        with self._lock:
            combined = self._partial + text
            parts = combined.splitlines(keepends=True)
            self._partial = ""
            for part in parts:
                if part.endswith(("\n", "\r")):
                    line = part.strip()
                    if line:
                        self._lines.append(line[:300])
                else:
                    self._partial = part[-300:]
        return len(data)

    def flush(self) -> None:
        return None

    def summary(self) -> str:
        with self._lock:
            items = list(self._lines)
            partial = self._partial.strip()
            if partial:
                items.append(partial[:300])
            if not items:
                return ""
            return " | ".join(items[-3:])

    @property
    def lines(self) -> deque[str]:
        return self._lines


def set_ffmpeg_cap(limit: int) -> None:
    global _FFMPEG_CAP
    with _FFMPEG_CAP_LOCK:
        _FFMPEG_CAP = max(1, min(256, int(limit)))


def get_ffmpeg_cap() -> int:
    with _FFMPEG_CAP_LOCK:
        return _FFMPEG_CAP


def active_ffmpeg_count() -> int:
    with _FFMPEG_CAP_LOCK:
        return _ACTIVE_FFMPEG


def _acquire_ffmpeg_slot() -> None:
    global _ACTIVE_FFMPEG
    with _FFMPEG_CAP_LOCK:
        if _ACTIVE_FFMPEG >= _FFMPEG_CAP:
            raise RuntimeError(
                f"FFmpeg global concurrency cap ({_ACTIVE_FFMPEG}/{_FFMPEG_CAP}) reached."
            )
        _ACTIVE_FFMPEG += 1


def _release_ffmpeg_slot() -> None:
    global _ACTIVE_FFMPEG
    with _FFMPEG_CAP_LOCK:
        if _ACTIVE_FFMPEG > 0:
            _ACTIVE_FFMPEG -= 1


def can_passthrough_opus(
    *,
    codec: str | None,
    volume: int = 100,
    filter_profile: FilterProfile | None = None,
    fade_in_seconds: float = 0.0,
    ducking_active: bool = False,
    start_seconds: float = 0.0,
) -> bool:
    """Return True when a stream can bypass PCM re-encoding via direct Opus passthrough."""
    if not codec or not codec.strip().lower().startswith(("opus", "libopus")):
        return False
    if volume != 100:
        return False
    if ducking_active:
        return False
    if filter_profile is not None and filter_profile.is_active:
        return False
    if math.isfinite(fade_in_seconds) and fade_in_seconds > 0.05:
        return False
    return not (math.isfinite(start_seconds) and start_seconds > 0.1)


def build_ffmpeg_options(
    stream_url: str,
    *,
    start_seconds: float = 0.0,
    filter_profile: FilterProfile | None = None,
    http_headers: dict[str, str] | None = None,
    fade_in_seconds: float = 0.0,
) -> dict[str, str]:
    """Build fast-startup FFmpeg before_options and options safely."""
    before_parts: list[str] = ["-nostdin -loglevel warning"]

    if stream_url.startswith(("http://", "https://")):
        before_parts.append(
            "-protocol_whitelist http,https,tcp,tls,crypto "
            "-reconnect 1 -reconnect_streamed 1 -reconnect_delay_max 2 "
            "-reconnect_on_network_error 1 -reconnect_on_http_error 408,429,500,502,503,504 "
            "-rw_timeout 5000000 "
            "-probesize 65536 -analyzeduration 300000 -fflags +discardcorrupt"
        )

    if http_headers:
        safe_pairs: list[str] = []
        for k, v in http_headers.items():
            clean_k = sanitize_header_value(k, max_length=64)
            clean_v = sanitize_header_value(v, max_length=512)
            if clean_k and clean_v and clean_k.lower() in {"user-agent", "referer", "origin"}:
                safe_pairs.append(f"{clean_k}: {clean_v}")
        if safe_pairs:
            header_blob = "\r\n".join(safe_pairs) + "\r\n"
            before_parts.append(f'-headers "{header_blob}"')

    if math.isfinite(start_seconds) and start_seconds > 0.1:
        before_parts.append(f"-ss {start_seconds:.3f}")

    option_parts: list[str] = ["-vn", "-sn", "-dn"]
    effective_fade = fade_in_seconds if start_seconds <= 0.1 else 0.0
    filtergraph: str | None = None
    if filter_profile is not None:
        filtergraph = build_ffmpeg_filtergraph(filter_profile, fade_in_seconds=effective_fade)
    elif effective_fade > 0.05:
        filtergraph = build_ffmpeg_filtergraph(FilterProfile(), fade_in_seconds=effective_fade)
    resample_spec = _get_aresample_spec()
    if filtergraph:
        if "aresample=" not in filtergraph:
            filtergraph = f"{filtergraph},{resample_spec}"
        elif "async=" not in filtergraph:
            filtergraph = re.sub(
                r"aresample=48000(?![:\w])",
                resample_spec,
                filtergraph,
            )
        option_parts.append(f'-af "{filtergraph}"')
    else:
        option_parts.append(f'-af "{resample_spec}"')

    return {
        "before_options": " ".join(before_parts),
        "options": " ".join(option_parts),
    }


class ManagedFFmpegAudio(discord.FFmpegPCMAudio):
    """FFmpegPCMAudio wrapper with read-ahead buffering, EOF-safe stderr reader, and cleanup."""

    def __init__(
        self,
        source: str,
        *,
        before_options: str = "",
        options: str = "-vn",
        executable: str = "ffmpeg",
        buffer_frames: int = _PCM_BUFFER_FRAMES,
    ) -> None:
        self._stderr_buffer = _StderrRingBuffer(maxlen=12)
        self._stderr_tail = self._stderr_buffer.lines
        self._slot_held = False
        self._pcm_frames_read = 0
        self._pcm_peak_seen = 0
        self._pcm_check_done = False
        self._pcm_prefilled = False
        self._consecutive_underruns = 0
        self._underrun_count = 0
        self._rebuffering = False
        self._rebuffer_waited = 0
        self._last_rms = 0.0
        self._last_peak = 0.0
        self._last_real_frame: bytes | None = None
        self._had_recent_underrun = False
        self._pcm_queue: queue.Queue[bytes] = queue.Queue(maxsize=max(1, int(buffer_frames)))
        self._pcm_stop = threading.Event()
        self._pcm_eof = False
        self._pcm_reader_thread: threading.Thread | None = None
        _acquire_ffmpeg_slot()
        self._slot_held = True
        resolved_executable = (
            shutil.which("ffmpeg") or executable if executable == "ffmpeg" else executable
        )
        self._executable = resolved_executable
        try:
            super().__init__(
                source,
                executable=resolved_executable,
                before_options=before_options or None,
                options=options,
                stderr=cast(Any, self._stderr_buffer),
            )
            proc: Any = getattr(self, "_process", None)
            pid = getattr(proc, "pid", "unknown") if proc else "unknown"
            self._pcm_reader_thread = threading.Thread(
                target=self._pcm_reader_loop,
                daemon=True,
                name=f"ffmpeg-pcm-reader:pid-{pid}",
            )
            self._pcm_reader_thread.start()
        except Exception:
            self._stop_pcm_signal()
            with contextlib.suppress(Exception):
                self.cleanup()
            if self._slot_held:
                self._slot_held = False
                _release_ffmpeg_slot()
            raise

    def _pipe_reader(self, dest: Any) -> None:
        """Read FFmpeg stderr without busy-looping on EOF (works around discord.py bug)."""
        while not getattr(self, "_stopped", False):
            proc: Any = getattr(self, "_process", None)
            stderr: Any = getattr(self, "_stderr", None)
            if not proc or stderr is None:
                return
            try:
                read_fn = getattr(stderr, "read1", stderr.read)
                data: bytes = read_fn(self.BLOCKSIZE)
            except Exception:
                logger.debug("FFmpeg stderr read error for %s", self, exc_info=True)
                return
            if not data:
                return
            try:
                dest.write(data)
            except Exception:
                logger.debug("FFmpeg stderr write error for %s", self, exc_info=True)
                with contextlib.suppress(Exception):
                    stderr.close()
                return

    def _enqueue_pcm(self, item: bytes) -> bool:
        """Put a PCM frame (or EOF sentinel) into the bounded queue without deadlocking stop."""
        while not self._pcm_stop.is_set():
            try:
                self._pcm_queue.put(item, timeout=0.1)
                return True
            except queue.Full:
                continue
        return False

    def _pcm_reader_loop(self) -> None:
        """Continuously drain FFmpeg stdout in chunks into a bounded jitter buffer off the voice thread."""
        frame_size = discord.opus.Encoder.FRAME_SIZE
        chunk_size = frame_size * 32
        stdout: Any = getattr(self, "_stdout", None)
        read1_fn = getattr(stdout, "read1", None) if stdout is not None else None
        buf = bytearray()
        try:
            while not self._pcm_stop.is_set() and stdout:
                try:
                    data = read1_fn(chunk_size) if callable(read1_fn) else stdout.read(frame_size)
                except Exception:
                    if not self._pcm_stop.is_set():
                        logger.debug("FFmpeg stdout read error for %s", self, exc_info=True)
                    break
                if not data:
                    with contextlib.suppress(Exception):
                        self._check_process_returncode()
                    break
                buf.extend(data)
                enqueued_ok = True
                offset = 0
                available = len(buf)
                view = memoryview(buf)
                try:
                    while available - offset >= frame_size:
                        if not self._enqueue_pcm(view[offset : offset + frame_size].tobytes()):
                            enqueued_ok = False
                            break
                        offset += frame_size
                finally:
                    view.release()
                if offset:
                    del buf[:offset]
                if not enqueued_ok:
                    break
        finally:
            if not self._pcm_stop.is_set():
                self._enqueue_pcm(b"")

    def _stop_pcm_signal(self) -> None:
        """Signal the PCM reader to exit and wake any thread blocked on the queue."""
        stop_event: Any = getattr(self, "_pcm_stop", None)
        if stop_event is not None:
            stop_event.set()
        pcm_queue: Any = getattr(self, "_pcm_queue", None)
        if pcm_queue is None:
            return
        while True:
            try:
                pcm_queue.get_nowait()
            except queue.Empty:
                break
        with contextlib.suppress(queue.Full):
            pcm_queue.put_nowait(b"")

    def ensure_prefilled(self) -> None:
        """Pre-buffer startup PCM frames outside discord.py's AudioPlayer clock."""
        self._wait_initial_prefill()

    def _wait_initial_prefill(self) -> None:
        """Buffer a short startup cushion, but start as soon as frames flow and stall."""
        if self._pcm_prefilled:
            return
        self._pcm_prefilled = True
        target = min(_PCM_PREFILL_FRAMES, max(1, self._pcm_queue.maxsize // 4))
        started = time.monotonic()
        deadline = started + _PCM_PREFILL_MAX_WAIT_SECONDS
        last_progress = started
        last_size = self._pcm_queue.qsize()
        while not self._pcm_stop.is_set():
            size = self._pcm_queue.qsize()
            now = time.monotonic()
            if size >= target:
                return
            if size > last_size:
                last_size = size
                last_progress = now
            reader = self._pcm_reader_thread
            if reader is None or not reader.is_alive():
                return
            if now >= deadline:
                return
            if size > 0 and now - last_progress >= _PCM_PREFILL_QUIET_SECONDS:
                return
            time.sleep(0.005)

    def _read_buffered_frame(self) -> bytes:
        if self._pcm_eof or self._pcm_stop.is_set():
            return b""
        if not self._pcm_prefilled and self._pcm_frames_read == 0:
            self._wait_initial_prefill()

        if getattr(self, "_rebuffering", False):
            reader = self._pcm_reader_thread
            rebuffer_waited = int(getattr(self, "_rebuffer_waited", 0))
            if (
                reader is None
                or not reader.is_alive()
                or self._pcm_queue.qsize() >= _PCM_REBUFFER_TARGET
                or rebuffer_waited >= _PCM_REBUFFER_MAX_FRAMES
                or self._consecutive_underruns >= _PCM_UNDERRUN_LIMIT
            ):
                self._rebuffering = False
                self._rebuffer_waited = 0
            else:
                self._rebuffer_waited = rebuffer_waited + 1
                self._consecutive_underruns += 1
                self._underrun_count = getattr(self, "_underrun_count", 0) + 1
                self._had_recent_underrun = True
                return _SILENCE_FRAME

        try:
            frame = self._pcm_queue.get_nowait()
        except queue.Empty:
            frame = b""
        else:
            if not frame:
                self._pcm_eof = True
                return b""
            self._consecutive_underruns = 0
            self._rebuffering = False
            self._rebuffer_waited = 0
            self._last_real_frame = frame
            if getattr(self, "_had_recent_underrun", False):
                self._had_recent_underrun = False
                return _fade_in_pcm_head(frame)
            return frame

        while not self._pcm_stop.is_set():
            reader = self._pcm_reader_thread
            if reader is None or not reader.is_alive():
                try:
                    frame = self._pcm_queue.get_nowait()
                except queue.Empty:
                    self._pcm_eof = True
                    return b""
                if not frame:
                    self._pcm_eof = True
                    return b""
                self._consecutive_underruns = 0
                self._rebuffering = False
                self._rebuffer_waited = 0
                self._last_real_frame = frame
                if getattr(self, "_had_recent_underrun", False):
                    self._had_recent_underrun = False
                    return _fade_in_pcm_head(frame)
                return frame
            if self._pcm_frames_read > 0 and self._consecutive_underruns < _PCM_UNDERRUN_LIMIT:
                self._consecutive_underruns += 1
                self._underrun_count = getattr(self, "_underrun_count", 0) + 1
                self._had_recent_underrun = True
                if self._consecutive_underruns >= _PCM_REBUFFER_TRIGGER:
                    self._rebuffering = True
                    self._rebuffer_waited = 0
                if self._consecutive_underruns in {5, 50}:
                    logger.debug(
                        "FFmpeg PCM buffer underrun; injecting silence frame (%d/%d)",
                        self._consecutive_underruns,
                        _PCM_UNDERRUN_LIMIT,
                    )
                return _SILENCE_FRAME
            wait_timeout = 0.016
            try:
                frame = self._pcm_queue.get(timeout=wait_timeout)
            except queue.Empty:
                reader = self._pcm_reader_thread
                if reader is None or not reader.is_alive():
                    continue
                if self._consecutive_underruns >= _PCM_UNDERRUN_LIMIT:
                    continue
                continue
            if not frame:
                self._pcm_eof = True
                return b""
            self._consecutive_underruns = 0
            self._rebuffering = False
            self._rebuffer_waited = 0
            self._last_real_frame = frame
            if getattr(self, "_had_recent_underrun", False):
                self._had_recent_underrun = False
                return _fade_in_pcm_head(frame)
            return frame
        self._pcm_eof = True
        return b""

    def read(self) -> bytes:
        frame = self._read_buffered_frame()
        if frame:
            self._pcm_frames_read += 1
            if self._pcm_frames_read % 5 == 1:
                rms, peak_norm = _pcm_frame_levels(frame)
                self._last_rms = rms
                self._last_peak = peak_norm
        else:
            self._last_rms = 0.0
            self._last_peak = 0.0
        if not self._pcm_check_done:
            if not frame:
                self._pcm_check_done = True
                logger.warning(
                    "FFmpeg stream returned EOF before non-silent audio (frames=%d, rc=%s, stderr=%s)",
                    self._pcm_frames_read,
                    self.returncode,
                    self.stderr_summary or "none",
                )
            else:
                peak = _pcm_frame_peak(frame)
                if peak > self._pcm_peak_seen:
                    self._pcm_peak_seen = peak
                if peak > 0:
                    self._pcm_check_done = True
                    logger.info(
                        "FFmpeg PCM audio flowing (frame=%d, peak=%d/32767, bytes=%d)",
                        self._pcm_frames_read,
                        peak,
                        len(frame),
                    )
                elif self._pcm_frames_read in _PCM_SILENCE_WARN_FRAMES:
                    logger.warning(
                        "FFmpeg PCM output is silent after %d frames (%.1fs, stderr=%s)",
                        self._pcm_frames_read,
                        self._pcm_frames_read * 0.02,
                        self.stderr_summary or "none",
                    )
                elif self._pcm_frames_read >= _PCM_CHECK_FRAME_LIMIT:
                    self._pcm_check_done = True
                    logger.warning(
                        "FFmpeg PCM output remained silent after %d frames (%.1fs, stderr=%s)",
                        self._pcm_frames_read,
                        self._pcm_frames_read * 0.02,
                        self.stderr_summary or "none",
                    )
        return frame

    @property
    def pcm_stats(self) -> tuple[int, int]:
        return self._pcm_frames_read, self._pcm_peak_seen

    @property
    def audio_level(self) -> tuple[float, float]:
        return (
            round(float(getattr(self, "_last_rms", 0.0)), 4),
            round(float(getattr(self, "_last_peak", 0.0)), 4),
        )

    @property
    def underrun_count(self) -> int:
        return int(getattr(self, "_underrun_count", 0))

    @property
    def pcm_buffer_stats(self) -> tuple[int, int]:
        return self._pcm_queue.qsize(), int(getattr(self, "_underrun_count", 0))

    @property
    def returncode(self) -> int | None:
        proc: Any = getattr(self, "_process", None)
        if not proc:
            return None
        return cast(int | None, proc.poll())

    @property
    def stderr_summary(self) -> str:
        return self._stderr_buffer.summary()

    def _join_reader_threads(self) -> None:
        current = threading.current_thread()
        for attr in ("_pcm_reader_thread", "_pipe_reader_thread"):
            reader: Any = getattr(self, attr, None)
            if reader is not None and reader.is_alive() and reader is not current:
                with contextlib.suppress(RuntimeError):
                    reader.join(timeout=0.3)

    def _close_process_pipes(self) -> None:
        proc: Any = getattr(self, "_process", None)
        if proc is None:
            return
        for attr in ("stdout", "stderr", "stdin"):
            stream = getattr(proc, attr, None)
            if stream is not None and not getattr(stream, "closed", True):
                with contextlib.suppress(OSError, ValueError):
                    stream.close()

    def terminate_process(self) -> None:
        try:
            self._stop_pcm_signal()
            proc: Any = getattr(self, "_process", None)
            if proc and proc.poll() is None:
                try:
                    proc.terminate()
                    proc.wait(timeout=1.0)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    try:
                        proc.wait(timeout=1.0)
                    except Exception as wait_exc:
                        logger.debug("Wait after FFmpeg kill failed: %s", wait_exc)
                except Exception as exc:
                    logger.debug("Error terminating FFmpeg process: %s", exc)
            self._join_reader_threads()
            self.cleanup()
        finally:
            self._close_process_pipes()
            if getattr(self, "_slot_held", False):
                self._slot_held = False
                _release_ffmpeg_slot()

    def cleanup(self) -> None:
        try:
            self._stop_pcm_signal()
            super().cleanup()
            self._join_reader_threads()
        finally:
            self._close_process_pipes()
            if getattr(self, "_slot_held", False):
                self._slot_held = False
                _release_ffmpeg_slot()
