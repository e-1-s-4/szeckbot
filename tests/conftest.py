"""Shared pytest fixtures for offline Szeckbot testing."""

from __future__ import annotations

from pathlib import Path

import pytest

from szeckbot.config import BotConfig
from szeckbot.db import DatabaseManager


@pytest.fixture
def bot_config(tmp_path: Path) -> BotConfig:
    return BotConfig(
        discord_token="test-token-not-real-1234567890",
        dev_guild_id=None,
        db_path=tmp_path / "szeckbot_test.db",
        log_level="INFO",
        log_dir=None,
        health_file=tmp_path / "szeckbot.health",
        user_agent="Szeckbot/2.0.0-test (https://github.com/e-1-s-4/szeckbot)",
        sponsorblock_enabled=True,
        api_enabled=False,
    )


@pytest.fixture
async def db_manager(tmp_path: Path) -> DatabaseManager:
    db = DatabaseManager(tmp_path / "test_db.sqlite")
    await db.connect()
    try:
        yield db
    finally:
        await db.close()
