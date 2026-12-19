"""Tests for startup preflight diagnostics and operational metrics."""

from __future__ import annotations

from pathlib import Path

import pytest

from szeckbot.config import BotConfig
from szeckbot.diagnostics import OperationalMetrics, check_davey_support, run_preflight


def test_davey_and_pynacl_importable() -> None:
    ok, detail = check_davey_support()
    assert ok is True
    assert "davey" in detail.lower()


def test_preflight_requires_token_when_enabled(tmp_path: Path) -> None:
    cfg = BotConfig(
        discord_token="",
        dev_guild_id=None,
        db_path=tmp_path / "db.sqlite",
        log_level="INFO",
        log_dir=None,
        health_file=tmp_path / "health",
        user_agent="Szeckbot/2.0.0",
        sponsorblock_enabled=True,
    )
    report = run_preflight(cfg, require_token=True)
    assert report.ok is False
    token_check = next(c for c in report.checks if c.name == "discord_token")
    assert token_check.status == "fail"


def test_preflight_passes_without_token_when_optional(bot_config: BotConfig) -> None:
    report = run_preflight(bot_config, require_token=False)
    # ffmpeg, libopus, davey, and sqlite_storage are all present in container & CI
    required_failures = [c for c in report.checks if c.required and c.status == "fail"]
    assert required_failures == []
    assert "Szeckbot Preflight Diagnostics" in report.format_summary()


def test_preflight_detects_unwritable_db_dir(tmp_path: Path) -> None:
    blocking_file = tmp_path / "not_a_dir"
    blocking_file.write_text("x", encoding="utf-8")
    cfg = BotConfig(
        discord_token="dummy",
        dev_guild_id=None,
        db_path=blocking_file / "szeckbot.db",
        log_level="INFO",
        log_dir=None,
        health_file=tmp_path / "health",
        user_agent="Szeckbot/2.0.0",
        sponsorblock_enabled=True,
    )
    report = run_preflight(cfg, require_token=True)
    db_check = next(c for c in report.checks if c.name == "sqlite_storage")
    assert db_check.status == "fail"
    assert report.ok is False


def test_operational_metrics_tracking() -> None:
    metrics = OperationalMetrics()
    metrics.record_db_latency(2.0)
    metrics.record_db_latency(6.0)
    assert metrics.last_db_latency_ms == pytest.approx(6.0)
    assert metrics.avg_db_latency_ms == pytest.approx(4.0)

    metrics.cache_hits = 3
    metrics.cache_misses = 1
    assert metrics.cache_hit_rate == pytest.approx(0.75)


def test_empty_db_and_health_env_vars_use_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SZECKBOT_DB_PATH", "   ")
    monkeypatch.setenv("SZECKBOT_HEALTH_FILE", "")
    cfg = BotConfig.from_env(load_dotenv_file=False)
    assert cfg.db_path == Path("./data/szeckbot.db")
    assert cfg.health_file.name == "szeckbot.health"


def test_preflight_rejects_directory_as_db_path(tmp_path: Path) -> None:
    from szeckbot.diagnostics import check_sqlite_writable

    ok, detail = check_sqlite_writable(tmp_path)
    assert ok is False
    assert "directory" in detail.lower()


