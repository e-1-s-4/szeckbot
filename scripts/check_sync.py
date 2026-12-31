#!/usr/bin/env python3
"""Zero-dependency parity/drift checker for Szeckbot.

Checks:
1. Filter presets: src/szeckbot/audio/filters.py (FILTER_PRESETS)
   vs lib/filter-engine.ts (BUILTIN_PRESETS)
   vs components/dashboard/FilterStudio.tsx (PRESET_DSP_NOTES)
   vs docs/FILTER_MATRIX.md
2. Commands: src/szeckbot/cogs/*.py (top-level slash commands, GroupCog
   subcommands, context menus) vs src/szeckbot/ui/views.py (HelpView.CATEGORIES)
   and lib/commands-catalog.ts (COMMAND_CATALOG)
3. Env vars: os.getenv/os.environ in src/szeckbot/ and process.env.* in
   app/, components/, lib/ vs .env.example
"""

from __future__ import annotations

import ast
import re
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent


def _extract_python_filter_presets() -> list[str]:
    src = (REPO_ROOT / "src" / "szeckbot" / "audio" / "filters.py").read_text(encoding="utf-8")
    tree = ast.parse(src)
    for node in tree.body:
        target_name = None
        value = None
        if (
            isinstance(node, ast.Assign)
            and len(node.targets) == 1
            and isinstance(node.targets[0], ast.Name)
        ):
            target_name = node.targets[0].id
            value = node.value
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            target_name = node.target.id
            value = node.value
        if target_name == "FILTER_PRESETS" and isinstance(value, ast.Dict):
            keys: list[str] = []
            for k in value.keys:
                if isinstance(k, ast.Constant) and isinstance(k.value, str):
                    keys.append(k.value)
            return keys
    raise RuntimeError("FILTER_PRESETS dict not found in filters.py")


def _extract_ts_builtin_presets() -> list[str]:
    src = (REPO_ROOT / "lib" / "filter-engine.ts").read_text(encoding="utf-8")
    m = re.search(r"export const BUILTIN_PRESETS:\s*FilterConfig\[\]\s*=\s*\[(.*?)\n\];", src, re.S)
    if not m:
        raise RuntimeError("BUILTIN_PRESETS not found in lib/filter-engine.ts")
    return re.findall(r'key:\s*"([^"]+)"', m.group(1))


def _extract_studio_dsp_notes() -> list[str]:
    src = (REPO_ROOT / "components" / "dashboard" / "FilterStudio.tsx").read_text(encoding="utf-8")
    m = re.search(
        r"const PRESET_DSP_NOTES:\s*Record<string,\s*string>\s*=\s*\{(.*?)\n\};", src, re.S
    )
    if not m:
        raise RuntimeError("PRESET_DSP_NOTES not found in FilterStudio.tsx")
    pairs = re.findall(r'^\s*(?:"([^"]+)"|([a-zA-Z0-9_]+))\s*:', m.group(1), re.M)
    return [a or b for a, b in pairs]


def _extract_filter_matrix_keys() -> set[str]:
    src = (REPO_ROOT / "docs" / "FILTER_MATRIX.md").read_text(encoding="utf-8")
    return set(re.findall(r"^\|\s*`([a-z0-9_]+)`\s*\|", src, re.M))


def _extract_cog_commands() -> tuple[set[str], set[str], set[str]]:
    """Return (top_level_commands, group_subcommands, context_menus)."""
    top_level: set[str] = set()
    subcommands: set[str] = set()
    context_menus: set[str] = set()

    for path in sorted((REPO_ROOT / "src" / "szeckbot" / "cogs").glob("*.py")):
        if path.name == "__init__.py":
            continue
        src = path.read_text(encoding="utf-8")
        tree = ast.parse(src, filename=str(path))

        for node in tree.body:
            if isinstance(node, ast.ClassDef):
                bases = [ast.unparse(b) for b in node.bases]
                group_name: str | None = None
                if any("GroupCog" in b for b in bases):
                    for kw in node.keywords:
                        if (
                            kw.arg in ("name", "group_name")
                            and isinstance(kw.value, ast.Constant)
                            and isinstance(kw.value.value, str)
                        ):
                            group_name = kw.value.value
                    if group_name:
                        top_level.add(group_name)
                for item in node.body:
                    if not isinstance(item, (ast.AsyncFunctionDef, ast.FunctionDef)):
                        continue
                    for dec in item.decorator_list:
                        if not isinstance(dec, ast.Call) or not isinstance(dec.func, ast.Attribute):
                            continue
                        if dec.func.attr != "command":
                            continue
                        cmd_name = item.name
                        for kw in dec.keywords:
                            if (
                                kw.arg == "name"
                                and isinstance(kw.value, ast.Constant)
                                and isinstance(kw.value.value, str)
                            ):
                                cmd_name = kw.value.value
                        if group_name:
                            subcommands.add(f"{group_name} {cmd_name}")
                        else:
                            top_level.add(cmd_name)
            elif isinstance(node, (ast.AsyncFunctionDef, ast.FunctionDef)):
                for dec in node.decorator_list:
                    if (
                        isinstance(dec, ast.Call)
                        and isinstance(dec.func, ast.Attribute)
                        and dec.func.attr == "context_menu"
                    ):
                        for kw in dec.keywords:
                            if (
                                kw.arg == "name"
                                and isinstance(kw.value, ast.Constant)
                                and isinstance(kw.value.value, str)
                            ):
                                context_menus.add(kw.value.value)
    return top_level, subcommands, context_menus


