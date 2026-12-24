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
        normalize_lavalink_query,
        parse_lavalink_nodes,
        select_backend_for_profile,
    )
    from szeckbot.audio.filters import FILTER_PRESETS, FilterProfile
    from szeckbot.audio.lavalink import (
        LavalinkManager,
        LavalinkNodeStats,
        parse_lavalink_load_response,
    )
except ModuleNotFoundError:
    # Allow running pure-contract tests in environments without discord.py installed
    pkg_root = types.ModuleType("szeckbot")
    pkg_root.__path__ = [str(SRC_DIR / "szeckbot")]
    pkg_root.__version__ = "2.0.0"  # type: ignore[attr-defined]
    pkg_audio = types.ModuleType("szeckbot.audio")
    pkg_audio.__path__ = [str(SRC_DIR / "szeckbot" / "audio")]
    pkg_providers = types.ModuleType("szeckbot.providers")
    pkg_providers.__path__ = [str(SRC_DIR / "szeckbot" / "providers")]
    sys.modules.setdefault("szeckbot", pkg_root)
    sys.modules.setdefault("szeckbot.audio", pkg_audio)
    sys.modules.setdefault("szeckbot.providers", pkg_providers)
    _models_mod = _load_module(
        "szeckbot.providers.models", SRC_DIR / "szeckbot" / "providers" / "models.py"
    )
    _filters_mod = _load_module(
        "szeckbot.audio.filters", SRC_DIR / "szeckbot" / "audio" / "filters.py"
    )
    _backend_mod = _load_module(
        "szeckbot.audio.backend", SRC_DIR / "szeckbot" / "audio" / "backend.py"
    )
    _lavalink_mod = _load_module(
        "szeckbot.audio.lavalink", SRC_DIR / "szeckbot" / "audio" / "lavalink.py"
    )
    FFmpegAudioBackend = _backend_mod.FFmpegAudioBackend
    build_lavalink_voice_state_payload = _backend_mod.build_lavalink_voice_state_payload
    map_filter_to_lavalink = _backend_mod.map_filter_to_lavalink
    normalize_lavalink_query = _backend_mod.normalize_lavalink_query
    parse_lavalink_nodes = _backend_mod.parse_lavalink_nodes
    select_backend_for_profile = _backend_mod.select_backend_for_profile
    FILTER_PRESETS = _filters_mod.FILTER_PRESETS
    FilterProfile = _filters_mod.FilterProfile
    LavalinkManager = _lavalink_mod.LavalinkManager
    LavalinkNodeStats = _lavalink_mod.LavalinkNodeStats
    parse_lavalink_load_response = _lavalink_mod.parse_lavalink_load_response