def test_find_windows_opus_candidates_includes_msys2_ucrt64_and_path(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from szeckbot.diagnostics import find_windows_opus_candidates

    existing = {
        r"c:\msys64\ucrt64\bin\libopus-0.dll",
        r"c:\custom\opus\libopus.dll",
        r"c:\custom\opus\opus.dll",
    }
    monkeypatch.setattr("szeckbot.diagnostics.shutil.which", lambda _: None)
    candidates = find_windows_opus_candidates(
        env={"PATH": r"C:\custom\opus;C:\MSYS64\UCRT64\BIN"},
        find_library_fn=lambda _: None,
        exists_fn=lambda path: path.lower() in existing,
    )
    lowered = [p.lower() for p in candidates]
    assert r"c:\msys64\ucrt64\bin\libopus-0.dll" in lowered
    assert r"c:\custom\opus\opus.dll" in lowered
    assert r"c:\custom\opus\libopus.dll" in lowered
    assert len(lowered) == len(set(lowered))


def test_ensure_opus_loaded_windows_retains_dll_dir_handle_and_verifies_symbol(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import sys
    import types

    from szeckbot import diagnostics

    dll_path = r"C:\msys64\ucrt64\bin\libopus-0.dll"
    added_dirs: list[str] = []
    loaded_cdll_paths: list[str] = []
    discord_load_paths: list[str] = []
    handle_cookie = object()
    state = {"loaded": False}

    fake_opus = types.ModuleType("discord.opus")
    fake_opus.is_loaded = lambda: state["loaded"]  # type: ignore[attr-defined]

    def _fake_load_opus(path: str) -> None:
        discord_load_paths.append(path)
        state["loaded"] = True

    fake_opus.load_opus = _fake_load_opus  # type: ignore[attr-defined]

    class _FakeFunc:
        restype: object = None

        def __call__(self) -> bytes:
            return b"libopus 1.5.2"

    fake_lib = types.SimpleNamespace(opus_get_version_string=_FakeFunc())

    fake_discord = types.ModuleType("discord")
    fake_discord.opus = fake_opus  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "discord", fake_discord)
    monkeypatch.setitem(sys.modules, "discord.opus", fake_opus)
    monkeypatch.setattr(diagnostics.sys, "platform", "win32")
    monkeypatch.setattr(
        diagnostics.os,
        "add_dll_directory",
        lambda d: (added_dirs.append(d), handle_cookie)[1],
        raising=False,
    )
    monkeypatch.setattr(
        diagnostics.ctypes, "CDLL", lambda p: (loaded_cdll_paths.append(p), fake_lib)[1]
    )
    monkeypatch.setattr(diagnostics, "find_windows_opus_candidates", lambda: [dll_path])
    monkeypatch.setattr(diagnostics, "_DLL_DIRECTORY_HANDLES", {})
    monkeypatch.setattr(diagnostics, "_LOADED_OPUS_HANDLE", None)
    monkeypatch.setattr(diagnostics, "_LOADED_OPUS_PATH", None)

    ok, detail = diagnostics.ensure_opus_loaded()
    assert ok is True
    assert dll_path in detail
    assert "libopus 1.5.2" in detail
    assert added_dirs == [r"C:\msys64\ucrt64\bin"]
    assert list(diagnostics._DLL_DIRECTORY_HANDLES.values()) == [handle_cookie]
    assert loaded_cdll_paths == [dll_path]
    assert discord_load_paths == [dll_path]
    assert diagnostics._LOADED_OPUS_HANDLE is fake_lib
    assert dll_path == diagnostics._LOADED_OPUS_PATH


def test_ensure_opus_loaded_windows_reports_missing_dependency_and_arch_mismatch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import sys
    import types

    from szeckbot import diagnostics

    dep_path = r"C:\msys64\ucrt64\bin\libopus-0.dll"
    arch_path = r"C:\tools\opus\opus.dll"

    fake_opus = types.ModuleType("discord.opus")
    fake_opus.is_loaded = lambda: False  # type: ignore[attr-defined]
    fake_opus.load_opus = lambda _: None  # type: ignore[attr-defined]

    def _failing_cdll(path: str) -> object:
        err = OSError("Could not find module or one of its dependencies")
        err.winerror = 126 if path == dep_path else 193  # type: ignore[attr-defined]
        raise err

    fake_discord = types.ModuleType("discord")
    fake_discord.opus = fake_opus  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "discord", fake_discord)
    monkeypatch.setitem(sys.modules, "discord.opus", fake_opus)
    monkeypatch.setattr(diagnostics.sys, "platform", "win32")
    monkeypatch.setattr(diagnostics.os, "add_dll_directory", lambda _: object(), raising=False)
    monkeypatch.setattr(diagnostics.ctypes, "CDLL", _failing_cdll)
    monkeypatch.setattr(diagnostics, "find_windows_opus_candidates", lambda: [dep_path, arch_path])
    monkeypatch.setattr(diagnostics, "_DLL_DIRECTORY_HANDLES", {})
    monkeypatch.setattr(diagnostics, "_LOADED_OPUS_HANDLE", None)
    monkeypatch.setattr(diagnostics, "_LOADED_OPUS_PATH", None)

    ok, detail = diagnostics.ensure_opus_loaded()
    assert ok is False
    assert dep_path in detail
    assert "dependent dll" in detail.lower()
    assert arch_path in detail
    assert "architecture mismatch" in detail.lower()


