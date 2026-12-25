"""Regression tests for Phase 1 platform/configuration fixes."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_compose_starts_without_lavalink_settings() -> None:
    compose = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    assert "LAVALINK_SERVER_PASSWORD:?" not in compose
    assert "LAVALINK_SERVER_PASSWORD:-" in compose
    assert "entrypoint.sh" in compose


def test_ci_validates_docker_compose_config() -> None:
    ci = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    assert "docker compose config" in ci


def test_lavalink_entrypoint_rejects_missing_and_default_password(tmp_path: Path) -> None:
    script = ROOT / "lavalink" / "entrypoint.sh"
    assert script.is_file()
    base_env = {
        "PATH": os.environ.get("PATH", ""),
        "LAVALINK_SERVER_PASSWORD": "",
        "YT_CIPHER_PASSWORD": "cipher-secret",
    }
    missing = subprocess.run(
        ["sh", str(script)], env=base_env, capture_output=True, text=True, check=False
    )
    assert missing.returncode != 0
    assert "LAVALINK_SERVER_PASSWORD" in (missing.stderr + missing.stdout)

    default_pw = subprocess.run(
        ["sh", str(script)],
        env={**base_env, "LAVALINK_SERVER_PASSWORD": "youshallnotpass"},
        capture_output=True,
        text=True,
        check=False,
    )
    assert default_pw.returncode != 0
    assert "youshallnotpass" in (default_pw.stderr + default_pw.stdout)

    missing_cipher = subprocess.run(
        ["sh", str(script)],
        env={
            **base_env,
            "LAVALINK_SERVER_PASSWORD": "strong-lavalink-password",
            "YT_CIPHER_PASSWORD": "",
        },
        capture_output=True,
        text=True,
        check=False,
    )
    assert missing_cipher.returncode != 0
    assert "YT_CIPHER_PASSWORD" in (missing_cipher.stderr + missing_cipher.stdout)

    # A valid configuration must reach `java -jar Lavalink.jar`.
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    fake_java = fake_bin / "java"
    fake_java.write_text("#!/bin/sh\necho \"JAVA:$*\"\n", encoding="utf-8")
    fake_java.chmod(0o755)
    ok = subprocess.run(
        ["sh", str(script)],
        env={
            "PATH": f"{fake_bin}:{os.environ.get('PATH', '')}",
            "LAVALINK_SERVER_PASSWORD": "strong-lavalink-password",
            "YT_CIPHER_PASSWORD": "cipher-secret",
        },
        capture_output=True,
        text=True,
        check=False,
    )
    assert ok.returncode == 0, ok.stderr
    assert "JAVA:-jar Lavalink.jar" in ok.stdout
