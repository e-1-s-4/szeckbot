"""Structured contextual logging setup with secret redaction."""

from __future__ import annotations

import logging
import sys
from collections.abc import Iterable
from logging.handlers import RotatingFileHandler
from pathlib import Path

from szeckbot.security.redaction import TokenRedactingFilter


class ContextFormatter(logging.Formatter):
    """Formats structured context fields alongside standard log fields."""

    def format(self, record: logging.LogRecord) -> str:
        context_parts: list[str] = []
        for field in ("guild_id", "channel_id", "user_id", "track_id", "event"):
            value = getattr(record, field, None)
            if value is not None:
                context_parts.append(f"{field}={value}")
        suffix = f" [{' '.join(context_parts)}]" if context_parts else ""
        base = super().format(record)
        return f"{base}{suffix}"


def configure_logging(
    *,
    level: str = "INFO",
    log_dir: Path | None = None,
    secrets: Iterable[str] = (),
) -> TokenRedactingFilter:
    """Configure root and szeckbot loggers with stdout + optional rotating file handlers."""
    numeric_level = getattr(logging, level.upper(), logging.INFO)
    redacting_filter = TokenRedactingFilter(secrets=secrets)

    formatter = ContextFormatter(
        fmt="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    root_logger = logging.getLogger()
    root_logger.handlers.clear()
    root_logger.setLevel(numeric_level)

    stream_handler = logging.StreamHandler(sys.stdout)
    stream_handler.setLevel(numeric_level)
    stream_handler.setFormatter(formatter)
    stream_handler.addFilter(redacting_filter)
    root_logger.addHandler(stream_handler)

    if log_dir is not None:
        try:
            log_dir.mkdir(parents=True, exist_ok=True)
            file_handler = RotatingFileHandler(
                log_dir / "szeckbot.log",
                maxBytes=5 * 1024 * 1024,
                backupCount=5,
                encoding="utf-8",
            )
            file_handler.setLevel(numeric_level)
            file_handler.setFormatter(formatter)
            file_handler.addFilter(redacting_filter)
            root_logger.addHandler(file_handler)
        except OSError as exc:
            root_logger.warning("Could not initialize file logging in %s: %s", log_dir, exc)

    # Reduce noise from third-party libraries
    logging.getLogger("discord.http").setLevel(logging.WARNING)
    logging.getLogger("discord.gateway").setLevel(logging.INFO)
    logging.getLogger("aiosqlite").setLevel(logging.WARNING)

    return redacting_filter
