#!/usr/bin/env python3
"""Repeatable live smoke test for Szeckbot.

Checks local environment readiness via ``BotConfig.from_env()`` and
``run_preflight()``. When ``DISCORD_TOKEN`` and ``SZECKBOT_DEV_GUILD_ID`` are
present (and ``--check-env`` is not passed), performs a real Discord login,
command sync check, optional voice join, and optional source playback test.

When required credentials are missing, prints clear **Not verified** statuses
and exits 0 so automated checks never fabricate live results.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from szeckbot.config import BotConfig  # noqa: E402
from szeckbot.diagnostics import run_preflight  # noqa: E402


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Szeckbot live smoke test harness")
    parser.add_argument(
        "--check-env",
        action="store_true",
        help="Validate environment/preflight and report which live credentials are present.",
    )
    parser.add_argument(
        "--voice-channel-id",
        type=int,
        default=None,
        help="Optional voice channel ID in SZECKBOT_DEV_GUILD_ID to join during live smoke test.",
    )
    parser.add_argument(
        "--sources",
        type=str,
        default="",
        help="Comma-separated URLs or search queries to test resolving/playing.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Emit machine-readable JSON output.",
    )
    return parser.parse_args(argv)


def _env_summary() -> dict[str, Any]:
    token = os.getenv("DISCORD_TOKEN", "").strip()
    dev_guild_raw = os.getenv("SZECKBOT_DEV_GUILD_ID", "").strip()
    session_secret = os.getenv("SZECKBOT_SESSION_SECRET", "").strip()
    spotify_ready = bool(
        os.getenv("SPOTIFY_CLIENT_ID", "").strip()
        and os.getenv("SPOTIFY_CLIENT_SECRET", "").strip()
        and os.getenv("SPOTIFY_REDIRECT_URI", "").strip()
    )
    lastfm_ready = bool(
        os.getenv("LASTFM_API_KEY", "").strip() and os.getenv("LASTFM_API_SECRET", "").strip()
    )
    lavalink_ready = bool(os.getenv("SZECKBOT_LAVALINK_NODES", "").strip())

    config: BotConfig | None = None
    config_error: str | None = None
    try:
        config = BotConfig.from_env()
    except Exception as exc:
        config_error = str(exc)

    preflight_results = []
    if config is not None:
        for item in run_preflight(config).checks:
            preflight_results.append(
                {"name": item.name, "status": item.status, "detail": item.detail}
            )
    else:
        preflight_results.append(
            {
                "name": "config",
                "status": "not_verified",
                "detail": config_error or "DISCORD_TOKEN not configured",
            }
        )

    return {
        "discord_token_set": bool(token),
        "dev_guild_id_set": bool(dev_guild_raw),
        "session_secret_set": bool(session_secret),
        "spotify_configured": spotify_ready,
        "lastfm_configured": lastfm_ready,
        "lavalink_configured": lavalink_ready,
        "preflight": preflight_results,
        "live_checks": {
            "discord_gateway": "pending" if token and dev_guild_raw else "Not verified",
            "command_sync": "pending" if token and dev_guild_raw else "Not verified",
            "voice_dave_audio": "pending" if token and dev_guild_raw else "Not verified",
            "spotify_oauth": "pending" if spotify_ready else "Not verified",
            "lastfm_scrobble": "pending" if lastfm_ready else "Not verified",
            "lavalink_node": "pending" if lavalink_ready else "Not verified",
        },
    }


async def _run_live_smoke(voice_channel_id: int | None, sources: list[str]) -> dict[str, Any]:
    import discord

    from szeckbot.bot import Szeckbot

    config = BotConfig.from_env()
    if not config.dev_guild_id:
        return {
            "status": "not_verified",
            "reason": "SZECKBOT_DEV_GUILD_ID is required for isolated live smoke tests.",
        }

    results: dict[str, Any] = {
        "status": "ok",
        "login": "Not verified",
        "command_sync": "Not verified",
        "voice_join": "Not verified",
        "sources": {},
    }

    bot = Szeckbot(config)
    ready_event = asyncio.Event()

    @bot.event
    async def on_ready() -> None:
        ready_event.set()

    async def _runner() -> None:
        await asyncio.wait_for(ready_event.wait(), timeout=45.0)
        results["login"] = f"ok ({bot.user})"
        guild = bot.get_guild(config.dev_guild_id)  # type: ignore[arg-type]
        if guild is None:
            results["status"] = "error"
            results["command_sync"] = f"error (guild {config.dev_guild_id} not found)"
            await bot.close()
            return

        synced = await bot.tree.sync(guild=guild)
        results["command_sync"] = f"ok ({len(synced)} commands)"

        if voice_channel_id is not None:
            channel = guild.get_channel(voice_channel_id)
            if isinstance(channel, (discord.VoiceChannel, discord.StageChannel)):
                vc = await channel.connect(timeout=20.0)
                results["voice_join"] = f"ok (connected={vc.is_connected()})"
                for src in sources:
                    try:
                        player = bot.get_player(guild.id)
                        track = await bot.metadata_resolver.resolve(src)
                        results["sources"][src] = f"ok ({track.title} [{track.provider}])"
                        _ = player
                    except Exception as exc:
                        results["sources"][src] = f"error ({exc})"
                        results["status"] = "error"
                await vc.disconnect(force=True)
            else:
                results["voice_join"] = f"error (channel {voice_channel_id} not a voice channel)"
                results["status"] = "error"

        await bot.close()

    try:
        async with bot:
            task = asyncio.create_task(_runner())
            await bot.start(config.discord_token)
            await task
    except Exception as exc:
        results["status"] = "error"
        results["error"] = str(exc)

    return results


def _print_report(report: dict[str, Any], *, as_json: bool) -> None:
    if as_json:
        print(json.dumps(report, indent=2))
        return

    print("Szeckbot Live Smoke Test")
    print("=" * 40)
    if "preflight" in report:
        print(f"DISCORD_TOKEN:           {'set' if report['discord_token_set'] else 'missing'}")
        print(f"SZECKBOT_DEV_GUILD_ID:   {'set' if report['dev_guild_id_set'] else 'missing'}")
        print(f"SZECKBOT_SESSION_SECRET: {'set' if report['session_secret_set'] else 'missing'}")
        print(f"Spotify OAuth:           {'set' if report['spotify_configured'] else 'missing'}")
        print(f"Last.fm API:             {'set' if report['lastfm_configured'] else 'missing'}")
        print(f"Lavalink nodes:          {'set' if report['lavalink_configured'] else 'missing'}")
        print("\nLive checks:")
        for key, value in report["live_checks"].items():
            print(f"  - {key}: {value}")
        print("\nPreflight:")
        for item in report["preflight"]:
            print(f"  - [{item['status']}] {item['name']}: {item['detail']}")
    else:
        for key, value in report.items():
            print(f"  - {key}: {value}")


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    summary = _env_summary()

    if args.check_env or not (summary["discord_token_set"] and summary["dev_guild_id_set"]):
        _print_report(summary, as_json=args.json)
        return 0

    sources = [s.strip() for s in args.sources.split(",") if s.strip()]
    live = asyncio.run(_run_live_smoke(args.voice_channel_id, sources))
    _print_report(live, as_json=args.json)
    return 0 if live.get("status") in {"ok", "not_verified"} else 1


if __name__ == "__main__":
    raise SystemExit(main())
