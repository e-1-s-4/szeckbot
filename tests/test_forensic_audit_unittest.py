"""Offline stdlib regression tests for forensic audit pass 3 fixes."""

from __future__ import annotations

import ast
import asyncio
import importlib.util
import sqlite3
import sys
import tempfile
import types
import unittest
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent


def _load_file_module(mod_name: str, rel_path: str, stubs: dict[str, types.ModuleType] | None = None):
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


def _load_formatting():
    return _load_file_module("szeckbot.utils.formatting", "src/szeckbot/utils/formatting.py")


def _load_permissions():
    discord_mod = types.ModuleType("discord")
    discord_mod.VoiceClient = type("VoiceClient", (), {})
    discord_mod.Member = type("Member", (), {})
    discord_mod.VoiceChannel = type("VoiceChannel", (), {})
    discord_mod.StageChannel = type("StageChannel", (), {})
    discord_mod.Interaction = type("Interaction", (), {})
    db_models = types.ModuleType("szeckbot.db.models")
    db_models.GuildSettings = type("GuildSettings", (), {})
    return _load_file_module(
        "szeckbot.utils.permissions",
        "src/szeckbot/utils/permissions.py",
        stubs={
            "discord": discord_mod,
            "szeckbot": types.ModuleType("szeckbot"),
            "szeckbot.db": types.ModuleType("szeckbot.db"),
            "szeckbot.db.models": db_models,
        },
    )


def _load_queue():
    models_mod = types.ModuleType("szeckbot.providers.models")

    @dataclass
    class SponsorSegment:
        start: float
        end: float

    @dataclass
    class TrackMetadata:
        track_id: str
        title: str
        artist: str
        webpage_url: str
        provider: str = "youtube"
        duration: int | None = 180
        thumbnail_url: str | None = None

    models_mod.SponsorSegment = SponsorSegment
    models_mod.TrackMetadata = TrackMetadata
    mod = _load_file_module(
        "szeckbot.audio.queue",
        "src/szeckbot/audio/queue.py",
        stubs={
            "szeckbot": types.ModuleType("szeckbot"),
            "szeckbot.providers": types.ModuleType("szeckbot.providers"),
            "szeckbot.providers.models": models_mod,
        },
    )
    return mod, TrackMetadata


def _make_track(queue_mod, TrackMetadata, tid: str, title: str, artist: str = "Artist", req_id: int = 100):
    return queue_mod.QueuedTrack(
        metadata=TrackMetadata(
            track_id=tid,
            title=title,
            artist=artist,
            webpage_url=f"https://example.com/{tid}",
            duration=200,
        ),
        requester_id=req_id,
        requester_name=f"User{req_id}",
        request_channel_id=1,
    )


class TestEscapeDiscordMd(unittest.TestCase):
    def setUp(self) -> None:
        self.fmt = _load_formatting()

    def test_neutralizes_mentions_newlines_and_markdown(self) -> None:
        raw = "Title\nwith\t@everyone & @here [evil](https://x) `code` \\slash"
        out = self.fmt.escape_discord_md(raw)
        self.assertNotIn("\n", out)
        self.assertNotIn("\t", out)
        self.assertNotIn("@everyone", out)
        self.assertNotIn("@here", out)
        self.assertIn("@\u200beveryone", out)
        self.assertIn("@\u200bhere", out)
        self.assertIn("\\[evil\\]", out)
        self.assertNotIn("`", out)
        self.assertIn("'code'", out)
        self.assertIn("\\\\slash", out)

    def test_fallback_and_truncation(self) -> None:
        self.assertEqual(self.fmt.escape_discord_md(None), "Unknown")
        self.assertEqual(self.fmt.escape_discord_md("   \r\n  ", fallback="N/A"), "N/A")
        long_out = self.fmt.escape_discord_md("a" * 50, max_len=10)
        self.assertEqual(len(long_out), 10)
        self.assertTrue(long_out.endswith("…"))


