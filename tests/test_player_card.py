"""Unit tests for sleek Components V2 player card, More menu, Effects modal, and assets."""

from __future__ import annotations

import pytest

from szeckbot.audio.filters import FILTER_PRESETS
from szeckbot.providers.models import LyricsResult, SyncedLyricLine
from szeckbot.ui.assets import (
    ICON_ASSET_NAMES,
    PROGRESS_ASSET_MAP,
    ensure_ui_application_emojis,
    get_ui_emojis,
    reset_ui_emojis,
)
from szeckbot.ui.player_card import (
    EFFECT_MODAL_OPTIONS,
    format_inline_lyrics_snippet,
)
from szeckbot.utils.formatting import format_sleek_progress_bar


def test_effect_modal_options_are_valid_and_within_discord_limit() -> None:
    assert 1 <= len(EFFECT_MODAL_OPTIONS) <= 25
    keys = [key for key, _, _ in EFFECT_MODAL_OPTIONS]
    assert len(keys) == len(set(keys))
    for key in keys:
        assert key in FILTER_PRESETS, f"Unknown filter preset in EffectsModal: {key}"


def test_format_sleek_progress_bar_line_and_custom_emoji_modes() -> None:
    line_bar = format_sleek_progress_bar(152, 237, width=12)
    assert line_bar.startswith("2:32")
    assert line_bar.endswith("3:57")
    assert "━" in line_bar and "─" in line_bar

    live_bar = format_sleek_progress_bar(42, None, width=10)
    assert live_bar.startswith("0:42")
    assert "LIVE" in live_bar

    custom = {
        "left_filled": "<:lf:1>",
        "center_filled": "<:cf:2>",
        "right_filled": "<:rf:3>",
        "half_filled": "<:hf:4>",
        "left_empty": "<:le:5>",
        "empty": "<:ce:6>",
        "right_empty": "<:re:7>",
    }
    emoji_bar = format_sleek_progress_bar(118, 237, width=10, custom_emojis=custom)
    assert "<:lf:1>" in emoji_bar
    assert "<:re:7>" in emoji_bar


def test_inline_lyrics_snippet_highlights_when_playing_and_mutes_when_paused() -> None:
    result = LyricsResult(
        track_name="Janice",
        artist_name="Artist",
        album_name=None,
        plain_lyrics="",
        synced_lyrics=[
            SyncedLyricLine(timestamp_seconds=10.0, text="Line one"),
            SyncedLyricLine(timestamp_seconds=20.0, text="Line two"),
            SyncedLyricLine(timestamp_seconds=30.0, text="Line three"),
            SyncedLyricLine(timestamp_seconds=40.0, text="Line four"),
            SyncedLyricLine(timestamp_seconds=50.0, text="Line five"),
        ],
        source="lrclib",
    )
    playing = format_inline_lyrics_snippet(result, 21.0, is_paused=False, max_lines=4)
    assert playing is not None
    assert "**Line two**" in playing
    assert len(playing.splitlines()) == 4

    paused = format_inline_lyrics_snippet(result, 21.0, is_paused=True, max_lines=4)
    assert paused is not None
    assert "**" not in paused
    assert paused.startswith("-# ")


async def test_ensure_ui_application_emojis_graceful_fallback() -> None:
    reset_ui_emojis()
    try:

        class _DummyBot:
            pass

        reg = await ensure_ui_application_emojis(_DummyBot())
        assert reg is get_ui_emojis()
        assert reg.play == "▶"
        assert len(ICON_ASSET_NAMES) == 6
        assert len(PROGRESS_ASSET_MAP) == 7
    finally:
        reset_ui_emojis()


@pytest.mark.parametrize("name", list(ICON_ASSET_NAMES))
def test_icon_png_generation_if_pillow_available(name: str) -> None:
    pytest.importorskip("PIL")
    from szeckbot.ui.assets import render_icon_png

    data = render_icon_png(name)
    assert data.startswith(b"\x89PNG\r\n\x1a\n")
