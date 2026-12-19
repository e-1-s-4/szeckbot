"""Startup preflight diagnostics for voice, media pipeline, and storage."""

from __future__ import annotations

import ctypes
import ctypes.util
import importlib
import os
import re
import shutil
import subprocess
import sys
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from szeckbot.config import BotConfig

WINDOWS_OPUS_DLL_NAMES: tuple[str, ...] = ("opus.dll", "libopus-0.dll", "libopus.dll")
WINDOWS_OPUS_SEARCH_DIRS: tuple[str, ...] = (
    r"C:\msys64\ucrt64\bin",
    r"C:\msys64\mingw64\bin",
    r"C:\msys64\clang64\bin",
    r"C:\msys64\usr\bin",
    r"C:\Program Files\Opus",
    r"C:\Program Files (x86)\Opus",
    r"C:\tools\opus",
    r"C:\vcpkg\installed\x64-windows\bin",
)

# Keep DLL directory cookies and loaded CDLL handle alive for the lifetime of the process.
_DLL_DIRECTORY_HANDLES: dict[str, Any] = {}
_LOADED_OPUS_HANDLE: Any = None
_LOADED_OPUS_PATH: str | None = None


@dataclass(frozen=True, slots=True)
class DiagnosticCheck:
    name: str
    status: str  # "ok", "warn", "fail"
    detail: str
    required: bool = True


@dataclass(frozen=True, slots=True)
class PreflightReport:
    checks: list[DiagnosticCheck]

    @property
    def ok(self) -> bool:
        return all(check.status != "fail" for check in self.checks)

    @property
    def has_warnings(self) -> bool:
        return any(check.status == "warn" for check in self.checks)

    def format_summary(self) -> str:
        lines = ["Szeckbot Preflight Diagnostics:"]
        for check in self.checks:
            tag = {"ok": "[OK]  ", "warn": "[WARN]", "fail": "[FAIL]"}[check.status]
            lines.append(f"  {tag} {check.name}: {check.detail}")
        return "\n".join(lines)


@dataclass(slots=True)
class OperationalMetrics:
    """In-memory runtime telemetry counters (zero PII or secrets)."""

    tracks_played: int = 0
    extraction_failures: int = 0
    playback_failures: int = 0
    ffmpeg_failures: int = 0
    voice_connection_failures: int = 0
    api_errors: int = 0
    autoplay_selections: int = 0
    sponsorblock_skips: int = 0
    stream_recoveries: int = 0
    cache_hits: int = 0
    cache_misses: int = 0
    last_db_latency_ms: float = 0.0
    _db_samples: int = 0
    _db_total_ms: float = 0.0

    def record_db_latency(self, latency_ms: float) -> None:
        self.last_db_latency_ms = max(0.0, latency_ms)
        self._db_samples += 1
        self._db_total_ms += self.last_db_latency_ms

    def record_api_error(self) -> None:
        self.api_errors += 1

    @property
    def avg_db_latency_ms(self) -> float:
        if self._db_samples == 0:
            return 0.0
        return self._db_total_ms / self._db_samples

    @property
    def cache_hit_rate(self) -> float:
        total = self.cache_hits + self.cache_misses
        if total == 0:
            return 0.0
        return self.cache_hits / total


def _dedupe_paths(paths: Sequence[str], *, case_insensitive: bool = False) -> list[str]:
    seen: set[str] = set()
    unique: list[str] = []
    for raw in paths:
        cleaned = raw.strip()
        if not cleaned:
            continue
        key = os.path.normcase(cleaned) if case_insensitive else cleaned
        if case_insensitive:
            key = key.lower()
        if key in seen:
            continue
        seen.add(key)
        unique.append(cleaned)
    return unique


def _join_dir_and_dll(directory: str, filename: str) -> str:
    if "\\" in directory and "/" not in directory:
        base = directory.rstrip("\\")
        return f"{base}\\{filename}"
    return str(Path(directory) / filename)