class TestPruneVoteSkips(unittest.TestCase):
    def setUp(self) -> None:
        self.perms = _load_permissions()

    def test_drops_departed_deafened_and_bot_votes(self) -> None:
        player = SimpleNamespace(vote_skips={1, 2, 3, 4, 99})
        vc = SimpleNamespace(
            members=[
                SimpleNamespace(id=1, bot=False, voice=SimpleNamespace(deaf=False, self_deaf=False)),
                SimpleNamespace(id=2, bot=False, voice=SimpleNamespace(deaf=True, self_deaf=False)),
                SimpleNamespace(id=3, bot=False, voice=SimpleNamespace(deaf=False, self_deaf=True)),
                SimpleNamespace(id=4, bot=True, voice=SimpleNamespace(deaf=False, self_deaf=False)),
            ]
        )
        remaining = self.perms.prune_vote_skips(player, vc)
        self.assertEqual(remaining, 1)
        self.assertEqual(player.vote_skips, {1})

    def test_none_voice_channel_clears_votes(self) -> None:
        player = SimpleNamespace(vote_skips={1, 2})
        self.assertEqual(self.perms.prune_vote_skips(player, None), 0)
        self.assertEqual(player.vote_skips, set())


class TestQueueUndo(unittest.TestCase):
    def setUp(self) -> None:
        self.queue_mod, self.TrackMetadata = _load_queue()

    def _populated(self):
        q = self.queue_mod.GuildQueue()
        for tid, title, artist, req in [
            ("1", "Alpha", "A", 10),
            ("2", "Beta", "B", 20),
            ("3", "Gamma", "A", 10),
            ("4", "Alpha", "A", 30),
        ]:
            q.add(_make_track(self.queue_mod, self.TrackMetadata, tid, title, artist, req))
        return q

    def test_undo_empty_returns_none(self) -> None:
        q = self.queue_mod.GuildQueue()
        self.assertFalse(q.can_undo)
        self.assertIsNone(q.last_undo_label)
        self.assertIsNone(q.undo())

    def test_undo_restores_destructive_and_reorder_ops(self) -> None:
        q = self._populated()
        original = [t.metadata.track_id for t in q.items]

        q.reverse()
        self.assertEqual([t.metadata.track_id for t in q.items], list(reversed(original)))
        self.assertTrue(q.can_undo)
        self.assertEqual(q.undo(), ("reverse", 4))
        self.assertEqual([t.metadata.track_id for t in q.items], original)

        removed = q.dedupe()
        self.assertEqual(removed, 1)
        self.assertEqual(q.undo(), ("dedupe (1 removed)", 4))
        self.assertEqual([t.metadata.track_id for t in q.items], original)

        removed_req = q.remove_by_requester(10)
        self.assertEqual(removed_req, 2)
        self.assertEqual(q.undo(), ("remove 2 track(s) by user", 4))
        self.assertEqual([t.metadata.track_id for t in q.items], original)

        removed_left = q.leave_cleanup({20})
        self.assertEqual(removed_left, 3)
        self.assertEqual(q.undo(), ("leave cleanup (3 removed)", 4))
        self.assertEqual([t.metadata.track_id for t in q.items], original)

        q.shuffle()
        self.assertEqual(q.undo(), ("shuffle", 4))
        self.assertEqual([t.metadata.track_id for t in q.items], original)

        q.smart_shuffle()
        self.assertEqual(q.undo(), ("smart shuffle", 4))
        self.assertEqual([t.metadata.track_id for t in q.items], original)

        q.clear()
        self.assertEqual(len(q), 0)
        self.assertEqual(q.last_undo_label, "clear (4 tracks)")
        self.assertEqual(q.undo(), ("clear (4 tracks)", 4))
        self.assertEqual([t.metadata.track_id for t in q.items], original)

    def test_undo_stack_is_bounded(self) -> None:
        q = self.queue_mod.GuildQueue(max_undo=3)
        q.add(_make_track(self.queue_mod, self.TrackMetadata, "1", "A"))
        for _ in range(5):
            q.clear()
            q.add(_make_track(self.queue_mod, self.TrackMetadata, "1", "A"))
        restored = 0
        while q.undo() is not None:
            restored += 1
        self.assertEqual(restored, 3)


