"""Offline stdlib regression tests for bulk queue editing, route ordering, and dislike controls."""

from __future__ import annotations

import ast
import importlib.util
import sys
import types
import unittest
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _load_queue_module():
    pkg = types.ModuleType("szeckbot")
    providers_pkg = types.ModuleType("szeckbot.providers")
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

    prev = {
        k: sys.modules.get(k)
        for k in (
            "szeckbot",
            "szeckbot.providers",
            "szeckbot.providers.models",
            "szeckbot.audio.queue",
        )
    }
    sys.modules["szeckbot"] = pkg
    sys.modules["szeckbot.providers"] = providers_pkg
    sys.modules["szeckbot.providers.models"] = models_mod
    try:
        spec = importlib.util.spec_from_file_location(
            "szeckbot.audio.queue", ROOT / "src" / "szeckbot" / "audio" / "queue.py"
        )
        assert spec and spec.loader
        mod = importlib.util.module_from_spec(spec)
        sys.modules["szeckbot.audio.queue"] = mod
        spec.loader.exec_module(mod)
        return mod, TrackMetadata
    finally:
        for k, val in prev.items():
            if val is None:
                sys.modules.pop(k, None)
            else:
                sys.modules[k] = val


queue_mod, TrackMetadata = _load_queue_module()
GuildQueue = queue_mod.GuildQueue
QueuedTrack = queue_mod.QueuedTrack


def _make_track(tid: str, title: str, requester_id: int = 100) -> QueuedTrack:
    return QueuedTrack(
        metadata=TrackMetadata(
            track_id=tid,
            title=title,
            artist="Artist",
            webpage_url=f"https://example.com/{tid}",
            duration=200,
        ),
        requester_id=requester_id,
        requester_name="Listener",
        request_channel_id=1,
    )


class TestBulkQueueOperations(unittest.TestCase):
    def test_remove_positions_atomic_with_single_undo(self) -> None:
        q = GuildQueue()
        for idx in range(1, 6):
            q.add(_make_track(f"t{idx}", f"Track {idx}"))

        removed = q.remove_positions({2, 4, 99, 0})
        self.assertEqual([t.metadata.track_id for t in removed], ["t2", "t4"])
        self.assertEqual([t.metadata.track_id for t in q.items], ["t1", "t3", "t5"])

        # A single undo restores both removed tracks together.
        desc = q.undo()
        self.assertIsNotNone(desc)
        self.assertEqual(
            [t.metadata.track_id for t in q.items],
            ["t1", "t2", "t3", "t4", "t5"],
        )

    def test_remove_positions_invalid_or_empty_is_noop(self) -> None:
        q = GuildQueue()
        q.add(_make_track("t1", "One"))
        q.add(_make_track("t2", "Two"))

        self.assertEqual(q.remove_positions(set()), [])
        self.assertEqual(q.remove_positions({0, -1, 10}), [])
        self.assertEqual([t.metadata.track_id for t in q.items], ["t1", "t2"])
        self.assertIsNone(q.undo())

    def test_move_positions_to_top_preserves_relative_order_and_undoes(self) -> None:
        q = GuildQueue()
        for idx in range(1, 6):
            q.add(_make_track(f"t{idx}", f"Track {idx}"))

        moved = q.move_positions_to_top({3, 5, 42})
        self.assertEqual(moved, 2)
        self.assertEqual(
            [t.metadata.track_id for t in q.items],
            ["t3", "t5", "t1", "t2", "t4"],
        )

        desc = q.undo()
        self.assertIsNotNone(desc)
        self.assertEqual(
            [t.metadata.track_id for t in q.items],
            ["t1", "t2", "t3", "t4", "t5"],
        )

    def test_move_positions_to_top_empty_is_noop(self) -> None:
        q = GuildQueue()
        q.add(_make_track("t1", "One"))
        self.assertEqual(q.move_positions_to_top({0, 5}), 0)
        self.assertIsNone(q.undo())


class TestRound2RoutesAndDiscordControls(unittest.TestCase):
    def test_playlist_clone_registered_before_name_route(self) -> None:
        src = (ROOT / "src" / "szeckbot" / "web" / "routes.py").read_text(encoding="utf-8")
        clone_idx = src.find('"/api/guilds/{guild_id}/playlists/clone"')
        detail_idx = src.find('"/api/guilds/{guild_id}/playlists/{name}"')
        self.assertGreater(clone_idx, -1, "playlists/clone route not registered")
        self.assertGreater(detail_idx, -1, "playlists/{name} route not registered")
        self.assertLess(
            clone_idx,
            detail_idx,
            "playlists/clone must be registered before playlists/{name} to avoid shadowing",
        )

    def test_round2_routes_and_handlers_exist(self) -> None:
        src = (ROOT / "src" / "szeckbot" / "web" / "routes.py").read_text(encoding="utf-8")
        expected_routes = [
            "/api/guilds/{guild_id}/autoplay/dislikes",
            "/api/guilds/{guild_id}/queue/bulk",
            "/api/guilds/{guild_id}/playlists/clone",
            "/api/guilds/{guild_id}/playlists/{name}",
            "/api/guilds/{guild_id}/playlists/{name}/share",
            "/api/guilds/{guild_id}/playlists/{name}/items",
            "/api/guilds/{guild_id}/playlists/{name}/items/reorder",
            "/api/guilds/{guild_id}/playlists/{name}/items/{pos}",
        ]
        for route in expected_routes:
            self.assertIn(f'"{route}"', src, f"Missing route {route}")

        expected_handlers = [
            "autoplay_dislikes_list",
            "autoplay_dislikes_remove",
            "queue_bulk",
            "playlists_clone",
            "playlists_detail",
            "playlists_update",
            "playlists_share",
            "playlists_add_item",
            "playlists_reorder_item",
            "playlists_remove_item",
        ]
        for handler in expected_handlers:
            self.assertIn(f"async def {handler}(", src, f"Missing handler {handler}")

    def test_now_playing_view_includes_dislike_control(self) -> None:
        src = (ROOT / "src" / "szeckbot" / "ui" / "views.py").read_text(encoding="utf-8")
        tree = ast.parse(src)
        default_controls: list[str] = []
        for node in tree.body:
            if (
                isinstance(node, ast.AnnAssign)
                and isinstance(node.target, ast.Name)
                and node.target.id == "DEFAULT_NP_CONTROLS"
                and isinstance(node.value, (ast.Tuple, ast.List))
            ):
                default_controls = [
                    str(elt.value) for elt in node.value.elts if isinstance(elt, ast.Constant)
                ]
            elif isinstance(node, ast.Assign):
                for target in node.targets:
                    if (
                        isinstance(target, ast.Name)
                        and target.id == "DEFAULT_NP_CONTROLS"
                        and isinstance(node.value, (ast.Tuple, ast.List))
                    ):
                        default_controls = [
                            str(elt.value)
                            for elt in node.value.elts
                            if isinstance(elt, ast.Constant)
                        ]
        self.assertIn("dislike", default_controls)
        self.assertLessEqual(len(default_controls), 25)
        self.assertIn("async def dislike_btn(", src)


if __name__ == "__main__":
    unittest.main()
