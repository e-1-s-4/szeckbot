#!/usr/bin/env python3
"""Live verification kit for Szeckbot release sign-off.

Run on a host with a real DISCORD_TOKEN, FFmpeg, libopus, Deno, and (optionally)
a running Szeckbot HTTP API to collect honest, non-secret proof logs.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import urllib.error
import urllib.request
from datetime import UTC, datetime
from pathlib import Path


def _check_http(url: str, timeout: float = 3.0) -> tuple[bool, str]:
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:  # noqa: S310
            return (200 <= resp.status < 300), f"HTTP {resp.status}"
    except urllib.error.HTTPError as exc:
        return False, f"HTTP {exc.code}"
    except Exception as exc:
        return False, str(exc)[:120]


def main() -> int:
    results: dict[str, object] = {
        "timestamp": datetime.now(UTC).isoformat(),
        "python": sys.version.split()[0],
        "checks": {},
    }
    checks: dict[str, object] = {}

    token_present = bool(os.getenv("DISCORD_TOKEN", "").strip())
    checks["discord_token_set"] = token_present

    for binary in ("ffmpeg", "deno", "yt-dlp", "docker"):
        checks[f"binary_{binary}"] = shutil.which(binary) is not None

    szeckbot_bin = shutil.which("szeckbot")
    if szeckbot_bin:
        proc = subprocess.run(  # noqa: S603
            [szeckbot_bin, "check-config"],
            capture_output=True,
            text=True,
            timeout=20,
            check=False,
        )
        checks["preflight_exit_code"] = proc.returncode
        checks["preflight_ok"] = proc.returncode == 0
    else:
        checks["preflight_ok"] = None

    api_base = os.getenv("SZECKBOT_API_INTERNAL_URL", "http://127.0.0.1:8765").rstrip("/")
    for endpoint in ("/live", "/health", "/ready", "/api/now-playing", "/api/top-songs"):
        ok, detail = _check_http(f"{api_base}{endpoint}")
        checks[f"api_{endpoint.strip('/').replace('/', '_')}"] = {"ok": ok, "detail": detail}

    results["checks"] = checks
    out_path = Path("live-verification-report.json")
    out_path.write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(results, indent=2))
    print(f"\nSaved secret-free report to {out_path}")
    print("Next: follow docs/LIVE_VERIFICATION.md in a Discord voice channel for manual sign-off.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
