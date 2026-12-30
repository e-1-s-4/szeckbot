"""Offline stdlib regression tests for principal engineering audit fixes."""

from __future__ import annotations

import ast
import importlib.util
import sys
import types
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

ROOT = Path(__file__).resolve().parent.parent


def _load_file_module(
    mod_name: str, rel_path: str, stubs: dict[str, types.ModuleType] | None = None
) -> types.ModuleType:
    prev: dict[str, types.ModuleType | None] = {}
    if stubs:
        for k, v in stubs.items():
            prev[k] = sys.modules.get(k)
            sys.modules[k] = v
    prev[mod_name] = sys.modules.get(mod_name)
    try:
        spec = importlib.util.spec_from_file_location(mod_name, ROOT / rel_path)
        assert spec and spec.loader
        mod = importlib.util.module_from_spec(spec)
        sys.modules[mod_name] = mod
        spec.loader.exec_module(mod)
        return mod
    finally:
        for k, val in prev.items():
            if val is None:
                sys.modules.pop(k, None)
            else:
                sys.modules[k] = val


def _make_discord_stub() -> types.ModuleType:
    discord_mod = types.ModuleType("discord")
    discord_mod.VoiceClient = type("VoiceClient", (), {})
    discord_mod.Member = type("Member", (), {})
    discord_mod.VoiceChannel = type("VoiceChannel", (), {})
    discord_mod.StageChannel = type("StageChannel", (), {})
    discord_mod.Interaction = type("Interaction", (), {})
    discord_mod.Guild = type("Guild", (), {})
    discord_mod.Forbidden = type("Forbidden", (Exception,), {})
    discord_mod.NotFound = type("NotFound", (Exception,), {})
    discord_mod.HTTPException = type("HTTPException", (Exception,), {})
    discord_mod.abc = SimpleNamespace(Messageable=type("Messageable", (), {}))
    discord_mod.Permissions = type("Permissions", (), {"administrator": False})
    discord_mod.Embed = type("Embed", (), {"__init__": lambda self, **kw: None})
    return discord_mod


class TestPlayerSourceInvariants(unittest.TestCase):
    """Static invariants verifying critical fixes stay intact in player.py and bot.py."""

    def test_lavalink_set_volume_not_capped_at_150(self) -> None:
        src = (ROOT / "src/szeckbot/audio/player.py").read_text(encoding="utf-8")
        self.assertNotIn("min(150, clamped)", src)
        self.assertIn("clamped = max(0, min(200, volume))", src)
        self.assertIn("effective = self.ducking.effective_volume(clamped)", src)
        self.assertIn("await ll.set_volume(self.guild_id, effective)", src)

    def test_orchestra_worker_label_no_off_by_one(self) -> None:
        src = (ROOT / "src/szeckbot/audio/player.py").read_text(encoding="utf-8")
        self.assertNotIn("Orchestra worker #{self.assigned_bot_index + 1}", src)
        self.assertIn("Orchestra worker #{self.assigned_bot_index} is not available", src)
        self.assertIn("Orchestra worker #{self.assigned_bot_index} cannot see", src)

    def test_soundboard_clip_guards_generation_before_restore(self) -> None:
        src = (ROOT / "src/szeckbot/audio/player.py").read_text(encoding="utf-8")
        tree = ast.parse(src)
        fn = next(
            node
            for node in ast.walk(tree)
            if isinstance(node, ast.AsyncFunctionDef) and node.name == "play_soundboard_clip"
        )
        fn_src = ast.get_source_segment(src, fn) or ""
        self.assertIn("clip_gen = self._generation", fn_src)
        self.assertIn("if self._generation != clip_gen:", fn_src)
        self.assertLess(
            fn_src.index("vc_now.stop()"),
            fn_src.index("clip_source.terminate_process()", fn_src.index("vc_now.stop()") - 200),
        )

    def test_handle_bot_disconnected_clears_session_log_and_forgets_status(self) -> None:
        src = (ROOT / "src/szeckbot/audio/player.py").read_text(encoding="utf-8")
        tree = ast.parse(src)
        fn = next(
            node
            for node in ast.walk(tree)
            if isinstance(node, ast.AsyncFunctionDef) and node.name == "handle_bot_disconnected"
        )
        fn_src = ast.get_source_segment(src, fn) or ""
        self.assertIn("self.session_log.clear()", fn_src)
        self.assertIn("self._current_history_id = None", fn_src)
        self.assertIn("self._active_opus_passthrough = False", fn_src)
        self.assertIn("self._auto_paused_empty_vc = False", fn_src)
        self.assertIn("voice_status.forget(vc_channel_id)", fn_src)

    def test_disconnect_paths_clear_voice_status_before_disconnect(self) -> None:
        src = (ROOT / "src/szeckbot/audio/player.py").read_text(encoding="utf-8")
        tree = ast.parse(src)
        helper = next(
            (
                node
                for node in ast.walk(tree)
                if isinstance(node, ast.AsyncFunctionDef) and node.name == "_disconnect_locked"
            ),
            None,
        )
        self.assertIsNotNone(helper, "_disconnect_locked helper must centralize disconnect cleanup")
        helper_src = ast.get_source_segment(src, helper) or ""
        self.assertIn("await self._clear_voice_status_before_disconnect(vc)", helper_src)
        # stop(), end-of-track sleep timer, and inactivity disconnect all use the helper.
        self.assertGreaterEqual(src.count("await self._disconnect_locked("), 3)

    def test_alert_webhook_disables_redirects(self) -> None:
        src = (ROOT / "src/szeckbot/bot.py").read_text(encoding="utf-8")
        tree = ast.parse(src)
        fn = next(
            node
            for node in ast.walk(tree)
            if isinstance(node, ast.AsyncFunctionDef) and node.name == "send_alert"
        )
        fn_src = ast.get_source_segment(src, fn) or ""
        self.assertIn("allow_redirects=False", fn_src)

    def test_auto_pause_distinguishes_manual_pause(self) -> None:
        src = (ROOT / "src/szeckbot/audio/player.py").read_text(encoding="utf-8")
        tree = ast.parse(src)
        methods = {
            node.name: (ast.get_source_segment(src, node) or "")
            for node in ast.walk(tree)
            if isinstance(node, ast.AsyncFunctionDef)
            and node.name in {"pause", "resume", "evaluate_voice_presence"}
        }
        self.assertIn("self._auto_paused_empty_vc = False", methods["pause"])
        self.assertIn("self._auto_paused_empty_vc = False", methods["resume"])
        self.assertIn("self._auto_paused_empty_vc = True", methods["evaluate_voice_presence"])
        normalized_eval = " ".join(methods["evaluate_voice_presence"].split())
        self.assertIn(
            "self._auto_paused_empty_vc and self.state == PlayerState.PAUSED",
            normalized_eval,
        )

    def test_bot_close_clears_voice_status_before_shutdown(self) -> None:
        src = (ROOT / "src/szeckbot/bot.py").read_text(encoding="utf-8")
        close_idx = src.index("async def close(self)")
        close_src = src[close_idx:]
        self.assertIn("_clear_voice_status_before_disconnect", close_src)
        self.assertLess(
            close_src.index("_clear_voice_status_before_disconnect"),
            close_src.index("await self.players.shutdown_all()"),
        )


