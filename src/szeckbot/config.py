"""Environment-driven configuration for Szeckbot."""

from __future__ import annotations

import os
import tempfile
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

from szeckbot import __version__

DEFAULT_USER_AGENT = f"Szeckbot/{__version__} (https://github.com/qylen/szeckbot)"
DEFAULT_REPO_URL = "https://github.com/qylen/szeckbot"


def _parse_bool(value: str | None, default: bool) -> bool:
    if value is None or value == "":
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _parse_optional_int(value: str | None, name: str) -> int | None:
    if value is None or not value.strip():
        return None
    try:
        parsed = int(value.strip())
    except ValueError as exc:
        raise ValueError(f"{name} must be an integer, got {value!r}") from exc
    if parsed <= 0:
        raise ValueError(f"{name} must be a positive integer, got {parsed}")
    return parsed


@dataclass(frozen=True, slots=True)
class BotConfig:
    """Immutable runtime configuration loaded from environment variables."""

    discord_token: str
    dev_guild_id: int | None
    db_path: Path
    log_level: str
    log_dir: Path | None
    health_file: Path
    user_agent: str
    sponsorblock_enabled: bool
    version: str = __version__
    repo_url: str = DEFAULT_REPO_URL

    @classmethod
    def from_env(cls, *, load_dotenv_file: bool = True) -> BotConfig:
        """Load configuration from environment variables and optional .env file."""
        if load_dotenv_file:
            load_dotenv(override=False)

        token = os.getenv("DISCORD_TOKEN", "").strip()
        dev_guild_id = _parse_optional_int(
            os.getenv("SZECKBOT_DEV_GUILD_ID"),
            "SZECKBOT_DEV_GUILD_ID",
        )
        db_path = Path(os.getenv("SZECKBOT_DB_PATH", "./data/szeckbot.db")).expanduser()
        log_level = os.getenv("SZECKBOT_LOG_LEVEL", "INFO").strip().upper() or "INFO"
        raw_log_dir = os.getenv("SZECKBOT_LOG_DIR", "./logs").strip()
        log_dir = Path(raw_log_dir).expanduser() if raw_log_dir else None
        default_health = str(Path(tempfile.gettempdir()) / "szeckbot.health")
        health_file = Path(os.getenv("SZECKBOT_HEALTH_FILE", default_health)).expanduser()
        user_agent = os.getenv("SZECKBOT_USER_AGENT", DEFAULT_USER_AGENT).strip()
        if not user_agent:
            user_agent = DEFAULT_USER_AGENT
        sponsorblock_enabled = _parse_bool(os.getenv("SZECKBOT_SPONSORBLOCK_ENABLED"), True)

        return cls(
            discord_token=token,
            dev_guild_id=dev_guild_id,
            db_path=db_path,
            log_level=log_level,
            log_dir=log_dir,
            health_file=health_file,
            user_agent=user_agent,
            sponsorblock_enabled=sponsorblock_enabled,
        )
