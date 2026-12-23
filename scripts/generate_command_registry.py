#!/usr/bin/env python3
"""Generate or verify lib/commands-catalog.ts from src/szeckbot/commands_registry.py."""

from __future__ import annotations

import argparse
import importlib.util
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
REGISTRY_PATH = REPO_ROOT / "src" / "szeckbot" / "commands_registry.py"
OUTPUT_PATH = REPO_ROOT / "lib" / "commands-catalog.ts"


def _load_registry():
    spec = importlib.util.spec_from_file_location("szeckbot_commands_registry", REGISTRY_PATH)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod.COMMAND_REGISTRY


def render_ts_catalog(entries) -> str:
    lines: list[str] = [
        "// Generated from src/szeckbot/commands_registry.py by scripts/generate_command_registry.py.",
        "// Do not edit by hand; run `python3 scripts/generate_command_registry.py --write`.",
        "",
        "export type CommandPermission =",
        '  | "Everyone"',
        '  | "Requester / DJ"',
        '  | "DJ / Manage Server"',
        '  | "Manage Server";',
        "",
        "export interface CommandEntry {",
        "  command: string;",
        '  category: "Playback" | "Queue" | "Playlists & Library" | "Discovery & Radio" | "Filters & Lyrics" | "Settings & Diagnostics";',
        "  permission: CommandPermission;",
        "  description: string;",
        "}",
        "",
        "export const COMMAND_CATALOG: CommandEntry[] = [",
    ]
    for e in entries:
        lines.extend(
            [
                "  {",
                f"    command: {json.dumps(e.command, ensure_ascii=False)},",
                f"    category: {json.dumps(e.category, ensure_ascii=False)},",
                f"    permission: {json.dumps(e.permission, ensure_ascii=False)},",
                f"    description: {json.dumps(e.description, ensure_ascii=False)},",
                "  },",
            ]
        )
    lines.append("];")
    lines.append("")
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--write", action="store_true", help="Write lib/commands-catalog.ts")
    parser.add_argument("--check", action="store_true", help="Fail if generated output differs")
    args = parser.parse_args()

    rendered = render_ts_catalog(_load_registry())
    if args.write:
        OUTPUT_PATH.write_text(rendered, encoding="utf-8")
        print(f"Wrote {OUTPUT_PATH.relative_to(REPO_ROOT)}")
        return 0

    existing = OUTPUT_PATH.read_text(encoding="utf-8") if OUTPUT_PATH.exists() else ""
    if existing != rendered:
        print(
            "DRIFT: lib/commands-catalog.ts does not match src/szeckbot/commands_registry.py.\n"
            "Run: python3 scripts/generate_command_registry.py --write",
            file=sys.stderr,
        )
        return 1
    print("OK: lib/commands-catalog.ts matches src/szeckbot/commands_registry.py")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
