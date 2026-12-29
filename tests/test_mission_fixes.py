"""Regression tests for P0/P1 mission fixes: disk cache integrity, ducking wiring,
album-art accent caching, SafeIPResolver factory, online token check, and web console config."""

from __future__ import annotations

import io
import json
import urllib.error
from pathlib import Path
from unittest.mock import patch

import pytest

from szeckbot.audio.disk_cache import DiskAudioCache
from szeckbot.audio.ducking import VoiceDuckingController, supports_dave_voice_receive
from szeckbot.config import BotConfig
from szeckbot.diagnostics import check_discord_token_online
from szeckbot.ui.player_card import (
    _ACCENT_CACHE,
    DEFAULT_ACCENT_COLOR,
    get_cached_accent_color,
    populate_accent_color,
)


def test_disk_cache_integrity_evicts_corrupted_entry(tmp_path: Path) -> None:
    cache = DiskAudioCache(tmp_path / "audio-cache", max_bytes=1024 * 1024)
    stored = cache.put_bytes("track:youtube:abc", b"valid-audio-bytes", suffix=".opus")
    assert stored is not None and stored.is_file()
    assert cache.get("track:youtube:abc", suffix=".opus") == stored

    # Corrupt file bytes after storage; SHA-256 verification must evict and return None.
    stored.write_bytes(b"corrupted-data")
    assert cache.get("track:youtube:abc", suffix=".opus") is None
    assert not stored.exists()


def test_voice_ducking_helper_returns_bool() -> None:
    ctrl = VoiceDuckingController(enabled=True, duck_pct=25, hold_seconds=0.5)
    assert ctrl.update_speakers(1, now=1.0) == 1.0
    assert ctrl.update_speakers(1, now=1.2) == 0.25
    assert isinstance(supports_dave_voice_receive(), bool)


def test_bot_config_parses_web_console_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SZECKBOT_WEB_DIST", "/opt/szeckbot/web")
    monkeypatch.setenv("SZECKBOT_WEB_HOST", "0.0.0.0")
    monkeypatch.setenv("SZECKBOT_WEB_PORT", "3010")
    monkeypatch.setenv("SZECKBOT_WEB_ENABLED", "true")
    cfg = BotConfig.from_env(load_dotenv_file=False)
    assert cfg.web_dist == Path("/opt/szeckbot/web")
    assert cfg.web_host == "0.0.0.0"
    assert cfg.web_port == 3010
    assert cfg.web_enabled is True


@pytest.mark.asyncio
async def test_populate_accent_color_caches_dominant_tint() -> None:
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (16, 16), (220, 40, 80)).save(buf, format="PNG")
    url = "https://cdn.example.com/album-test-mission.png"
    _ACCENT_CACHE.pop(url, None)

    with patch(
        "szeckbot.security.ssrf.safe_fetch_bytes",
        return_value=(200, {"Content-Type": "image/png"}, buf.getvalue()),
    ):
        color = await populate_accent_color(object(), url)
    assert color is not None and color != DEFAULT_ACCENT_COLOR
    assert get_cached_accent_color(url) == color


def test_check_discord_token_online_rejects_unauthorized() -> None:
    err = urllib.error.HTTPError(
        url="https://discord.com/api/v10/users/@me",
        code=401,
        msg="Unauthorized",
        hdrs=None,  # type: ignore[arg-type]
        fp=io.BytesIO(json.dumps({"message": "401: Unauthorized"}).encode()),
    )
    with patch("urllib.request.urlopen", side_effect=err):
        checks = check_discord_token_online("fake-token")
    assert len(checks) == 1
    assert checks[0].status == "fail"
    assert "401" in checks[0].detail