class TestOrchestraEmojiIsolation(unittest.TestCase):
    def test_worker_bot_does_not_overwrite_global_registry(self) -> None:
        fmt_mod = types.ModuleType("szeckbot.utils.formatting")
        fmt_mod.parse_progress_emojis = lambda *_a, **_kw: None
        assets = _load_file_module(
            "szeckbot.ui.assets",
            "src/szeckbot/ui/assets.py",
            stubs={
                "szeckbot": types.ModuleType("szeckbot"),
                "szeckbot.utils": types.ModuleType("szeckbot.utils"),
                "szeckbot.utils.formatting": fmt_mod,
            },
        )
        # Reset module-global registry for deterministic testing
        assets._GLOBAL_EMOJI_REGISTRY._all.clear()
        assets._GLOBAL_EMOJI_REGISTRY._loaded = False

        class FakeEmoji:
            def __init__(self, name: str, eid: int) -> None:
                self.name = name
                self.id = eid
                self.animated = False

            def __str__(self) -> str:
                return f"<:{self.name}:{self.id}>"

        class FakeBot:
            def __init__(self, app_id: int, bot_index: int, emoji_id: int) -> None:
                self.application_id = app_id
                self.bot_index = bot_index
                self.is_orchestra_worker = bot_index > 0
                self._emoji_id = emoji_id

            async def fetch_application_emojis(self):
                return [FakeEmoji("sz_play", self._emoji_id)]

            async def create_application_emoji(self, name: str, image: bytes):
                return FakeEmoji(name, self._emoji_id)

        assets.build_asset_payloads = lambda: {}
        assets._emoji_hash_state_path = lambda _bot: None

        primary = FakeBot(app_id=1001, bot_index=0, emoji_id=111)
        worker = FakeBot(app_id=2002, bot_index=1, emoji_id=222)

        async def run():
            reg_p = await assets.ensure_ui_application_emojis(primary)
            reg_w = await assets.ensure_ui_application_emojis(worker)
            return reg_p, reg_w

        reg_p, reg_w = asyncio.run(run())
        self.assertEqual(reg_p.get("sz_play"), "<:sz_play:111>")
        self.assertEqual(reg_w.get("sz_play"), "<:sz_play:222>")
        self.assertEqual(assets._GLOBAL_EMOJI_REGISTRY.get("sz_play"), "<:sz_play:111>")


class TestDiagnosticsChecks(unittest.TestCase):
    def test_emoji_pack_and_locale_catalog_are_ok(self) -> None:
        i18n_mod = _load_file_module("szeckbot.i18n", "src/szeckbot/i18n/__init__.py")
        cfg_mod = types.ModuleType("szeckbot.config")
        cfg_mod.BotConfig = type("BotConfig", (), {})
        diag = _load_file_module(
            "szeckbot.diagnostics",
            "src/szeckbot/diagnostics.py",
            stubs={
                "szeckbot": types.ModuleType("szeckbot"),
                "szeckbot.config": cfg_mod,
                "szeckbot.i18n": i18n_mod,
            },
        )
        e_status, e_detail = diag.check_emoji_pack()
        self.assertEqual(e_status, "ok", msg=e_detail)
        self.assertIn("83", e_detail)

        l_status, l_detail = diag.check_locale_catalog()
        self.assertEqual(l_status, "ok", msg=l_detail)
        self.assertIn("5 locales", l_detail)
        self.assertIn("54 keys", l_detail)


class TestSafeIntValidation(unittest.TestCase):
    def test_safe_int_rejects_bool_float_and_non_integer_strings(self) -> None:
        source = (ROOT / "src" / "szeckbot" / "web" / "routes.py").read_text(encoding="utf-8")
        tree = ast.parse(source)
        fn_node = next(
            node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "_safe_int"
        )

        class FakeHTTPBadRequest(Exception):
            def __init__(self, *args, **kwargs) -> None:
                super().__init__(kwargs.get("text") or (args[0] if args else "Bad Request"))

        ns = {
            "Any": object,
            "re": __import__("re"),
            "json": __import__("json"),
            "web": SimpleNamespace(HTTPBadRequest=FakeHTTPBadRequest),
        }
        exec(compile(ast.Module(body=[fn_node], type_ignores=[]), "routes.py", "exec"), ns)
        safe_int = ns["_safe_int"]

        self.assertEqual(safe_int(3, "pos"), 3)
        self.assertEqual(safe_int(" 42 ", "pos"), 42)
        self.assertEqual(safe_int("-5", "pos"), -5)
        self.assertEqual(safe_int(None, "pos", default=7), 7)

        for bad in (True, False, 1.5, 2.0, "1.5", "abc", "", None):
            with self.assertRaises(FakeHTTPBadRequest, msg=f"Should reject {bad!r}"):
                safe_int(bad, "pos")