def _extract_help_view_text() -> str:
    src = (REPO_ROOT / "src" / "szeckbot" / "ui" / "views.py").read_text(encoding="utf-8")
    tree = ast.parse(src)
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and node.name == "HelpView":
            for item in node.body:
                target = None
                if isinstance(item, ast.AnnAssign) and isinstance(item.target, ast.Name):
                    target = item.target.id
                    val = item.value
                elif (
                    isinstance(item, ast.Assign)
                    and len(item.targets) == 1
                    and isinstance(item.targets[0], ast.Name)
                ):
                    target = item.targets[0].id
                    val = item.value
                else:
                    continue
                if target == "CATEGORIES" and isinstance(val, ast.Dict):
                    parts: list[str] = []
                    for v in val.values:
                        if isinstance(v, ast.Tuple):
                            for elt in v.elts:
                                if isinstance(elt, ast.Constant) and isinstance(elt.value, str):
                                    parts.append(elt.value)
                    return "\n".join(parts)
    raise RuntimeError("HelpView.CATEGORIES not found in src/szeckbot/ui/views.py")


def _extract_env_example() -> set[str]:
    text = (REPO_ROOT / ".env.example").read_text(encoding="utf-8")
    keys: set[str] = set()
    for line in text.splitlines():
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        if "=" in s:
            keys.add(s.split("=", 1)[0].strip())
    return keys


def _extract_code_env_vars() -> tuple[set[str], set[str]]:
    py_vars: set[str] = set()
    ts_vars: set[str] = set()
    py_pat = re.compile(r'os\.(?:getenv|environ\.get)\(\s*["\']([A-Z][A-Z0-9_]+)["\']')
    py_sub = re.compile(r'os\.environ\[\s*["\']([A-Z][A-Z0-9_]+)["\']')
    for path in (REPO_ROOT / "src" / "szeckbot").rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        py_vars.update(py_pat.findall(text))
        py_vars.update(py_sub.findall(text))

    ts_pat = re.compile(r"process\.env\.([A-Z][A-Z0-9_]+)")
    ts_br = re.compile(r'process\.env\[["\']([A-Z][A-Z0-9_]+)["\']\]')
    for folder in ("app", "components", "lib"):
        base = REPO_ROOT / folder
        if not base.exists():
            continue
        for ext in ("*.ts", "*.tsx"):
            for path in base.rglob(ext):
                if path.name.endswith(".test.ts"):
                    continue
                text = path.read_text(encoding="utf-8")
                ts_vars.update(ts_pat.findall(text))
                ts_vars.update(ts_br.findall(text))
    return py_vars, ts_vars


