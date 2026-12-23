#!/usr/bin/env python3
"""Idempotent Discord Application Emoji uploader for Szeckbot.

Usage:
  python scripts/sync_emojis.py --dry-run
  python scripts/sync_emojis.py
  python scripts/sync_emojis.py --prune --force
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
EMOJI_DIR = REPO_ROOT / "assets" / "emojis"
MANIFEST_PATH = EMOJI_DIR / "manifest.json"
STATE_PATH = EMOJI_DIR / ".synced_hashes.json"


def _load_manifest() -> dict[str, dict[str, object]]:
    if not MANIFEST_PATH.is_file():
        raise FileNotFoundError(
            f"Manifest not found at {MANIFEST_PATH}. Run 'python scripts/build_emojis.py' first."
        )
    data = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    emojis = data.get("emojis")
    if not isinstance(emojis, dict):
        raise ValueError("Invalid emoji manifest format.")
    return emojis


def _load_synced_hashes() -> dict[str, str]:
    if not STATE_PATH.is_file():
        return {}
    try:
        raw = json.loads(STATE_PATH.read_text(encoding="utf-8"))
        return {str(k): str(v) for k, v in raw.items()} if isinstance(raw, dict) else {}
    except Exception:
        return {}


async def sync_emojis(*, dry_run: bool, prune: bool, force: bool) -> int:
    manifest = _load_manifest()
    synced_hashes = _load_synced_hashes()

    if dry_run:
        to_upload = [
            name
            for name, meta in manifest.items()
            if force or synced_hashes.get(name) != str(meta.get("sha256", ""))
        ]
        print(f"[DRY RUN] Manifest contains {len(manifest)} emojis; {len(to_upload)} would upload.")
        for name in to_upload[:20]:
            print(f"  + {name} ({manifest[name]['file']})")
        if len(to_upload) > 20:
            print(f"  ... and {len(to_upload) - 20} more.")
        return 0

    token = os.getenv("DISCORD_TOKEN", "").strip()
    if not token:
        print("DISCORD_TOKEN is required (or pass --dry-run).", file=sys.stderr)
        return 2

    import discord

    intents = discord.Intents.none()
    client = discord.Client(intents=intents)
    exit_code = 0

    async with client:
        await client.login(token)
        existing = {str(e.name): e for e in await client.fetch_application_emojis()}
        print(f"Found {len(existing)} existing application emoji(s).")

        uploaded = 0
        skipped = 0
        for name, meta in manifest.items():
            file_rel = str(meta["file"])
            digest = str(meta["sha256"])
            if not force and name in existing and synced_hashes.get(name) == digest:
                skipped += 1
                continue
            payload = (EMOJI_DIR / file_rel).read_bytes()
            if name in existing and (force or synced_hashes.get(name) != digest):
                await existing[name].delete()
            created = await client.create_application_emoji(name=name, image=payload)
            synced_hashes[name] = digest
            uploaded += 1
            print(f"  Synced {name} -> {created}")
            await asyncio.sleep(0.35)

        pruned = 0
        if prune:
            for name, emoji in list(existing.items()):
                if name.startswith("sz_") and name not in manifest:
                    await emoji.delete()
                    synced_hashes.pop(name, None)
                    pruned += 1
                    print(f"  Pruned obsolete emoji {name}")
                    await asyncio.sleep(0.35)

        STATE_PATH.write_text(json.dumps(synced_hashes, indent=2) + "\n", encoding="utf-8")
        print(f"Done: uploaded={uploaded}, skipped={skipped}, pruned={pruned}.")

    return exit_code


def main() -> int:
    parser = argparse.ArgumentParser(description="Sync Szeckbot Application Emojis to Discord.")
    parser.add_argument(
        "--dry-run", action="store_true", help="Preview changes without calling Discord."
    )
    parser.add_argument(
        "--prune", action="store_true", help="Delete obsolete sz_* emojis not in manifest."
    )
    parser.add_argument(
        "--force", action="store_true", help="Re-upload emojis even if SHA-256 hash matches."
    )
    args = parser.parse_args()
    return asyncio.run(sync_emojis(dry_run=args.dry_run, prune=args.prune, force=args.force))


if __name__ == "__main__":
    raise SystemExit(main())
