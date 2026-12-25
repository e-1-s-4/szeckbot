"""Offline stdlib unit tests for autoplay taste steering and variety ranking."""

from __future__ import annotations

import importlib.util
import random
import sys
import unittest
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _load_ranker():
    spec = importlib.util.spec_from_file_location(
        "szeckbot.providers.autoplay_ranker_test",
        ROOT / "src" / "szeckbot" / "providers" / "autoplay_ranker.py",
    )
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


@dataclass(frozen=True)
class FakeTrack:
    track_id: str
    title: str
    artist: str
    webpage_url: str


class TestAutoplayRanker(unittest.TestCase):
    def setUp(self) -> None:
        self.ranker = _load_ranker()

    def test_normalization_strips_topic_vevo_and_video_noise(self) -> None:
        self.assertEqual(self.ranker.normalize_artist_key("Daft Punk - Topic"), "daft punk")
        self.assertEqual(self.ranker.normalize_artist_key("TaylorSwiftVEVO"), "taylorswiftvevo")
        self.assertEqual(self.ranker.normalize_artist_key("Tame Impala Official"), "tame impala")
        self.assertEqual(self.ranker.normalize_artist_key("Unknown Artist"), "")
        self.assertEqual(
            self.ranker.normalize_title_key(
                "Instant Crush (Official Video) ft. Julian Casablancas"
            ),
            "instant crush",
        )
        self.assertEqual(
            self.ranker.normalize_title_key("Instant Crush [Lyrics] (HD)"),
            "instant crush",
        )

    def test_suppresses_disliked_artist_topic_variant(self) -> None:
        tracks = [
            FakeTrack("1", "Track A", "Disliked Band - Topic", "https://example.com/1"),
            FakeTrack("2", "Track B", "Fresh Artist", "https://example.com/2"),
        ]
        ranked = self.ranker.rank_autoplay_candidates(
            tracks,
            skipped_artists={"disliked band"},
            mode="balanced",
        )
        self.assertEqual(ranked[0].track_id, "2")
        self.assertEqual(ranked[-1].track_id, "1")

    def test_deduplicates_recent_session_titles(self) -> None:
        tracks = [
            FakeTrack(
                "1", "Midnight City (Official Audio)", "M83", "https://example.com/new-upload"
            ),
            FakeTrack("2", "Wait", "M83", "https://example.com/wait"),
        ]
        ranked = self.ranker.rank_autoplay_candidates(
            tracks,
            recent_titles=["Midnight City [Lyrics]"],
            mode="artist",
            seed_artist="M83",
        )
        self.assertEqual(ranked[0].track_id, "2")

    def test_discovery_mode_applies_artist_cooldown_over_preferred(self) -> None:
        tracks = [
            FakeTrack("1", "Song 1", "Current Artist", "https://example.com/1"),
            FakeTrack("2", "Song 2", "Recent Artist", "https://example.com/2"),
            FakeTrack("3", "Song 3", "New Explorer", "https://example.com/3"),
        ]
        ranked = self.ranker.rank_autoplay_candidates(
            tracks,
            seed_artist="Current Artist",
            recent_artists=["Recent Artist", "Current Artist"],
            preferred_artists={"Current Artist"},
            mode="discovery",
        )
        self.assertEqual(ranked[0].track_id, "3")
        self.assertEqual(ranked[-1].track_id, "1")

    def test_artist_mode_boosts_seed_artist(self) -> None:
        tracks = [
            FakeTrack("1", "Other Track", "Different Artist", "https://example.com/1"),
            FakeTrack("2", "Deep Cut", "Seed Band - Topic", "https://example.com/2"),
        ]
        ranked = self.ranker.rank_autoplay_candidates(
            tracks,
            seed_artist="Seed Band",
            mode="artist",
        )
        self.assertEqual(ranked[0].track_id, "2")

    def test_preferred_artists_boosted_in_balanced_mode(self) -> None:
        tracks = [
            FakeTrack("1", "Neutral Song", "Neutral Band", "https://example.com/1"),
            FakeTrack("2", "Fav Song", "Loved Band - Topic", "https://example.com/2"),
        ]
        ranked = self.ranker.rank_autoplay_candidates(
            tracks,
            preferred_artists={"Loved Band"},
            mode="balanced",
        )
        self.assertEqual(ranked[0].track_id, "2")

    def test_choose_respects_top_k_variety_and_excludes_disliked(self) -> None:
        tracks = [
            FakeTrack("1", "Clean 1", "Artist A", "https://example.com/1"),
            FakeTrack("2", "Clean 2", "Artist B", "https://example.com/2"),
            FakeTrack("3", "Clean 3", "Artist C", "https://example.com/3"),
            FakeTrack("4", "Disliked", "Bad Artist - Topic", "https://example.com/4"),
        ]
        picks = set()
        rng = random.Random(42)
        for _ in range(30):
            chosen = self.ranker.choose_autoplay_candidate(
                tracks,
                skipped_artists={"bad artist"},
                mode="balanced",
                top_k=3,
                rng=rng,
            )
            assert chosen is not None
            self.assertNotEqual(chosen.track_id, "4")
            picks.add(chosen.track_id)
        self.assertGreaterEqual(len(picks), 2)

    def test_falls_back_gracefully_when_all_candidates_excluded_or_disliked(self) -> None:
        tracks = [
            FakeTrack("1", "Only Track", "Disliked", "https://example.com/1"),
        ]
        chosen = self.ranker.choose_autoplay_candidate(
            tracks,
            exclude_urls={"https://example.com/1"},
            skipped_artists={"disliked"},
            mode="balanced",
        )
        self.assertIsNotNone(chosen)
        assert chosen is not None
        self.assertEqual(chosen.track_id, "1")

    def test_empty_candidates_returns_none(self) -> None:
        self.assertEqual(self.ranker.rank_autoplay_candidates([]), [])
        self.assertIsNone(self.ranker.choose_autoplay_candidate([]))


if __name__ == "__main__":
    unittest.main()
