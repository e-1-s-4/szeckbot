"""Tests for Wrapped PNG rendering, playlist sharing, GDPR privacy controls, Music Quiz, and Soundboard."""

from __future__ import annotations

import io

import pytest
from PIL import Image

from szeckbot.cogs.social import (
    MAX_SOUNDBOARD_BYTES,
    build_quiz_questions,
    sanitize_clip_slug,
    validate_soundboard_bytes,
)
from szeckbot.db import (
    DatabaseManager,
    HistoryRepository,
    PlaylistRepository,
    QuizRepository,
    SoundboardRepository,
    UserPreferencesRepository,
)
from szeckbot.db.models import AnalyticsSummary, RankedEntry
from szeckbot.db.repositories import TrackInput
from szeckbot.ui.wrapped import render_wrapped_card


def test_render_wrapped_card_outputs_valid_png() -> None:
    summary = AnalyticsSummary(
        total_plays=42,
        total_duration_seconds=9450,
        top_tracks=[
            RankedEntry(label="Midnight City", count=14),
            RankedEntry(label="Nightcall", count=9),
        ],
        top_artists=[
            RankedEntry(label="M83", count=14),
            RankedEntry(label="Kavinsky", count=9),
        ],
    )
    png_bytes = render_wrapped_card(
        subject_name="Studio Listener",
        period_label="Last 30 Days",
        summary=summary,
        top_provider="youtube",
        streak_days=5,
    )
    assert png_bytes[:8] == b"\x89PNG\r\n\x1a\n"
    img = Image.open(io.BytesIO(png_bytes))
    assert img.size == (960, 540)


async def test_playlist_share_code_and_clone_workflow(db_manager: DatabaseManager) -> None:
    repo = PlaylistRepository(db_manager)
    pl = await repo.create_playlist(100, 1, "Roadtrip", visibility="private")
    await repo.add_items(
        pl.id,
        1,
        [
            TrackInput(
                title="Resonance",
                url="https://example.com/resonance",
                artist="HOME",
                duration=212,
                provider="youtube",
            )
        ],
    )
    code = await repo.generate_share_code(100, 1, "Roadtrip")
    assert code.startswith("SZK-")

    # Calling again returns the same code idempotently
    assert await repo.generate_share_code(100, 1, "Roadtrip") == code

    cloned = await repo.clone_by_share_code(code, target_guild_id=200, new_owner_id=2)
    assert cloned.owner_id == 2
    assert cloned.guild_id == 200
    items = await repo.get_items(cloned.id)
    assert len(items) == 1
    assert items[0].title == "Resonance"


async def test_privacy_optout_leaderboard_exclusion_export_and_delete(
    db_manager: DatabaseManager,
) -> None:
    history = HistoryRepository(db_manager)
    prefs = UserPreferencesRepository(db_manager)
    quiz = QuizRepository(db_manager)

    await history.record_play(
        guild_id=50,
        user_id=10,
        track_key="t1",
        title="Track A",
        url="https://example.com/a",
        artist="Artist A",
        duration=180,
        provider="youtube",
    )
    await history.record_play(
        guild_id=50,
        user_id=20,
        track_key="t2",
        title="Track B",
        url="https://example.com/b",
        artist="Artist B",
        duration=200,
        provider="soundcloud",
    )
    await quiz.record_result(guild_id=50, user_id=10, points_delta=150, won=True)

    # Opt-out user 10 -> excluded from server listener leaderboard
    await prefs.update_preferences(10, analytics_opt_out=True, locale="es")
    board = await history.get_guild_leaderboard(50)
    assert [uid for uid, _, _ in board] == [20]

    exported = await prefs.export_user_data(10)
    assert exported["preferences"]["analytics_opt_out"] is True
    assert exported["preferences"]["locale"] == "es"
    assert len(exported["recent_history"]) == 1

    counts = await prefs.delete_user_data(10)
    assert counts["play_history"] == 1
    assert counts["quiz_scores"] == 1
    assert counts["user_preferences"] == 1


async def test_quiz_builder_and_leaderboard(db_manager: DatabaseManager) -> None:
    questions = build_quiz_questions(
        [("Song One", "Artist A"), ("Song Two", "Artist B")],
        rounds=5,
    )
    assert len(questions) == 5
    for q in questions:
        assert len(q.options) == 4
        assert q.options[q.correct_index] == q.correct_answer

    quiz = QuizRepository(db_manager)
    await quiz.record_result(guild_id=77, user_id=1, points_delta=200, won=True)
    await quiz.record_result(guild_id=77, user_id=2, points_delta=100, won=False)
    lb = await quiz.get_leaderboard(77)
    assert lb[0].user_id == 1 and lb[0].points == 200 and lb[0].wins == 1


async def test_soundboard_validation_and_repository(db_manager: DatabaseManager) -> None:
    assert sanitize_clip_slug("Air Horn!! #1") == "air-horn-1"
    assert validate_soundboard_bytes("horn.mp3", 128_000) == ".mp3"
    with pytest.raises(ValueError, match="Unsupported audio format"):
        validate_soundboard_bytes("bad.exe", 1000)
    with pytest.raises(ValueError, match="1 MiB"):
        validate_soundboard_bytes("huge.mp3", MAX_SOUNDBOARD_BYTES + 1)

    sb = SoundboardRepository(db_manager)
    clip = await sb.add_clip(
        guild_id=9,
        name="airhorn",
        file_path="/tmp/9_airhorn.mp3",
        duration_seconds=2.4,
        size_bytes=24576,
        added_by=42,
    )
    assert clip.name == "airhorn"
    clips = await sb.list_clips(9)
    assert len(clips) == 1
    removed = await sb.remove_clip(9, "airhorn")
    assert removed is not None and await sb.list_clips(9) == []