class TestWebSocketOverlaySafety(unittest.TestCase):
    def _load_ws(self) -> types.ModuleType:
        discord_mod = _make_discord_stub()
        aiohttp_mod = types.ModuleType("aiohttp")
        aiohttp_mod.WSMsgType = SimpleNamespace(TEXT=1, CLOSE=2, ERROR=3)
        aiohttp_web = types.ModuleType("aiohttp.web")
        aiohttp_web.Request = type("Request", (), {})
        aiohttp_web.WebSocketResponse = type("WebSocketResponse", (), {})
        aiohttp_mod.web = aiohttp_web
        perms_mod = types.ModuleType("szeckbot.utils.permissions")
        perms_mod.can_control_track = lambda member, player, settings: True
        perms_mod.compute_vote_skip_threshold = lambda vc, ratio: 1
        perms_mod.prune_vote_skips = lambda player, vc: len(player.vote_skips)
        auth_mod = types.ModuleType("szeckbot.web.auth")
        auth_mod.SESSION_COOKIE_NAME = "szeck_sess"
        auth_mod.SessionManager = type("SessionManager", (), {})
        auth_mod.WebSession = type("WebSession", (), {})
        auth_mod.authorize_guild_member_async = AsyncMock()
        auth_mod.resolve_member_role = lambda member, settings: "listener"
        auth_mod.is_origin_allowed = lambda *args, **kwargs: True
        providers_models_mod = types.ModuleType("szeckbot.providers.models")
        providers_models_mod.TrackMetadata = type("TrackMetadata", (), {})
        audio_persistence_mod = types.ModuleType("szeckbot.audio.persistence")
        audio_persistence_mod.is_obfuscated_channel = lambda ch: False
        audio_persistence_mod.safe_display_channel_name = lambda ch: str(getattr(ch, "name", ""))
        stubs = {
            "discord": discord_mod,
            "aiohttp": aiohttp_mod,
            "aiohttp.web": aiohttp_web,
            "szeckbot": types.ModuleType("szeckbot"),
            "szeckbot.audio": types.ModuleType("szeckbot.audio"),
            "szeckbot.audio.persistence": audio_persistence_mod,
            "szeckbot.providers": types.ModuleType("szeckbot.providers"),
            "szeckbot.providers.models": providers_models_mod,
            "szeckbot.utils": types.ModuleType("szeckbot.utils"),
            "szeckbot.utils.permissions": perms_mod,
            "szeckbot.web": types.ModuleType("szeckbot.web"),
            "szeckbot.web.auth": auth_mod,
        }
        return _load_file_module("szeckbot.web.ws_test", "src/szeckbot/web/ws.py", stubs=stubs)

    def test_overlay_skips_when_track_order_changed_concurrently(self) -> None:
        ws = self._load_ws()
        base_state = {
            "voteSkips": {"count": 0, "threshold": 1, "userVoted": False},
            "queue": [
                {"trackId": "track-a", "userUpvoted": False},
                {"trackId": "track-b", "userUpvoted": False},
            ],
        }
        # Same length (2) but order swapped concurrently
        swapped_player = SimpleNamespace(
            vote_skips=set(),
            queue=SimpleNamespace(
                items=[
                    SimpleNamespace(metadata=SimpleNamespace(track_id="track-b"), upvotes={42}),
                    SimpleNamespace(metadata=SimpleNamespace(track_id="track-a"), upvotes=set()),
                ]
            ),
        )
        member = SimpleNamespace(id=42)
        out = ws._apply_member_overlay(base_state, swapped_player, SimpleNamespace(), member)
        # Must NOT misattribute track-b's upvote onto track-a
        self.assertFalse(out["queue"][0]["userUpvoted"])
        self.assertFalse(out["queue"][1]["userUpvoted"])

    def test_overlay_applies_when_track_order_matches(self) -> None:
        ws = self._load_ws()
        base_state = {
            "voteSkips": {"count": 0, "threshold": 1, "userVoted": False},
            "queue": [
                {"trackId": "track-a", "userUpvoted": False},
                {"trackId": "track-b", "userUpvoted": False},
            ],
        }
        player = SimpleNamespace(
            vote_skips=set(),
            queue=SimpleNamespace(
                items=[
                    SimpleNamespace(metadata=SimpleNamespace(track_id="track-a"), upvotes=set()),
                    SimpleNamespace(metadata=SimpleNamespace(track_id="track-b"), upvotes={42}),
                ]
            ),
        )
        member = SimpleNamespace(id=42)
        out = ws._apply_member_overlay(base_state, player, SimpleNamespace(), member)
        self.assertFalse(out["queue"][0]["userUpvoted"])
        self.assertTrue(out["queue"][1]["userUpvoted"])


