"""CLI entrypoint for Szeckbot."""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import logging
import signal
import sys

import discord

from szeckbot.bot import Szeckbot
from szeckbot.config import BotConfig
from szeckbot.diagnostics import run_preflight
from szeckbot.logging_setup import configure_logging


async def _run_bot(config: BotConfig) -> None:
    bot = Szeckbot(config)
    loop = asyncio.get_running_loop()
    stop_event = asyncio.Event()

    def _signal_handler(sig_name: str) -> None:
        logging.getLogger(__name__).info("Received %s, initiating graceful shutdown", sig_name)
        stop_event.set()

    for sig in (signal.SIGINT, signal.SIGTERM):
        with contextlib.suppress(NotImplementedError):
            loop.add_signal_handler(sig, _signal_handler, sig.name)

    async def _watch_stop() -> None:
        await stop_event.wait()
        await bot.close()

    watcher = asyncio.create_task(_watch_stop())
    try:
        async with bot:
            await bot.start(config.discord_token, reconnect=True)
    finally:
        stop_event.set()
        if not watcher.done():
            watcher.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await watcher


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="szeckbot", description="Szeckbot Discord music bot")
    parser.add_argument(
        "--check",
        action="store_true",
        help="Run startup preflight diagnostics (FFmpeg, libopus, davey, Deno, SQLite) and exit.",
    )
    args = parser.parse_args(argv)

    config = BotConfig.from_env()
    configure_logging(
        level=config.log_level,
        log_dir=config.log_dir,
        secrets=[config.discord_token],
    )
    logger = logging.getLogger(__name__)

    report = run_preflight(config, require_token=not args.check)
    print(report.format_summary())

    if args.check:
        return 0 if report.ok else 1

    if not report.ok:
        logger.critical("Startup preflight failed. Fix the [FAIL] checks above and retry.")
        return 1

    if report.has_warnings:
        logger.warning("Preflight completed with warnings; some features may run in degraded mode.")

    try:
        asyncio.run(_run_bot(config))
    except KeyboardInterrupt:
        logger.info("Interrupted by user.")
    except discord.PrivilegedIntentsRequired as exc:
        logger.critical(
            "Discord rejected the gateway connection (shard %s): Szeckbot requested the privileged "
            "Message Content intent because SZECKBOT_MESSAGE_CONTENT_INTENT is enabled, but the intent "
            "is not enabled for this application. Either enable 'Message Content Intent' in the Discord "
            "Developer Portal (Bot -> Privileged Gateway Intents) or set "
            "SZECKBOT_MESSAGE_CONTENT_INTENT=false and leave dedicated request channels disabled. "
            "Details: %s",
            getattr(exc, "shard_id", None),
            exc,
        )
        return 2
    except Exception as exc:
        logger.critical("Fatal error running Szeckbot: %s", exc, exc_info=exc)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
