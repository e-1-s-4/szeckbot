"""Regression tests for Phase 1 platform/configuration fixes."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _run_entrypoint(script: Path, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603
        ["/bin/sh", str(script)],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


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
    missing = _run_entrypoint(script, base_env)
    assert missing.returncode != 0
    assert "LAVALINK_SERVER_PASSWORD" in (missing.stderr + missing.stdout)

    default_pw = _run_entrypoint(
        script, {**base_env, "LAVALINK_SERVER_PASSWORD": "youshallnotpass"}
    )
    assert default_pw.returncode != 0
    assert "youshallnotpass" in (default_pw.stderr + default_pw.stdout)

    missing_cipher = _run_entrypoint(
        script,
        {
            **base_env,
            "LAVALINK_SERVER_PASSWORD": "strong-lavalink-password",
            "YT_CIPHER_PASSWORD": "",
        },
    )
    assert missing_cipher.returncode != 0
    assert "YT_CIPHER_PASSWORD" in (missing_cipher.stderr + missing_cipher.stdout)

    # A valid configuration must reach `java -jar Lavalink.jar`.
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    fake_java = fake_bin / "java"
    fake_java.write_text('#!/bin/sh\necho "JAVA:$*"\n', encoding="utf-8")
    fake_java.chmod(0o755)
    ok = _run_entrypoint(
        script,
        {
            "PATH": f"{fake_bin}:{os.environ.get('PATH', '')}",
            "LAVALINK_SERVER_PASSWORD": "strong-lavalink-password",
            "YT_CIPHER_PASSWORD": "cipher-secret",
        },
    )
    assert ok.returncode == 0, ok.stderr
    assert "JAVA:-jar Lavalink.jar" in ok.stdout


async def test_message_content_intent_is_configurable(monkeypatch, bot_config) -> None:
    from dataclasses import replace

    from szeckbot.bot import Szeckbot
    from szeckbot.config import BotConfig

    monkeypatch.delenv("SZECKBOT_MESSAGE_CONTENT_INTENT", raising=False)
    assert BotConfig.from_env(load_dotenv_file=False).message_content_intent is False
    monkeypatch.setenv("SZECKBOT_MESSAGE_CONTENT_INTENT", "true")
    assert BotConfig.from_env(load_dotenv_file=False).message_content_intent is True

    bot = Szeckbot(replace(bot_config, message_content_intent=False))
    assert bot.intents.message_content is False
    bot_on = Szeckbot(replace(bot_config, message_content_intent=True))
    assert bot_on.intents.message_content is True


def test_main_reports_privileged_intents_required(monkeypatch, bot_config, caplog) -> None:
    import logging
    from dataclasses import replace

    import discord

    import szeckbot.__main__ as main_mod

    cfg = replace(bot_config, message_content_intent=True)

    class _Report:
        ok = True
        has_warnings = False

        def format_summary(self) -> str:
            return ""

    async def _raise_privileged(_cfg) -> None:
        raise discord.PrivilegedIntentsRequired(0)

    monkeypatch.setattr(main_mod.BotConfig, "from_env", lambda: cfg)
    monkeypatch.setattr(main_mod, "run_preflight", lambda *a, **k: _Report())
    monkeypatch.setattr(main_mod, "_run_bot", _raise_privileged)
    monkeypatch.setattr(main_mod, "configure_logging", lambda **k: None)
    with caplog.at_level(logging.CRITICAL):
        rc = main_mod.main([])
    assert rc == 2
    text = caplog.text
    assert "Message Content Intent" in text
    assert "SZECKBOT_MESSAGE_CONTENT_INTENT" in text


def _fake_member(guild_obj):
    import discord

    class _Member(discord.Member):
        def __init__(self) -> None:
            self._uid = 1
            self._guild = guild_obj

        @property
        def id(self) -> int:
            return self._uid

        @property
        def guild(self):
            return self._guild

        @property
        def guild_permissions(self):
            from types import SimpleNamespace

            return SimpleNamespace(administrator=True, manage_guild=True)

        @property
        def roles(self):
            return []

    return _Member()


async def test_request_channel_refuses_without_message_content_intent() -> None:
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    import discord

    from szeckbot.cogs.settings import SettingsCog

    class _Response:
        def __init__(self) -> None:
            self.sent: list[tuple[object, bool]] = []

        async def send_message(self, *, embed=None, ephemeral=False, **kwargs) -> None:
            self.sent.append((embed, ephemeral))

    class _Followup:
        def __init__(self) -> None:
            self.sent: list[tuple[object, bool]] = []

        async def send(self, *, embed=None, ephemeral=False, **kwargs) -> None:
            self.sent.append((embed, ephemeral))

    guild = SimpleNamespace(id=42, name="Guild")
    user = _fake_member(guild)
    channel = SimpleNamespace(id=99, mention="<#99>")
    bot = SimpleNamespace(
        intents=discord.Intents.none(),
        settings_repo=SimpleNamespace(
            update_settings=AsyncMock(), set_now_playing_message=AsyncMock()
        ),
        ensure_request_channel_panel=AsyncMock(),
    )
    cog = SettingsCog(bot)  # type: ignore[arg-type]

    response = _Response()
    interaction = SimpleNamespace(
        guild=guild,
        user=user,
        response=response,
        followup=_Followup(),
    )
    await cog.request_channel_cmd.callback(cog, interaction, channel)  # type: ignore[arg-type]
    assert len(response.sent) == 1
    embed, ephemeral = response.sent[0]
    assert ephemeral is True
    assert "Message Content Intent" in embed.description
    assert "SZECKBOT_MESSAGE_CONTENT_INTENT" in embed.description
    assert bot.settings_repo.update_settings.await_count == 0

    # With the intent enabled, the same command configures the channel.
    bot.intents.message_content = True
    response2 = _Response()
    deferred: list[bool] = []

    async def _defer() -> None:
        deferred.append(True)

    response2.defer = _defer  # type: ignore[attr-defined]
    interaction2 = SimpleNamespace(
        guild=guild,
        user=user,
        response=response2,
        followup=_Followup(),
    )
    await cog.request_channel_cmd.callback(cog, interaction2, channel)  # type: ignore[arg-type]
    assert deferred == [True]
    assert bot.settings_repo.update_settings.await_count == 1
    assert bot.ensure_request_channel_panel.await_count == 1
    assert len(interaction2.followup.sent) == 1


def test_frontend_uses_npm_lockfile_clean_metadata_and_no_unused_deps() -> None:
    import json

    assert not (ROOT / "bun.lock").exists()
    assert (ROOT / "package-lock.json").is_file()
    pkg = json.loads((ROOT / "package.json").read_text(encoding="utf-8"))
    assert pkg["name"] == "szeckbot"
    deps = pkg.get("dependencies", {})
    dev_deps = pkg.get("devDependencies", {})
    for unused in ("@google/genai", "@hookform/resolvers"):
        assert unused not in deps
    assert "firebase-tools" not in dev_deps
    lock = json.loads((ROOT / "package-lock.json").read_text(encoding="utf-8"))
    assert lock["name"] == "szeckbot"
    assert lock["packages"][""]["name"] == "szeckbot"

    ci = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    assert "bun " not in ci
    assert "npm ci" in ci
    assert "Skipping npm audit" not in ci
    assert "npm audit --omit=dev --audit-level=high" in ci


def test_frontend_fonts_are_self_hosted() -> None:
    layout = (ROOT / "app" / "layout.tsx").read_text(encoding="utf-8")
    assert "next/font/google" not in layout
    assert "next/font/local" in layout
    for name in ("plus-jakarta-sans-latin.woff2", "jetbrains-mono-latin.woff2"):
        font = ROOT / "app" / "fonts" / name
        assert font.is_file() and font.stat().st_size > 1_000
    assert (ROOT / "app" / "fonts" / "OFL-PlusJakartaSans.txt").is_file()
    assert (ROOT / "app" / "fonts" / "OFL-JetBrainsMono.txt").is_file()