def _get_windows_opus_search_dirs(
    *,
    env: Mapping[str, str] | None = None,
    extra_dirs: Sequence[str | Path] = (),
) -> list[str]:
    """Build ordered Windows search directories for Opus DLLs."""
    active_env = os.environ if env is None else env
    dirs: list[str] = []

    for extra in extra_dirs:
        dirs.append(str(extra))

    msystem_prefix = active_env.get("MSYSTEM_PREFIX", "").strip()
    if msystem_prefix:
        dirs.append(_join_dir_and_dll(msystem_prefix, "bin"))

    msys2_root = active_env.get("MSYS2_ROOT", "").strip()
    if msys2_root:
        for sub in ("ucrt64", "mingw64", "clang64", "usr"):
            dirs.append(_join_dir_and_dll(_join_dir_and_dll(msys2_root, sub), "bin"))

    dirs.extend(WINDOWS_OPUS_SEARCH_DIRS)

    raw_path = active_env.get("PATH", "")
    if raw_path:
        sep = ";" if (";" in raw_path or sys.platform == "win32") else os.pathsep
        for entry in raw_path.split(sep):
            cleaned = entry.strip().strip('"')
            if cleaned:
                dirs.append(cleaned)

    # Conda / Python executable / virtualenv locations
    exe_dir = str(Path(sys.executable).resolve().parent) if sys.executable else ""
    if exe_dir:
        dirs.append(exe_dir)
    if sys.prefix:
        dirs.append(str(Path(sys.prefix) / "Library" / "bin"))
        dirs.append(str(Path(sys.prefix) / "bin"))

    ffmpeg_path = shutil.which("ffmpeg")
    if ffmpeg_path:
        dirs.append(str(Path(ffmpeg_path).resolve().parent))

    return _dedupe_paths(dirs, case_insensitive=True)


def find_windows_opus_candidates(
    *,
    env: Mapping[str, str] | None = None,
    extra_dirs: Sequence[str | Path] = (),
    find_library_fn: Callable[[str], str | None] | None = None,
    exists_fn: Callable[[str], bool] | None = None,
) -> list[str]:
    """Locate existing full-path Opus DLL candidates on Windows in deterministic order."""
    finder = ctypes.util.find_library if find_library_fn is None else find_library_fn
    exists = os.path.isfile if exists_fn is None else exists_fn
    candidates: list[str] = []

    try:
        found = finder("opus")
    except Exception:
        found = None
    if found and exists(found):
        candidates.append(found)

    for directory in _get_windows_opus_search_dirs(env=env, extra_dirs=extra_dirs):
        for dll_name in WINDOWS_OPUS_DLL_NAMES:
            full_path = _join_dir_and_dll(directory, dll_name)
            if exists(full_path):
                candidates.append(full_path)

    return _dedupe_paths(candidates, case_insensitive=True)


def _register_dll_directory(directory: str) -> Any | None:
    """Register a DLL search directory via os.add_dll_directory and retain its cookie."""
    add_dll_dir = getattr(os, "add_dll_directory", None)
    if add_dll_dir is None or not directory:
        return None
    norm_key = os.path.normcase(directory).lower()
    if norm_key in _DLL_DIRECTORY_HANDLES:
        return _DLL_DIRECTORY_HANDLES[norm_key]
    try:
        handle = add_dll_dir(directory)
    except OSError:
        return None
    _DLL_DIRECTORY_HANDLES[norm_key] = handle
    return handle


def _get_opus_version_string(lib: Any) -> str | None:
    """Verify lib exposes opus_get_version_string and return its version string."""
    fn = getattr(lib, "opus_get_version_string", None)
    if not callable(fn):
        return None
    fn.restype = ctypes.c_char_p
    raw = fn()
    if isinstance(raw, bytes):
        return raw.decode("utf-8", errors="replace").strip() or None
    if isinstance(raw, str):
        return raw.strip() or None
    return None


def _format_opus_load_error(path: str, exc: OSError) -> str:
    """Format a clear error message for Windows DLL loading failures."""
    winerror = getattr(exc, "winerror", None)
    msg = str(exc).strip()
    if winerror == 193:
        return (
            f"{path}: {msg} (architecture mismatch; ensure 64-bit Python uses a 64-bit Opus DLL)"
        )
    if winerror == 126 or "dependencies" in msg.lower():
        return (
            f"{path}: {msg} (a dependent DLL required by this Opus build may be missing; "
            "ensure the directory containing sibling runtime DLLs is present)"
        )
    return f"{path}: {msg}"


def _parent_dir_str(full_path: str) -> str:
    if "\\" in full_path and "/" not in full_path:
        idx = full_path.rfind("\\")
        return full_path[:idx] if idx > 0 else full_path
    return str(Path(full_path).parent)


def _load_and_verify_opus_cdll(full_path: str) -> tuple[Any, str | None]:
    """Load an Opus shared library by full path and verify opus_get_version_string."""
    _register_dll_directory(_parent_dir_str(full_path))
    lib = ctypes.CDLL(full_path)
    fn = getattr(lib, "opus_get_version_string", None)
    if not callable(fn):
        raise RuntimeError(
            f"{full_path} loaded but does not export required symbol 'opus_get_version_string'"
        )
    try:
        version = _get_opus_version_string(lib)
    except Exception as exc:
        raise RuntimeError(
            f"{full_path} loaded but calling 'opus_get_version_string' failed: {exc}"
        ) from exc
    return lib, version


