"""Dynamic Discord bot presence controller with custom text status rotation."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from dataclasses import dataclass
from typing import Any, Literal

import discord

from szeckbot.audio.state import PlayerState

logger = logging.getLogger(__name__)

PRESENCE_ROTATION_SECONDS = 45.0
MIN_PRESENCE_INTERVAL_SECONDS = 15.0
MAX_ACTIVITY_LEN = 128

DEFAULT_IDLE_STATUS = "♪ Hi-fi music, encrypted · /play"
DEFAULT_FEATURES_STATUS = "27 filters · Smart DJ · /activity"


@dataclass(frozen=True, slots=True)
class PresenceFrame:
    """Single Discord bot presence entry (listening activity or custom text status)."""

    kind: Literal["listening", "custom"]
    text: str


@dataclass(frozen=True, slots=True)
class PresenceSnapshot:
    """Aggregated playback statistics used to render global bot presence."""

    guild_count: int = 0
    active_players: int = 0
    queued_count: int = 0
    single_title: str | None = None
    single_artist: str | None = None
    single_paused: bool = False
    single_is_live: bool = False


def _clamp_activity_text(text: str, *, limit: int = MAX_ACTIVITY_LEN) -> str:
    clean = " ".join(text.split())
    if len(clean) <= limit:
        return clean
    return clean[: max(1, limit - 1)].rstrip() + "…"


def _format_single_track(
    title: str | None,
    artist: str | None,
    *,
    paused: bool = False,
    is_live: bool = False,
) -> str:
    clean_title = " ".join((title or "").split())
    clean_artist = " ".join((artist or "").split())
    if not clean_title:
        return "♪ Playing · /play"
    if clean_artist and clean_artist.lower() not in {"unknown", "unknown artist"}:
        body = f"{clean_title} — {clean_artist}"
    else:
        body = clean_title
    if paused:
        return _clamp_activity_text(f"Paused · {body}")
    if is_live:
        return _clamp_activity_text(f"LIVE · {body}")
    return _clamp_activity_text(body)


def build_presence_frames(snapshot: PresenceSnapshot) -> tuple[PresenceFrame, ...]:
    """Build rotating listening and custom text status frames without leaking guild names."""
    guilds = max(0, int(snapshot.guild_count))
    active = max(0, int(snapshot.active_players))
    queued = max(0, int(snapshot.queued_count))

    if active == 1 and snapshot.single_title:
        track_line = _format_single_track(
            snapshot.single_title,
            snapshot.single_artist,
            paused=snapshot.single_paused,
            is_live=snapshot.single_is_live,
        )
        custom_line = (
            f"♪ Playing in 1 server · {queued} queued · /activity"
            if queued > 0
            else "♪ Playing in 1 server · /queue · /activity"
        )
        return (
            PresenceFrame(kind="listening", text=track_line),
            PresenceFrame(kind="custom", text=_clamp_activity_text(custom_line)),
        )

    if active > 0:
        server_word = "server" if active == 1 else "servers"
        custom_line = (
            f"♪ {queued} queued · 27 filters · /activity"
            if queued > 0
            else f"♪ {active} {server_word} live · /activity"
        )
        return (
            PresenceFrame(
                kind="listening", text=_clamp_activity_text(f"{active} {server_word} · /play")
            ),
            PresenceFrame(kind="custom", text=_clamp_activity_text(custom_line)),
        )

    guild_word = "server" if guilds == 1 else "servers"
    listening_idle = f"{guilds} {guild_word} · /play" if guilds > 0 else "Szeckbot · /play"
    return (
        PresenceFrame(kind="custom", text=_clamp_activity_text(DEFAULT_IDLE_STATUS)),
        PresenceFrame(kind="listening", text=_clamp_activity_text(listening_idle)),
        PresenceFrame(kind="custom", text=_clamp_activity_text(DEFAULT_FEATURES_STATUS)),
    )


def to_discord_activity(frame: PresenceFrame) -> discord.BaseActivity:
    """Convert a PresenceFrame into a discord.py Activity or CustomActivity instance."""
    if frame.kind == "custom":
        return discord.CustomActivity(name=frame.text)
    return discord.Activity(type=discord.ActivityType.listening, name=frame.text)


def collect_presence_snapshot(bot: Any) -> PresenceSnapshot:
    """Read aggregate playback state safely from a bot instance."""
    guilds = getattr(bot, "guilds", ()) or ()
    guild_count = len(guilds)
    players_mgr = getattr(bot, "players", None)
    if players_mgr is None:
        return PresenceSnapshot(guild_count=guild_count)

    raw_players = getattr(players_mgr, "_players", {})
    if not isinstance(raw_players, dict):
        return PresenceSnapshot(guild_count=guild_count)

    active_list: list[Any] = []
    queued_total = 0
    for player in raw_players.values():
        queue = getattr(player, "queue", None)
        if queue is not None:
            with contextlib.suppress(TypeError):
                queued_total += max(0, len(queue))
        current = getattr(player, "current", None)
        state = getattr(player, "state", None)
        if current is not None and state in {PlayerState.PLAYING, PlayerState.PAUSED}:
            active_list.append(player)

    active_count = len(active_list)
    if active_count == 1:
        sole = active_list[0]
        meta = getattr(sole.current, "metadata", None)
        return PresenceSnapshot(
            guild_count=guild_count,
            active_players=1,
            queued_count=queued_total,
            single_title=getattr(meta, "title", None),
            single_artist=getattr(meta, "artist", None),
            single_paused=(getattr(sole, "state", None) == PlayerState.PAUSED),
            single_is_live=bool(getattr(meta, "is_live", False)),
        )

    return PresenceSnapshot(
        guild_count=guild_count,
        active_players=active_count,
        queued_count=queued_total,
    )


class BotPresenceController:
    """Rate-limit-safe rotating presence updater (dynamic listening + custom text status)."""

    def __init__(self, *, min_interval_seconds: float = MIN_PRESENCE_INTERVAL_SECONDS) -> None:
        self._min_interval = max(1.0, float(min_interval_seconds))
        self._rotation_index = 0
        self._last_key: tuple[str, str] | None = None
        self._last_updated_at = 0.0
        self._lock = asyncio.Lock()

    async def update(
        self,
        bot: Any,
        *,
        advance: bool = False,
        force: bool = False,
    ) -> bool:
        """Apply the current or next presence frame if changed and outside the cooldown."""
        if not callable(getattr(bot, "change_presence", None)):
            return False
        if getattr(bot, "is_closed", lambda: False)():
            return False

        async with self._lock:
            now = time.monotonic()
            if (
                not force
                and self._last_key is not None
                and (now - self._last_updated_at) < self._min_interval
            ):
                return False

            snapshot = collect_presence_snapshot(bot)
            frames = build_presence_frames(snapshot)
            if not frames:
                return False

            if advance:
                self._rotation_index = (self._rotation_index + 1) % len(frames)
            else:
                self._rotation_index %= len(frames)

            frame = frames[self._rotation_index]
            key = (frame.kind, frame.text)
            if not force and key == self._last_key:
                return False

            try:
                await bot.change_presence(
                    activity=to_discord_activity(frame),
                    status=discord.Status.online,
                )
            except (discord.HTTPException, OSError, RuntimeError) as exc:
                logger.debug("Bot presence update skipped: %s", exc)
                return False

            self._last_key = key
            self._last_updated_at = now
            return True
