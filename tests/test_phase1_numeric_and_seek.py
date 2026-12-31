"""Phase 1 regression tests for non-finite numeric inputs and signed mm:ss seeks."""

from __future__ import annotations

import subprocess
from pathlib import Path
from unittest.mock import patch

import pytest

from szeckbot.audio.lavalink import LavalinkManager, _CachedPlayerState
from szeckbot.cogs.social import probe_audio_duration_sync
from szeckbot.providers.podcast_provider import parse_podcast_duration
from szeckbot.utils.formatting import parse_seek_timestamp


@pytest.mark.parametrize(
    "raw",
    [
        "+nan",
        "-nan",
        "nan",
        "NaN",
        "+NaN",
        "-NaN",
        "+inf",
        "-inf",
        "inf",
        "+infinity",
        "-infinity",
        "+1e999",
        "-1e999",
        "1" + "0" * 400,
    ],
)
def test_parse_seek_timestamp_rejects_non_finite_values(raw: str) -> None:
    with pytest.raises(ValueError):
        parse_seek_timestamp(raw, 30.0, 200)


def test_parse_seek_timestamp_rejects_non_finite_current_pos() -> None:
    with pytest.raises(ValueError):
        parse_seek_timestamp("+10", float("nan"), 200)
    with pytest.raises(ValueError):
        parse_seek_timestamp("+10", float("inf"), 200)


@pytest.mark.parametrize(
    ("raw", "current_pos", "duration", "expected"),
    [
        ("+1:30", 10.0, 200, 100.0),
        ("-1:30", 120.0, 200, 30.0),
        ("-1:30", 20.0, 200, 0.0),
        ("+1:30", 150.0, 200, 199.0),
        ("+0:01:30", 10.0, 200, 100.0),
        ("-0:01:30", 120.0, 200, 30.0),
        ("+1:00:00", 30.0, 7200, 3630.0),
        ("+1:30.5", 10.0, 200, 100.5),
        ("+15", 20.0, 200, 35.0),
        ("-15", 20.0, 200, 5.0),
        ("1:30", 10.0, 200, 90.0),
    ],
)
def test_parse_seek_timestamp_supports_relative_and_absolute_timecodes(
    raw: str, current_pos: float, duration: int, expected: float
) -> None:
    assert parse_seek_timestamp(raw, current_pos, duration) == pytest.approx(expected)


@pytest.mark.parametrize("raw", ["+1:60", "-1:60", "+1:65:00", "+1:2:3:4", "+", "-", "+:30"])
def test_parse_seek_timestamp_rejects_invalid_relative_timecodes(raw: str) -> None:
    with pytest.raises(ValueError):
        parse_seek_timestamp(raw, 30.0, 200)


@pytest.mark.parametrize("stdout_val", ["nan", "inf", "-inf", "N/A", "0", "-5"])
def test_probe_audio_duration_sync_rejects_non_finite_and_non_positive(
    tmp_path: Path, stdout_val: str
) -> None:
    fake_file = tmp_path / "clip.wav"
    fake_file.write_bytes(b"fake")
    fake_proc = subprocess.CompletedProcess(
        args=["ffprobe"], returncode=0, stdout=f"{stdout_val}\n", stderr=""
    )
    with (
        patch("szeckbot.cogs.social.shutil.which", return_value="/usr/bin/ffprobe"),
        patch("szeckbot.cogs.social.subprocess.run", return_value=fake_proc),
        pytest.raises(ValueError),
    ):
        probe_audio_duration_sync(fake_file)


@pytest.mark.parametrize("raw", ["inf", "-inf", "nan", "1e999", True, False, "0", "-10"])
def test_parse_podcast_duration_rejects_non_finite_and_invalid(raw: object) -> None:
    assert parse_podcast_duration(raw) is None


def test_lavalink_state_speed_ignores_non_finite_and_bool() -> None:
    for bad in (float("nan"), float("inf"), float("-inf"), True, False, -1.0, 0.0):
        st = _CachedPlayerState(guild_id=1, filters={"timescale": {"speed": bad}})
        assert LavalinkManager._state_speed(st) == 1.0
