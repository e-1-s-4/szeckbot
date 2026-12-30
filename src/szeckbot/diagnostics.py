"""Startup preflight diagnostics for voice, media pipeline, and storage."""

from __future__ import annotations

import ctypes
import ctypes.util
import importlib
import logging
import os
import re
import shutil
import subprocess
import sys
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from szeckbot.config import BotConfig

logger = logging.getLogger(__name__)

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

# Keep loaded CDLL handles, discord.opus._lib reference, and optional DLL dir cookies alive.
_DLL_DIRECTORY_HANDLES: dict[str, Any] = {}
_LOADED_OPUS_HANDLE: Any = None
_LOADED_DISCORD_OPUS_LIB: Any = None
_LOADED_OPUS_PATH: str | None = None
_LOADED_OPUS_VERSION: str | None = None


@dataclass(frozen=True, slots=True)
class DiagnosticCheck:
    name: str
    status: str  # "ok", "warn", "fail"
    detail: str
    required: bool = True
    fix: str = ""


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
            if check.fix and check.status in {"warn", "fail"}:
                lines.append(f"         Fix: {check.fix}")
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


def _is_windows_platform() -> bool:
    return sys.platform == "win32" or os.name == "nt"


def _env_get(env: Mapping[str, str], key: str) -> str:
    if key in env:
        return env[key]
    key_lower = key.lower()
    for env_key, env_val in env.items():
        if env_key.lower() == key_lower:
            return env_val
    return ""


def _safe_parent_dir(path_str: str) -> str:
    if not path_str:
        return ""
    try:
        return str(Path(path_str).resolve().parent)
    except OSError:
        return _parent_dir_str(path_str)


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

    msystem_prefix = _env_get(active_env, "MSYSTEM_PREFIX").strip()
    if msystem_prefix:
        dirs.append(_join_dir_and_dll(msystem_prefix, "bin"))

    msys2_root = _env_get(active_env, "MSYS2_ROOT").strip()
    if msys2_root:
        for sub in ("ucrt64", "mingw64", "clang64", "usr"):
            dirs.append(_join_dir_and_dll(_join_dir_and_dll(msys2_root, sub), "bin"))

    dirs.extend(WINDOWS_OPUS_SEARCH_DIRS)

    raw_path = _env_get(active_env, "PATH")
    if raw_path:
        sep = ";" if (";" in raw_path or _is_windows_platform()) else os.pathsep
        for entry in raw_path.split(sep):
            cleaned = entry.strip().strip('"')
            if cleaned:
                dirs.append(cleaned)

    # Conda / Python executable / virtualenv locations
    exe_dir = _safe_parent_dir(sys.executable) if sys.executable else ""
    if exe_dir:
        dirs.append(exe_dir)
    if sys.prefix:
        dirs.append(str(Path(sys.prefix) / "Library" / "bin"))
        dirs.append(str(Path(sys.prefix) / "bin"))

    ffmpeg_path = shutil.which("ffmpeg")
    if ffmpeg_path:
        ffmpeg_dir = _safe_parent_dir(ffmpeg_path)
        if ffmpeg_dir:
            dirs.append(ffmpeg_dir)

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

    for directory in _get_windows_opus_search_dirs(env=env, extra_dirs=extra_dirs):
        for dll_name in WINDOWS_OPUS_DLL_NAMES:
            full_path = _join_dir_and_dll(directory, dll_name)
            if exists(full_path):
                candidates.append(full_path)

    # Also include ctypes.util.find_library("opus") as a secondary source if it resolves to a real file.
    try:
        found = finder("opus")
    except Exception:
        found = None
    if found and exists(found):
        candidates.append(os.path.abspath(found) if os.path.exists(found) else found)

    return _dedupe_paths(candidates, case_insensitive=True)


def _register_dll_directory(directory: str) -> Any | None:
    """Optionally register a DLL directory via os.add_dll_directory and retain its cookie.

    Never requires add_dll_directory to exist (neither on os nor on ctypes).
    """
    add_dll_dir = getattr(os, "add_dll_directory", None)
    if not callable(add_dll_dir) or not directory:
        return None
    norm_key = os.path.normcase(directory).lower()
    if norm_key in _DLL_DIRECTORY_HANDLES:
        return _DLL_DIRECTORY_HANDLES[norm_key]
    try:
        handle = add_dll_dir(directory)
    except (AttributeError, NotImplementedError, OSError):
        return None
    _DLL_DIRECTORY_HANDLES[norm_key] = handle
    return handle