def test_ensure_opus_loaded_windows_rejects_missing_symbol_and_tries_next(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import sys
    import types

    from szeckbot import diagnostics

    bad_path = r"C:\broken\opus.dll"
    good_path = r"C:\msys64\ucrt64\bin\libopus-0.dll"
    state = {"loaded": False}

    fake_opus = types.ModuleType("discord.opus")
    fake_opus.is_loaded = lambda: state["loaded"]  # type: ignore[attr-defined]
    fake_opus.load_opus = lambda p: state.__setitem__("loaded", p == good_path)  # type: ignore[attr-defined]

    class _FakeFunc:
        restype: object = None

        def __call__(self) -> bytes:
            return b"libopus 1.5.2"

    good_lib = types.SimpleNamespace(opus_get_version_string=_FakeFunc())

    fake_discord = types.ModuleType("discord")
    fake_discord.opus = fake_opus  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "discord", fake_discord)
    monkeypatch.setitem(sys.modules, "discord.opus", fake_opus)
    monkeypatch.setattr(diagnostics.sys, "platform", "win32")
    monkeypatch.setattr(diagnostics.os, "add_dll_directory", lambda _: object(), raising=False)
    monkeypatch.setattr(
        diagnostics.ctypes,
        "CDLL",
        lambda p: object() if p == bad_path else good_lib,
    )
    monkeypatch.setattr(diagnostics, "find_windows_opus_candidates", lambda: [bad_path, good_path])
    monkeypatch.setattr(diagnostics, "_DLL_DIRECTORY_HANDLES", {})
    monkeypatch.setattr(diagnostics, "_LOADED_OPUS_HANDLE", None)
    monkeypatch.setattr(diagnostics, "_LOADED_OPUS_PATH", None)

    ok, detail = diagnostics.ensure_opus_loaded()
    assert ok is True
    assert good_path in detail


def test_ensure_opus_loaded_preserves_linux_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import sys
    import types

    from szeckbot import diagnostics

    attempted: list[str] = []
    state = {"loaded": False}

    fake_opus = types.ModuleType("discord.opus")
    fake_opus.is_loaded = lambda: state["loaded"]  # type: ignore[attr-defined]

    def _fake_load(candidate: str) -> None:
        attempted.append(candidate)
        if candidate == "libopus.so.0":
            state["loaded"] = True
            return
        raise OSError("not found")

    fake_opus.load_opus = _fake_load  # type: ignore[attr-defined]

    fake_discord = types.ModuleType("discord")
    fake_discord.opus = fake_opus  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "discord", fake_discord)
    monkeypatch.setitem(sys.modules, "discord.opus", fake_opus)
    monkeypatch.setattr(diagnostics.sys, "platform", "linux")
    monkeypatch.setattr(diagnostics.ctypes.util, "find_library", lambda _: None)
    monkeypatch.setattr(diagnostics, "_LOADED_OPUS_HANDLE", None)
    monkeypatch.setattr(diagnostics, "_LOADED_OPUS_PATH", None)

    ok, detail = diagnostics.ensure_opus_loaded()
    assert ok is True
    assert detail == "Loaded libopus.so.0"
    assert attempted == ["libopus.so.0"]


