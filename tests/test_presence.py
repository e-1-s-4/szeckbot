"""Tests for dynamic bot presence and custom text Discord status rotation."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock

import discord

from szeckbot.audio.state import PlayerState
from szeckbot.presence import (
    DEFAULT_IDLE_STATUS,
    BotPresenceController,
    PresenceSnapshot,
    build_presence_frames,
    collect_presence_snapshot,
    to_discord_activity,
)


def test_build_presence_frames_idle_includes_custom_text_and_listening() -> None:
    frames = build_presence_frames(PresenceSnapshot(guild_count=3, active_players=0))
    assert any(f.kind == "custom" and f.text == DEFAULT_IDLE_STATUS for f in frames)
    assert any(f.kind == "listening" and "3 servers" in f.text for f in frames)
    custom_act = to_discord_activity(frames[0])
    assert isinstance(custom_act, discord.CustomActivity)
    assert custom_act.name == DEFAULT_IDLE_STATUS


def test_build_presence_frames_single_track_and_multi_guild_no_guild_names() -> None:
    single = build_presence_frames(
        PresenceSnapshot(
            guild_count=5,
            active_players=1,
            queued_count=4,
            single_title="Midnight City",
            single_artist="M83",
            single_paused=False,
        )
    )
    assert single[0].kind == "listening"
    assert single[0].text == "Midnight City — M83"
    assert single[1].kind == "custom"
    assert "4 queued" in single[1].text

    paused = build_presence_frames(
        PresenceSnapshot(
            guild_count=1,
            active_players=1,
            single_title="Song " * 40,
            single_artist="Artist",
            single_paused=True,
        )
    )
    assert paused[0].text.startswith("Paused · ")
    assert len(paused[0].text) <= 128

    multi = build_presence_frames(
        PresenceSnapshot(guild_count=10, active_players=3, queued_count=12)
    )
    assert multi[0].kind == "listening"
    assert "3 servers" in multi[0].text
    assert multi[1].kind == "custom"
    assert "12 queued" in multi[1].text


async def test_presence_controller_rotates_deduplicates_and_throttles() -> None:
    meta = SimpleNamespace(title="Veridis Quo", artist="Daft Punk", is_live=False)
    player = SimpleNamespace(
        current=SimpleNamespace(metadata=meta),
        state=PlayerState.PLAYING,
        queue=[object(), object()],
    )
    bot = SimpleNamespace(
        guilds=[object(), object()],
        players=SimpleNamespace(_players={(1, 0): player}),
        is_closed=lambda: False,
        change_presence=AsyncMock(),
    )

    snap = collect_presence_snapshot(bot)
    assert snap.active_players == 1
    assert snap.queued_count == 2
    assert snap.single_title == "Veridis Quo"

    ctrl = BotPresenceController(min_interval_seconds=60.0)
    # First update succeeds and sends Listening activity.
    assert await ctrl.update(bot, force=True) is True
    first_act = bot.change_presence.await_args.kwargs["activity"]
    assert isinstance(first_act, discord.Activity)
    assert first_act.type == discord.ActivityType.listening
    assert "Veridis Quo" in (first_act.name or "")

    # Throttled without force.
    assert await ctrl.update(bot, advance=True) is False
    assert bot.change_presence.await_count == 1

    # Forced advance rotates to CustomActivity text status.
    assert await ctrl.update(bot, advance=True, force=True) is True
    second_act = bot.change_presence.await_args.kwargs["activity"]
    assert isinstance(second_act, discord.CustomActivity)
    assert "2 queued" in (second_act.name or "")

    # Error handling does not propagate gateway failures.
    bot.change_presence.side_effect = OSError("socket reset")
    assert await ctrl.update(bot, advance=True, force=True) is False