def _get_opus_version_string(lib: Any) -> str | None:
    """Verify lib exposes opus_get_version_string (restype=c_char_p) and return its version string."""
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
        return f"{path}: {msg} (architecture mismatch; ensure 64-bit Python uses a 64-bit Opus DLL)"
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


def get_loaded_opus_info() -> dict[str, Any]:
    """Return metadata about the retained Opus library loaded in this process."""
    return {
        "path": _LOADED_OPUS_PATH,
        "version": _LOADED_OPUS_VERSION,
        "cdll_retained": _LOADED_OPUS_HANDLE is not None,
        "discord_lib_retained": _LOADED_DISCORD_OPUS_LIB is not None,
    }


def ensure_opus_loaded() -> tuple[bool, str]:
    """Ensure discord.opus is loaded and verified across Linux, macOS, and Windows."""
    global _LOADED_OPUS_HANDLE, _LOADED_DISCORD_OPUS_LIB, _LOADED_OPUS_PATH, _LOADED_OPUS_VERSION
    import discord.opus

    if discord.opus.is_loaded():
        loaded_lib = getattr(discord.opus, "_lib", None)
        if loaded_lib is not None and _LOADED_DISCORD_OPUS_LIB is None:
            _LOADED_DISCORD_OPUS_LIB = loaded_lib
        if _LOADED_OPUS_PATH:
            if _LOADED_OPUS_VERSION:
                return True, f"Loaded {_LOADED_OPUS_PATH} ({_LOADED_OPUS_VERSION})"
            return True, f"Loaded {_LOADED_OPUS_PATH}"
        lib_name = getattr(loaded_lib, "_name", None)
        if isinstance(lib_name, str) and lib_name.strip():
            return True, f"libopus already loaded ({lib_name})"
        return True, "libopus already loaded"

    if _is_windows_platform():
        candidates = find_windows_opus_candidates()
        if not candidates:
            return (
                False,
                "libopus not found on Windows; searched opus.dll, libopus-0.dll, and "
                r"libopus.dll in C:\msys64\ucrt64\bin, PATH, and common install locations",
            )

        errors: list[str] = []
        for candidate in candidates:
            full_path = os.path.abspath(candidate) if os.path.exists(candidate) else candidate
            try:
                lib, version = _load_and_verify_opus_cdll(full_path)
                discord.opus.load_opus(full_path)
                if not discord.opus.is_loaded():
                    errors.append(
                        f"{full_path}: discord.opus.load_opus returned without loading library"
                    )
                    continue

                discord_lib = getattr(discord.opus, "_lib", None)
                if discord_lib is not None and callable(
                    getattr(discord_lib, "opus_get_version_string", None)
                ):
                    discord_version = _get_opus_version_string(discord_lib)
                    if discord_version:
                        version = discord_version

                _LOADED_OPUS_HANDLE = lib
                _LOADED_DISCORD_OPUS_LIB = discord_lib
                _LOADED_OPUS_PATH = full_path
                _LOADED_OPUS_VERSION = version
                if version:
                    return True, f"Loaded {full_path} ({version})"
                return True, f"Loaded {full_path}"
            except OSError as exc:
                errors.append(_format_opus_load_error(full_path, exc))
            except Exception as exc:
                errors.append(f"{full_path}: {exc}")

        return (
            False,
            f"Found Opus DLL candidate(s) but failed to load libopus: {'; '.join(errors)}",
        )

    # Linux, macOS, and MSYS2/Cygwin POSIX Python support
    posix_candidates: list[str] = []
    if sys.platform in {"msys", "cygwin"}:
        for msys_dir in ("/ucrt64/bin", "/mingw64/bin", "/clang64/bin", "/usr/bin"):
            for dll_name in WINDOWS_OPUS_DLL_NAMES:
                msys_path = f"{msys_dir}/{dll_name}"
                if os.path.isfile(msys_path):
                    posix_candidates.append(msys_path)
    found = ctypes.util.find_library("opus")
    if found:
        posix_candidates.append(found)
    if sys.platform.startswith("linux"):
        posix_candidates.extend(["libopus.so.0", "libopus.so"])
    elif sys.platform == "darwin":
        posix_candidates.extend(
            ["libopus.0.dylib", "libopus.dylib", "/opt/homebrew/lib/libopus.dylib"]
        )

    for candidate in posix_candidates:
        try:
            discord.opus.load_opus(candidate)
            if discord.opus.is_loaded():
                discord_lib = getattr(discord.opus, "_lib", None)
                posix_version: str | None = None
                if discord_lib is not None and callable(
                    getattr(discord_lib, "opus_get_version_string", None)
                ):
                    try:
                        posix_version = _get_opus_version_string(discord_lib)
                    except Exception:
                        posix_version = None
                _LOADED_DISCORD_OPUS_LIB = discord_lib
                _LOADED_OPUS_PATH = candidate
                _LOADED_OPUS_VERSION = posix_version
                if posix_version:
                    return True, f"Loaded {candidate} ({posix_version})"
                return True, f"Loaded {candidate}"
        except OSError:
            continue

    return False, "libopus not found; install system libopus (e.g. libopus0)"