def ensure_opus_loaded() -> tuple[bool, str]:
    """Ensure discord.opus is loaded across Linux, macOS, and Windows."""
    global _LOADED_OPUS_HANDLE, _LOADED_OPUS_PATH
    import discord.opus

    if discord.opus.is_loaded():
        if _LOADED_OPUS_PATH:
            return True, f"Loaded {_LOADED_OPUS_PATH}"
        loaded_lib = getattr(discord.opus, "_lib", None)
        lib_name = getattr(loaded_lib, "_name", None)
        if isinstance(lib_name, str) and lib_name.strip():
            return True, f"libopus already loaded ({lib_name})"
        return True, "libopus already loaded"

    if sys.platform == "win32":
        candidates = find_windows_opus_candidates()
        if not candidates:
            return (
                False,
                "libopus not found on Windows; searched opus.dll, libopus-0.dll, and "
                r"libopus.dll in PATH, C:\msys64\ucrt64\bin, and common install locations",
            )

        errors: list[str] = []
        for candidate in candidates:
            full_path = os.path.abspath(candidate) if os.path.exists(candidate) else candidate
            try:
                lib, version = _load_and_verify_opus_cdll(full_path)
                discord.opus.load_opus(full_path)
                if discord.opus.is_loaded():
                    _LOADED_OPUS_HANDLE = lib
                    _LOADED_OPUS_PATH = full_path
                    if version:
                        return True, f"Loaded {full_path} ({version})"
                    return True, f"Loaded {full_path}"
                errors.append(f"{full_path}: discord.opus.load_opus returned without loading library")
            except OSError as exc:
                errors.append(_format_opus_load_error(full_path, exc))
            except Exception as exc:
                errors.append(f"{full_path}: {exc}")

        return (
            False,
            f"Found Opus DLL candidate(s) but failed to load libopus: {'; '.join(errors)}",
        )

    # Linux and macOS behavior preserved
    candidates: list[str] = []
    found = ctypes.util.find_library("opus")
    if found:
        candidates.append(found)
    if sys.platform.startswith("linux"):
        candidates.extend(["libopus.so.0", "libopus.so"])
    elif sys.platform == "darwin":
        candidates.extend(["libopus.0.dylib", "libopus.dylib", "/opt/homebrew/lib/libopus.dylib"])

    for candidate in candidates:
        try:
            discord.opus.load_opus(candidate)
            if discord.opus.is_loaded():
                _LOADED_OPUS_PATH = candidate
                return True, f"Loaded {candidate}"
        except OSError:
            continue

    return False, "libopus not found; install system libopus (e.g. libopus0)"


def check_davey_support() -> tuple[bool, str]:
    """Verify davey (DAVE E2EE voice library) and PyNaCl are importable."""
    try:
        davey = importlib.import_module("davey")
    except Exception as exc:
        return False, f"davey import failed ({exc}); install discord.py[voice]>=2.7.1"

    try:
        importlib.import_module("nacl")
    except Exception as exc:
        return False, f"PyNaCl import failed ({exc}); install discord.py[voice]>=2.7.1"

    version = getattr(davey, "__version__", "installed")
    return True, f"davey {version} + PyNaCl ready (DAVE E2EE enabled)"