class TestAudioBackendContracts(unittest.TestCase):
    def test_parse_lavalink_nodes_ignores_invalid_entries(self) -> None:
        nodes = parse_lavalink_nodes(
            [
                "http://lavalink-a:2333:supersecret",
                "https://node.internal:443:pass:with:colons",
                "ws://stream-node:2333:wssecret",
                "wss://secure-node.example:securepass",
                "http://[::1]:2333:ipv6pass",
                "malformed-entry",
                "http://missing-port:abc:secret",
            ]
        )
        self.assertEqual(len(nodes), 5)
        self.assertEqual(nodes[0].uri, "http://lavalink-a:2333")
        self.assertEqual(nodes[0].ws_uri, "ws://lavalink-a:2333/v4/websocket")
        self.assertEqual(nodes[0].password, "supersecret")
        self.assertEqual(nodes[1].password, "pass:with:colons")
        self.assertEqual(nodes[2].uri, "http://stream-node:2333")
        self.assertEqual(nodes[2].password, "wssecret")
        self.assertEqual(nodes[3].uri, "https://secure-node.example:443")
        self.assertEqual(nodes[3].ws_uri, "wss://secure-node.example:443/v4/websocket")
        self.assertEqual(nodes[4].uri, "http://[::1]:2333")
        self.assertEqual(nodes[4].password, "ipv6pass")

    def test_parse_lavalink_nodes_json_array(self) -> None:
        raw = (
            '[{"name":"eu-1","uri":"wss://eu1.example:443","password":"secret"},'
            '{"name":"local","host":"127.0.0.1","port":2333,"password":"pw","secure":false}]'
        )
        nodes = parse_lavalink_nodes(raw)
        self.assertEqual(len(nodes), 2)
        self.assertEqual(nodes[0].name, "eu-1")
        self.assertEqual(nodes[0].uri, "https://eu1.example:443")
        self.assertTrue(nodes[0].secure)
        self.assertEqual(nodes[1].name, "local")
        self.assertEqual(nodes[1].uri, "http://127.0.0.1:2333")
        self.assertFalse(nodes[1].secure)

    def test_normalize_lavalink_query(self) -> None:
        self.assertEqual(
            normalize_lavalink_query("https://www.youtube.com/watch?v=abc"),
            "https://www.youtube.com/watch?v=abc",
        )
        self.assertEqual(
            normalize_lavalink_query("daft punk around the world"),
            "ytsearch:daft punk around the world",
        )
        self.assertEqual(
            normalize_lavalink_query("daft punk", default_source="soundcloud"),
            "scsearch:daft punk",
        )
        self.assertEqual(
            normalize_lavalink_query("spsearch:midnight city"),
            "spsearch:midnight city",
        )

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
        for preset in (
            "off",
            "bassboost",
            "bassboost_high",
            "nightcore",
            "vaporwave",
            "daycore",
            "chipmunk",
            "8d",
            "tremolo",
            "vibrato",
            "party",
            "karaoke",
            "soft",
        ):
            decision = map_filter_to_lavalink(FILTER_PRESETS[preset])
            self.assertEqual(decision.target_backend, "lavalink", f"preset={preset}")
            self.assertEqual(decision.fallback_reasons, ())
            self.assertIsNotNone(decision.lavalink_filters)

        nc = map_filter_to_lavalink(FILTER_PRESETS["nightcore"])
        assert nc.lavalink_filters is not None
        self.assertEqual(nc.lavalink_filters["timescale"]["speed"], 1.25)

        tr = map_filter_to_lavalink(FILTER_PRESETS["tremolo"])
        assert tr.lavalink_filters is not None
        self.assertIn("tremolo", tr.lavalink_filters)

        party = map_filter_to_lavalink(FILTER_PRESETS["party"])
        assert party.lavalink_filters is not None
        self.assertIn("equalizer", party.lavalink_filters)
        self.assertIn("vibrato", party.lavalink_filters)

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

    def test_select_backend_auto_and_fallback(self) -> None:
        # Auto chooses Lavalink when healthy & filter is supported
        auto_ll = select_backend_for_profile(
            "auto", FILTER_PRESETS["bassboost"], lavalink_available=True
        )
        self.assertEqual(auto_ll.target_backend, "lavalink")

        # Auto smoothly routes FFmpeg-only preset to FFmpeg
        auto_dsp = select_backend_for_profile(
            "auto", FILTER_PRESETS["lofi"], lavalink_available=True
        )
        self.assertEqual(auto_dsp.target_backend, "ffmpeg")

        # Auto and lavalink fall back to FFmpeg when no node is available
        for mode in ("lavalink", "auto"):
            decision = select_backend_for_profile(
                mode,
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
        profile = FilterProfile(
            key="off", eq_bands=(12.0, -12.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 6.0)
        )
        decision = map_filter_to_lavalink(profile)
        self.assertEqual(decision.target_backend, "lavalink")
        assert decision.lavalink_filters is not None
        eq = decision.lavalink_filters["equalizer"]
        self.assertEqual(eq[0], {"band": 0, "gain": 1.0})
        self.assertEqual(eq[1], {"band": 2, "gain": -0.25})
        self.assertEqual(eq[2], {"band": 14, "gain": 0.5})

        treble_decision = map_filter_to_lavalink(FILTER_PRESETS["treble"])
        assert treble_decision.lavalink_filters is not None
        treble_bands = {entry["band"] for entry in treble_decision.lavalink_filters["equalizer"]}
        self.assertEqual(treble_bands, {13, 14})

    def test_lavalink_load_response_parser(self) -> None:
        sample_track = {
            "encoded": "QAAAjQIA",
            "info": {
                "identifier": "dQw4w9WgXcQ",
                "title": "Test Song",
                "author": "Test Artist",
                "length": 185000,
                "isStream": False,
                "uri": "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
                "sourceName": "youtube",
                "isrc": "USRC12345678",
                "artworkUrl": "https://img.example/cover.jpg",
            },
        }
        single = parse_lavalink_load_response({"loadType": "track", "data": sample_track})
        self.assertEqual(single.load_type, "track")
        self.assertEqual(len(single.tracks), 1)
        self.assertEqual(single.tracks[0].encoded_track, "QAAAjQIA")
        self.assertEqual(single.tracks[0].isrc, "USRC12345678")
        self.assertEqual(single.tracks[0].duration, 185)

        pl = parse_lavalink_load_response(
            {
                "loadType": "playlist",
                "data": {
                    "info": {"name": "Chill Mix", "selectedTrack": 0},
                    "tracks": [sample_track],
                },
            }
        )
        self.assertEqual(pl.playlist_name, "Chill Mix")
        self.assertEqual(len(pl.tracks), 1)

        err = parse_lavalink_load_response(
            {"loadType": "error", "data": {"message": "Blocked", "severity": "fault"}}
        )
        self.assertEqual(err.load_type, "error")
        self.assertEqual(err.error_message, "Blocked")

        empty = parse_lavalink_load_response({"loadType": "empty", "data": None})
        self.assertEqual(empty.tracks, [])

    def test_lavalink_node_penalty_and_snapshot_redacts_password(self) -> None:
        light = LavalinkNodeStats.from_payload(
            {"players": 2, "playingPlayers": 1, "cpu": {"systemLoad": 0.05, "lavalinkLoad": 0.03}}
        )
        heavy = LavalinkNodeStats.from_payload(
            {
                "players": 20,
                "playingPlayers": 18,
                "cpu": {"systemLoad": 0.65, "lavalinkLoad": 0.55},
                "frameStats": {"sent": 3000, "nulled": 120, "deficit": 80},
            }
        )
        self.assertLess(light.load_penalty(), heavy.load_penalty())

        mgr = LavalinkManager(["http://node1:2333:top-secret-password"])
        snap = mgr.snapshot()
        self.assertTrue(snap["configured"])
        self.assertNotIn("top-secret-password", str(snap))

    def test_lavalink_application_yml_pins_current_youtube_plugin(self) -> None:
        yml_path = Path(__file__).resolve().parents[1] / "lavalink" / "application.yml"
        raw = yml_path.read_text(encoding="utf-8")
        self.assertIn("dev.lavalink.youtube:youtube-plugin:1.18.2", raw)
        self.assertNotIn("youtube-plugin:1.13.4", raw)
        self.assertIn("- ANDROID_VR", raw)
        self.assertIn("- TV", raw)
        self.assertIn("enabled: true", raw)

    def test_lavalink_provider_cooldown_circuit_breaker(self) -> None:
        mgr = LavalinkManager(["http://node1:2333:pw"])
        self.assertFalse(mgr.is_provider_cooled_down("youtube"))

        # Single non-systemic failure does not trip threshold=2
        self.assertFalse(mgr.record_provider_failure("youtube", "transient error"))
        self.assertFalse(mgr.is_provider_cooled_down("youtube"))

        # Second consecutive failure trips cooldown (300s default for non-systemic)
        self.assertTrue(mgr.record_provider_failure("youtube", "transient error"))
        self.assertTrue(mgr.is_provider_cooled_down("youtube"))
        snap = mgr.snapshot()
        self.assertIn("youtube", snap["providerCooldowns"])
        self.assertGreater(snap["providerCooldowns"]["youtube"], 0)
        self.assertLessEqual(snap["providerCooldowns"]["youtube"], 300)

        # Success resets cooldown & failure count
        mgr.record_provider_success("youtube")
        self.assertFalse(mgr.is_provider_cooled_down("youtube"))
        self.assertEqual(mgr.provider_cooldowns(), {})

        # Systemic YouTube cipher failure trips immediately on first error for 30 min (1800s)
        self.assertTrue(
            mgr.record_provider_failure(
                "youtube",
                "Must find sig function from script: /s/player/32ecd6ef/base.js",
            )
        )
        self.assertTrue(mgr.is_provider_cooled_down("youtube"))
        self.assertGreaterEqual(mgr.provider_cooldowns()["youtube"], 1790)

        # cached_player_state returns None when absent and a snapshot dict when present
        self.assertIsNone(mgr.cached_player_state(999))
        st = mgr._state(999)
        st.encoded_track = "ENC_123"
        st.position_ms = 42000
        cached = mgr.cached_player_state(999)
        self.assertEqual(cached["encoded_track"], "ENC_123")
        self.assertEqual(cached["position_ms"], 42000)
        self.assertFalse(cached["paused"])

    def test_ffmpeg_options_include_reconnect_and_low_latency_flags(self) -> None:
        try:
            from szeckbot.audio.ffmpeg import build_ffmpeg_options
        except ModuleNotFoundError:
            if "discord" not in sys.modules:
                fake_discord = types.ModuleType("discord")
                fake_discord.FFmpegPCMAudio = object  # type: ignore[attr-defined]
                fake_discord.opus = types.SimpleNamespace(  # type: ignore[attr-defined]
                    Encoder=types.SimpleNamespace(FRAME_SIZE=3840)
                )
                sys.modules["discord"] = fake_discord
            if "aiohttp" not in sys.modules:
                fake_aiohttp = types.ModuleType("aiohttp")
                fake_aiohttp.abc = types.SimpleNamespace(  # type: ignore[attr-defined]
                    AbstractResolver=object,
                    ResolveResult=dict,
                )
                sys.modules["aiohttp"] = fake_aiohttp
            if "szeckbot.security" not in sys.modules:
                pkg_sec = types.ModuleType("szeckbot.security")
                pkg_sec.__path__ = [str(SRC_DIR / "szeckbot" / "security")]
                sys.modules["szeckbot.security"] = pkg_sec
            if "szeckbot.security.ssrf" not in sys.modules:
                _load_module(
                    "szeckbot.security.ssrf", SRC_DIR / "szeckbot" / "security" / "ssrf.py"
                )
            ffmpeg_mod = _load_module(
                "szeckbot.audio.ffmpeg", SRC_DIR / "szeckbot" / "audio" / "ffmpeg.py"
            )
            build_ffmpeg_options = ffmpeg_mod.build_ffmpeg_options

        opts = build_ffmpeg_options("https://rr1---sn.googlevideo.com/videoplayback?id=abc")
        before = opts["before_options"]
        options = opts["options"]
        self.assertIn("-nostdin", before)
        self.assertIn("-loglevel warning", before)
        self.assertIn("-reconnect_on_http_error", before)
        self.assertIn("-rw_timeout 5000000", before)
        self.assertNotIn("-http_persistent", before)
        self.assertNotIn("-thread_queue_size", before)
        self.assertIn("-probesize 65536", before)
        self.assertIn("-analyzeduration 300000", before)
        self.assertNotIn("-threads 1", options)
        self.assertIn("-vn", options)
        self.assertIn("-sn", options)
        self.assertIn("-dn", options)

    def test_lavalink_supports_source(self) -> None:
        mgr = LavalinkManager(["http://node1:2333:pw"])
        node = types.SimpleNamespace(
            is_ready=True,
            source_managers=(),
            plugins=(),
            plugin_features=lambda: {"sponsorblock": False, "lavasrc": False},
        )
        mgr.nodes = [node]  # type: ignore[list-item]

        # Unknown before /v4/info populates source_managers/plugins
        self.assertIsNone(mgr.supports_source("spotify"))

        node.source_managers = ("youtube", "soundcloud", "http")
        node.plugins = ("youtube-plugin",)
        self.assertTrue(mgr.supports_source("youtube"))
        self.assertTrue(mgr.supports_source("direct"))
        self.assertFalse(mgr.supports_source("spotify"))
        self.assertFalse(mgr.supports_source("apple_music"))

        node.plugins = ("youtube-plugin", "lavasrc-plugin")
        node.plugin_features = lambda: {"sponsorblock": False, "lavasrc": True}
        self.assertTrue(mgr.supports_source("spotify"))
        self.assertTrue(mgr.supports_source("apple_music"))


if __name__ == "__main__":
    unittest.main()
