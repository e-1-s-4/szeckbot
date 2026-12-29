"""Offline stdlib regression tests for platform compatibility & security guards."""

from __future__ import annotations

import importlib.util
import sys
import tomllib
import types
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

ROOT = Path(__file__).resolve().parents[1]


def _load_module(
    name: str, rel_path: str, *, stubs: dict[str, types.ModuleType] | None = None
) -> types.ModuleType:
    path = ROOT / rel_path
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    applied: dict[str, types.ModuleType | None] = {}
    try:
        if stubs:
            for key, value in stubs.items():
                applied[key] = sys.modules.get(key)
                sys.modules[key] = value
        applied[name] = sys.modules.get(name)
        sys.modules[name] = mod
        spec.loader.exec_module(mod)
    finally:
        for key, prev in applied.items():
            if prev is None:
                sys.modules.pop(key, None)
            else:
                sys.modules[key] = prev
    return mod


class TestDependencyGuards(unittest.TestCase):
    def test_pyproject_pins_davey_below_0_2_and_declares_yt_dlp_ejs(self) -> None:
        data = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
        deps: list[str] = list(data["project"]["dependencies"])
        self.assertIn("davey>=0.1.7,<0.2", deps)
        self.assertFalse(any(d.startswith("davey>=0.2") for d in deps))
        self.assertTrue(any(d.startswith("yt-dlp-ejs") for d in deps))
        self.assertTrue(any(d.startswith("yt-dlp[default]") for d in deps))

    def test_ci_covers_python_314_npm_and_docker(self) -> None:
        ci_text = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
        self.assertIn('"3.14"', ci_text)
        self.assertNotIn("bun install --frozen-lockfile", ci_text)
        self.assertIn("docker build -t szeckbot:ci .", ci_text)
        self.assertIn("NODE_ENV: production", ci_text)


class TestDiagnosticsPlatformWarnings(unittest.TestCase):
    def _load_diagnostics(self) -> types.ModuleType:
        cfg_mod = types.ModuleType("szeckbot.config")
        cfg_mod.BotConfig = type("BotConfig", (), {})
        return _load_module(
            "szeckbot.diagnostics_guard_test",
            "src/szeckbot/diagnostics.py",
            stubs={
                "szeckbot": types.ModuleType("szeckbot"),
                "szeckbot.config": cfg_mod,
            },
        )

    def test_warns_on_davey_02_with_discord_py_27(self) -> None:
        diag = self._load_diagnostics()
        fake_map = {
            "davey": SimpleNamespace(__version__="0.2.1"),
            "nacl": SimpleNamespace(),
            "discord": SimpleNamespace(__version__="2.7.1"),
        }
        with patch.object(diag.importlib, "import_module", side_effect=lambda n: fake_map[n]):
            status, detail = diag.check_davey_compatibility()
            ok, ok_detail = diag.check_davey_support()
        self.assertEqual(status, "warn")
        self.assertIn("PR #10548", detail)
        self.assertIn("davey>=0.1.7,<0.2", detail)
        self.assertTrue(ok)
        self.assertEqual(ok_detail, detail)

    def test_ok_on_davey_017_with_discord_py_27(self) -> None:
        diag = self._load_diagnostics()
        fake_map = {
            "davey": SimpleNamespace(__version__="0.1.7"),
            "nacl": SimpleNamespace(),
            "discord": SimpleNamespace(__version__="2.7.1"),
        }
        with patch.object(diag.importlib, "import_module", side_effect=lambda n: fake_map[n]):
            status, detail = diag.check_davey_compatibility()
        self.assertEqual(status, "ok")
        self.assertIn("0.1.7", detail)

    def test_ytdlp_runtime_warns_when_ejs_missing(self) -> None:
        diag = self._load_diagnostics()

        def _fake_import(name: str) -> object:
            if name == "yt_dlp":
                return SimpleNamespace(version=SimpleNamespace(__version__="2026.1.1"))
            raise ModuleNotFoundError(name)

        with patch.object(diag.importlib, "import_module", side_effect=_fake_import):
            status, detail = diag.check_ytdlp_runtime()
        self.assertEqual(status, "warn")
        self.assertIn("yt-dlp-ejs", detail)


class TestYtDlpErrorClassification(unittest.TestCase):
    def _load_ytdlp(self) -> types.ModuleType:
        ytdlp_stub = types.ModuleType("yt_dlp")
        models_mod = _load_module(
            "szeckbot.providers.models_test", "src/szeckbot/providers/models.py"
        )
        resilience_mod = types.ModuleType("szeckbot.providers.resilience")
        resilience_mod.BreakerRegistry = type("BreakerRegistry", (), {})
        resilience_mod.CircuitOpenError = type("CircuitOpenError", (Exception,), {})
        ssrf_mod = types.ModuleType("szeckbot.security.ssrf")
        ssrf_mod.SSRFError = type("SSRFError", (ValueError,), {})
        ssrf_mod.sanitize_input_text = lambda text, max_length=512: text[:max_length]
        ssrf_mod.validate_http_url = lambda u, **kw: u
        ssrf_mod.validate_http_url_async = AsyncMock(side_effect=lambda u, **kw: u)
        ssrf_mod.validate_thumbnail_url = lambda u: u
        return _load_module(
            "szeckbot.providers.ytdlp_guard_test",
            "src/szeckbot/providers/ytdlp_provider.py",
            stubs={
                "yt_dlp": ytdlp_stub,
                "szeckbot": types.ModuleType("szeckbot"),
                "szeckbot.providers": types.ModuleType("szeckbot.providers"),
                "szeckbot.providers.models": models_mod,
                "szeckbot.providers.resilience": resilience_mod,
                "szeckbot.security": types.ModuleType("szeckbot.security"),
                "szeckbot.security.ssrf": ssrf_mod,
            },
        )

    def test_classifies_sabr_po_token_ejs_and_geo_errors(self) -> None:
        mod = self._load_ytdlp()
        sabr = mod._classify_ytdlp_error(
            RuntimeError("YouTube SABR streaming only images are available")
        )
        self.assertIn("SABR", str(sabr))
        po = mod._classify_ytdlp_error(RuntimeError("Missing GVS PO token for client"))
        self.assertIn("PO token", str(po))
        ejs = mod._classify_ytdlp_error(
            RuntimeError("No supported JavaScript runtime could be found")
        )
        self.assertIn("yt-dlp-ejs", str(ejs))
        geo = mod._classify_ytdlp_error(RuntimeError("Video is not available in your country"))
        self.assertIn("region", str(geo))