def check_ffmpeg_binary() -> tuple[bool, str]:
    """Check whether ffmpeg is available on PATH and report its version."""
    ffmpeg_path = shutil.which("ffmpeg")
    if not ffmpeg_path:
        return False, "ffmpeg not found on PATH; install FFmpeg"

    try:
        proc = subprocess.run(  # noqa: S603
            [ffmpeg_path, "-version"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        first_line = (
            (proc.stdout or proc.stderr).splitlines()[0] if (proc.stdout or proc.stderr) else ""
        )
        return True, f"{ffmpeg_path} ({first_line})"
    except Exception as exc:
        return False, f"ffmpeg execution failed: {exc}"


def check_deno_runtime() -> tuple[str, str]:
    """Check whether Deno >= 2.3.0 is installed for yt-dlp YouTube JS extraction."""
    deno_path = shutil.which("deno")
    if not deno_path:
        return (
            "warn",
            "deno not found on PATH; YouTube extraction will run in degraded mode (install Deno >= 2.3.0)",
        )
    try:
        proc = subprocess.run(  # noqa: S603
            [deno_path, "--version"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        output = (proc.stdout or "").strip()
        match = re.search(r"deno\s+(\d+)\.(\d+)\.(\d+)", output)
        if not match:
            return "warn", f"deno found at {deno_path} but version could not be parsed"
        major, minor, patch = int(match.group(1)), int(match.group(2)), int(match.group(3))
        if (major, minor, patch) < (2, 3, 0):
            return (
                "warn",
                f"deno {major}.{minor}.{patch} at {deno_path} is older than recommended 2.3.0",
            )
        return "ok", f"deno {major}.{minor}.{patch} ({deno_path})"
    except Exception as exc:
        return "warn", f"deno check failed: {exc}"


def check_sqlite_writable(db_path: Path) -> tuple[bool, str]:
    """Ensure SQLite path is a file path (not a directory) and its parent directory is writable."""
    if str(db_path) == ":memory:":
        return True, "Using in-memory SQLite database"
    if not str(db_path).strip() or db_path.is_dir():
        return False, f"SZECKBOT_DB_PATH must be a file path, not a directory ({db_path})"
    try:
        parent = db_path.parent
        parent.mkdir(parents=True, exist_ok=True)
        probe = parent / f".szeckbot_write_test_{os.getpid()}"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink(missing_ok=True)
        return True, f"SQLite directory writable ({parent.resolve()})"
    except OSError as exc:
        return False, f"SQLite directory not writable ({db_path.parent}): {exc}"


def run_preflight(config: BotConfig, *, require_token: bool = True) -> PreflightReport:
    """Run all startup preflight checks and return a structured report."""
    checks: list[DiagnosticCheck] = []

    if sys.version_info < (3, 12) or sys.version_info >= (3, 15):
        checks.append(
            DiagnosticCheck(
                name="python",
                status="warn",
                detail=(
                    f"Running Python {sys.version_info.major}.{sys.version_info.minor}; "
                    "recommended 3.12, 3.13, or 3.14"
                ),
                required=False,
            )
        )
    else:
        checks.append(
            DiagnosticCheck(
                name="python",
                status="ok",
                detail=f"Python {sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}",
            )
        )

    if require_token:
        if config.discord_token:
            checks.append(
                DiagnosticCheck(
                    name="discord_token",
                    status="ok",
                    detail="DISCORD_TOKEN configured",
                )
            )
        else:
            checks.append(
                DiagnosticCheck(
                    name="discord_token",
                    status="fail",
                    detail="DISCORD_TOKEN is missing; set it in environment or .env",
                )
            )

    backend = (config.audio_backend or "ffmpeg").strip().lower()
    ffmpeg_required = backend != "lavalink"

    if backend in {"lavalink", "auto"}:
        from szeckbot.audio.backend import parse_lavalink_nodes

        specs = parse_lavalink_nodes(config.lavalink_nodes)
        if specs:
            uris = ", ".join(s.uri for s in specs)
            checks.append(
                DiagnosticCheck(
                    name="lavalink_nodes",
                    status="ok",
                    detail=f"{len(specs)} node(s) configured ({uris}) [backend={backend}]",
                    required=backend == "lavalink",
                )
            )
        else:
            checks.append(
                DiagnosticCheck(
                    name="lavalink_nodes",
                    status="fail" if backend == "lavalink" else "warn",
                    detail="No valid Lavalink nodes parsed from SZECKBOT_LAVALINK_NODES",
                    required=backend == "lavalink",
                )
            )

    ffmpeg_ok, ffmpeg_detail = check_ffmpeg_binary()
    checks.append(
        DiagnosticCheck(
            name="ffmpeg",
            status="ok" if ffmpeg_ok else ("fail" if ffmpeg_required else "warn"),
            detail=ffmpeg_detail
            if ffmpeg_ok or ffmpeg_required
            else f"{ffmpeg_detail} (optional when SZECKBOT_AUDIO_BACKEND=lavalink)",
            required=ffmpeg_required,
        )
    )

    opus_ok, opus_detail = ensure_opus_loaded()
    checks.append(
        DiagnosticCheck(
            name="libopus",
            status="ok" if opus_ok else ("fail" if ffmpeg_required else "warn"),
            detail=opus_detail
            if opus_ok or ffmpeg_required
            else f"{opus_detail} (handled remotely by Lavalink)",
            required=ffmpeg_required,
        )
    )

    davey_ok, davey_detail = check_davey_support()
    checks.append(
        DiagnosticCheck(
            name="dave_e2ee",
            status="ok" if davey_ok else ("fail" if ffmpeg_required else "warn"),
            detail=davey_detail
            if davey_ok or ffmpeg_required
            else f"{davey_detail} (handled remotely by Lavalink v4.2.0+)",
            required=ffmpeg_required,
        )
    )

    deno_status, deno_detail = check_deno_runtime()
    checks.append(
        DiagnosticCheck(
            name="deno",
            status=deno_status,
            detail=deno_detail,
            required=False,
        )
    )

    db_ok, db_detail = check_sqlite_writable(config.db_path)
    checks.append(
        DiagnosticCheck(
            name="sqlite_storage",
            status="ok" if db_ok else "fail",
            detail=db_detail,
        )
    )

    return PreflightReport(checks=checks)
