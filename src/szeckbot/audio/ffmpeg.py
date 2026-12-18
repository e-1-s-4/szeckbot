"""FFmpeg options builder and managed subprocess audio source."""

from __future__ import annotations

import logging
import subprocess
from typing import Any, cast

import discord

from szeckbot.audio.filters import FilterProfile, build_ffmpeg_filtergraph

logger = logging.getLogger(__name__)


def build_ffmpeg_options(
    stream_url: str,
    *,
    start_seconds: float = 0.0,
    filter_profile: FilterProfile | None = None,
    http_headers: dict[str, str] | None = None,
) -> dict[str, str]:
    """Build fast-startup FFmpeg before_options and options safely."""
    before_parts: list[str] = []

    if stream_url.startswith(("http://", "https://")):
        before_parts.append("-reconnect 1 -reconnect_streamed 1 -reconnect_delay_max 5")

    if http_headers:
        safe_pairs: list[str] = []
        for k, v in http_headers.items():
            clean_k = k.replace("\r", "").replace("\n", "").strip()
            clean_v = v.replace("\r", "").replace("\n", "").strip()
            if clean_k and clean_v and clean_k.lower() in {"user-agent", "referer", "origin"}:
                safe_pairs.append(f"{clean_k}: {clean_v}")
        if safe_pairs:
            header_blob = "\\r\\n".join(safe_pairs) + "\\r\\n"
            before_parts.append(f'-headers "{header_blob}"')

    if start_seconds > 0.1:
        before_parts.append(f"-ss {start_seconds:.3f}")

    option_parts: list[str] = ["-vn"]
    if filter_profile is not None:
        filtergraph = build_ffmpeg_filtergraph(filter_profile)
        if filtergraph:
            option_parts.append(f'-af "{filtergraph}"')

    return {
        "before_options": " ".join(before_parts),
        "options": " ".join(option_parts),
    }


class ManagedFFmpegAudio(discord.FFmpegPCMAudio):
    """FFmpegPCMAudio wrapper guaranteeing explicit subprocess termination on cleanup."""

    def __init__(
        self,
        source: str,
        *,
        before_options: str = "",
        options: str = "-vn",
        executable: str = "ffmpeg",
    ) -> None:
        super().__init__(
            source,
            executable=executable,
            before_options=before_options or None,
            options=options,
            stderr=cast(Any, subprocess.DEVNULL),
        )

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
        self.cleanup()