def test_ensure_opus_loaded_windows_without_add_dll_directory(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import sys
    import types

    from szeckbot import diagnostics

    dll_path = r"C:\msys64\ucrt64\bin\libopus-0.dll"

    class _FakeFunc:
        restype: object = None

        def __call__(self) -> bytes:
            return b"libopus 1.6.1"

    direct_lib = types.SimpleNamespace(opus_get_version_string=_FakeFunc())
    discord_lib = types.SimpleNamespace(opus_get_version_string=_FakeFunc())
    state = {"loaded": False}

    fake_opus = types.ModuleType("discord.opus")
    fake_opus.is_loaded = lambda: state["loaded"]  # type: ignore[attr-defined]
    fake_opus._lib = None  # type: ignore[attr-defined]

    def _fake_load_opus(path: str) -> None:
        assert path == dll_path
        state["loaded"] = True
        fake_opus._lib = discord_lib  # type: ignore[attr-defined]

    fake_opus.load_opus = _fake_load_opus  # type: ignore[attr-defined]
    fake_discord = types.ModuleType("discord")
    fake_discord.opus = fake_opus  # type: ignore[attr-defined]

    monkeypatch.setitem(sys.modules, "discord", fake_discord)
    monkeypatch.setitem(sys.modules, "discord.opus", fake_opus)
    monkeypatch.setattr(diagnostics.sys, "platform", "win32")
    monkeypatch.delattr(diagnostics.os, "add_dll_directory", raising=False)
    monkeypatch.setattr(diagnostics.ctypes, "CDLL", lambda _: direct_lib)
    monkeypatch.setattr(diagnostics, "find_windows_opus_candidates", lambda: [dll_path])
    monkeypatch.setattr(diagnostics, "_DLL_DIRECTORY_HANDLES", {})
    monkeypatch.setattr(diagnostics, "_LOADED_OPUS_HANDLE", None)
    monkeypatch.setattr(diagnostics, "_LOADED_DISCORD_OPUS_LIB", None)
    monkeypatch.setattr(diagnostics, "_LOADED_OPUS_PATH", None)
    monkeypatch.setattr(diagnostics, "_LOADED_OPUS_VERSION", None)

    ok, detail = diagnostics.ensure_opus_loaded()
    assert ok is True
    assert detail == r"Loaded C:\msys64\ucrt64\bin\libopus-0.dll (libopus 1.6.1)"
    assert direct_lib.opus_get_version_string.restype is diagnostics.ctypes.c_char_p
    assert discord_lib.opus_get_version_string.restype is diagnostics.ctypes.c_char_p
    assert diagnostics._LOADED_OPUS_HANDLE is direct_lib
    assert diagnostics._LOADED_DISCORD_OPUS_LIB is discord_lib


def test_ensure_opus_loaded_msys_posix_python(monkeypatch: pytest.MonkeyPatch) -> None:
    import sys
    import types

    from szeckbot import diagnostics

    msys_dll = "/ucrt64/bin/libopus-0.dll"

    class _FakeFunc:
        restype: object = None

        def __call__(self) -> bytes:
            return b"libopus 1.6.1"

    discord_lib = types.SimpleNamespace(opus_get_version_string=_FakeFunc())
    state = {"loaded": False}

    fake_opus = types.ModuleType("discord.opus")
    fake_opus.is_loaded = lambda: state["loaded"]  # type: ignore[attr-defined]
    fake_opus._lib = None  # type: ignore[attr-defined]

    def _fake_load(candidate: str) -> None:
        if candidate == msys_dll:
            state["loaded"] = True
            fake_opus._lib = discord_lib  # type: ignore[attr-defined]
            return
        raise OSError("missing")

    fake_opus.load_opus = _fake_load  # type: ignore[attr-defined]
    fake_discord = types.ModuleType("discord")
    fake_discord.opus = fake_opus  # type: ignore[attr-defined]

    monkeypatch.setitem(sys.modules, "discord", fake_discord)
    monkeypatch.setitem(sys.modules, "discord.opus", fake_opus)
    monkeypatch.setattr(diagnostics.sys, "platform", "msys")
    monkeypatch.setattr(diagnostics.os, "name", "posix")
    monkeypatch.setattr(diagnostics.os.path, "isfile", lambda p: p == msys_dll)
    monkeypatch.setattr(diagnostics.ctypes.util, "find_library", lambda _: None)
    monkeypatch.setattr(diagnostics, "_LOADED_OPUS_HANDLE", None)
    monkeypatch.setattr(diagnostics, "_LOADED_DISCORD_OPUS_LIB", None)
    monkeypatch.setattr(diagnostics, "_LOADED_OPUS_PATH", None)
    monkeypatch.setattr(diagnostics, "_LOADED_OPUS_VERSION", None)

    ok, detail = diagnostics.ensure_opus_loaded()
    assert ok is True
    assert detail == f"Loaded {msys_dll} (libopus 1.6.1)"


def test_opus_encoder_and_decoder_round_trip() -> None:
    import discord.opus

    from szeckbot.diagnostics import ensure_opus_loaded

    ok, detail = ensure_opus_loaded()
    assert ok is True
    assert "libopus" in detail.lower()
    encoder = discord.opus.Encoder()
    decoder = discord.opus.Decoder()
    silence = bytes(discord.opus.Encoder.FRAME_SIZE)
    packet = encoder.encode(silence, discord.opus.Encoder.SAMPLES_PER_FRAME)
    decoded = decoder.decode(packet)
    assert len(packet) > 0
    assert len(decoded) == discord.opus.Encoder.FRAME_SIZE


def test_windows_end_to_end_find_library_none_loads_ucrt64_dll(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import sys
    import types

    from szeckbot import diagnostics

    dll_path = r"C:\msys64\ucrt64\bin\libopus-0.dll"

    class _FakeFunc:
        restype: object = None

        def __call__(self) -> bytes:
            return b"libopus 1.6.1"

    direct_lib = types.SimpleNamespace(opus_get_version_string=_FakeFunc())
    discord_lib = types.SimpleNamespace(opus_get_version_string=_FakeFunc())
    state = {"loaded": False}
    loaded_cdll: list[str] = []
    loaded_discord: list[str] = []

    fake_opus = types.ModuleType("discord.opus")
    fake_opus.is_loaded = lambda: state["loaded"]  # type: ignore[attr-defined]
    fake_opus._lib = None  # type: ignore[attr-defined]

    def _fake_load(path: str) -> None:
        loaded_discord.append(path)
        state["loaded"] = True
        fake_opus._lib = discord_lib  # type: ignore[attr-defined]

    fake_opus.load_opus = _fake_load  # type: ignore[attr-defined]
    fake_discord = types.ModuleType("discord")
    fake_discord.opus = fake_opus  # type: ignore[attr-defined]

    monkeypatch.setitem(sys.modules, "discord", fake_discord)
    monkeypatch.setitem(sys.modules, "discord.opus", fake_opus)
    monkeypatch.setenv("PATH", r"C:\Windows\System32")
    monkeypatch.delenv("MSYSTEM_PREFIX", raising=False)
    monkeypatch.delenv("MSYS2_ROOT", raising=False)
    monkeypatch.setattr(diagnostics.sys, "platform", "win32")
    monkeypatch.setattr(diagnostics.shutil, "which", lambda _: None)
    monkeypatch.setattr(diagnostics.ctypes.util, "find_library", lambda _: None)
    monkeypatch.setattr(diagnostics.os.path, "isfile", lambda p: p == dll_path)
    monkeypatch.setattr(
        diagnostics.ctypes,
        "CDLL",
        lambda p: (loaded_cdll.append(p), direct_lib)[1],
    )
    monkeypatch.setattr(diagnostics, "_DLL_DIRECTORY_HANDLES", {})
    monkeypatch.setattr(diagnostics, "_LOADED_OPUS_HANDLE", None)
    monkeypatch.setattr(diagnostics, "_LOADED_DISCORD_OPUS_LIB", None)
    monkeypatch.setattr(diagnostics, "_LOADED_OPUS_PATH", None)
    monkeypatch.setattr(diagnostics, "_LOADED_OPUS_VERSION", None)

    ok, detail = diagnostics.ensure_opus_loaded()
    assert ok is True
    assert detail == r"Loaded C:\msys64\ucrt64\bin\libopus-0.dll (libopus 1.6.1)"
    assert loaded_cdll == [dll_path]
    assert loaded_discord == [dll_path]
    assert direct_lib.opus_get_version_string.restype is diagnostics.ctypes.c_char_p
    assert discord_lib.opus_get_version_string.restype is diagnostics.ctypes.c_char_p
    assert diagnostics._LOADED_OPUS_HANDLE is direct_lib
    assert diagnostics._LOADED_DISCORD_OPUS_LIB is discord_lib


def test_utility_cog_loads_without_resource_module(monkeypatch: pytest.MonkeyPatch) -> None:
    import importlib
    import sys

    from szeckbot.cogs import utility

    monkeypatch.setitem(sys.modules, "resource", None)
    monkeypatch.setattr(utility.sys, "platform", "win32")
    monkeypatch.setattr(utility, "resource", None)
    reloaded = importlib.reload(utility)
    try:
        assert reloaded.resource is None
        rss = reloaded._get_peak_rss_mb()
        assert rss is None or rss >= 0.0
    finally:
        monkeypatch.undo()
        importlib.reload(utility)
