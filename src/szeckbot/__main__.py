"""CLI entrypoint for Szeckbot."""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import logging
import os
import shutil
import signal
import sqlite3
import sys
from pathlib import Path

import discord

from szeckbot.bot import Szeckbot
from szeckbot.config import BotConfig
from szeckbot.diagnostics import run_preflight
from szeckbot.logging_setup import configure_logging


def backup_sqlite_db(source: Path, destination: Path) -> Path:
    """Create an atomic WAL-safe online backup of the SQLite database."""
    if not source.exists():
        raise FileNotFoundError(f"Database file not found: {source}")
    destination.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = destination.with_name(f".{destination.name}.tmp-{os.getpid()}")
    try:
        with (
            contextlib.closing(sqlite3.connect(str(source))) as src_conn,
            contextlib.closing(sqlite3.connect(str(tmp_path))) as dst_conn,
        ):
            src_conn.backup(dst_conn)
            check = dst_conn.execute("PRAGMA integrity_check;").fetchone()
            if not check or str(check[0]).lower() != "ok":
                raise RuntimeError(f"Backup integrity check failed: {check}")
        os.replace(tmp_path, destination)
    except Exception:
        with contextlib.suppress(OSError):
            tmp_path.unlink()
        raise
    return destination


def restore_sqlite_db(backup_file: Path, destination: Path) -> Path:
    """Verify and atomically restore a SQLite backup, keeping a .pre-restore.bak copy."""
    if not backup_file.exists():
        raise FileNotFoundError(f"Backup file not found: {backup_file}")
    from urllib.parse import quote as _url_quote

    ro_uri = f"file:{_url_quote(str(backup_file.resolve()), safe='/:')}?mode=ro"
    with contextlib.closing(sqlite3.connect(ro_uri, uri=True)) as check_conn:
        row = check_conn.execute("PRAGMA integrity_check;").fetchone()
        if not row or str(row[0]).lower() != "ok":
            raise ValueError(f"Backup failed integrity_check: {row}")

    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.exists():
        safety_copy = destination.with_name(f"{destination.name}.pre-restore.bak")
        shutil.copy2(destination, safety_copy)

    tmp_path = destination.with_name(f".{destination.name}.restore-{os.getpid()}")
    try:
        with (
            contextlib.closing(sqlite3.connect(str(backup_file))) as src_conn,
            contextlib.closing(sqlite3.connect(str(tmp_path))) as dst_conn,
        ):
            src_conn.backup(dst_conn)
        os.replace(tmp_path, destination)
        for suffix in ("-wal", "-shm"):
            sidecar = destination.with_name(f"{destination.name}{suffix}")
            with contextlib.suppress(OSError):
                sidecar.unlink()
    except Exception:
        with contextlib.suppress(OSError):
            tmp_path.unlink()
        raise
    return destination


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
        "command",
        nargs="?",
        choices=["check-config"],
        help="Optional command alias: 'check-config' runs preflight diagnostics and exits.",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Run startup preflight diagnostics (FFmpeg, libopus, davey, Deno, SQLite, Discord token) and exit.",
    )
    parser.add_argument(
        "--offline",
        action="store_true",
        help="Skip online Discord API token and privileged-intents verification during --check / check-config.",
    )
    parser.add_argument(
        "--backup",
        metavar="PATH",
        help="Create an atomic, verified online backup of the SQLite database to PATH and exit.",
    )
    parser.add_argument(
        "--restore",
        metavar="PATH",
        help="Verify and atomically restore the SQLite database from backup PATH (keeps .pre-restore.bak) and exit.",
    )
    args = parser.parse_args(argv)
    check_only = bool(args.check or args.command == "check-config")

    if args.backup and args.restore:
        parser.error("Use either --backup or --restore, not both.")

    config = BotConfig.from_env()
    configure_logging(
        level=config.log_level,
        log_dir=config.log_dir,
        secrets=[
            config.discord_token,
            config.discord_client_secret,
            config.session_secret,
            config.youtube_po_token,
            *config.worker_tokens,
        ],
    )
    logger = logging.getLogger(__name__)

    if args.backup:
        try:
            out = backup_sqlite_db(config.db_path, Path(args.backup))
            print(f"[OK] Database backup written and verified: {out}")
            return 0
        except Exception as exc:
            logger.error("Database backup failed: %s", exc)
            print(f"[FAIL] Database backup failed: {exc}", file=sys.stderr)
            return 1

    if args.restore:
        try:
            out = restore_sqlite_db(Path(args.restore), config.db_path)
            print(f"[OK] Database restored and verified: {out}")
            return 0
        except Exception as exc:
            logger.error("Database restore failed: %s", exc)
            print(f"[FAIL] Database restore failed: {exc}", file=sys.stderr)
            return 1

    report = run_preflight(
        config,
        require_token=not check_only,
        online=check_only and not args.offline,
    )
    print(report.format_summary())

    if check_only:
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
