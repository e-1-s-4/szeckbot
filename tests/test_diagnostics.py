"""Tests for startup preflight diagnostics and operational metrics."""

from __future__ import annotations

from pathlib import Path

import pytest

from szeckbot.config import BotConfig
from szeckbot.diagnostics import OperationalMetrics, check_davey_support, run_preflight


def test_davey_and_pynacl_importable() -> None:
    ok, detail = check_davey_support()
    assert ok is True
    assert "davey" in detail.lower()


def test_preflight_requires_token_when_enabled(tmp_path: Path) -> None:
    cfg = BotConfig(
        discord_token="",
        dev_guild_id=None,
        db_path=tmp_path / "db.sqlite",
        log_level="INFO",
        log_dir=None,
        health_file=tmp_path / "health",
        user_agent="Szeckbot/2.0.0",
        sponsorblock_enabled=True,
    )
    report = run_preflight(cfg, require_token=True)
    assert report.ok is False
    token_check = next(c for c in report.checks if c.name == "discord_token")
    assert token_check.status == "fail"


def test_preflight_passes_without_token_when_optional(bot_config: BotConfig) -> None:
    report = run_preflight(bot_config, require_token=False)
    # ffmpeg, libopus, davey, and sqlite_storage are all present in container & CI
    required_failures = [c for c in report.checks if c.required and c.status == "fail"]
    assert required_failures == []
    assert "Szeckbot Preflight Diagnostics" in report.format_summary()


def test_preflight_detects_unwritable_db_dir(tmp_path: Path) -> None:
    blocking_file = tmp_path / "not_a_dir"
    blocking_file.write_text("x", encoding="utf-8")
    cfg = BotConfig(
        discord_token="dummy",
        dev_guild_id=None,
        db_path=blocking_file / "szeckbot.db",
        log_level="INFO",
        log_dir=None,
        health_file=tmp_path / "health",
        user_agent="Szeckbot/2.0.0",
        sponsorblock_enabled=True,
    )
    report = run_preflight(cfg, require_token=True)
    db_check = next(c for c in report.checks if c.name == "sqlite_storage")
    assert db_check.status == "fail"
    assert report.ok is False


def test_operational_metrics_tracking() -> None:
    metrics = OperationalMetrics()
    metrics.record_db_latency(2.0)
    metrics.record_db_latency(6.0)
    assert metrics.last_db_latency_ms == pytest.approx(6.0)
    assert metrics.avg_db_latency_ms == pytest.approx(4.0)

    metrics.cache_hits = 3
    metrics.cache_misses = 1
    assert metrics.cache_hit_rate == pytest.approx(0.75)
