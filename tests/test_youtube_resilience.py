"""Offline unit tests for v2.7.0 YouTube resilience helpers and updater."""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from szeckbot.config import BotConfig
from szeckbot.providers.ytdlp_updater import (
    YtDlpUpdater,
    parse_sha256sums,
    select_ytdlp_asset_name,
)


def test_select_ytdlp_asset_name() -> None:
    assert select_ytdlp_asset_name("Linux", "x86_64") == "yt-dlp_linux"
    assert select_ytdlp_asset_name("Linux", "aarch64") == "yt-dlp_linux_aarch64"
    assert select_ytdlp_asset_name("Darwin", "arm64") == "yt-dlp_macos"
    assert select_ytdlp_asset_name("Windows", "AMD64") == "yt-dlp.exe"


def test_parse_sha256sums_matches_exact_asset() -> None:
    digest = "a" * 64
    text = f"# comment\n{'b' * 64}  yt-dlp_linux_aarch64\n{digest} *yt-dlp_linux\n"
    assert parse_sha256sums(text, "yt-dlp_linux") == digest
    assert parse_sha256sums(text, "yt-dlp_missing") is None


def test_ytdlp_updater_verified_swap_and_rollback(tmp_path: Path) -> None:
    v1_bytes = b"#!/bin/sh\necho v1\n"
    v2_bytes = b"#!/bin/sh\necho v2\n"
    v1_sha = hashlib.sha256(v1_bytes).hexdigest()
    v2_sha = hashlib.sha256(v2_bytes).hexdigest()

    updater = YtDlpUpdater(tmp_path, enabled=True, interval_hours=24)
    updater.install_verified_bytes(v1_bytes, expected_sha256=v1_sha, version="2026.01.01")
    assert updater.get_status().version == "2026.01.01"

    with pytest.raises(ValueError, match="SHA256 verification failed"):
        updater.install_verified_bytes(v2_bytes, expected_sha256="0" * 64, version="2026.01.02")
    assert updater.get_status().version == "2026.01.01"

    updater.install_verified_bytes(v2_bytes, expected_sha256=v2_sha, version="2026.01.02")
    assert updater.get_status().version == "2026.01.02"
    assert updater.get_status().has_rollback is True

    assert updater.rollback() is True
    assert Path(updater.get_status().binary_path).read_bytes() == v1_bytes


def test_ytdlp_updater_refuses_swap_while_busy(tmp_path: Path) -> None:
    payload = b"#!/bin/sh\necho busy\n"
    sha = hashlib.sha256(payload).hexdigest()
    updater = YtDlpUpdater(tmp_path, is_busy=lambda: True)
    with pytest.raises(RuntimeError, match="Deferring yt-dlp binary swap"):
        updater.install_verified_bytes(payload, expected_sha256=sha, version="2026.02.01")


def test_config_cookies_alias_and_proxy_list(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DISCORD_TOKEN", "dummy-token-value")
    monkeypatch.setenv("SZECKBOT_COOKIES_FILE", "/tmp/new-cookies.txt")
    monkeypatch.setenv("SZECKBOT_YTDLP_COOKIES_FILE", "/tmp/old-cookies.txt")
    monkeypatch.setenv(
        "SZECKBOT_PROXY_URL", "https://proxy1.example:8443, https://proxy2.example:8443"
    )
    monkeypatch.setenv("SZECKBOT_YT_FALLBACK", "false")
    monkeypatch.setenv("SZECKBOT_YTDLP_UPDATE_INTERVAL_HOURS", "12")
    cfg = BotConfig.from_env()
    assert str(cfg.ytdlp_cookies_file) == "/tmp/new-cookies.txt"
    assert cfg.proxy_urls == ("https://proxy1.example:8443", "https://proxy2.example:8443")
    assert cfg.yt_fallback is False
    assert cfg.ytdlp_update_interval_hours == 12


def test_ytdlp_updater_smoke_test_auto_rollback(tmp_path: Path) -> None:
    good_bytes = b"#!/bin/sh\necho 2026.06.09\n"
    bad_bytes = b"#!/bin/sh\nexit 1\n"
    good_sha = hashlib.sha256(good_bytes).hexdigest()
    bad_sha = hashlib.sha256(bad_bytes).hexdigest()

    updater = YtDlpUpdater(tmp_path, enabled=True, interval_hours=24)
    updater.install_verified_bytes(
        good_bytes,
        expected_sha256=good_sha,
        version="2026.06.09",
        run_smoke_test=True,
    )
    assert updater.get_status().version == "2026.06.09"

    with pytest.raises(RuntimeError, match="Post-swap smoke test failed"):
        updater.install_verified_bytes(
            bad_bytes,
            expected_sha256=bad_sha,
            version="2026.06.10",
            run_smoke_test=True,
        )
    assert Path(updater.get_status().binary_path).read_bytes() == good_bytes
    assert updater.get_status().version == "2026.06.09"


def test_detect_ytdlp_js_runtime_prefers_deno_then_node(monkeypatch: pytest.MonkeyPatch) -> None:
    from types import SimpleNamespace

    from szeckbot.providers import ytdlp_provider

    monkeypatch.setattr(
        ytdlp_provider.shutil, "which", lambda name: f"/usr/bin/{name}" if name == "deno" else None
    )
    assert ytdlp_provider.detect_ytdlp_js_runtime() == {"deno": {"path": "/usr/bin/deno"}}

    monkeypatch.setattr(
        ytdlp_provider.shutil, "which", lambda name: f"/usr/bin/{name}" if name == "node" else None
    )
    monkeypatch.setattr(
        ytdlp_provider.subprocess,
        "run",
        lambda *_a, **_kw: SimpleNamespace(stdout="v22.24.0\n", returncode=0),
    )
    assert ytdlp_provider.detect_ytdlp_js_runtime() == {"node": {"path": "/usr/bin/node"}}

    monkeypatch.setattr(
        ytdlp_provider.subprocess,
        "run",
        lambda *_a, **_kw: SimpleNamespace(stdout="v20.11.0\n", returncode=0),
    )
    assert ytdlp_provider.detect_ytdlp_js_runtime() is None
