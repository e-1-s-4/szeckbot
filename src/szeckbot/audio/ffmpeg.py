"""FFmpeg options builder, global process cap, and managed subprocess audio source."""

from __future__ import annotations

import logging
import shutil
import subprocess
import threading
from collections import deque
from typing import Any, cast

import discord

from szeckbot.audio.filters import FilterProfile, build_ffmpeg_filtergraph
from szeckbot.security.ssrf import sanitize_header_value

logger = logging.getLogger(__name__)

_FFMPEG_CAP_LOCK = threading.Lock()
_FFMPEG_CAP = 32
_ACTIVE_FFMPEG = 0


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


def build_ffmpeg_options(
    stream_url: str,
    *,
    start_seconds: float = 0.0,
    filter_profile: FilterProfile | None = None,
    http_headers: dict[str, str] | None = None,
    fade_in_seconds: float = 0.0,
) -> dict[str, str]:
    """Build fast-startup FFmpeg before_options and options safely."""
    before_parts: list[str] = []

    if stream_url.startswith(("http://", "https://")):
        before_parts.append("-reconnect 1 -reconnect_streamed 1 -reconnect_delay_max 5")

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

    if start_seconds > 0.1:
        before_parts.append(f"-ss {start_seconds:.3f}")

    option_parts: list[str] = ["-vn"]
    effective_fade = fade_in_seconds if start_seconds <= 0.1 else 0.0
    if filter_profile is not None:
        filtergraph = build_ffmpeg_filtergraph(filter_profile, fade_in_seconds=effective_fade)
        if filtergraph:
            option_parts.append(f'-af "{filtergraph}"')
    elif effective_fade > 0.05:
        filtergraph = build_ffmpeg_filtergraph(FilterProfile(), fade_in_seconds=effective_fade)
        if filtergraph:
            option_parts.append(f'-af "{filtergraph}"')

    return {
        "before_options": " ".join(before_parts),
        "options": " ".join(option_parts),
    }


class ManagedFFmpegAudio(discord.FFmpegPCMAudio):
    """FFmpegPCMAudio wrapper guaranteeing explicit cleanup, global cap, and stderr capture."""

    def __init__(
        self,
        source: str,
        *,
        before_options: str = "",
        options: str = "-vn",
        executable: str = "ffmpeg",
    ) -> None:
        self._stderr_tail: deque[str] = deque(maxlen=12)
        self._stderr_thread: threading.Thread | None = None
        self._slot_held = False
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
                stderr=cast(Any, subprocess.PIPE),
            )
        except Exception:
            if self._slot_held:
                self._slot_held = False
                _release_ffmpeg_slot()
            raise
        proc: Any = getattr(self, "_process", None)
        if proc is not None and getattr(proc, "stderr", None) is not None:
            self._stderr_thread = threading.Thread(
                target=self._drain_stderr,
                args=(proc.stderr,),
                name="szeckbot-ffmpeg-stderr",
                daemon=True,
            )
            self._stderr_thread.start()

    def _drain_stderr(self, pipe: Any) -> None:
        try:
            for raw_line in iter(pipe.readline, b""):
                if isinstance(raw_line, bytes):
                    text = raw_line.decode("utf-8", errors="replace").strip()
                else:
                    text = str(raw_line).strip()
                if text:
                    self._stderr_tail.append(text[:300])
        except Exception:
            return

    @property
    def returncode(self) -> int | None:
        proc: Any = getattr(self, "_process", None)
        if proc is None:
            return None
        return cast(int | None, proc.poll())

    @property
    def stderr_summary(self) -> str:
        if not self._stderr_tail:
            return ""
        return " | ".join(list(self._stderr_tail)[-3:])

    def terminate_process(self) -> None:
        try:
            proc: Any = getattr(self, "_process", None)
            if proc is not None and proc.poll() is None:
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
            if self._stderr_thread is not None and self._stderr_thread.is_alive():
                self._stderr_thread.join(timeout=0.3)
            self.cleanup()
        finally:
            if self._slot_held:
                self._slot_held = False
                _release_ffmpeg_slot()

    def cleanup(self) -> None:
        try:
            super().cleanup()
        finally:
            if self._slot_held:
                self._slot_held = False
                _release_ffmpeg_slot()
