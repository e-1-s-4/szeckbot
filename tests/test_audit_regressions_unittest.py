"""Pure-stdlib regression tests for Szeckbot engineering audit fixes."""

from __future__ import annotations

import ast
import importlib.util
import re
import sys
import types
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))


def _load_module(name: str, path: Path) -> types.ModuleType:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


try:
    from szeckbot.audio.backend import EQ_TO_LAVALINK_BAND, map_filter_to_lavalink
    from szeckbot.audio.ducking import VoiceDuckingController
    from szeckbot.audio.filters import FILTER_PRESETS, FilterProfile
except ModuleNotFoundError:
    _filters = _load_module("szeckbot.audio.filters", SRC / "szeckbot" / "audio" / "filters.py")
    _backend = _load_module("szeckbot.audio.backend", SRC / "szeckbot" / "audio" / "backend.py")
    _ducking = _load_module("szeckbot.audio.ducking", SRC / "szeckbot" / "audio" / "ducking.py")
    EQ_TO_LAVALINK_BAND = _backend.EQ_TO_LAVALINK_BAND
    map_filter_to_lavalink = _backend.map_filter_to_lavalink
    VoiceDuckingController = _ducking.VoiceDuckingController
    FILTER_PRESETS = _filters.FILTER_PRESETS
    FilterProfile = _filters.FilterProfile

from szeckbot.i18n import MESSAGES  # noqa: E402


class AuditRegressionTests(unittest.TestCase):
    def test_ducking_no_voice_yet_stays_unity(self) -> None:
        ctrl = VoiceDuckingController(enabled=True, duck_pct=20, hold_seconds=0.85)
        self.assertEqual(ctrl.update_speakers(0, now=100.0), 1.0)
        self.assertEqual(ctrl.effective_volume(80, now=105.0), 80)
        self.assertFalse(ctrl.is_ducked)

    def test_ducking_interrupted_attack_releases_without_snap(self) -> None:
        ctrl = VoiceDuckingController(enabled=True, duck_pct=20, hold_seconds=0.5)
        # Start speaking at t=10.0, stop halfway through 0.12s attack at t=10.06
        m0 = ctrl.update_speakers(1, now=10.0)
        self.assertAlmostEqual(m0, 1.0, places=3)
        mid_attack = ctrl.update_speakers(1, now=10.06)
        self.assertGreater(mid_attack, 0.5)
        self.assertLess(mid_attack, 0.7)

        # Hold phase maintains mid_attack gain
        hold_gain = ctrl.update_speakers(0, now=10.30)
        self.assertAlmostEqual(hold_gain, mid_attack, places=3)

        # Just after hold expires, release must start from mid_attack (NOT snap down to 0.20!)
        early_release = ctrl.update_speakers(0, now=10.57)
        self.assertGreaterEqual(early_release, mid_attack)

        # Full release returns smoothly to unity
        done = ctrl.update_speakers(0, now=12.0)
        self.assertEqual(done, 1.0)

    def test_lavalink_eq_band_mapping_is_monotonic_iso(self) -> None:
        self.assertEqual(len(EQ_TO_LAVALINK_BAND), 10)
        self.assertEqual(list(EQ_TO_LAVALINK_BAND), sorted(set(EQ_TO_LAVALINK_BAND)))
        self.assertEqual(EQ_TO_LAVALINK_BAND[0], 0)
        self.assertEqual(EQ_TO_LAVALINK_BAND[-1], 14)

        custom = FilterProfile(
            key="off",
            treble=6.0,
            eq_bands=(0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 3.0, 0.0),
        )
        decision = map_filter_to_lavalink(custom)
        assert decision.lavalink_filters is not None
        eq = {e["band"]: e["gain"] for e in decision.lavalink_filters["equalizer"]}
        self.assertEqual(set(eq.keys()), {13})
        self.assertAlmostEqual(eq[13], 0.75, places=3)

        party = map_filter_to_lavalink(FILTER_PRESETS["party"])
        assert party.lavalink_filters is not None
        party_bands = {e["band"] for e in party.lavalink_filters["equalizer"]}
        self.assertEqual(party_bands, {0, 1, 13})

    def test_all_translate_keys_exist_in_en_catalog(self) -> None:
        en_keys = set(MESSAGES["en"].keys())
        pattern = re.compile(r'\btranslate\(\s*["\']([a-zA-Z0-9_.-]+)["\']')
        missing: list[str] = []
        for py_file in (SRC / "szeckbot").rglob("*.py"):
            text = py_file.read_text(encoding="utf-8")
            for match in pattern.finditer(text):
                key = match.group(1)
                if key not in en_keys:
                    missing.append(f"{py_file.relative_to(ROOT)}:{key}")
        self.assertEqual(missing, [], f"Missing i18n keys: {missing}")

    def test_crossfade_exposes_returncode_and_stderr_summary(self) -> None:
        tree = ast.parse((SRC / "szeckbot" / "audio" / "crossfade.py").read_text(encoding="utf-8"))
        cls = next(
            n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "CrossfadeAudioSource"
        )
        methods = {n.name for n in cls.body if isinstance(n, ast.FunctionDef)}
        self.assertIn("returncode", methods)
        self.assertIn("stderr_summary", methods)

    def test_dockerfile_copies_assets_and_manifest_exists(self) -> None:
        dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
        self.assertIn("COPY assets ./assets", dockerfile)
        self.assertTrue((ROOT / "assets" / "emojis" / "manifest.json").is_file())


if __name__ == "__main__":
    unittest.main()
