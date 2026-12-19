"""Stdlib-runnable unit tests for cross-platform libopus discovery and loading."""

from __future__ import annotations

import importlib.util
import sys
import types
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
SRC_DIR = ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))


def _load_diagnostics_module() -> types.ModuleType:
    """Import szeckbot.diagnostics even when optional deps (dotenv/discord.py) are absent."""
    try:
        import szeckbot.diagnostics as mod

        return mod
    except ModuleNotFoundError:
        pkg_root = sys.modules.get("szeckbot") or types.ModuleType("szeckbot")
        pkg_root.__path__ = [str(SRC_DIR / "szeckbot")]
        sys.modules["szeckbot"] = pkg_root

        if "szeckbot.config" not in sys.modules:
            fake_config = types.ModuleType("szeckbot.config")

            class _StubBotConfig:
                pass

            fake_config.BotConfig = _StubBotConfig  # type: ignore[attr-defined]
            sys.modules["szeckbot.config"] = fake_config

        spec = importlib.util.spec_from_file_location(
            "szeckbot.diagnostics",
            SRC_DIR / "szeckbot" / "diagnostics.py",
        )
        assert spec is not None and spec.loader is not None
        mod = importlib.util.module_from_spec(spec)
        sys.modules["szeckbot.diagnostics"] = mod
        spec.loader.exec_module(mod)
        return mod


diagnostics = _load_diagnostics_module()


class _FakeDiscordOpus(types.ModuleType):
    def __init__(self, *, loaded: bool = False, lib_name: str | None = None) -> None:
        super().__init__("discord.opus")
        self._loaded = loaded
        self.loaded_paths: list[str] = []
        self._lib = types.SimpleNamespace(_name=lib_name) if lib_name is not None else None

    def is_loaded(self) -> bool:
        return self._loaded

    def load_opus(self, path: str) -> None:
        self.loaded_paths.append(path)
        self._loaded = True
        self._lib = types.SimpleNamespace(_name=path)


def _fake_discord_modules(fake_opus: _FakeDiscordOpus) -> dict[str, types.ModuleType]:
    fake_discord = types.ModuleType("discord")
    fake_discord.opus = fake_opus  # type: ignore[attr-defined]
    return {"discord": fake_discord, "discord.opus": fake_opus}


class _FakeCFunction:
    def __init__(self, impl: object) -> None:
        self._impl = impl
        self.restype: object = None

    def __call__(self, *args: object, **kwargs: object) -> object:
        return self._impl(*args, **kwargs)  # type: ignore[operator]


def _make_fake_lib(
    version: bytes | None = b"libopus 1.5.2", exc: BaseException | None = None
) -> types.SimpleNamespace:
    def _impl() -> bytes | None:
        if exc is not None:
            raise exc
        return version

    return types.SimpleNamespace(opus_get_version_string=_FakeCFunction(_impl))


