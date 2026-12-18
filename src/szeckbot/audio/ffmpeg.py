"""FFmpeg options builder and managed subprocess audio source."""

from __future__ import annotations

import logging
import subprocess
import threading
from collections import deque
from typing import Any, cast

import discord

from szeckbot.audio.filters import FilterProfile, build_ffmpeg_filtergraph
from szeckbot.security.ssrf import sanitize_header_value

logger = logging.getLogger(__name__)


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
            header_blob = "\\r\\n".join(safe_pairs) + "\\r\\n"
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
    """FFmpegPCMAudio wrapper guaranteeing explicit cleanup and bounded stderr diagnostics."""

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
        super().__init__(
            source,
            executable=executable,
            before_options=before_options or None,
            options=options,
            stderr=cast(Any, subprocess.PIPE),
        )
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
