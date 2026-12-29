#!/usr/bin/env python3
"""Validate Szeckbot JSON locale catalogs against the English baseline.

Checks:
- Valid JSON structure with `_meta` object and `messages` dictionary
- Exact key parity with `en.json`
- Matching `{placeholder}` sets per key
- Matching markdown bold (`**`) and inline code (`` ` ``) delimiter counts
- Preservation of slash command references (`/play`, `/lastfm`, etc.) and env var tokens
- Prints review status (`_meta.reviewed`) for every locale
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
LOCALES_DIR = REPO_ROOT / "src" / "szeckbot" / "locales"
EXPECTED_LOCALES = ("en", "de", "es", "fr", "pt-BR", "tr", "ja", "ru")

PLACEHOLDER_RE = re.compile(r"\{([a-zA-Z0-9_]+)\}")
ENV_TOKEN_RE = re.compile(r"\b(?:SZECKBOT|SPOTIFY|LAVALINK|DISCORD)_[A-Z0-9_]+\b")
CMD_TOKEN_RE = re.compile(r"`(/[a-z][a-z0-9_ -]*)(?::[^`]*)?`")


def _extract_cmd_names(text: str) -> set[str]:
    names: set[str] = set()
    for match in CMD_TOKEN_RE.findall(text):
        parts = match.strip().split()
        if parts:
            names.add(" ".join(parts[:2]) if len(parts) >= 2 and parts[1].islower() else parts[0])
    return names


def main() -> int:
    issues: list[str] = []
    if not LOCALES_DIR.is_dir():
        print(f"ERROR: locales directory not found: {LOCALES_DIR}", file=sys.stderr)
        return 1

    catalogs: dict[str, tuple[dict[str, object], dict[str, str]]] = {}
    for code in EXPECTED_LOCALES:
        path = LOCALES_DIR / f"{code}.json"
        if not path.is_file():
            issues.append(f"Missing locale file: {path.relative_to(REPO_ROOT)}")
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            issues.append(f"{code}.json: invalid JSON ({exc})")
            continue
        if not isinstance(data, dict) or not isinstance(data.get("messages"), dict):
            issues.append(f"{code}.json: expected top-level object with 'messages' dict")
            continue
        meta = data.get("_meta") if isinstance(data.get("_meta"), dict) else {}
        msgs = {str(k): str(v) for k, v in data["messages"].items()}
        catalogs[code] = (meta, msgs)

    if "en" not in catalogs:
        print("ERROR: English baseline locale (en.json) missing or invalid.", file=sys.stderr)
        return 1

    _, en_msgs = catalogs["en"]
    en_keys = set(en_msgs.keys())

    print(f"Validated {len(catalogs)} locale file(s) ({len(en_keys)} baseline keys):")
    for code in EXPECTED_LOCALES:
        if code not in catalogs:
            continue
        meta, msgs = catalogs[code]
        reviewed = bool(meta.get("reviewed", False))
        source = str(meta.get("source", "unknown"))
        status = "reviewed" if reviewed else f"UNREVIEWED ({source})"
        print(f"  - {code:5s}: {len(msgs):3d} keys | {status}")

        if code == "en":
            if not reviewed:
                issues.append("en.json should have _meta.reviewed = true")
            continue

        keys = set(msgs.keys())
        missing = sorted(en_keys - keys)
        extra = sorted(keys - en_keys)
        if missing:
            issues.append(f"{code}.json missing keys: {missing[:10]}")
        if extra:
            issues.append(f"{code}.json extra keys: {extra[:10]}")

        for key in sorted(en_keys & keys):
            en_val = en_msgs[key]
            loc_val = msgs[key]
            en_ph = set(PLACEHOLDER_RE.findall(en_val))
            loc_ph = set(PLACEHOLDER_RE.findall(loc_val))
            if en_ph != loc_ph:
                issues.append(
                    f"{code}.{key}: placeholder mismatch en={sorted(en_ph)} vs {code}={sorted(loc_ph)}"
                )
            if en_val.count("**") != loc_val.count("**"):
                issues.append(
                    f"{code}.{key}: bold '**' count mismatch en={en_val.count('**')} vs {code}={loc_val.count('**')}"
                )
            if en_val.count("`") != loc_val.count("`"):
                issues.append(
                    f"{code}.{key}: backtick '`' count mismatch en={en_val.count('`')} vs {code}={loc_val.count('`')}"
                )
            en_envs = set(ENV_TOKEN_RE.findall(en_val))
            loc_envs = set(ENV_TOKEN_RE.findall(loc_val))
            if en_envs and not en_envs.issubset(loc_envs):
                issues.append(
                    f"{code}.{key}: env var token(s) altered/missing: {sorted(en_envs - loc_envs)}"
                )
            en_cmds = _extract_cmd_names(en_val)
            if en_cmds:
                loc_cmds = _extract_cmd_names(loc_val)
                missing_cmds = sorted(c for c in en_cmds if c not in loc_cmds and c not in loc_val)
                if missing_cmds:
                    issues.append(f"{code}.{key}: slash command token(s) missing: {missing_cmds}")

    if issues:
        print("\ni18n VALIDATION FAILED:", file=sys.stderr)
        for item in issues:
            print(f"  - {item}", file=sys.stderr)
        return 1

    print("ALL i18n LOCALE CHECKS PASSED.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
