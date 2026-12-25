"""Stdlib-runnable regression tests for mission audit fixes."""

from __future__ import annotations

import logging
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))


def _ensure_minimal_stubs() -> None:
    """Install lightweight stubs only when optional third-party runtime deps are absent."""
    try:
        import discord  # noqa: F401
    except ModuleNotFoundError:
        discord_mod = types.ModuleType("discord")
        discord_mod.__path__ = []  # type: ignore[attr-defined]
        opus_mod = types.ModuleType("discord.opus")

        class _Encoder:
            FRAME_SIZE = 3840

        opus_mod.Encoder = _Encoder
        discord_mod.opus = opus_mod
        discord_mod.AudioSource = object
        discord_mod.FFmpegPCMAudio = object
        discord_mod.Guild = object
        discord_mod.Member = object
        discord_mod.Client = object
        discord_mod.VoiceClient = object
        discord_mod.VoiceProtocol = object
        sys.modules["discord"] = discord_mod
        sys.modules["discord.opus"] = opus_mod

    try:
        import aiohttp  # noqa: F401
    except ModuleNotFoundError:
        aiohttp_mod = types.ModuleType("aiohttp")
        aiohttp_mod.__path__ = []  # type: ignore[attr-defined]
        abc_mod = types.ModuleType("aiohttp.abc")
        abc_mod.AbstractResolver = object
        typedefs_mod = types.ModuleType("aiohttp.typedefs")
        typedefs_mod.Handler = object
        web_mod = types.ModuleType("aiohttp.web")
        web_mod.Request = object
        web_mod.Response = object
        web_mod.WebSocketResponse = object
        web_mod.Application = object

        class _HTTPException(Exception):
            def __init__(self, *, text: str = "", content_type: str = "", **_kw: object) -> None:
                super().__init__(text)
                self.text = text
                self.content_type = content_type

        web_mod.HTTPException = _HTTPException
        web_mod.HTTPBadRequest = type("HTTPBadRequest", (_HTTPException,), {})
        web_mod.HTTPUnauthorized = type("HTTPUnauthorized", (_HTTPException,), {})
        web_mod.HTTPForbidden = type("HTTPForbidden", (_HTTPException,), {})
        web_mod.HTTPNotFound = type("HTTPNotFound", (_HTTPException,), {})
        web_mod.middleware = lambda fn: fn
        aiohttp_mod.abc = abc_mod
        aiohttp_mod.typedefs = typedefs_mod
        aiohttp_mod.web = web_mod
        aiohttp_mod.ClientSession = object
        aiohttp_mod.ClientTimeout = object
        aiohttp_mod.TCPConnector = object
        sys.modules["aiohttp"] = aiohttp_mod
        sys.modules["aiohttp.abc"] = abc_mod
        sys.modules["aiohttp.typedefs"] = typedefs_mod
        sys.modules["aiohttp.web"] = web_mod

    try:
        import aiosqlite  # noqa: F401
    except ModuleNotFoundError:
        aiosqlite_mod = types.ModuleType("aiosqlite")
        aiosqlite_mod.Connection = object
        aiosqlite_mod.Row = dict
        sys.modules["aiosqlite"] = aiosqlite_mod

    try:
        import yt_dlp  # noqa: F401
    except ModuleNotFoundError:
        yt_dlp_mod = types.ModuleType("yt_dlp")
        yt_dlp_mod.YoutubeDL = object
        utils_mod = types.ModuleType("yt_dlp.utils")
        utils_mod.DownloadError = RuntimeError
        utils_mod.ExtractorError = RuntimeError
        yt_dlp_mod.utils = utils_mod
        sys.modules["yt_dlp"] = yt_dlp_mod
        sys.modules["yt_dlp.utils"] = utils_mod


_ensure_minimal_stubs()

import importlib.util  # noqa: E402