class LibopusDiagnosticsTests(unittest.TestCase):
    def setUp(self) -> None:
        self._saved_handles = dict(diagnostics._DLL_DIRECTORY_HANDLES)
        self._saved_loaded_handle = diagnostics._LOADED_OPUS_HANDLE
        self._saved_discord_lib = diagnostics._LOADED_DISCORD_OPUS_LIB
        self._saved_loaded_path = diagnostics._LOADED_OPUS_PATH
        self._saved_loaded_version = diagnostics._LOADED_OPUS_VERSION
        diagnostics._DLL_DIRECTORY_HANDLES.clear()
        diagnostics._LOADED_OPUS_HANDLE = None
        diagnostics._LOADED_DISCORD_OPUS_LIB = None
        diagnostics._LOADED_OPUS_PATH = None
        diagnostics._LOADED_OPUS_VERSION = None

    def tearDown(self) -> None:
        diagnostics._DLL_DIRECTORY_HANDLES.clear()
        diagnostics._DLL_DIRECTORY_HANDLES.update(self._saved_handles)
        diagnostics._LOADED_OPUS_HANDLE = self._saved_loaded_handle
        diagnostics._LOADED_DISCORD_OPUS_LIB = self._saved_discord_lib
        diagnostics._LOADED_OPUS_PATH = self._saved_loaded_path
        diagnostics._LOADED_OPUS_VERSION = self._saved_loaded_version

    def test_windows_discovery_finds_msys2_ucrt64_and_all_dll_names(self) -> None:
        existing = {
            r"c:\msys64\ucrt64\bin\libopus-0.dll",
            r"c:\custom\bin\opus.dll",
            r"c:\alt\opus\libopus.dll",
        }
        with mock.patch.object(diagnostics.shutil, "which", return_value=None):
            candidates = diagnostics.find_windows_opus_candidates(
                env={"Path": r"C:\custom\bin;C:\alt\opus;C:\MSYS64\UCRT64\BIN"},
                find_library_fn=lambda _: (_ for _ in ()).throw(
                    RuntimeError("find_library broken")
                ),
                exists_fn=lambda p: p.lower() in existing,
            )
        lowered = [p.lower() for p in candidates]
        self.assertIn(r"c:\msys64\ucrt64\bin\libopus-0.dll", lowered)
        self.assertIn(r"c:\custom\bin\opus.dll", lowered)
        self.assertIn(r"c:\alt\opus\libopus.dll", lowered)
        self.assertEqual(len(lowered), len(set(lowered)))

    def test_windows_discovery_respects_msystem_prefix_and_msys2_root(self) -> None:
        existing = {r"d:\msys2\ucrt64\bin\libopus-0.dll"}
        with mock.patch.object(diagnostics.shutil, "which", return_value=None):
            candidates = diagnostics.find_windows_opus_candidates(
                env={"MSYS2_ROOT": r"D:\msys2", "MSYSTEM_PREFIX": r"D:\msys2\ucrt64"},
                find_library_fn=lambda _: None,
                exists_fn=lambda p: p.lower() in existing,
            )
        self.assertEqual(candidates, [r"D:\msys2\ucrt64\bin\libopus-0.dll"])

    def test_windows_load_succeeds_without_add_dll_directory_and_verifies_both_libs(self) -> None:
        dll_path = r"C:\msys64\ucrt64\bin\libopus-0.dll"
        discord_lib = _make_fake_lib(b"libopus 1.6.1")
        direct_lib = _make_fake_lib(b"libopus 1.6.1")
        fake_opus = _FakeDiscordOpus()

        def _fake_load_opus(path: str) -> None:
            fake_opus.loaded_paths.append(path)
            fake_opus._loaded = True
            fake_opus._lib = discord_lib

        fake_opus.load_opus = _fake_load_opus  # type: ignore[method-assign]

        had_add_dll_dir = hasattr(diagnostics.os, "add_dll_directory")
        orig_add_dll_dir = getattr(diagnostics.os, "add_dll_directory", None)
        if had_add_dll_dir:
            delattr(diagnostics.os, "add_dll_directory")
        try:
            with (
                mock.patch.dict(sys.modules, _fake_discord_modules(fake_opus)),
                mock.patch.object(diagnostics.sys, "platform", "win32"),
                mock.patch.object(diagnostics.ctypes, "CDLL", return_value=direct_lib),
                mock.patch.object(
                    diagnostics, "find_windows_opus_candidates", return_value=[dll_path]
                ),
            ):
                self.assertFalse(hasattr(diagnostics.ctypes, "add_dll_directory"))
                self.assertFalse(hasattr(diagnostics.os, "add_dll_directory"))
                ok, detail = diagnostics.ensure_opus_loaded()
        finally:
            if had_add_dll_dir:
                diagnostics.os.add_dll_directory = orig_add_dll_dir

        self.assertTrue(ok)
        self.assertEqual(detail, r"Loaded C:\msys64\ucrt64\bin\libopus-0.dll (libopus 1.6.1)")
        self.assertEqual(fake_opus.loaded_paths, [dll_path])
        self.assertIs(direct_lib.opus_get_version_string.restype, diagnostics.ctypes.c_char_p)
        self.assertIs(discord_lib.opus_get_version_string.restype, diagnostics.ctypes.c_char_p)
        self.assertIs(diagnostics._LOADED_OPUS_HANDLE, direct_lib)
        self.assertIs(diagnostics._LOADED_DISCORD_OPUS_LIB, discord_lib)
        info = diagnostics.get_loaded_opus_info()
        self.assertEqual(
            info,
            {
                "path": dll_path,
                "version": "libopus 1.6.1",
                "cdll_retained": True,
                "discord_lib_retained": True,
            },
        )

    def test_windows_load_tolerates_add_dll_directory_not_implemented(self) -> None:
        dll_path = r"C:\msys64\ucrt64\bin\libopus-0.dll"
        fake_opus = _FakeDiscordOpus()
        fake_lib = _make_fake_lib(b"libopus 1.6.1")

        with (
            mock.patch.dict(sys.modules, _fake_discord_modules(fake_opus)),
            mock.patch.object(diagnostics.sys, "platform", "win32"),
            mock.patch.object(
                diagnostics.os,
                "add_dll_directory",
                side_effect=NotImplementedError("unsupported"),
                create=True,
            ),
            mock.patch.object(diagnostics.ctypes, "CDLL", return_value=fake_lib),
            mock.patch.object(diagnostics, "find_windows_opus_candidates", return_value=[dll_path]),
        ):
            ok, detail = diagnostics.ensure_opus_loaded()

        self.assertTrue(ok)
        self.assertIn("libopus 1.6.1", detail)
        self.assertEqual(diagnostics._DLL_DIRECTORY_HANDLES, {})

    def test_windows_load_retains_dll_directory_handle_and_verifies_version(self) -> None:
        dll_path = r"C:\msys64\ucrt64\bin\libopus-0.dll"
        fake_opus = _FakeDiscordOpus()
        added_dirs: list[str] = []
        loaded_paths: list[str] = []
        cookie = object()
        fake_lib = _make_fake_lib(b"libopus 1.6.1")

        def _fake_add_dll_dir(directory: str) -> object:
            added_dirs.append(directory)
            return cookie

        def _fake_cdll(path: str) -> object:
            loaded_paths.append(path)
            return fake_lib

        with (
            mock.patch.dict(sys.modules, _fake_discord_modules(fake_opus)),
            mock.patch.object(diagnostics.sys, "platform", "win32"),
            mock.patch.object(
                diagnostics.os, "add_dll_directory", side_effect=_fake_add_dll_dir, create=True
            ),
            mock.patch.object(diagnostics.ctypes, "CDLL", side_effect=_fake_cdll),
            mock.patch.object(diagnostics, "find_windows_opus_candidates", return_value=[dll_path]),
        ):
            ok, detail = diagnostics.ensure_opus_loaded()

        self.assertTrue(ok)
        self.assertIn(dll_path, detail)
        self.assertIn("libopus 1.6.1", detail)
        self.assertEqual(added_dirs, [r"C:\msys64\ucrt64\bin"])
        self.assertEqual(list(diagnostics._DLL_DIRECTORY_HANDLES.values()), [cookie])
        self.assertEqual(loaded_paths, [dll_path])
        self.assertEqual(fake_opus.loaded_paths, [dll_path])
        self.assertIs(diagnostics._LOADED_OPUS_HANDLE, fake_lib)
        self.assertEqual(diagnostics._LOADED_OPUS_PATH, dll_path)
        self.assertIs(fake_lib.opus_get_version_string.restype, diagnostics.ctypes.c_char_p)

    def test_windows_load_rejects_missing_symbol_and_falls_back(self) -> None:
        bad_path = r"C:\broken\opus.dll"
        good_path = r"C:\msys64\ucrt64\bin\libopus-0.dll"
        fake_opus = _FakeDiscordOpus()
        good_lib = _make_fake_lib(b"libopus 1.6.1")

        with (
            mock.patch.dict(sys.modules, _fake_discord_modules(fake_opus)),
            mock.patch.object(diagnostics.sys, "platform", "win32"),
            mock.patch.object(
                diagnostics.os, "add_dll_directory", return_value=object(), create=True
            ),
            mock.patch.object(
                diagnostics.ctypes,
                "CDLL",
                side_effect=lambda p: object() if p == bad_path else good_lib,
            ),
            mock.patch.object(
                diagnostics,
                "find_windows_opus_candidates",
                return_value=[bad_path, good_path],
            ),
        ):
            ok, detail = diagnostics.ensure_opus_loaded()

        self.assertTrue(ok)
        self.assertIn(good_path, detail)
        self.assertEqual(fake_opus.loaded_paths, [good_path])

    def test_windows_load_reports_symbol_call_failure(self) -> None:
        dll_path = r"C:\msys64\ucrt64\bin\libopus-0.dll"
        fake_opus = _FakeDiscordOpus()
        broken_lib = _make_fake_lib(exc=OSError("procedure entry point error"))

        with (
            mock.patch.dict(sys.modules, _fake_discord_modules(fake_opus)),
            mock.patch.object(diagnostics.sys, "platform", "win32"),
            mock.patch.object(
                diagnostics.os, "add_dll_directory", return_value=object(), create=True
            ),
            mock.patch.object(diagnostics.ctypes, "CDLL", return_value=broken_lib),
            mock.patch.object(diagnostics, "find_windows_opus_candidates", return_value=[dll_path]),
        ):
            ok, detail = diagnostics.ensure_opus_loaded()

        self.assertFalse(ok)
        self.assertIn(dll_path, detail)
        self.assertIn("opus_get_version_string", detail)
        self.assertIn("procedure entry point error", detail)

    def test_windows_load_reports_missing_dependencies_and_arch_mismatch(self) -> None:
        dep_path = r"C:\msys64\ucrt64\bin\libopus-0.dll"
        arch_path = r"C:\tools\opus\opus.dll"
        fake_opus = _FakeDiscordOpus()

        def _failing_cdll(path: str) -> object:
            if path == dep_path:
                err = OSError("Could not find module or one of its dependencies")
                err.winerror = 126  # type: ignore[attr-defined]
            else:
                err = OSError("%1 is not a valid Win32 application")
                err.winerror = 193  # type: ignore[attr-defined]
            raise err

        with (
            mock.patch.dict(sys.modules, _fake_discord_modules(fake_opus)),
            mock.patch.object(diagnostics.sys, "platform", "win32"),
            mock.patch.object(
                diagnostics.os, "add_dll_directory", return_value=object(), create=True
            ),
            mock.patch.object(diagnostics.ctypes, "CDLL", side_effect=_failing_cdll),
            mock.patch.object(
                diagnostics,
                "find_windows_opus_candidates",
                return_value=[dep_path, arch_path],
            ),
        ):
            ok, detail = diagnostics.ensure_opus_loaded()

        self.assertFalse(ok)
        self.assertIn(dep_path, detail)
        self.assertIn("dependent dll", detail.lower())
        self.assertIn(arch_path, detail)
        self.assertIn("architecture mismatch", detail.lower())

    def test_windows_no_candidates_gives_actionable_error(self) -> None:
        fake_opus = _FakeDiscordOpus()
        with (
            mock.patch.dict(sys.modules, _fake_discord_modules(fake_opus)),
            mock.patch.object(diagnostics.sys, "platform", "win32"),
            mock.patch.object(diagnostics, "find_windows_opus_candidates", return_value=[]),
        ):
            ok, detail = diagnostics.ensure_opus_loaded()

        self.assertFalse(ok)
        self.assertIn("opus.dll", detail)
        self.assertIn("libopus-0.dll", detail)
        self.assertIn("libopus.dll", detail)
        self.assertIn(r"C:\msys64\ucrt64\bin", detail)

    def test_linux_and_macos_fallbacks_preserved(self) -> None:
        for platform, expected in (("linux", "libopus.so.0"), ("darwin", "libopus.0.dylib")):
            fake_opus = _FakeDiscordOpus()
            attempted: list[str] = []

            def _fake_load(
                candidate: str,
                _target: str = expected,
                _opus: _FakeDiscordOpus = fake_opus,
                _log: list[str] = attempted,
            ) -> None:
                _log.append(candidate)
                if candidate == _target:
                    _opus._loaded = True
                    return
                raise OSError("missing")

            fake_opus.load_opus = _fake_load  # type: ignore[method-assign]

            with (
                mock.patch.dict(sys.modules, _fake_discord_modules(fake_opus)),
                mock.patch.object(diagnostics.sys, "platform", platform),
                mock.patch.object(diagnostics.os, "name", "posix"),
                mock.patch.object(diagnostics.ctypes.util, "find_library", return_value=None),
            ):
                ok, detail = diagnostics.ensure_opus_loaded()

            self.assertTrue(ok)
            self.assertEqual(detail, f"Loaded {expected}")
            self.assertEqual(attempted, [expected])

    def test_already_loaded_reports_path_or_lib_name(self) -> None:
        fake_opus = _FakeDiscordOpus(loaded=True, lib_name="/usr/lib/libopus.so.0")
        with mock.patch.dict(sys.modules, _fake_discord_modules(fake_opus)):
            ok, detail = diagnostics.ensure_opus_loaded()
        self.assertTrue(ok)
        self.assertIn("/usr/lib/libopus.so.0", detail)

        diagnostics._LOADED_OPUS_PATH = r"C:\msys64\ucrt64\bin\libopus-0.dll"
        with mock.patch.dict(sys.modules, _fake_discord_modules(fake_opus)):
            ok2, detail2 = diagnostics.ensure_opus_loaded()
        self.assertTrue(ok2)
        self.assertEqual(detail2, r"Loaded C:\msys64\ucrt64\bin\libopus-0.dll")

        diagnostics._LOADED_OPUS_VERSION = "libopus 1.6.1"
        with mock.patch.dict(sys.modules, _fake_discord_modules(fake_opus)):
            ok3, detail3 = diagnostics.ensure_opus_loaded()
        self.assertTrue(ok3)
        self.assertEqual(detail3, r"Loaded C:\msys64\ucrt64\bin\libopus-0.dll (libopus 1.6.1)")

    def test_safe_parent_dir_handles_oserror_on_resolve(self) -> None:
        with mock.patch.object(diagnostics.Path, "resolve", side_effect=OSError("bad symlink")):
            parent = diagnostics._safe_parent_dir(r"C:\msys64\ucrt64\bin\python.exe")
        self.assertEqual(parent, r"C:\msys64\ucrt64\bin")

    def test_voice_and_bot_wire_ensure_opus_loaded(self) -> None:
        bot_src = (ROOT / "src" / "szeckbot" / "bot.py").read_text(encoding="utf-8")
        player_src = (ROOT / "src" / "szeckbot" / "audio" / "player.py").read_text(encoding="utf-8")
        self.assertIn("ensure_opus_loaded()", bot_src)
        self.assertIn("ensure_opus_loaded()", player_src)

    def test_msys_posix_python_finds_ucrt64_libopus(self) -> None:
        msys_dll = "/ucrt64/bin/libopus-0.dll"
        discord_lib = _make_fake_lib(b"libopus 1.6.1")
        fake_opus = _FakeDiscordOpus()

        def _fake_load(candidate: str) -> None:
            fake_opus.loaded_paths.append(candidate)
            if candidate == msys_dll:
                fake_opus._loaded = True
                fake_opus._lib = discord_lib
                return
            raise OSError("missing")

        fake_opus.load_opus = _fake_load  # type: ignore[method-assign]

        with (
            mock.patch.dict(sys.modules, _fake_discord_modules(fake_opus)),
            mock.patch.object(diagnostics.sys, "platform", "msys"),
            mock.patch.object(diagnostics.os, "name", "posix"),
            mock.patch.object(diagnostics.os.path, "isfile", side_effect=lambda p: p == msys_dll),
            mock.patch.object(diagnostics.ctypes.util, "find_library", return_value=None),
        ):
            ok, detail = diagnostics.ensure_opus_loaded()

        self.assertTrue(ok)
        self.assertEqual(detail, f"Loaded {msys_dll} (libopus 1.6.1)")
        self.assertEqual(fake_opus.loaded_paths, [msys_dll])

    def test_windows_end_to_end_when_find_library_returns_none(self) -> None:
        for dll_path in (
            r"C:\msys64\ucrt64\bin\libopus-0.dll",
            r"C:\msys64\mingw64\bin\libopus-0.dll",
        ):
            with self.subTest(dll_path=dll_path):
                diagnostics._DLL_DIRECTORY_HANDLES.clear()
                diagnostics._LOADED_OPUS_HANDLE = None
                diagnostics._LOADED_DISCORD_OPUS_LIB = None
                diagnostics._LOADED_OPUS_PATH = None
                diagnostics._LOADED_OPUS_VERSION = None

                direct_lib = _make_fake_lib(b"libopus 1.6.1")
                discord_lib = _make_fake_lib(b"libopus 1.6.1")
                fake_opus = _FakeDiscordOpus()
                loaded_cdll: list[str] = []

                def _fake_cdll(
                    path: str, _lib: object = direct_lib, _log: list[str] = loaded_cdll
                ) -> object:
                    _log.append(path)
                    return _lib

                def _fake_load(
                    path: str, _opus: _FakeDiscordOpus = fake_opus, _dlib: object = discord_lib
                ) -> None:
                    _opus.loaded_paths.append(path)
                    _opus._loaded = True
                    _opus._lib = _dlib

                fake_opus.load_opus = _fake_load  # type: ignore[method-assign]

                with (
                    mock.patch.dict(sys.modules, _fake_discord_modules(fake_opus)),
                    mock.patch.dict(
                        diagnostics.os.environ, {"PATH": r"C:\Windows\System32"}, clear=True
                    ),
                    mock.patch.object(diagnostics.sys, "platform", "win32"),
                    mock.patch.object(diagnostics.shutil, "which", return_value=None),
                    mock.patch.object(diagnostics.ctypes.util, "find_library", return_value=None),
                    mock.patch.object(
                        diagnostics.os.path, "isfile", side_effect=lambda p, _t=dll_path: p == _t
                    ),
                    mock.patch.object(diagnostics.ctypes, "CDLL", side_effect=_fake_cdll),
                ):
                    ok, detail = diagnostics.ensure_opus_loaded()

                self.assertTrue(ok)
                self.assertEqual(detail, f"Loaded {dll_path} (libopus 1.6.1)")
                self.assertEqual(loaded_cdll, [dll_path])
                self.assertEqual(fake_opus.loaded_paths, [dll_path])
                self.assertIs(
                    direct_lib.opus_get_version_string.restype, diagnostics.ctypes.c_char_p
                )
                self.assertIs(
                    discord_lib.opus_get_version_string.restype, diagnostics.ctypes.c_char_p
                )
                self.assertIs(diagnostics._LOADED_OPUS_HANDLE, direct_lib)
                self.assertIs(diagnostics._LOADED_DISCORD_OPUS_LIB, discord_lib)


if __name__ == "__main__":
    unittest.main()