class TestSpotifyCollectionFallbackGuard(unittest.IsolatedAsyncioTestCase):
    def _load_metadata_resolver(self) -> tuple[types.ModuleType, types.ModuleType]:
        aiohttp_mod = types.ModuleType("aiohttp")
        aiohttp_mod.ClientSession = type("ClientSession", (), {})
        models_mod = _load_module(
            "szeckbot.providers.models_sp_test", "src/szeckbot/providers/models.py"
        )
        ssrf_mod = types.ModuleType("szeckbot.security.ssrf")
        ssrf_mod.safe_fetch_bytes = AsyncMock(return_value=(404, {}, b"not found"))
        ssrf_mod.safe_fetch_json = AsyncMock(
            return_value=(200, {"title": "Wrong Single Song", "author_name": "Spotify"})
        )
        ssrf_mod.sanitize_input_text = lambda text, max_length=512: text[:max_length]
        ssrf_mod.validate_thumbnail_url = lambda u: u
        mod = _load_module(
            "szeckbot.providers.metadata_sp_test",
            "src/szeckbot/providers/metadata_resolver.py",
            stubs={
                "aiohttp": aiohttp_mod,
                "szeckbot": types.ModuleType("szeckbot"),
                "szeckbot.providers": types.ModuleType("szeckbot.providers"),
                "szeckbot.providers.models": models_mod,
                "szeckbot.security": types.ModuleType("szeckbot.security"),
                "szeckbot.security.ssrf": ssrf_mod,
            },
        )
        return mod, models_mod

    async def test_spotify_playlist_404_raises_instead_of_playing_title(self) -> None:
        mod, models_mod = self._load_metadata_resolver()
        resolver = mod.MetadataResolver(user_agent="Szeckbot-Test/1.0")
        with self.assertRaises(models_mod.TrackNotFoundError) as ctx:
            await resolver.resolve(
                SimpleNamespace(),
                "https://open.spotify.com/playlist/37i9dQZF1DXcBWIGoYBM5M",
            )
        self.assertIn("HTTP 404", str(ctx.exception))
        self.assertIn("Spotify", str(ctx.exception))


class TestWebSecurityGuards(unittest.TestCase):
    def _load_auth(self) -> types.ModuleType:
        aiohttp_mod = types.ModuleType("aiohttp")
        discord_mod = types.ModuleType("discord")
        discord_mod.Guild = type("Guild", (), {})
        discord_mod.Member = type("Member", (), {})
        discord_mod.HTTPException = type("HTTPException", (Exception,), {})
        discord_mod.NotFound = type("NotFound", (Exception,), {})
        perms_mod = types.ModuleType("szeckbot.utils.permissions")
        perms_mod.can_control_track = lambda *a, **k: False
        perms_mod.is_dj_or_admin = lambda *a, **k: False
        return _load_module(
            "szeckbot.web.auth_guard_test",
            "src/szeckbot/web/auth.py",
            stubs={
                "aiohttp": aiohttp_mod,
                "discord": discord_mod,
                "szeckbot": types.ModuleType("szeckbot"),
                "szeckbot.utils": types.ModuleType("szeckbot.utils"),
                "szeckbot.utils.permissions": perms_mod,
            },
        )

    def test_is_origin_allowed_rejects_malformed_discordsays_hosts(self) -> None:
        auth = self._load_auth()
        self.assertTrue(
            auth.is_origin_allowed("https://12345.discordsays.com", set(), has_client_id=True)
        )
        self.assertFalse(
            auth.is_origin_allowed("https://12345..discordsays.com", set(), has_client_id=True)
        )
        self.assertFalse(
            auth.is_origin_allowed("https://-bad.discordsays.com", set(), has_client_id=True)
        )
        self.assertFalse(
            auth.is_origin_allowed("https://bad-.discordsays.com", set(), has_client_id=True)
        )
        self.assertFalse(
            auth.is_origin_allowed("https://evil-discordsays.com", set(), has_client_id=True)
        )
        self.assertFalse(
            auth.is_origin_allowed("http://12345.discordsays.com", set(), has_client_id=True)
        )

    def test_server_middleware_catches_http_exception_and_bounds_body_size(self) -> None:
        src = (ROOT / "src/szeckbot/web/server.py").read_text(encoding="utf-8")
        self.assertIn("except web.HTTPException as exc:", src)
        self.assertIn("client_max_size=1024 * 1024", src)

    def test_routes_bot_index_rejects_bool_and_float(self) -> None:
        src = (ROOT / "src/szeckbot/web/routes.py").read_text(encoding="utf-8")
        self.assertIn("if raw is None or isinstance(raw, (bool, float)):", src)


if __name__ == "__main__":
    unittest.main()
