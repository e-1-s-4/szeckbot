"""Stdlib-runnable unit tests for AudioBackend routing and Lavalink v4.2+ DAVE contracts."""

from __future__ import annotations

import importlib.util
import sys
import types
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC_DIR = ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))


def _load_module(name: str, path: Path) -> types.ModuleType:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


try:
    from szeckbot.audio.backend import (
        FFmpegAudioBackend,
        build_lavalink_voice_state_payload,
        map_filter_to_lavalink,
        parse_lavalink_nodes,
        select_backend_for_profile,
    )
    from szeckbot.audio.filters import FILTER_PRESETS, FilterProfile
except ModuleNotFoundError:
    # Allow running pure-contract tests in environments without discord.py installed
    pkg_root = types.ModuleType("szeckbot")
    pkg_root.__path__ = [str(SRC_DIR / "szeckbot")]
    pkg_audio = types.ModuleType("szeckbot.audio")
    pkg_audio.__path__ = [str(SRC_DIR / "szeckbot" / "audio")]
    sys.modules.setdefault("szeckbot", pkg_root)
    sys.modules.setdefault("szeckbot.audio", pkg_audio)
    _filters_mod = _load_module("szeckbot.audio.filters", SRC_DIR / "szeckbot" / "audio" / "filters.py")
    _backend_mod = _load_module("szeckbot.audio.backend", SRC_DIR / "szeckbot" / "audio" / "backend.py")
    FFmpegAudioBackend = _backend_mod.FFmpegAudioBackend
    build_lavalink_voice_state_payload = _backend_mod.build_lavalink_voice_state_payload
    map_filter_to_lavalink = _backend_mod.map_filter_to_lavalink
    parse_lavalink_nodes = _backend_mod.parse_lavalink_nodes
    select_backend_for_profile = _backend_mod.select_backend_for_profile
    FILTER_PRESETS = _filters_mod.FILTER_PRESETS
    FilterProfile = _filters_mod.FilterProfile


class TestAudioBackendContracts(unittest.TestCase):
    def test_parse_lavalink_nodes_ignores_invalid_entries(self) -> None:
        nodes = parse_lavalink_nodes(
            [
                "http://lavalink-a:2333:supersecret",
                "https://node.internal:443:pass:with:colons",
                "malformed-entry",
                "http://missing-port:abc:secret",
            ]
        )
        self.assertEqual(len(nodes), 2)
        self.assertEqual(nodes[0].uri, "http://lavalink-a:2333")
        self.assertEqual(nodes[0].password, "supersecret")
        self.assertEqual(nodes[1].password, "pass:with:colons")

    def test_voice_state_payload_includes_dave_channel_id(self) -> None:
        payload = build_lavalink_voice_state_payload(
            token="tok",
            endpoint="us-east.discord.media:443",
            session_id="sess123",
            channel_id=123456789012345678,
        )
        self.assertEqual(
            payload,
            {
                "token": "tok",
                "endpoint": "us-east.discord.media:443",
                "sessionId": "sess123",
                "channelId": "123456789012345678",
            },
        )
        with self.assertRaises(ValueError):
            build_lavalink_voice_state_payload(
                token="tok",
                endpoint="ep",
                session_id="sess",
                channel_id="",
            )

    def test_mappable_filters_stay_on_lavalink(self) -> None:
        for preset in ("off", "bassboost", "nightcore", "vaporwave", "8d", "karaoke", "soft"):
            decision = map_filter_to_lavalink(FILTER_PRESETS[preset])
            self.assertEqual(decision.target_backend, "lavalink", f"preset={preset}")
            self.assertEqual(decision.fallback_reasons, ())
            self.assertIsNotNone(decision.lavalink_filters)

        nc = map_filter_to_lavalink(FILTER_PRESETS["nightcore"])
        assert nc.lavalink_filters is not None
        self.assertEqual(nc.lavalink_filters["timescale"]["speed"], 1.25)

    def test_ffmpeg_only_features_never_drop_silently(self) -> None:
        for preset in ("loudnorm", "lofi", "compressor", "slowed_reverb", "echo", "wide", "mono"):
            decision = map_filter_to_lavalink(FILTER_PRESETS[preset])
            self.assertEqual(decision.target_backend, "ffmpeg", f"preset={preset}")
            self.assertTrue(len(decision.fallback_reasons) > 0)

        crossfade_decision = map_filter_to_lavalink(FILTER_PRESETS["off"], fade_in_seconds=1.5)
        self.assertEqual(crossfade_decision.target_backend, "ffmpeg")
        self.assertIn("crossfade", crossfade_decision.fallback_reasons)

        quiz_decision = map_filter_to_lavalink(FILTER_PRESETS["off"], requires_clip_seek=True)
        self.assertEqual(quiz_decision.target_backend, "ffmpeg")
        self.assertIn("quiz_clip_seek", quiz_decision.fallback_reasons)

    def test_select_backend_falls_back_when_lavalink_unavailable(self) -> None:
        decision = select_backend_for_profile(
            "lavalink",
            FILTER_PRESETS["bassboost"],
            lavalink_available=False,
        )
        self.assertEqual(decision.target_backend, "ffmpeg")
        self.assertIn("lavalink_unavailable", decision.fallback_reasons)

    def test_ffmpeg_backend_descriptor_defaults(self) -> None:
        backend = FFmpegAudioBackend()
        self.assertEqual(backend.kind, "ffmpeg")
        self.assertEqual(backend.stats_snapshot(active_players=3).active_players, 3)
        self.assertTrue(backend.health_snapshot().healthy)

    def test_eq_bands_clamped_for_lavalink(self) -> None:
        profile = FilterProfile(key="off", eq_bands=(12.0, -12.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 6.0))
        decision = map_filter_to_lavalink(profile)
        self.assertEqual(decision.target_backend, "lavalink")
        assert decision.lavalink_filters is not None
        eq = decision.lavalink_filters["equalizer"]
        self.assertEqual(eq[0], {"band": 0, "gain": 1.0})
        self.assertEqual(eq[1], {"band": 1, "gain": -0.25})
        self.assertEqual(eq[2], {"band": 9, "gain": 0.5})


if __name__ == "__main__":
    unittest.main()
