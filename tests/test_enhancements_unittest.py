"""Regression tests for Szeckbot audio, queue, web, and provider enhancements."""

from __future__ import annotations

import importlib.util
import math
import sys
import types
import unittest
from pathlib import Path

_SRC_ROOT = Path(__file__).resolve().parents[1] / "src"


def _has_module(name: str) -> bool:
    return importlib.util.find_spec(name) is not None


def _ensure_stdlib_package(pkg_name: str, rel_dir: str) -> None:
    if pkg_name not in sys.modules:
        pkg = types.ModuleType(pkg_name)
        pkg.__path__ = [str(_SRC_ROOT / rel_dir)]
        sys.modules[pkg_name] = pkg


if not _has_module("discord"):
    _ensure_stdlib_package("szeckbot", "szeckbot")
    _ensure_stdlib_package("szeckbot.audio", "szeckbot/audio")
    _ensure_stdlib_package("szeckbot.providers", "szeckbot/providers")

from szeckbot.audio.backend import map_filter_to_lavalink  # noqa: E402
from szeckbot.audio.filters import (  # noqa: E402
    FILTER_PRESETS,
    FilterProfile,
    build_ffmpeg_filtergraph,
    clamp_extended_values,
    clamp_filter_values,
    normalize_eq_bands,
)
from szeckbot.audio.queue import GuildQueue, QueuedTrack  # noqa: E402
from szeckbot.providers.models import TrackMetadata  # noqa: E402


class FilterEnhancementsTests(unittest.TestCase):
    def test_nan_and_inf_are_sanitized(self) -> None:
        bands = normalize_eq_bands([math.nan, math.inf, -math.inf, 20.0, -20.0])
        self.assertEqual(len(bands), 10)
        self.assertEqual(bands[:5], (0.0, 0.0, 0.0, 12.0, -12.0))
        self.assertTrue(all(math.isfinite(v) for v in bands))

        speed, pitch, bass, treble = clamp_filter_values(
            speed=math.nan, pitch=math.inf, bass=-math.inf, treble=math.nan
        )
        self.assertEqual((speed, pitch, bass, treble), (1.0, 1.0, 0.0, 0.0))

        sw, rev = clamp_extended_values(stereo_width=math.nan, reverb=math.inf)
        self.assertEqual((sw, rev), (1.0, 0.0))

        profile = FilterProfile(
            key="custom",
            speed=math.nan,
            pitch=math.inf,
            bass=math.nan,
            treble=math.nan,
            eq_bands=(math.nan,) * 10,
        )
        graph = build_ffmpeg_filtergraph(profile, fade_in_seconds=math.nan)
        self.assertIsNone(graph)

    def test_new_curated_eq_presets_produce_valid_filtergraphs(self) -> None:
        for preset_key in ("pop", "rock", "jazz", "classical"):
            self.assertIn(preset_key, FILTER_PRESETS)
            profile = FILTER_PRESETS[preset_key]
            graph = build_ffmpeg_filtergraph(profile)
            self.assertIsNotNone(graph)
            self.assertIn("equalizer=", graph or "")


class LavalinkBackendTests(unittest.TestCase):
    def test_equalizer_bands_are_deduplicated_and_clamped(self) -> None:
        profile = FilterProfile(
            key="custom",
            bass=15.0,
            treble=15.0,
            eq_bands=(12.0, 12.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 12.0, 12.0),
        )
        decision = map_filter_to_lavalink(profile)
        self.assertEqual(decision.target_backend, "lavalink")
        self.assertIsNotNone(decision.lavalink_filters)
        eq = (decision.lavalink_filters or {}).get("equalizer", [])
        indices = [entry["band"] for entry in eq]
        self.assertEqual(len(indices), len(set(indices)), "Lavalink EQ bands must be unique")
        for entry in eq:
            self.assertGreaterEqual(entry["gain"], -0.25)
            self.assertLessEqual(entry["gain"], 1.0)


class QueueReverseTests(unittest.TestCase):
    def _make_track(self, idx: int) -> QueuedTrack:
        return QueuedTrack(
            metadata=TrackMetadata(
                track_id=f"id-{idx}",
                title=f"Track {idx}",
                artist=f"Artist {idx}",
                webpage_url=f"https://example.com/{idx}",
                provider="youtube",
                duration=180,
            ),
            requester_id=1,
            requester_name="Tester",
            request_channel_id=10,
        )

    def test_reverse_reorders_upcoming_tracks(self) -> None:
        queue = GuildQueue()
        queue.add_many([self._make_track(1), self._make_track(2), self._make_track(3)])
        count = queue.reverse()
        self.assertEqual(count, 3)
        self.assertEqual([t.metadata.track_id for t in queue.items], ["id-3", "id-2", "id-1"])


class OptionalDependencyRegressionTests(unittest.TestCase):
    @unittest.skipUnless(_has_module("aiohttp"), "aiohttp not installed")
    def test_registry_is_source_allowed_signature(self) -> None:
        from szeckbot.providers.registry import ProviderRegistry

        reg = ProviderRegistry()
        self.assertTrue(
            reg.is_source_allowed(
                "youtube", enabled_sources_csv="youtube,soundcloud", disabled_sources_csv=""
            )
        )
        self.assertFalse(
            reg.is_source_allowed(
                "bandcamp", enabled_sources_csv="youtube,soundcloud", disabled_sources_csv=""
            )
        )

    @unittest.skipUnless(
        _has_module("discord") and _has_module("aiohttp"), "discord/aiohttp missing"
    )
    def test_oauth_url_uses_consent_prompt(self) -> None:
        from szeckbot.web.auth import build_discord_authorize_url

        url = build_discord_authorize_url(
            client_id="123456",
            redirect_uri="https://example.com/callback",
            state="abc",
        )
        self.assertIn("prompt=consent", url)
        self.assertNotIn("prompt=none", url)

    @unittest.skipUnless(
        _has_module("aiohttp") and _has_module("discord"), "discord/aiohttp missing"
    )
    def test_routes_safe_numeric_helpers(self) -> None:
        from aiohttp import web

        from szeckbot.web.routes import _safe_float, _safe_int

        self.assertEqual(_safe_float(1.5, "speed"), 1.5)
        self.assertEqual(_safe_int(10, "pos"), 10)
        for bad in (True, False, math.nan, math.inf, "not-a-number"):
            with self.assertRaises(web.HTTPBadRequest):
                _safe_float(bad, "x")
        for bad_int in (True, False, "12.5", math.nan):
            with self.assertRaises(web.HTTPBadRequest):
                _safe_int(bad_int, "x")

    @unittest.skipUnless(_has_module("yt_dlp") and _has_module("aiohttp"), "yt_dlp/aiohttp missing")
    def test_ytdlp_needs_stream_refresh_flag(self) -> None:
        from szeckbot.providers.ytdlp_provider import _info_to_track

        meta = _info_to_track(
            {
                "id": "abc",
                "title": "Sample Track",
                "uploader": "Sample Artist",
                "webpage_url": "https://www.youtube.com/watch?v=abc",
                "url": "https://cdn.example.com/audio.webm",
                "acodec": "opus",
            },
            include_stream=True,
        )
        self.assertFalse(meta.needs_stream_refresh)


if __name__ == "__main__":
    unittest.main()
