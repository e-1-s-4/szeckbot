"""Regression tests for mission security and reliability fixes (stdlib unittest).

Covers:
1. DirectStreamProvider SSRF protection (no GET retry after SSRFError; attachment propagates SSRFError).
2. RadioProvider malformed bitrate tolerance and SSRFError wrapping.
3. LavalinkRoutesMixin._lavalink_payload redacts sensitive node internals for non-owners.
4. /metrics loopback guard rejects forwarding headers and enforces bot-owner check remotely.
5. MoreMenuView._on_favorite uses atomic toggle_favorite with ValueError cap handling.
6. GuildPlayer.evaluate_voice_presence only mutates pause state when pause actually succeeds.
"""

from __future__ import annotations

import ast
import asyncio
import importlib.util
import sys
import types
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"


class _FakeSSRFError(Exception):
    pass


class _FakeClientTimeout:
    def __init__(self, **kwargs: object) -> None:
        self.kwargs = kwargs


class _FakeResponse:
    def __init__(
        self,
        *,
        status: int = 200,
        headers: dict[str, str] | None = None,
    ) -> None:
        self.status = status
        self.headers = headers or {}

    async def __aenter__(self) -> _FakeResponse:
        return self

    async def __aexit__(self, *args: object) -> bool:
        return False


def _load_isolated_module(
    mod_name: str,
    rel_path: str,
    stubs: dict[str, types.ModuleType],
) -> types.ModuleType:
    path = SRC / rel_path
    spec = importlib.util.spec_from_file_location(mod_name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    with patch.dict(sys.modules, {**stubs, mod_name: module}):
        spec.loader.exec_module(module)
    return module


def _make_provider_stubs(
    *,
    validate_fn: object,
    safe_fetch_json_fn: object | None = None,
) -> dict[str, types.ModuleType]:
    aiohttp_mod = types.ModuleType("aiohttp")
    aiohttp_mod.ClientSession = object  # type: ignore[attr-defined]
    aiohttp_mod.ClientTimeout = _FakeClientTimeout  # type: ignore[attr-defined]

    models_mod = types.ModuleType("szeckbot.providers.models")

    class TrackUnavailableError(Exception):
        pass

    class TrackMetadata:
        def __init__(self, **kwargs: object) -> None:
            for k, v in kwargs.items():
                setattr(self, k, v)

    models_mod.TrackUnavailableError = TrackUnavailableError  # type: ignore[attr-defined]
    models_mod.TrackMetadata = TrackMetadata  # type: ignore[attr-defined]

    ssrf_mod = types.ModuleType("szeckbot.security.ssrf")
    ssrf_mod.SSRFError = _FakeSSRFError  # type: ignore[attr-defined]
    ssrf_mod._verify_response_peer_ip = lambda _resp: None  # type: ignore[attr-defined]
    ssrf_mod.sanitize_input_text = lambda text, max_length=200: str(text).strip()[:max_length]  # type: ignore[attr-defined]
    ssrf_mod.validate_http_url_async = validate_fn  # type: ignore[attr-defined]
    ssrf_mod.safe_fetch_json = safe_fetch_json_fn  # type: ignore[attr-defined]

    return {
        "aiohttp": aiohttp_mod,
        "szeckbot": types.ModuleType("szeckbot"),
        "szeckbot.providers": types.ModuleType("szeckbot.providers"),
        "szeckbot.providers.models": models_mod,
        "szeckbot.security": types.ModuleType("szeckbot.security"),
        "szeckbot.security.ssrf": ssrf_mod,
    }


class TestDirectProviderHardening(unittest.TestCase):
    def test_probe_audio_headers_raises_on_ssrf_without_get_retry(self) -> None:
        calls: list[str] = []

        async def _validate(url: str) -> str:
            if "169.254.169.254" in url:
                raise _FakeSSRFError("Blocked private metadata address")
            return url

        stubs = _make_provider_stubs(validate_fn=_validate)
        mod = _load_isolated_module(
            "_test_direct_provider_ssrf",
            "szeckbot/providers/direct_provider.py",
            stubs,
        )
        provider = mod.DirectStreamProvider(user_agent="SzeckbotTest/1.0")
        TrackUnavailableError = stubs["szeckbot.providers.models"].TrackUnavailableError

        class _FakeSession:
            def head(self, url: str, **_kwargs: object) -> _FakeResponse:
                calls.append("HEAD")
                return _FakeResponse(
                    status=302,
                    headers={"Location": "http://169.254.169.254/latest/meta-data/"},
                )

            def get(self, url: str, **_kwargs: object) -> _FakeResponse:
                calls.append("GET")
                return _FakeResponse(status=200, headers={"Content-Type": "audio/mpeg"})

        with self.assertRaises(TrackUnavailableError):
            asyncio.run(provider._probe_audio_headers(_FakeSession(), "https://example.com/stream"))
        self.assertEqual(calls, ["HEAD"])

    def test_from_attachment_propagates_ssrf_error(self) -> None:
        async def _validate(_url: str) -> str:
            raise _FakeSSRFError("Blocked internal host")

        stubs = _make_provider_stubs(validate_fn=_validate)
        mod = _load_isolated_module(
            "_test_direct_provider_attach",
            "szeckbot/providers/direct_provider.py",
            stubs,
        )
        provider = mod.DirectStreamProvider(user_agent="SzeckbotTest/1.0")

        with self.assertRaises(_FakeSSRFError):
            asyncio.run(
                provider.from_attachment(
                    attachment_id=123,
                    filename="song.mp3",
                    url="http://127.0.0.1/song.mp3",
                    content_type="audio/mpeg",
                )
            )


class TestRadioProviderHardening(unittest.TestCase):
    def test_search_stations_handles_malformed_bitrate_without_dropping_rows(self) -> None:
        async def _validate(url: str) -> str:
            return url

        async def _fake_fetch_json(
            *_args: object, **_kwargs: object
        ) -> tuple[int, list[dict[str, object]]]:
            return 200, [
                {
                    "stationuuid": "uuid-bad-bitrate",
                    "name": "Weird Bitrate Radio",
                    "tags": "ambient",
                    "url_resolved": "https://stream.example.org/ambient.mp3",
                    "bitrate": "not-a-number",
                },
                {
                    "stationuuid": "uuid-float-bitrate",
                    "name": "Float Bitrate Radio",
                    "tags": "dub",
                    "url_resolved": "https://stream.example.org/dub.mp3",
                    "bitrate": "192.9",
                },
            ]

        stubs = _make_provider_stubs(
            validate_fn=_validate,
            safe_fetch_json_fn=_fake_fetch_json,
        )
        mod = _load_isolated_module(
            "_test_radio_bitrate",
            "szeckbot/providers/radio_provider.py",
            stubs,
        )
        provider = mod.RadioProvider(user_agent="SzeckbotTest/1.0")
        results = asyncio.run(provider.search_stations(object(), "unmatchedquery", limit=5))
        self.assertEqual(len(results), 2)
        self.assertEqual(results[0].bitrate, 128)
        self.assertEqual(results[1].bitrate, 192)

    def test_station_to_track_wraps_ssrf_error(self) -> None:
        async def _validate(_url: str) -> str:
            raise _FakeSSRFError("Blocked SSRF URL")

        stubs = _make_provider_stubs(validate_fn=_validate)
        mod = _load_isolated_module(
            "_test_radio_ssrf",
            "szeckbot/providers/radio_provider.py",
            stubs,
        )
        provider = mod.RadioProvider(user_agent="SzeckbotTest/1.0")
        TrackUnavailableError = stubs["szeckbot.providers.models"].TrackUnavailableError
        station = mod.RadioStation(
            key="local",
            name="Internal",
            genre="Test",
            stream_url="http://127.0.0.1:8080/live.mp3",
            homepage_url="http://127.0.0.1:8080/",
        )
        with self.assertRaises(TrackUnavailableError):
            asyncio.run(provider.station_to_track(object(), station, probe_title=False))


class TestLavalinkPayloadRedaction(unittest.TestCase):
    def _load_mixin(self) -> types.ModuleType:
        aiohttp_mod = types.ModuleType("aiohttp")
        aiohttp_mod.web = SimpleNamespace(
            Request=object,
            Response=object,
            HTTPForbidden=Exception,
            HTTPBadRequest=Exception,
            json_response=lambda data, status=200: (data, status),
        )
        perms_mod = types.ModuleType("szeckbot.utils.permissions")

        async def _is_owner(_bot: object, _uid: int) -> bool:
            return False

        perms_mod.is_bot_owner_async = _is_owner  # type: ignore[attr-defined]
        auth_mod = types.ModuleType("szeckbot.web.auth")
        auth_mod.WebSession = object  # type: ignore[attr-defined]
        helpers_mod = types.ModuleType("szeckbot.web.route_helpers")
        helpers_mod._json_body = lambda _req: {}  # type: ignore[attr-defined]

        stubs = {
            "aiohttp": aiohttp_mod,
            "szeckbot": types.ModuleType("szeckbot"),
            "szeckbot.utils": types.ModuleType("szeckbot.utils"),
            "szeckbot.utils.permissions": perms_mod,
            "szeckbot.web": types.ModuleType("szeckbot.web"),
            "szeckbot.web.auth": auth_mod,
            "szeckbot.web.route_helpers": helpers_mod,
        }
        return _load_isolated_module(
            "_test_routes_lavalink_redact",
            "szeckbot/web/routes_lavalink.py",
            stubs,
        )

    def test_non_owner_lavalink_payload_redacts_internal_fields(self) -> None:
        mod = self._load_mixin()

        class _Host(mod.LavalinkRoutesMixin):
            bot = SimpleNamespace(config=SimpleNamespace(audio_backend="lavalink"))

        ll = SimpleNamespace(
            snapshot=lambda: {
                "configured": True,
                "available": True,
                "healthy": True,
                "nodes": [
                    {
                        "name": "primary",
                        "uri": "http://10.0.0.15:2333",
                        "connected": True,
                        "draining": False,
                        "resumed": True,
                        "version": "4.0.8",
                        "pingMs": 12,
                        "players": 7,
                        "playingPlayers": 5,
                        "assignedGuilds": 7,
                        "plugins": ["lavasrc"],
                        "pluginFeatures": {"spotify": True},
                        "lastError": "secret internal stack trace",
                    }
                ],
            }
        )

        host = _Host()
        redacted = host._lavalink_payload(ll, can_manage=False)
        node_r = redacted["nodes"][0]
        self.assertEqual(node_r["name"], "primary")
        self.assertEqual(node_r["uri"], "")
        self.assertEqual(node_r["players"], 0)
        self.assertEqual(node_r["playingPlayers"], 0)
        self.assertEqual(node_r["assignedGuilds"], 0)
        self.assertIsNone(node_r["lastError"])
        self.assertFalse(redacted["canManage"])

        owner = host._lavalink_payload(ll, can_manage=True)
        node_o = owner["nodes"][0]
        self.assertEqual(node_o["uri"], "http://10.0.0.15:2333")
        self.assertEqual(node_o["players"], 7)
        self.assertEqual(node_o["lastError"], "secret internal stack trace")
        self.assertTrue(owner["canManage"])


class TestSecurityAndReliabilityContracts(unittest.TestCase):
    def test_metrics_guard_blocks_forwarded_loopback_and_requires_owner(self) -> None:
        src = (ROOT / "src/szeckbot/web/routes.py").read_text(encoding="utf-8")
        tree = ast.parse(src)
        guard_fn = next(
            n
            for n in ast.walk(tree)
            if isinstance(n, ast.AsyncFunctionDef) and n.name == "_require_loopback_or_owner"
        )
        guard_src = ast.get_source_segment(src, guard_fn) or ""
        for hdr in ("X-Forwarded-For", "X-Real-IP", "Forwarded", "X-Szeckbot-Proxy-Token"):
            self.assertIn(hdr, guard_src)
        self.assertIn("and not forwarded", guard_src)
        self.assertIn("is_bot_owner_async", guard_src)

        metrics_fn = next(
            n
            for n in ast.walk(tree)
            if isinstance(n, ast.AsyncFunctionDef) and n.name == "metrics_exposition"
        )
        metrics_src = ast.get_source_segment(src, metrics_fn) or ""
        self.assertIn("await self._require_loopback_or_owner(request)", metrics_src)

    def test_more_menu_favorite_uses_atomic_toggle_and_handles_limit_error(self) -> None:
        src = (ROOT / "src/szeckbot/ui/player_card.py").read_text(encoding="utf-8")
        tree = ast.parse(src)
        fn = next(
            n
            for n in ast.walk(tree)
            if isinstance(n, ast.AsyncFunctionDef) and n.name == "_on_favorite"
        )
        fn_src = ast.get_source_segment(src, fn) or ""
        self.assertIn("toggle_favorite", fn_src)
        self.assertIn("except ValueError", fn_src)
        from szeckbot.i18n import translate

        self.assertIn("ui_favorites_limit_0f2184", fn_src)
        self.assertEqual(translate("ui_favorites_limit_0f2184", locale="en"), "Favorites Limit")

    def test_evaluate_voice_presence_mutates_state_only_when_paused(self) -> None:
        src = (ROOT / "src/szeckbot/audio/player.py").read_text(encoding="utf-8")
        tree = ast.parse(src)
        fn = next(
            n
            for n in ast.walk(tree)
            if isinstance(n, ast.AsyncFunctionDef) and n.name == "evaluate_voice_presence"
        )
        fn_src = ast.get_source_segment(src, fn) or ""
        self.assertIn("pause_pos = self.playback_position()", fn_src)
        self.assertIn("if paused_ok:", fn_src)
        self.assertIn("logger.warning(", fn_src)


class TestRound6Hardening(unittest.TestCase):
    def test_ssrf_blocks_obfuscated_ip_literals_and_strips_custom_headers(self) -> None:
        aiohttp_mod = types.ModuleType("aiohttp")
        aiohttp_mod.abc = SimpleNamespace(AbstractResolver=object)  # type: ignore[attr-defined]
        aiohttp_mod.ClientSession = object  # type: ignore[attr-defined]
        aiohttp_mod.ClientTimeout = _FakeClientTimeout  # type: ignore[attr-defined]
        mod = _load_isolated_module(
            "_test_ssrf_round6",
            "szeckbot/security/ssrf.py",
            {"aiohttp": aiohttp_mod},
        )
        for literal in ("2130706433", "0x7f000001", "0177.0.0.1", "127.0.0.1"):
            with self.assertRaises(mod.SSRFError):
                mod._check_literal_ip_or_raise(literal)
        self.assertTrue(mod._check_literal_ip_or_raise("93.184.216.34"))
        self.assertFalse(mod._check_literal_ip_or_raise("cdn.example.com"))

        src = (ROOT / "src/szeckbot/security/ssrf.py").read_text(encoding="utf-8")
        for hdr in ("x-api-key", "x-csrf-token", "x-szeckbot-proxy-token"):
            self.assertIn(hdr, src)

    def test_guild_dj_guards_filter_and_allowed_origin_includes_web_port(self) -> None:
        src = (ROOT / "src/szeckbot/web/routes.py").read_text(encoding="utf-8")
        tree = ast.parse(src)
        dj_fn = next(
            n
            for n in ast.walk(tree)
            if isinstance(n, ast.AsyncFunctionDef) and n.name == "guild_dj"
        )
        dj_src = ast.get_source_segment(src, dj_fn) or ""
        self.assertIn("can_control_track(member, player, settings)", dj_src)
        self.assertIn('"filterApplied": filter_applied', dj_src)

        origin_fn = next(
            n
            for n in ast.walk(tree)
            if isinstance(n, ast.FunctionDef) and n.name == "_allowed_origin"
        )
        origin_src = ast.get_source_segment(src, origin_fn) or ""
        self.assertIn("web_port", origin_src)

    def test_settings_patch_validation_and_orchestra_broadcast(self) -> None:
        src = (ROOT / "src/szeckbot/web/routes_settings_quiz.py").read_text(encoding="utf-8")
        tree = ast.parse(src)
        fn = next(
            n
            for n in ast.walk(tree)
            if isinstance(n, ast.AsyncFunctionDef) and n.name == "settings_patch"
        )
        fn_src = ast.get_source_segment(src, fn) or ""
        self.assertIn("blockedWords must be a JSON array of strings.", fn_src)
        self.assertIn('hasattr(audit_channel, "send")', fn_src)
        self.assertIn("status_list", fn_src)

    def test_db_connect_closes_on_init_failure_and_soundboard_cleans_up(self) -> None:
        db_src = (ROOT / "src/szeckbot/db/database.py").read_text(encoding="utf-8")
        self.assertIn("await conn.close()", db_src)
        self.assertIn("self._conn = None", db_src)

        player_src = (ROOT / "src/szeckbot/audio/player.py").read_text(encoding="utf-8")
        tree = ast.parse(player_src)
        fn = next(
            n
            for n in ast.walk(tree)
            if isinstance(n, ast.AsyncFunctionDef) and n.name == "play_soundboard_clip"
        )
        fn_src = ast.get_source_segment(player_src, fn) or ""
        self.assertGreaterEqual(fn_src.count("self._cleanup_active_source()"), 2)

    def test_queue_loop_resets_and_smart_dj_bounded_read(self) -> None:
        q_src = (ROOT / "src/szeckbot/audio/queue.py").read_text(encoding="utf-8")
        tree = ast.parse(q_src)
        fn = next(
            n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "pop_next"
        )
        fn_src = ast.get_source_segment(q_src, fn) or ""
        self.assertIn("current.upvotes.clear()", fn_src)
        self.assertIn("current.retry_count = 0", fn_src)
        self.assertIn("current.recovery_attempts = 0", fn_src)
        self.assertIn("current.pending_resume_position = 0.0", fn_src)

        dj_src = (ROOT / "src/szeckbot/providers/smart_dj.py").read_text(encoding="utf-8")
        self.assertIn("max_bytes = 65536", dj_src)
        self.assertIn("iter_chunked", dj_src)
        self.assertNotIn("resp.json(", dj_src)


if __name__ == "__main__":
    unittest.main()