def _parse_semver_tuple(raw: str) -> tuple[int, int, int] | None:
    match = re.search(r"(\d+)\.(\d+)(?:\.(\d+))?", raw or "")
    if not match:
        return None
    return (int(match.group(1)), int(match.group(2)), int(match.group(3) or 0))


def check_davey_compatibility() -> tuple[str, str]:
    """Verify davey + PyNaCl availability and warn on davey>=0.2.0 with unpatched discord.py<2.8."""
    try:
        davey = importlib.import_module("davey")
    except Exception as exc:
        return "fail", f"davey import failed ({exc}); install discord.py[voice]>=2.7.1"

    try:
        importlib.import_module("nacl")
    except Exception as exc:
        return "fail", f"PyNaCl import failed ({exc}); install discord.py[voice]>=2.7.1"

    version = str(getattr(davey, "__version__", "installed"))
    davey_ver = _parse_semver_tuple(version)
    discord_ver: tuple[int, int, int] | None = None
    try:
        discord_mod = importlib.import_module("discord")
        discord_ver = _parse_semver_tuple(str(getattr(discord_mod, "__version__", "")))
    except Exception:
        discord_ver = None

    if (
        davey_ver is not None
        and davey_ver >= (0, 2, 0)
        and (discord_ver is None or discord_ver < (2, 8, 0))
    ):
        return (
            "warn",
            f"davey {version} with discord.py can cause silent audio on joins/transitions "
            "(Rapptz/discord.py PR #10548); pin davey>=0.1.7,<0.2 or verify the runtime compat patch.",
        )

    return "ok", f"davey {version} + PyNaCl ready (DAVE E2EE enabled)"


