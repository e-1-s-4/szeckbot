"""Offline stdlib regression tests for queue voting, CV2 MoreMenuView compaction, and new API routes."""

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
    # Stub szeckbot.providers.models so importing queue.py works without discord.py installed.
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


def _make_track(tid: str, title: str, artist: str = "Artist") -> QueuedTrack:
    return QueuedTrack(
        metadata=TrackMetadata(
            track_id=tid,
            title=title,
            artist=artist,
            webpage_url=f"https://example.com/{tid}",
            duration=200,
        ),
        requester_id=100,
        requester_name="Listener",
        request_channel_id=1,
    )


class TestQueueVoting(unittest.TestCase):
    def test_upvote_bubbles_track_up_and_preserves_tie_order(self) -> None:
        q = GuildQueue()
        q.add(_make_track("t1", "Alpha"))
        q.add(_make_track("t2", "Beta"))
        q.add(_make_track("t3", "Gamma"))

        track, upvoted, new_pos = q.toggle_upvote(3, user_id=1)
        self.assertEqual(track.metadata.track_id, "t3")
        self.assertTrue(upvoted)
        self.assertEqual(new_pos, 1)
        self.assertEqual([t.metadata.track_id for t in q.items], ["t3", "t1", "t2"])

        # Upvoting t2 gives it 1 vote, tying t3 — stable sort keeps t3 ahead of t2.
        _, upvoted2, new_pos2 = q.toggle_upvote(3, user_id=2)
        self.assertTrue(upvoted2)
        self.assertEqual(new_pos2, 2)
        self.assertEqual([t.metadata.track_id for t in q.items], ["t3", "t2", "t1"])

        # Second vote on t2 pushes it past t3 to #1.
        _, upvoted3, new_pos3 = q.toggle_upvote(2, user_id=3)
        self.assertTrue(upvoted3)
        self.assertEqual(new_pos3, 1)
        self.assertEqual([t.metadata.track_id for t in q.items], ["t2", "t3", "t1"])

    def test_upvote_toggles_off_and_reorders_down(self) -> None:
        q = GuildQueue()
        q.add(_make_track("t1", "Alpha"))
        q.add(_make_track("t2", "Beta"))

        q.toggle_upvote(2, user_id=7)
        self.assertEqual([t.metadata.track_id for t in q.items], ["t2", "t1"])

        track, upvoted, new_pos = q.toggle_upvote(1, user_id=7)
        self.assertEqual(track.metadata.track_id, "t2")
        self.assertFalse(upvoted)
        self.assertEqual(len(track.upvotes), 0)
        self.assertEqual(new_pos, 1)

    def test_upvote_out_of_range_raises_index_error(self) -> None:
        q = GuildQueue()
        q.add(_make_track("t1", "Alpha"))
        with self.assertRaises(IndexError):
            q.toggle_upvote(0, user_id=1)
        with self.assertRaises(IndexError):
            q.toggle_upvote(2, user_id=1)


class TestDiscordViewStructure(unittest.TestCase):
    def test_more_menu_view_is_compacted_and_preserves_all_handlers(self) -> None:
        src = (ROOT / "src" / "szeckbot" / "ui" / "player_card.py").read_text(encoding="utf-8")
        tree = ast.parse(src)
        build_menu = None
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and node.name == "_build_menu":
                build_menu = node
                break
        self.assertIsNotNone(build_menu, "MoreMenuView._build_menu not found")
        segment = ast.get_source_segment(src, build_menu) or ""

        expected_handlers = [
            "_on_queue",
            "_on_rewind_10",
            "_on_seek",
            "_on_forward_10",
            "_on_sleep",
            "_on_toggle_lyrics",
            "_on_repeat",
            "_on_toggle_automix",
            "_on_toggle_autodj",
            "_on_effects",
            "_on_volume",
            "_on_favorite",
            "_on_activity",
            "_on_stop",
        ]
        for handler in expected_handlers:
            self.assertIn(f"handler=self.{handler}", segment, f"Missing handler {handler}")

        # Compaction verification: 1 header Section + 3 ActionRows + 1 Separator + 1 Container.
        self.assertEqual(segment.count("discord.ui.Section("), 1)
        self.assertGreaterEqual(segment.count("discord.ui.ActionRow("), 3)
        self.assertLessEqual(segment.count("discord.ui.Separator("), 1)
        # Upper bound CV2 component count: 1 Container + 3 (Section) + 5 (seek) + 5 (mode) + 1 (sep) + 6 (utility) = 21 <= 40.
        estimated_components = (
            1
            + segment.count("discord.ui.Section(") * 3
            + segment.count("discord.ui.ActionRow(")
            + segment.count("_create_action_button(")
            - segment.count("discord.ui.Section(")
            + segment.count("discord.ui.Separator(")
        )
        self.assertLessEqual(estimated_components, 24)

    def test_queue_pagination_view_adds_reverse_and_jump_within_row_limits(self) -> None:
        src = (ROOT / "src" / "szeckbot" / "ui" / "views.py").read_text(encoding="utf-8")
        tree = ast.parse(src)
        classes = {n.name: n for n in ast.walk(tree) if isinstance(n, ast.ClassDef)}
        self.assertIn("_QueueJumpModal", classes)
        self.assertIn("QueuePaginationView", classes)

        q_view = classes["QueuePaginationView"]
        row_counts: dict[int, int] = {}
        method_names: set[str] = set()
        for item in q_view.body:
            if isinstance(item, ast.AsyncFunctionDef):
                method_names.add(item.name)
                for dec in item.decorator_list:
                    if isinstance(dec, ast.Call):
                        for kw in dec.keywords:
                            if kw.arg == "row" and isinstance(kw.value, ast.Constant):
                                r = int(kw.value.value)
                                row_counts[r] = row_counts.get(r, 0) + 1
        self.assertIn("reverse_btn", method_names)
        self.assertIn("jump_btn", method_names)
        for row_idx, count in row_counts.items():
            self.assertLessEqual(
                count, 5, f"Row {row_idx} exceeds Discord 5-button limit ({count})"
            )

    def test_web_routes_register_queue_vote_and_guild_stats(self) -> None:
        src = (ROOT / "src" / "szeckbot" / "web" / "routes.py").read_text(encoding="utf-8")
        self.assertIn('"/api/guilds/{guild_id}/queue/vote", self.queue_vote', src)
        self.assertIn('"/api/guilds/{guild_id}/stats", self.guild_stats', src)
        self.assertIn("async def queue_vote(", src)
        self.assertIn("async def guild_stats(", src)


if __name__ == "__main__":
    unittest.main()