def _load_module(alias: str, rel_path: str):
    spec = importlib.util.spec_from_file_location(alias, SRC / rel_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[alias] = mod
    spec.loader.exec_module(mod)
    return mod


def _make_pkg(name: str, rel_dir: str) -> types.ModuleType:
    pkg = types.ModuleType(name)
    pkg.__path__ = [str(SRC / rel_dir)]  # type: ignore[attr-defined]
    return pkg


_pkg_stubs = {
    "szeckbot.audio": _make_pkg("szeckbot.audio", "szeckbot/audio"),
    "szeckbot.providers": _make_pkg("szeckbot.providers", "szeckbot/providers"),
    "szeckbot.security": _make_pkg("szeckbot.security", "szeckbot/security"),
    "szeckbot.web": _make_pkg("szeckbot.web", "szeckbot/web"),
}
with patch.dict(sys.modules, _pkg_stubs):
    _crossfade_mod = _load_module("_mission_crossfade", "szeckbot/audio/crossfade.py")
    _filters_mod = _load_module("_mission_filters", "szeckbot/audio/filters.py")
    _models_mod = _load_module("_mission_models", "szeckbot/providers/models.py")
    with patch.dict(
        sys.modules,
        {
            "szeckbot.audio.filters": _filters_mod,
            "szeckbot.providers.models": _models_mod,
        },
    ):
        _queue_mod = _load_module("_mission_queue", "szeckbot/audio/queue.py")
        _smart_dj_mod = _load_module("_mission_smart_dj", "szeckbot/providers/smart_dj.py")
        _redaction_mod = _load_module("_mission_redaction", "szeckbot/security/redaction.py")
        _auth_mod = _load_module("_mission_web_auth", "szeckbot/web/auth.py")

CrossfadeAudioSource = _crossfade_mod.CrossfadeAudioSource
FilterProfile = _filters_mod.FilterProfile
build_ffmpeg_filtergraph = _filters_mod.build_ffmpeg_filtergraph
TrackMetadata = _models_mod.TrackMetadata
GuildQueue = _queue_mod.GuildQueue
QueuedTrack = _queue_mod.QueuedTrack
plan_smart_dj_deterministic = _smart_dj_mod.plan_smart_dj_deterministic
TokenRedactingFilter = _redaction_mod.TokenRedactingFilter
redact_secrets = _redaction_mod.redact_secrets
is_origin_allowed = _auth_mod.is_origin_allowed


def _make_track(idx: int, artist: str = "Artist", title: str | None = None) -> QueuedTrack:
    meta = TrackMetadata(
        track_id=f"id-{idx}",
        title=title or f"Track {idx}",
        artist=artist,
        webpage_url=f"https://example.com/track/{idx}",
        provider="youtube",
        duration=180,
    )
    return QueuedTrack(
        metadata=meta,
        requester_id=1000 + idx,
        requester_name=f"User {idx}",
        request_channel_id=2000,
    )


class _DummySource:
    def __init__(self) -> None:
        self.terminated = False
        self.cleaned = False

    def read(self) -> bytes:
        return b""

    def is_opus(self) -> bool:
        return False

    def terminate_process(self) -> None:
        self.terminated = True

    def cleanup(self) -> None:
        self.cleaned = True


class RedactionTests(unittest.TestCase):
    def test_redacts_basic_raw_auth_and_query_secrets(self) -> None:
        raw = (
            "Authorization: Basic dXNlcjpwYXNz "
            "Authorization: rawsecretvalue "
            "https://api.example.com/play?api_key=abc123&token=tok999&password=pw1&ok=keep"
        )
        masked = redact_secrets(raw)
        self.assertNotIn("dXNlcjpwYXNz", masked)
        self.assertNotIn("rawsecretvalue", masked)
        self.assertNotIn("abc123", masked)
        self.assertNotIn("tok999", masked)
        self.assertNotIn("pw1", masked)
        self.assertIn("ok=keep", masked)

    def test_redacts_exception_tracebacks_in_log_filter(self) -> None:
        filt = TokenRedactingFilter(secrets=("super-secret-value",))
        try:
            raise RuntimeError("Failed with ?access_token=mysecret&foo=bar super-secret-value")
        except RuntimeError:
            exc_info = sys.exc_info()

        record = logging.LogRecord(
            name="test",
            level=logging.ERROR,
            pathname=__file__,
            lineno=1,
            msg="Boom",
            args=(),
            exc_info=exc_info,
        )
        self.assertTrue(filt.filter(record))
        self.assertIsNone(record.exc_info)
        self.assertIsInstance(record.exc_text, str)
        self.assertNotIn("mysecret", record.exc_text)
        self.assertNotIn("super-secret-value", record.exc_text)
        self.assertIn("[REDACTED]", record.exc_text)


class OriginValidationTests(unittest.TestCase):
    def test_strict_discordsays_and_allowlist_checks(self) -> None:
        allowed = {"https://console.example.com"}
        self.assertTrue(is_origin_allowed("https://console.example.com/", allowed))
        self.assertTrue(
            is_origin_allowed("https://123456.discordsays.com", allowed, has_client_id=True)
        )
        self.assertTrue(
            is_origin_allowed("https://123456.discordsays.com:443", allowed, has_client_id=True)
        )
        self.assertFalse(
            is_origin_allowed("https://123456.discordsays.com", allowed, has_client_id=False)
        )
        for bad in (
            "",
            "http://123456.discordsays.com",
            "https://evil.com/.discordsays.com",
            "https://evil.com?.discordsays.com",
            "https://evil.com#.discordsays.com",
            "https://user@123456.discordsays.com",
            "https://123456.discordsays.com:8443",
            "https://.discordsays.com",
        ):
            self.assertFalse(
                is_origin_allowed(bad, allowed, has_client_id=True),
                f"Expected origin to be rejected: {bad!r}",
            )


class CrossfadeAndFilterTests(unittest.TestCase):
    def test_terminate_process_marks_cleaned_immediately(self) -> None:
        out = _DummySource()
        inc = _DummySource()
        src = CrossfadeAudioSource(out, inc, crossfade_seconds=1.0)
        src.terminate_process()
        self.assertTrue(src._cleaned)
        self.assertTrue(out.terminated)
        self.assertTrue(inc.terminated)
        self.assertEqual(src.read(), b"")

    def test_combined_stacked_boosts_enable_alimiter(self) -> None:
        bass_stack = FilterProfile(
            key="custom",
            bass=3.0,
            eq_bands=(2.5, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0),
        )
        self.assertIn("alimiter=", build_ffmpeg_filtergraph(bass_stack))

        vocal_stack = FilterProfile(
            key="custom",
            vocal_boost=True,
            eq_bands=(0.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0),
        )
        self.assertIn("alimiter=", build_ffmpeg_filtergraph(vocal_stack))

        treble_stack = FilterProfile(
            key="custom",
            treble=3.0,
            eq_bands=(0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 2.5, 0.0),
        )
        self.assertIn("alimiter=", build_ffmpeg_filtergraph(treble_stack))


class QueueUndoAndSmartShuffleTests(unittest.TestCase):
    def test_undo_snapshots_for_remove_range_move_and_swap(self) -> None:
        q = GuildQueue()
        for i in range(1, 5):
            q.add(_make_track(i))

        q.remove(2)
        self.assertEqual([t.metadata.track_id for t in q.items], ["id-1", "id-3", "id-4"])
        restored = q.undo()
        self.assertIsNotNone(restored)
        self.assertEqual([t.metadata.track_id for t in q.items], ["id-1", "id-2", "id-3", "id-4"])

        q.remove_range(2, 3)
        self.assertEqual([t.metadata.track_id for t in q.items], ["id-1", "id-4"])
        q.undo()
        self.assertEqual([t.metadata.track_id for t in q.items], ["id-1", "id-2", "id-3", "id-4"])

        q.move(1, 3)
        self.assertEqual([t.metadata.track_id for t in q.items], ["id-2", "id-3", "id-1", "id-4"])
        q.undo()
        self.assertEqual([t.metadata.track_id for t in q.items], ["id-1", "id-2", "id-3", "id-4"])

        q.swap(1, 4)
        self.assertEqual([t.metadata.track_id for t in q.items], ["id-4", "id-2", "id-3", "id-1"])
        q.undo()
        self.assertEqual([t.metadata.track_id for t in q.items], ["id-1", "id-2", "id-3", "id-4"])

    def test_noop_move_and_swap_do_not_push_undo(self) -> None:
        q = GuildQueue()
        q.add(_make_track(1))
        q.add(_make_track(2))
        q.move(1, 1)
        q.swap(2, 2)
        self.assertFalse(q.can_undo)

    def test_smart_shuffle_avoids_same_artist_across_recent_seam(self) -> None:
        q = GuildQueue()
        fresh_a = _make_track(1, artist="Alpha")
        rep_a = _make_track(2, artist="Alpha")
        rep_b = _make_track(3, artist="Beta")
        q.add(fresh_a)
        q.add(rep_a)
        q.add(rep_b)

        with patch.object(_queue_mod.random, "shuffle", lambda items: None):
            q.smart_shuffle(recent_urls={rep_a.metadata.webpage_url, rep_b.metadata.webpage_url})

        artists = [t.metadata.artist for t in q.items]
        self.assertEqual(artists, ["Alpha", "Beta", "Alpha"])


class SmartDJTests(unittest.TestCase):
    def test_new_mood_presets_and_explicit_chill_keywords(self) -> None:
        cases = [
            ("house party dance tracks", "party"),
            ("classic rock guitar anthems", "rock"),
            ("90s hip-hop beats", "bassboost"),
            ("late classical symphony", "classical"),
            ("chill night drive vibes", "lofi"),
            ("relaxing Sunday morning", "lofi"),
        ]
        for prompt, expected_filter in cases:
            plan = plan_smart_dj_deterministic(prompt)
            self.assertEqual(plan.suggested_filter, expected_filter, f"Prompt: {prompt}")

    def test_word_boundary_matching_prevents_false_positives(self) -> None:
        cases = (
            ("training montage", "lofi"),
            ("crusade soundtrack", "slowed_reverb"),
            ("scrape metal", "bassboost"),
        )
        for benign, forbidden in cases:
            plan = plan_smart_dj_deterministic(benign)
            self.assertNotEqual(plan.suggested_filter, forbidden, f"Prompt: {benign}")


if __name__ == "__main__":
    unittest.main()
