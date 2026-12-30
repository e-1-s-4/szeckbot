"""Managed yt-dlp binary auto-updater with SHA256 verification and atomic rollback."""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import hmac
import json
import logging
import os
import platform
import shutil
import stat
import subprocess
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import aiohttp

from szeckbot.security.ssrf import safe_fetch_bytes

logger = logging.getLogger(__name__)

_GITHUB_LATEST_RELEASE_API = "https://api.github.com/repos/yt-dlp/yt-dlp/releases/latest"
_ALLOWED_UPDATE_HOSTS = frozenset(
    {
        "api.github.com",
        "github.com",
        "objects.githubusercontent.com",
        "release-assets.githubusercontent.com",
    }
)
_MAX_BINARY_BYTES = 80 * 1024 * 1024  # 80 MiB safety ceiling
_MAX_META_BYTES = 2 * 1024 * 1024


@dataclass(frozen=True, slots=True)
class UpdaterStatus:
    """Snapshot of the managed yt-dlp binary state for diagnostics and /api/health."""

    binary_path: str
    exists: bool
    version: str | None
    last_checked_at: str | None
    last_updated_at: str | None
    sha256: str | None
    has_rollback: bool
    enabled: bool
    interval_hours: int


def select_ytdlp_asset_name(system: str | None = None, machine: str | None = None) -> str:
    """Select the official yt-dlp standalone release asset name for this OS/architecture."""
    sys_name = (system or platform.system()).strip().lower()
    arch = (machine or platform.machine()).strip().lower()
    if sys_name == "windows":
        if arch in {"arm64", "aarch64"}:
            return "yt-dlp_arm64.exe"
        return "yt-dlp.exe"
    if sys_name == "darwin":
        return "yt-dlp_macos"
    if arch in {"aarch64", "arm64"}:
        return "yt-dlp_linux_aarch64"
    return "yt-dlp_linux"


def parse_sha256sums(content: str, target_asset: str) -> str | None:
    """Extract the expected lowercase SHA256 hex digest for target_asset from SHA2-256SUMS."""
    target = target_asset.strip()
    for raw_line in content.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split()
        if len(parts) < 2:
            continue
        digest = parts[0].strip().lower()
        name = parts[-1].strip().lstrip("*").lstrip("./")
        if name == target and len(digest) == 64 and all(c in "0123456789abcdef" for c in digest):
            return digest
    return None


def compute_sha256(path: Path) -> str:
    """Compute SHA256 hex digest of a file on disk without loading it fully into memory."""
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            chunk = fh.read(65536)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest().lower()


def _utc_now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def smoke_test_binary(path: Path, *, timeout_seconds: float = 10.0) -> bool:
    """Verify a newly swapped yt-dlp binary executes ``--version`` cleanly without shell."""
    try:
        proc = subprocess.run(  # noqa: S603
            [str(path), "--version"],
            capture_output=True,
            text=True,
            timeout=timeout_seconds,
            check=False,
        )
        return proc.returncode == 0 and bool((proc.stdout or "").strip())
    except (OSError, subprocess.SubprocessError) as exc:
        logger.warning("yt-dlp smoke test failed for %s: %s", path.name, exc)
        return False