class TestOAuthPayloadValidation(unittest.IsolatedAsyncioTestCase):
    def _load_auth(self) -> types.ModuleType:
        discord_mod = _make_discord_stub()
        aiohttp_mod = types.ModuleType("aiohttp")
        aiohttp_mod.ClientTimeout = lambda **kw: kw
        aiohttp_mod.ClientSession = type("ClientSession", (), {})
        perms_mod = types.ModuleType("szeckbot.utils.permissions")
        perms_mod.can_control_track = lambda member, player, settings: False
        perms_mod.is_dj_or_admin = lambda member, settings: False
        ssrf_mod = types.ModuleType("szeckbot.security.ssrf")
        ssrf_mod.redact_secrets = lambda text, secrets=None: text
        stubs = {
            "discord": discord_mod,
            "aiohttp": aiohttp_mod,
            "szeckbot": types.ModuleType("szeckbot"),
            "szeckbot.security": types.ModuleType("szeckbot.security"),
            "szeckbot.security.ssrf": ssrf_mod,
            "szeckbot.utils": types.ModuleType("szeckbot.utils"),
            "szeckbot.utils.permissions": perms_mod,
        }
        return _load_file_module("szeckbot.web.auth_test", "src/szeckbot/web/auth.py", stubs=stubs)

    @staticmethod
    def _resp(status: int, payload: object) -> object:
        ctx = MagicMock()
        r = SimpleNamespace(status=status, json=AsyncMock(return_value=payload))
        ctx.__aenter__ = AsyncMock(return_value=r)
        ctx.__aexit__ = AsyncMock(return_value=False)
        return ctx

    async def test_rejects_malformed_user_id(self) -> None:
        auth = self._load_auth()
        session = SimpleNamespace(
            post=lambda *a, **kw: self._resp(200, {"access_token": "tok"}),
            get=lambda url, *a, **kw: (
                self._resp(200, {"id": "not-a-snowflake", "username": "alice"})
                if url.endswith("/users/@me")
                else self._resp(200, [])
            ),
        )
        with self.assertRaises(PermissionError):
            await auth.exchange_discord_oauth_code(
                session,
                client_id="cid",
                client_secret="sec",
                code="code",
                redirect_uri="https://example.com/cb",
            )

    async def test_skips_malformed_guild_entry(self) -> None:
        auth = self._load_auth()
        session = SimpleNamespace(
            post=lambda *a, **kw: self._resp(200, {"access_token": "tok"}),
            get=lambda url, *a, **kw: (
                self._resp(200, {"id": "12345", "username": "alice"})
                if url.endswith("/users/@me")
                else self._resp(
                    200,
                    [
                        {"id": "bad-gid", "name": "Broken"},
                        {"id": "999", "name": "Valid", "permissions": "bad-perm"},
                    ],
                )
            ),
        )
        uid, username, _, claims = await auth.exchange_discord_oauth_code(
            session,
            client_id="cid",
            client_secret="sec",
            code="code",
            redirect_uri="https://example.com/cb",
        )
        self.assertEqual(uid, 12345)
        self.assertEqual(username, "alice")
        self.assertEqual(len(claims), 1)
        self.assertEqual(claims[0].guild_id, 999)
        self.assertEqual(claims[0].permissions, 0)


if __name__ == "__main__":
    unittest.main()