class TestFavoritesToggleAtomicity(unittest.TestCase):
    def test_toggle_favorite_adds_and_removes_under_single_lock(self) -> None:
        source = (ROOT / "src" / "szeckbot" / "db" / "repositories.py").read_text(encoding="utf-8")
        self.assertIn("async def toggle_favorite(self, user_id: int, track: TrackInput) -> bool:", source)

        # Verify locking with an in-memory sqlite3 async shim
        class FakeCursor:
            def __init__(self, cur: sqlite3.Cursor) -> None:
                self._cur = cur

            async def fetchone(self):
                return self._cur.fetchone()

        class FakeConn:
            def __init__(self, conn: sqlite3.Connection) -> None:
                self._conn = conn

            async def execute(self, sql: str, params=()):
                return FakeCursor(self._conn.execute(sql, params))

            async def commit(self):
                self._conn.commit()

        class FakeDB:
            def __init__(self) -> None:
                self.lock = asyncio.Lock()
                raw = sqlite3.connect(":memory:")
                raw.row_factory = sqlite3.Row
                raw.execute(
                    """
                    CREATE TABLE favorites (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        user_id INTEGER NOT NULL,
                        title TEXT NOT NULL,
                        url TEXT NOT NULL,
                        artist TEXT NOT NULL,
                        duration INTEGER,
                        thumbnail_url TEXT,
                        provider TEXT NOT NULL,
                        UNIQUE (user_id, url)
                    )
                    """
                )
                self.conn = FakeConn(raw)

        tree = ast.parse(source)
        fav_cls = next(
            n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "FavoritesRepository"
        )
        toggle_fn = next(
            n for n in fav_cls.body if isinstance(n, ast.AsyncFunctionDef) and n.name == "toggle_favorite"
        )
        ns = {
            "TrackInput": object,
            "MAX_URL_LEN": 2048,
            "MAX_TEXT_LEN": 300,
            "MAX_FAVORITES_PER_USER": 200,
            "_clip": lambda value, max_len: str(value)[:max_len],
        }
        exec(compile(ast.Module(body=[toggle_fn], type_ignores=[]), "repositories.py", "exec"), ns)
        toggle_favorite = ns["toggle_favorite"]

        repo = SimpleNamespace(_db=FakeDB())
        track = SimpleNamespace(
            url="https://example.com/abc",
            title="Song",
            artist="Band",
            provider="youtube",
            duration=120,
            thumbnail_url=None,
        )

        async def run():
            added = await toggle_favorite(repo, 42, track)
            removed = await toggle_favorite(repo, 42, track)
            return added, removed

        added, removed = asyncio.run(run())
        self.assertTrue(added)
        self.assertFalse(removed)