class YtDlpUpdater:
    """Downloads, SHA256-verifies, and atomically swaps yt-dlp into the data directory.

    Never mutates the binary while active playback is in progress (controlled via `is_busy`).
    """

    def __init__(
        self,
        data_dir: Path,
        *,
        enabled: bool = True,
        interval_hours: int = 24,
        is_busy: Callable[[], bool] | None = None,
        seed_binary: Path | None = None,
    ) -> None:
        self._bin_dir = data_dir / "bin"
        self._binary_name = "yt-dlp.exe" if platform.system().lower() == "windows" else "yt-dlp"
        self._binary_path = self._bin_dir / self._binary_name
        self._prev_path = self._bin_dir / f"{self._binary_name}.prev"
        self._meta_path = self._bin_dir / "yt-dlp-meta.json"
        self._enabled = bool(enabled)
        self._interval_hours = max(1, min(168, int(interval_hours)))
        self._is_busy = is_busy
        self._seed_binary = seed_binary
        self._lock = asyncio.Lock()

    @property
    def binary_path(self) -> Path:
        return self._binary_path

    @property
    def prev_path(self) -> Path:
        return self._prev_path

    @property
    def enabled(self) -> bool:
        return self._enabled

    @property
    def interval_hours(self) -> int:
        return self._interval_hours

    def ensure_seeded(self) -> bool:
        """Seed the managed binary from a pre-installed image path if missing."""
        if self._binary_path.is_file():
            return True
        candidates: list[Path] = []
        if self._seed_binary is not None:
            candidates.append(self._seed_binary)
        candidates.append(Path("/opt/szeckbot/yt-dlp"))
        which_path = shutil.which("yt-dlp")
        if which_path:
            candidates.append(Path(which_path))
        for cand in candidates:
            if cand.is_file() and cand.resolve() != self._binary_path.resolve():
                try:
                    self._bin_dir.mkdir(parents=True, exist_ok=True)
                    tmp = self._bin_dir / f".{self._binary_name}.seed-{os.getpid()}"
                    shutil.copy2(cand, tmp)
                    self._ensure_executable(tmp)
                    os.replace(tmp, self._binary_path)
                    digest = compute_sha256(self._binary_path)
                    self._write_meta(
                        {
                            "version": "seeded",
                            "last_checked_at": None,
                            "last_updated_at": _utc_now_iso(),
                            "sha256": digest,
                            "source": str(cand),
                        }
                    )
                    return True
                except OSError as exc:
                    logger.debug("Could not seed yt-dlp binary from %s: %s", cand, exc)
        return False

    @staticmethod
    def _ensure_executable(path: Path) -> None:
        with contextlib.suppress(OSError):
            mode = stat.S_IMODE(path.stat().st_mode)
            path.chmod(mode | 0o755)

    def read_meta(self) -> dict[str, Any]:
        if not self._meta_path.is_file():
            return {}
        try:
            data = json.loads(self._meta_path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except (OSError, json.JSONDecodeError):
            return {}

    def _write_meta(self, data: dict[str, Any]) -> None:
        self._bin_dir.mkdir(parents=True, exist_ok=True)
        tmp = self._bin_dir / f".yt-dlp-meta-{os.getpid()}.tmp"
        tmp.write_text(json.dumps(data, indent=2, sort_keys=True), encoding="utf-8")
        os.replace(tmp, self._meta_path)

    def get_status(self) -> UpdaterStatus:
        meta = self.read_meta()
        return UpdaterStatus(
            binary_path=str(self._binary_path),
            exists=self._binary_path.is_file(),
            version=str(meta["version"]) if meta.get("version") else None,
            last_checked_at=str(meta["last_checked_at"]) if meta.get("last_checked_at") else None,
            last_updated_at=str(meta["last_updated_at"]) if meta.get("last_updated_at") else None,
            sha256=str(meta["sha256"]) if meta.get("sha256") else None,
            has_rollback=self._prev_path.is_file(),
            enabled=self._enabled,
            interval_hours=self._interval_hours,
        )

    def rollback(self) -> bool:
        """Restore the previous yt-dlp binary from yt-dlp.prev if available."""
        if not self._prev_path.is_file():
            return False
        tmp_restore = self._bin_dir / f".{self._binary_name}.rollback-{os.getpid()}"
        try:
            shutil.copy2(self._prev_path, tmp_restore)
            self._ensure_executable(tmp_restore)
            os.replace(tmp_restore, self._binary_path)
            meta = self.read_meta()
            meta["rolled_back_at"] = _utc_now_iso()
            meta["sha256"] = compute_sha256(self._binary_path)
            self._write_meta(meta)
            logger.warning("Rolled back managed yt-dlp binary to previous version.")
            return True
        except OSError as exc:
            with contextlib.suppress(OSError):
                tmp_restore.unlink()
            logger.error("Failed to rollback managed yt-dlp binary: %s", exc)
            return False

    def install_verified_bytes(
        self,
        binary_bytes: bytes,
        *,
        expected_sha256: str,
        version: str,
        run_smoke_test: bool = False,
    ) -> str:
        """Verify SHA256, back up the existing binary, and atomically install the new binary.

        When ``run_smoke_test=True``, executes ``--version`` after the swap and automatically
        rolls back to the previous binary (or removes the broken binary) if it fails.
        """
        if not binary_bytes:
            raise ValueError("Downloaded yt-dlp binary payload is empty.")
        actual_sha = hashlib.sha256(binary_bytes).hexdigest().lower()
        expected = expected_sha256.strip().lower()
        if not expected or not hmac.compare_digest(actual_sha, expected):
            raise ValueError(
                f"SHA256 verification failed for yt-dlp {version}: "
                f"expected {expected or '<missing>'}, got {actual_sha}."
            )
        if self._is_busy is not None and self._is_busy():
            raise RuntimeError("Deferring yt-dlp binary swap until active playback finishes.")

        had_previous = self._binary_path.is_file()
        self._bin_dir.mkdir(parents=True, exist_ok=True)
        tmp_path = self._bin_dir / f".{self._binary_name}.new-{os.getpid()}-{int(time.time())}"
        try:
            tmp_path.write_bytes(binary_bytes)
            self._ensure_executable(tmp_path)
            if had_previous:
                tmp_prev = self._bin_dir / f".{self._binary_name}.prev-{os.getpid()}"
                shutil.copy2(self._binary_path, tmp_prev)
                os.replace(tmp_prev, self._prev_path)
            os.replace(tmp_path, self._binary_path)
        except Exception:
            with contextlib.suppress(OSError):
                tmp_path.unlink()
            raise

        if run_smoke_test and not smoke_test_binary(self._binary_path):
            if had_previous and self._prev_path.is_file():
                self.rollback()
            else:
                with contextlib.suppress(OSError):
                    self._binary_path.unlink()
            raise RuntimeError(
                f"Post-swap smoke test failed for yt-dlp {version}; reverted to previous binary."
            )

        now_iso = _utc_now_iso()
        self._write_meta(
            {
                "version": version,
                "last_checked_at": now_iso,
                "last_updated_at": now_iso,
                "sha256": actual_sha,
            }
        )
        logger.info("Updated managed yt-dlp binary to %s (sha256=%s...)", version, actual_sha[:12])
        return actual_sha

    async def check_and_update(
        self,
        session: aiohttp.ClientSession,
        *,
        force: bool = False,
        asset_name: str | None = None,
    ) -> str:
        """Check GitHub Releases for a newer yt-dlp binary and update if idle and verified.

        Returns a short status string: 'disabled', 'busy', 'up_to_date', 'updated:<ver>', or 'error'.
        """
        if not self._enabled and not force:
            return "disabled"
        if self._is_busy is not None and self._is_busy():
            logger.debug("Skipping yt-dlp auto-update while audio playback is active.")
            return "busy"

        async with self._lock:
            target_asset = asset_name or select_ytdlp_asset_name()
            meta = self.read_meta()
            checked_at = _utc_now_iso()
            allowed = set(_ALLOWED_UPDATE_HOSTS)
            try:
                status, _, raw_json = await safe_fetch_bytes(
                    session,
                    _GITHUB_LATEST_RELEASE_API,
                    headers={"Accept": "application/vnd.github+json"},
                    timeout_seconds=15.0,
                    max_bytes=_MAX_META_BYTES,
                    allowed_hosts=allowed,
                )
                if status != 200 or not raw_json:
                    logger.debug("yt-dlp release check returned HTTP %s", status)
                    meta["last_checked_at"] = checked_at
                    self._write_meta(meta)
                    return "error"
                release = json.loads(raw_json.decode("utf-8"))
                tag = str(release.get("tag_name") or "").strip()
                if not tag:
                    return "error"
                if not force and self._binary_path.is_file() and meta.get("version") == tag:
                    meta["last_checked_at"] = checked_at
                    self._write_meta(meta)
                    return "up_to_date"

                assets = release.get("assets") or []
                bin_url = ""
                sums_url = ""
                for asset in assets:
                    if not isinstance(asset, dict):
                        continue
                    name = str(asset.get("name") or "")
                    dl = str(asset.get("browser_download_url") or "")
                    if name == target_asset:
                        bin_url = dl
                    elif name == "SHA2-256SUMS":
                        sums_url = dl
                if not bin_url or not sums_url:
                    logger.warning(
                        "yt-dlp release %s missing asset '%s' or SHA2-256SUMS",
                        tag,
                        target_asset,
                    )
                    return "error"

                s_status, _, sums_bytes = await safe_fetch_bytes(
                    session,
                    sums_url,
                    timeout_seconds=15.0,
                    max_bytes=_MAX_META_BYTES,
                    allowed_hosts=allowed,
                )
                if s_status != 200:
                    logger.warning("Failed to download yt-dlp SHA2-256SUMS (HTTP %s)", s_status)
                    return "error"
                expected_sha = parse_sha256sums(sums_bytes.decode("utf-8", "replace"), target_asset)
                if not expected_sha:
                    logger.warning("Checksum entry for %s missing in SHA2-256SUMS", target_asset)
                    return "error"

                b_status, _, bin_bytes = await safe_fetch_bytes(
                    session,
                    bin_url,
                    timeout_seconds=60.0,
                    max_bytes=_MAX_BINARY_BYTES,
                    allowed_hosts=allowed,
                )
                if b_status != 200:
                    logger.warning("Failed to download yt-dlp %s (HTTP %s)", tag, b_status)
                    return "error"

                # Re-check playback state right before atomic swap so we never swap mid-track.
                if self._is_busy is not None and self._is_busy():
                    logger.info("Deferring yt-dlp %s swap: playback started during download.", tag)
                    return "busy"

                await asyncio.to_thread(
                    self.install_verified_bytes,
                    bin_bytes,
                    expected_sha256=expected_sha,
                    version=tag,
                    run_smoke_test=True,
                )
                return f"updated:{tag}"
            except Exception as exc:
                logger.warning("yt-dlp auto-update check failed: %s", exc)
                meta["last_checked_at"] = checked_at
                with contextlib.suppress(OSError):
                    self._write_meta(meta)
                return "error"