def main() -> int:
    issues: list[str] = []

    # 1. Filter presets parity
    py_presets = _extract_python_filter_presets()
    ts_presets = _extract_ts_builtin_presets()
    studio_notes = set(_extract_studio_dsp_notes())
    matrix_keys = _extract_filter_matrix_keys()

    py_set, ts_set = set(py_presets), set(ts_presets)
    print(
        f"Presets: Python={len(py_presets)}, TS={len(ts_presets)}, "
        f"FilterStudio={len(studio_notes)}, FILTER_MATRIX={len(matrix_keys)}"
    )

    for label, missing in [
        ("TS BUILTIN_PRESETS missing from Python", sorted(py_set - ts_set)),
        ("TS BUILTIN_PRESETS extra not in Python", sorted(ts_set - py_set)),
        ("FilterStudio PRESET_DSP_NOTES missing", sorted(py_set - studio_notes)),
        ("FilterStudio PRESET_DSP_NOTES extra", sorted(studio_notes - py_set)),
        ("FILTER_MATRIX.md missing", sorted(py_set - matrix_keys)),
        ("FILTER_MATRIX.md extra", sorted(matrix_keys - py_set)),
    ]:
        if missing:
            issues.append(f"{label}: {missing}")

    # 2. Commands coverage in HelpView and COMMAND_CATALOG
    top_cmds, sub_cmds, ctx_menus = _extract_cog_commands()
    help_text = _extract_help_view_text()
    catalog_text = (REPO_ROOT / "lib" / "commands-catalog.ts").read_text(encoding="utf-8")

    # /help is the viewer displaying HelpView; skip self-reference checks.
    doc_top_cmds = sorted(top_cmds - {"help"})
    missing_help = [f"/{c}" for c in doc_top_cmds if f"/{c}" not in help_text]
    missing_catalog = [f"/{c}" for c in doc_top_cmds if f"/{c}" not in catalog_text]

    missing_sub_help = [
        f"/{sc}"
        for sc in sorted(sub_cmds)
        if not re.search(rf"\b{re.escape(sc.split(' ', 1)[1])}\b", help_text)
    ]
    missing_sub_cat = [
        f"/{sc}"
        for sc in sorted(sub_cmds)
        if not re.search(rf"\b{re.escape(sc.split(' ', 1)[1])}\b", catalog_text)
    ]
    missing_ctx_help = [m for m in sorted(ctx_menus) if m not in help_text]
    missing_ctx_cat = [m for m in sorted(ctx_menus) if m not in catalog_text]

    print(
        f"Commands: {len(top_cmds)} top-level, {len(sub_cmds)} group subcommands, "
        f"{len(ctx_menus)} context menus"
    )
    for label, missing in [
        ("HelpView missing top-level commands", missing_help),
        ("COMMAND_CATALOG missing top-level commands", missing_catalog),
        ("HelpView missing subcommands", missing_sub_help),
        ("COMMAND_CATALOG missing subcommands", missing_sub_cat),
        ("HelpView missing context menus", missing_ctx_help),
        ("COMMAND_CATALOG missing context menus", missing_ctx_cat),
    ]:
        if missing:
            issues.append(f"{label}: {missing}")

    # Check README.md documents all 27 preset keys (display labels or keys)
    readme_text = (REPO_ROOT / "README.md").read_text(encoding="utf-8").lower()
    readme_missing_presets = [
        k for k in py_presets if k.replace("_", " ") not in readme_text and k not in readme_text
    ]
    if readme_missing_presets:
        issues.append(f"README.md missing filter presets: {readme_missing_presets}")

    # 3. Environment variable coverage
    env_example = _extract_env_example()
    py_env, ts_env = _extract_code_env_vars()
    all_code_env = (py_env | ts_env) - {"NODE_ENV", "PATH", "HOME", "TMPDIR", "PYTHONUNBUFFERED"}
    missing_env = sorted(all_code_env - env_example)
    unused_env = sorted(env_example - all_code_env)
    print(f"Env vars: .env.example={len(env_example)}, Python={len(py_env)}, TS={len(ts_env)}")
    if missing_env:
        issues.append(f"Env vars used in code but missing from .env.example: {missing_env}")
    if unused_env:
        print(f"  (Info) .env.example keys used externally (e.g. Docker Compose): {unused_env}")

    # 4. Python i18n JSON locale key & placeholder parity
    import json

    locales_dir = REPO_ROOT / "src" / "szeckbot" / "locales"
    locale_entries: dict[str, dict[str, str]] = {}
    for loc_path in sorted(locales_dir.glob("*.json")):
        raw = json.loads(loc_path.read_text(encoding="utf-8"))
        msgs = raw.get("messages", {}) if isinstance(raw, dict) else {}
        locale_entries[loc_path.stem] = {str(k): str(v) for k, v in msgs.items()}
    placeholder_pat = re.compile(r"\{([a-zA-Z0-9_]+)\}")
    if "en" not in locale_entries:
        issues.append("i18n locales missing 'en.json'")
    else:
        en_map = locale_entries["en"]
        en_keys = set(en_map.keys())
        print(f"i18n: {len(locale_entries)} locales, {len(en_keys)} keys (with placeholder checks)")
        for loc, loc_map in sorted(locale_entries.items()):
            keys = set(loc_map.keys())
            missing_loc = sorted(en_keys - keys)
            extra_loc = sorted(keys - en_keys)
            if missing_loc:
                issues.append(f"i18n locale '{loc}' missing keys: {missing_loc}")
            if extra_loc:
                issues.append(f"i18n locale '{loc}' extra keys: {extra_loc}")
            for k in sorted(en_keys & keys):
                en_ph = set(placeholder_pat.findall(en_map[k]))
                loc_ph = set(placeholder_pat.findall(loc_map[k]))
                if en_ph != loc_ph:
                    issues.append(
                        f"i18n locale '{loc}' key '{k}' placeholder mismatch: "
                        f"en={sorted(en_ph)} vs {loc}={sorted(loc_ph)}"
                    )

    # 5. Guard against hardcoded English strings in migrated i18n targets
    i18n_guard_targets: tuple[tuple[str, str | None], ...] = (
        ("src/szeckbot/cogs/lastfm.py", None),
        ("src/szeckbot/cogs/library.py", None),
        ("src/szeckbot/cogs/listenbrainz.py", None),
        ("src/szeckbot/cogs/podcast.py", None),
        ("src/szeckbot/cogs/schedule.py", None),
        ("src/szeckbot/cogs/spotify.py", None),
        ("src/szeckbot/cogs/settings.py", "SetupCog"),
        ("src/szeckbot/cogs/social.py", "PrivacyCog"),
        ("src/szeckbot/cogs/social.py", "PrivacyDeleteConfirmView"),
    )
    embed_helpers = {"error_embed", "info_embed", "success_embed"}

    def _collect_hardcoded_embeds(root: ast.AST, rel_path: str) -> list[str]:
        hits: list[str] = []
        for node in ast.walk(root):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id in embed_helpers
            ):
                for arg in node.args[:2]:
                    if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                        hits.append(
                            f"{rel_path}:{getattr(node, 'lineno', '?')} {node.func.id}({arg.value!r})"
                        )
                    elif isinstance(arg, ast.JoinedStr):
                        hits.append(
                            f"{rel_path}:{getattr(node, 'lineno', '?')} {node.func.id}(f-string)"
                        )
        return hits

    hardcoded_hits: list[str] = []
    for rel_path, cls_name in i18n_guard_targets:
        text = (REPO_ROOT / rel_path).read_text(encoding="utf-8")
        tree = ast.parse(text, filename=rel_path)
        roots: list[ast.AST] = []
        if cls_name is None:
            roots = [tree]
        else:
            for node in tree.body:
                if isinstance(node, ast.ClassDef) and node.name == cls_name:
                    roots.append(node)
        for root in roots:
            hardcoded_hits.extend(_collect_hardcoded_embeds(root, rel_path))
    print(f"i18n cog guard: scanned {len(i18n_guard_targets)} migrated target(s)")
    if hardcoded_hits:
        issues.append(f"Hardcoded embed strings in migrated i18n targets: {hardcoded_hits}")

    # Ratchet ceilings for unmigrated cogs/UI: counts may decrease, never increase.
    # Any new cog/UI file defaults to ceiling 0 so all new code must be localized.
    i18n_ratchet_ceilings: dict[str, int] = {
        "src/szeckbot/cogs/discovery.py": 85,
        "src/szeckbot/cogs/playback.py": 106,
        "src/szeckbot/cogs/playlists.py": 124,
        "src/szeckbot/cogs/queue.py": 82,
        "src/szeckbot/cogs/settings.py": 69,
        "src/szeckbot/cogs/social.py": 56,
        "src/szeckbot/cogs/utility.py": 66,
        "src/szeckbot/ui/player_card.py": 87,
        "src/szeckbot/ui/views.py": 119,
    }
    ratchet_regressions: list[str] = []
    for folder in ("src/szeckbot/cogs", "src/szeckbot/ui"):
        for py_path in sorted((REPO_ROOT / folder).glob("*.py")):
            if py_path.name == "__init__.py":
                continue
            rel = py_path.relative_to(REPO_ROOT).as_posix()
            tree = ast.parse(py_path.read_text(encoding="utf-8"), filename=rel)
            count = len(_collect_hardcoded_embeds(tree, rel))
            ceiling = i18n_ratchet_ceilings.get(rel, 0)
            if count > ceiling:
                ratchet_regressions.append(f"{rel}: {count} > ceiling {ceiling}")
    if ratchet_regressions:
        issues.append(f"i18n hardcoded embed ratchet exceeded: {ratchet_regressions}")

    if issues:
        print("\nDRIFT DETECTED:", file=sys.stderr)
        for item in issues:
            print(f"  - {item}", file=sys.stderr)
        return 1

    print("\nALL SYNC CHECKS PASSED (ZERO DRIFT).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