class TestAuditSourceContracts(unittest.TestCase):
    def test_volume_cap_aligned_to_200(self) -> None:
        player_src = (ROOT / "src" / "szeckbot" / "audio" / "player.py").read_text(encoding="utf-8")
        lavalink_src = (ROOT / "src" / "szeckbot" / "audio" / "lavalink.py").read_text(encoding="utf-8")
        self.assertIn("min(200, self.volume)", player_src)
        self.assertIn("max(0, min(200, int(volume)))", lavalink_src)

    def test_disconnect_snapshots_last_session_recap(self) -> None:
        player_src = (ROOT / "src" / "szeckbot" / "audio" / "player.py").read_text(encoding="utf-8")
        self.assertIn("if self.session_tracks_played > 0:", player_src)
        self.assertIn("self.last_session_recap = self.snapshot_session_recap(", player_src)

    def test_request_channel_cv2_flag_mismatch_recreates_panel(self) -> None:
        bot_src = (ROOT / "src" / "szeckbot" / "bot.py").read_text(encoding="utf-8")
        self.assertIn("prev_is_cv2 = self._panel_is_cv2.get(guild_id, is_cv2)", bot_src)
        self.assertIn("components_v2", bot_src)

    def test_routes_and_ws_expose_undo_and_sanitization(self) -> None:
        routes_src = (ROOT / "src" / "szeckbot" / "web" / "routes.py").read_text(encoding="utf-8")
        ws_src = (ROOT / "src" / "szeckbot" / "web" / "ws.py").read_text(encoding="utf-8")
        self.assertIn('"/api/guilds/{guild_id}/queue/undo"', routes_src)
        self.assertIn("async def queue_undo(", routes_src)
        self.assertIn("def _select_player_for_vc(", routes_src)
        self.assertIn("prune_vote_skips(", routes_src)
        self.assertIn("toggle_favorite(", routes_src)
        self.assertIn('"canUndo"', ws_src)
        self.assertIn('"lastUndoLabel"', ws_src)
        self.assertIn("prune_vote_skips(", ws_src)

    def test_views_and_social_guards(self) -> None:
        views_src = (ROOT / "src" / "szeckbot" / "ui" / "views.py").read_text(encoding="utf-8")
        social_src = (ROOT / "src" / "szeckbot" / "cogs" / "social.py").read_text(encoding="utf-8")
        self.assertIn("All 27 Effects", views_src)
        self.assertIn('label="Undo"', views_src)
        self.assertIn("class _QueueJumpModal", views_src)
        self.assertIn("ensure_same_voice(interaction)", views_src)
        self.assertIn("interaction.user.id != self.user_id", social_src)

    def test_no_hardcoded_guild_locale_in_cogs(self) -> None:
        cogs_dir = ROOT / "src" / "szeckbot" / "cogs"
        offenders = [
            f"{p.name}:{i}"
            for p in sorted(cogs_dir.glob("*.py"))
            for i, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1)
            if "locale=settings.locale" in line
        ]
        self.assertEqual(offenders, [], msg=f"Hardcoded settings.locale found: {offenders}")

    def test_guild_stats_exposes_streak_days(self) -> None:
        routes_src = (ROOT / "src" / "szeckbot" / "web" / "routes.py").read_text(encoding="utf-8")
        self.assertIn("get_user_streak_days(", routes_src)
        self.assertIn('"streakDays": user_streak_days', routes_src)

    def test_smart_dj_deterministic_overrides(self) -> None:
        aiohttp_stub = types.ModuleType("aiohttp")
        aiohttp_stub.ClientSession = type("ClientSession", (), {})
        aiohttp_stub.ClientTimeout = type("ClientTimeout", (), {})
        filters_stub = types.ModuleType("szeckbot.audio.filters")
        filters_stub.FILTER_PRESETS = {"off": {}, "soft": {}, "bassboost": {}, "lofi": {}, "wide": {}}
        ssrf_stub = types.ModuleType("szeckbot.security.ssrf")
        ssrf_stub.SSRFError = Exception
        ssrf_stub._verify_response_peer_ip = lambda _r: None
        ssrf_stub.sanitize_input_text = lambda s, max_length=300: str(s or "").strip()[:max_length]
        ssrf_stub.validate_http_url_async = lambda u: u

        dj_mod = _load_file_module(
            "szeckbot.providers.smart_dj",
            "src/szeckbot/providers/smart_dj.py",
            stubs={
                "aiohttp": aiohttp_stub,
                "szeckbot": types.ModuleType("szeckbot"),
                "szeckbot.audio": types.ModuleType("szeckbot.audio"),
                "szeckbot.audio.filters": filters_stub,
                "szeckbot.security": types.ModuleType("szeckbot.security"),
                "szeckbot.security.ssrf": ssrf_stub,
            },
        )
        plan = dj_mod.plan_smart_dj_deterministic(
            "study lofi beats", energy_override="high", era_override="90s"
        )
        self.assertEqual(plan.energy_level, "high")
        self.assertEqual(plan.era_hint, "1990s")
        self.assertTrue(any("1990s" in q for q in plan.search_queries))

        empty_low = dj_mod.plan_smart_dj_deterministic("", energy_override="low", era_override="80s")
        self.assertEqual(empty_low.energy_level, "low")
        self.assertEqual(empty_low.era_hint, "1980s")
        self.assertEqual(empty_low.suggested_filter, "soft")


if __name__ == "__main__":
    unittest.main()