def check_davey_support() -> tuple[bool, str]:
    """Verify davey (DAVE E2EE voice library) and PyNaCl are importable."""
    status, detail = check_davey_compatibility()
    return status != "fail", detail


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
    """Check whether Deno >= 2.3.0 (or fallback Node >= 22) is installed for yt-dlp EJS."""
    deno_path = shutil.which("deno")
    if not deno_path:
        node_path = shutil.which("node")
        if node_path:
            try:
                node_proc = subprocess.run(  # noqa: S603
                    [node_path, "--version"],
                    capture_output=True,
                    text=True,
                    timeout=5,
                    check=False,
                )
                node_out = (node_proc.stdout or "").strip()
                node_match = re.search(r"v?(\d+)\.(\d+)\.(\d+)", node_out)
                if node_match and int(node_match.group(1)) >= 22:
                    return (
                        "warn",
                        f"deno not found on PATH; using Node {node_match.group(0)} ({node_path}) "
                        "as explicit yt-dlp EJS fallback (install Deno >= 2.3.0 for default runtime)",
                    )
            except Exception as exc:
                logger.debug("Node fallback probe failed: %s", exc)
        return (
            "warn",
            "deno not found on PATH (and no Node >= 22 fallback); YouTube extraction will run in "
            "degraded mode (install Deno >= 2.3.0)",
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


def check_discord_token_online(
    token: str,
    *,
    message_content_intent: bool = False,
    timeout_seconds: float = 6.0,
) -> list[DiagnosticCheck]:
    """Validate DISCORD_TOKEN and optional Message Content intent against Discord's REST API."""
    import json
    import urllib.error
    import urllib.request

    results: list[DiagnosticCheck] = []
    if not token or not token.strip():
        return [
            DiagnosticCheck(
                name="discord_token",
                status="fail",
                detail="DISCORD_TOKEN is missing; set it in environment or .env",
            )
        ]

    headers = {
        "Authorization": f"Bot {token.strip()}",
        "User-Agent": "Szeckbot-Preflight (https://github.com/e-1-s-4/szeckbot)",
    }
    req = urllib.request.Request("https://discord.com/api/v10/users/@me", headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout_seconds) as resp:  # noqa: S310
            data = json.loads(resp.read().decode("utf-8"))
            bot_user = data.get("username", "unknown")
            results.append(
                DiagnosticCheck(
                    name="discord_token",
                    status="ok",
                    detail=f"DISCORD_TOKEN verified online as @{bot_user}",
                )
            )
    except urllib.error.HTTPError as exc:
        if exc.code in {401, 403}:
            return [
                DiagnosticCheck(
                    name="discord_token",
                    status="fail",
                    detail=f"DISCORD_TOKEN rejected by Discord API (HTTP {exc.code})",
                    fix="Verify your bot token in the Discord Developer Portal (Bot -> Reset Token).",
                )
            ]
        return [
            DiagnosticCheck(
                name="discord_token",
                status="warn",
                detail=f"Could not verify DISCORD_TOKEN online (HTTP {exc.code})",
                required=False,
            )
        ]
    except Exception as exc:
        return [
            DiagnosticCheck(
                name="discord_token",
                status="warn",
                detail=f"Online token check skipped ({exc})",
                required=False,
            )
        ]

    app_req = urllib.request.Request(
        "https://discord.com/api/v10/oauth2/applications/@me", headers=headers
    )
    try:
        with urllib.request.urlopen(app_req, timeout=timeout_seconds) as resp:  # noqa: S310
            app_data = json.loads(resp.read().decode("utf-8"))
            flags = int(app_data.get("flags") or 0)
            has_msg_content = bool(flags & ((1 << 18) | (1 << 19)))
            if message_content_intent and not has_msg_content:
                results.append(
                    DiagnosticCheck(
                        name="discord_intents",
                        status="fail",
                        detail=(
                            "SZECKBOT_MESSAGE_CONTENT_INTENT=true, but Message Content Intent "
                            "is not enabled on this Discord application."
                        ),
                        fix=(
                            "Enable 'Message Content Intent' in the Developer Portal or set "
                            "SZECKBOT_MESSAGE_CONTENT_INTENT=false."
                        ),
                    )
                )
            else:
                results.append(
                    DiagnosticCheck(
                        name="discord_intents",
                        status="ok",
                        detail=(
                            "Message Content Intent enabled"
                            if has_msg_content
                            else "Standard intents OK (Message Content Intent not required)"
                        ),
                        required=False,
                    )
                )
    except Exception as exc:
        results.append(
            DiagnosticCheck(
                name="discord_intents",
                status="warn",
                detail=f"Could not verify Discord application intents online ({exc})",
                required=False,
            )
        )
    return results


def run_preflight(
    config: BotConfig,
    *,
    require_token: bool = True,
    online: bool = False,
) -> PreflightReport:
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

    if online and config.discord_token:
        checks.extend(
            check_discord_token_online(
                config.discord_token,
                message_content_intent=bool(getattr(config, "message_content_intent", False)),
            )
        )
    elif require_token:
        if config.discord_token:
            checks.append(
                DiagnosticCheck(
                    name="discord_token",
                    status="ok",
                    detail="DISCORD_TOKEN configured (use check-config without --offline to verify live)",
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
            weak_nodes = [
                s.uri for s in specs if (s.password or "").strip().lower() in _WEAK_SECRET_VALUES
            ]
            if weak_nodes:
                checks.append(
                    DiagnosticCheck(
                        name="lavalink_auth",
                        status="warn",
                        detail=(
                            f"Default or weak Lavalink password configured on {len(weak_nodes)} "
                            "node(s); rotate LAVALINK_SERVER_PASSWORD before exposing externally."
                        ),
                        required=False,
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

    davey_status, davey_detail = check_davey_compatibility()
    if davey_status == "fail" and not ffmpeg_required:
        davey_status = "warn"
        davey_detail = f"{davey_detail} (handled remotely by Lavalink v4.2.0+ / v4.3.0)"
    checks.append(
        DiagnosticCheck(
            name="dave_e2ee",
            status=davey_status,
            detail=davey_detail,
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

    ytdlp_status, ytdlp_detail = check_ytdlp_runtime(data_dir=config.db_path.parent)
    checks.append(
        DiagnosticCheck(
            name="yt_dlp",
            status=ytdlp_status,
            detail=ytdlp_detail,
            required=False,
        )
    )

    cookie_check = check_cookies_file(str(getattr(config, "ytdlp_cookies_file", "") or ""))
    if cookie_check is not None:
        checks.append(cookie_check)

    pot_provider_url = str(getattr(config, "pot_provider_url", "") or "")
    youtube_po_token = str(getattr(config, "youtube_po_token", "") or "")
    if pot_provider_url or youtube_po_token:
        mode = []
        pot_status = "ok"
        pot_note = "value redacted"
        if pot_provider_url:
            mode.append("provider-sidecar")
            parsed_pot = urlparse(pot_provider_url)
            pot_host = (parsed_pot.hostname or "").strip().lower()
            if pot_host == "0.0.0.0":  # noqa: S104
                pot_status = "warn"
                pot_note = (
                    "binds 0.0.0.0; bgutil is unauthenticated — use 127.0.0.1:4416 "
                    "or an internal Docker network hostname instead"
                )
            else:
                pot_note = (
                    "value redacted; ensure bgutil plugin/server versions match and note "
                    "PO tokens do not bypass banned datacenter IPs"
                )
        if youtube_po_token:
            mode.append("static-token")
        checks.append(
            DiagnosticCheck(
                name="youtube_po_token",
                status=pot_status,
                detail=f"PO-token configured ({', '.join(mode)}; {pot_note})",
                required=False,
            )
        )

    proxy_urls = tuple(getattr(config, "proxy_urls", ()) or ())
    if proxy_urls:
        from szeckbot.security.ssrf import SSRFError, validate_http_url

        valid_cnt = 0
        for p_url in proxy_urls:
            try:
                validate_http_url(p_url)
                valid_cnt += 1
            except SSRFError:
                continue
        checks.append(
            DiagnosticCheck(
                name="proxy_pool",
                status="ok" if valid_cnt == len(proxy_urls) else "warn",
                detail=f"{valid_cnt}/{len(proxy_urls)} proxy URL(s) passed SSRF validation",
                required=False,
            )
        )

    emoji_status, emoji_detail = check_emoji_pack()
    checks.append(
        DiagnosticCheck(
            name="emoji_pack",
            status=emoji_status,
            detail=emoji_detail,
            required=False,
        )
    )

    locale_status, locale_detail = check_locale_catalog()
    checks.append(
        DiagnosticCheck(
            name="locales",
            status=locale_status,
            detail=locale_detail,
            required=False,
        )
    )

    lastfm_key = getattr(config, "lastfm_api_key", "")
    lastfm_secret = getattr(config, "lastfm_api_secret", "")
    if lastfm_key or lastfm_secret:
        configured = bool(lastfm_key and lastfm_secret)
        checks.append(
            DiagnosticCheck(
                name="lastfm",
                status="ok" if configured else "warn",
                detail=(
                    "Last.fm API credentials configured (per-user linking via /lastfm link)"
                    if configured
                    else "Both SZECKBOT_LASTFM_API_KEY and SZECKBOT_LASTFM_API_SECRET are required"
                ),
                required=False,
            )
        )

    spotify_id = getattr(config, "spotify_client_id", "")
    spotify_secret = getattr(config, "spotify_client_secret", "")
    if spotify_id or spotify_secret:
        configured = bool(spotify_id and spotify_secret)
        checks.append(
            DiagnosticCheck(
                name="spotify",
                status="ok" if configured else "warn",
                detail=(
                    "Spotify OAuth configured (metadata-only own-playlist linking via /spotify link; "
                    "Spotify developer-app limits apply)"
                    if configured
                    else "Both SPOTIFY_CLIENT_ID and SPOTIFY_CLIENT_SECRET are required"
                ),
                required=False,
            )
        )

    session_secret = str(getattr(config, "session_secret", "") or "")
    oauth_configured = bool(getattr(config, "discord_client_id", ""))
    public_url = str(getattr(config, "public_url", "") or "").strip().lower()
    session_check = evaluate_session_secret(
        session_secret,
        required_for_features=bool(
            (lastfm_key and lastfm_secret)
            or (spotify_id and spotify_secret)
            or oauth_configured
            or public_url.startswith("https://")
        ),
    )
    if session_check is not None:
        checks.append(session_check)

    obf_status, obf_detail = check_channel_obfuscation_readiness()
    checks.append(
        DiagnosticCheck(
            name="channel_obfuscation",
            status=obf_status,
            detail=obf_detail,
            required=False,
        )
    )

    return PreflightReport(checks=checks)


_WEAK_SECRET_VALUES: frozenset[str] = frozenset(
    {"changeme", "secret", "password", "default", "youshallnotpass", "test", "admin"}
)


def evaluate_session_secret(
    secret: str,
    *,
    required_for_features: bool = False,
) -> DiagnosticCheck | None:
    """Validate SZECKBOT_SESSION_SECRET presence and basic strength without echoing its value."""
    cleaned = (secret or "").strip()
    if not cleaned:
        if not required_for_features:
            return None
        return DiagnosticCheck(
            name="session_secret",
            status="warn",
            detail=(
                "SZECKBOT_SESSION_SECRET is not set; configure a random 32+ character value "
                "so sessions and linked Last.fm/Spotify accounts remain stable across restarts "
                "and token rotations."
            ),
            required=False,
        )
    if cleaned.lower() in _WEAK_SECRET_VALUES or len(cleaned) < 32:
        return DiagnosticCheck(
            name="session_secret",
            status="warn",
            detail=(
                "SZECKBOT_SESSION_SECRET is shorter than 32 characters or uses a weak "
                "placeholder; generate a random secret (e.g. `openssl rand -hex 32`)."
            ),
            required=False,
        )
    return None


def check_channel_obfuscation_readiness() -> tuple[str, str]:
    """Verify Nov-16, 2026 Discord private-channel obfuscation guards use flag bit 17 strictly."""
    try:
        from szeckbot.audio.persistence import (
            CHANNEL_OBFUSCATED_FLAG,
            is_obfuscated_channel,
        )

        class _FlagProbe:
            name = "private"
            flags = CHANNEL_OBFUSCATED_FLAG

        class _LiteralNameProbe:
            name = "___hidden___"
            flags = 0

        if is_obfuscated_channel(_FlagProbe()) and not is_obfuscated_channel(_LiteralNameProbe()):
            return (
                "ok",
                "Private-channel obfuscation guards active (strict CHANNEL_OBFUSCATED flag bit 17)",
            )
        return "warn", "Channel obfuscation guard probe returned unexpected result"
    except Exception as exc:
        return "warn", f"Could not verify channel obfuscation guards: {exc}"


def check_cookies_file(cookies_file: str) -> DiagnosticCheck | None:
    """Inspect cookie file existence and POSIX permissions without ever reading its contents."""
    import stat

    raw = (cookies_file or "").strip()
    if not raw:
        return None
    path = Path(raw).expanduser()
    if not path.is_file():
        return DiagnosticCheck(
            name="cookies_file",
            status="warn",
            detail=f"Configured cookies file not found: {path.name}",
            required=False,
        )
    if os.name == "posix":
        try:
            mode = stat.S_IMODE(path.stat().st_mode)
        except OSError as exc:
            return DiagnosticCheck(
                name="cookies_file",
                status="warn",
                detail=f"Could not stat cookies file {path.name}: {exc}",
                required=False,
            )
        if mode & 0o077:
            return DiagnosticCheck(
                name="cookies_file",
                status="warn",
                detail=(
                    f"{path.name} permissions are {mode:o} (looser than 600); "
                    "run `chmod 600` to protect session cookies"
                ),
                required=False,
            )
    return DiagnosticCheck(
        name="cookies_file",
        status="ok",
        detail=f"{path.name} present (contents never logged)",
        required=False,
    )


def check_ytdlp_runtime(*, data_dir: Path | None = None) -> tuple[str, str]:
    """Check yt-dlp, yt-dlp-ejs, and optional managed binary version + last update time."""
    managed_note = ""
    if data_dir is not None and str(data_dir) != ":memory:":
        try:
            from szeckbot.providers.ytdlp_updater import YtDlpUpdater

            st = YtDlpUpdater(data_dir).get_status()
            if st.exists or st.version or st.last_updated_at:
                ver_lbl = st.version or "unknown"
                upd_lbl = st.last_updated_at or "never"
                managed_note = f"; managed binary={ver_lbl} (updated: {upd_lbl})"
        except Exception:
            managed_note = ""

    try:
        mod = importlib.import_module("yt_dlp")
        ver = getattr(getattr(mod, "version", None), "__version__", "unknown")
        try:
            importlib.import_module("yt_dlp_ejs")
        except Exception:
            return (
                "warn",
                f"yt-dlp {ver} installed, but yt-dlp-ejs is missing "
                f"(install 'yt-dlp[default]' and 'yt-dlp-ejs' for YouTube JS challenges){managed_note}",
            )
        return "ok", f"yt-dlp {ver} + yt-dlp-ejs installed{managed_note}"
    except Exception:
        exe = shutil.which("yt-dlp")
        if exe:
            return "ok", f"yt-dlp binary found at {exe}{managed_note}"
    return (
        "warn",
        f"yt-dlp not found (required for YouTube/SoundCloud fallback extraction){managed_note}",
    )


def check_emoji_pack() -> tuple[str, str]:
    """Verify bundled Application Emoji manifest and PNG/GIF/SVG asset parity."""
    import json

    env_override = os.getenv("SZECKBOT_ASSETS_DIR", "").strip()
    candidates = [
        Path(env_override) / "emojis" if env_override else None,
        Path(__file__).resolve().parents[2] / "assets" / "emojis",
        Path.cwd() / "assets" / "emojis",
    ]
    assets_root = next(
        (c for c in candidates if c is not None and (c / "manifest.json").is_file()),
        candidates[1] if candidates[1] is not None else Path.cwd() / "assets" / "emojis",
    )
    manifest_path = assets_root / "manifest.json"
    if not manifest_path.is_file():
        return "warn", "assets/emojis/manifest.json not found (Unicode fallback will be used)"
    try:
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
        entries = data.get("emojis", {})
        if isinstance(entries, dict):
            names_and_meta = list(entries.items())
        elif isinstance(entries, list):
            names_and_meta = [
                (str(item.get("name", "")), item) for item in entries if isinstance(item, dict)
            ]
        else:
            names_and_meta = []
        if not names_and_meta:
            return "warn", "assets/emojis/manifest.json has no emoji entries"
        missing = 0
        for name, meta in names_and_meta:
            if not name:
                continue
            rel_file = meta.get("file") if isinstance(meta, dict) else None
            rel_svg = meta.get("svg") if isinstance(meta, dict) else None
            has_raster = (
                (isinstance(rel_file, str) and (assets_root / rel_file).is_file())
                or (assets_root / "png" / f"{name}.png").is_file()
                or (assets_root / "png" / f"{name}.gif").is_file()
            )
            has_svg = (isinstance(rel_svg, str) and (assets_root / rel_svg).is_file()) or (
                assets_root / "svg" / f"{name}.svg"
            ).is_file()
            if not has_raster or not has_svg:
                missing += 1
        if missing:
            return "warn", f"{len(names_and_meta)} manifest emojis, {missing} missing asset(s)"
        return "ok", f"{len(names_and_meta)} bundled Application Emojis verified"
    except Exception as exc:
        return "warn", f"Could not validate emoji manifest: {exc}"


def check_locale_catalog() -> tuple[str, str]:
    """Verify all supported locales define the same translation keys as English."""
    try:
        from szeckbot.i18n import MESSAGES

        base_keys = set(MESSAGES.get("en", {}).keys())
        if not base_keys:
            return "warn", "English locale catalog is empty"
        drift = [
            f"{loc} (missing {len(base_keys - set(entries.keys()))})"
            for loc, entries in MESSAGES.items()
            if loc != "en" and base_keys - set(entries.keys())
        ]
        if drift:
            return "warn", f"Locale key drift detected: {', '.join(drift)}"
        return "ok", f"{len(MESSAGES)} locales synced ({len(base_keys)} keys each)"
    except Exception as exc:
        return "warn", f"Could not inspect locale catalog: {exc}"
