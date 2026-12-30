"""Player/queue state snapshotting, auto-rejoin policy, and exponential backoff helpers."""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
from collections.abc import Awaitable, Callable
from typing import Any

import discord

logger = logging.getLogger(__name__)


def compute_reconnect_backoff(
    attempt: int,
    *,
    base_seconds: float = 2.0,
    cap_seconds: float = 60.0,
) -> float:
    """Return bounded exponential backoff delay in seconds for reconnect attempt >= 0."""
    exp = max(0, int(attempt))
    return float(min(cap_seconds, base_seconds * (2**exp)))


def count_human_listeners(channel: Any) -> int:
    """Count non-bot members currently connected to a voice or stage channel."""
    members = getattr(channel, "members", None)
    if not members:
        return 0
    return sum(1 for m in members if not getattr(m, "bot", False))


def safe_resolve_guild_channel(guild: Any, channel_id: int | None) -> Any | None:
    """Safely look up a guild channel under Discord's Nov-16 Channel Obfuscation rules.

    Returns ``None`` if the channel is missing, inaccessible, or raises on lookup.
    """
    if guild is None or not channel_id:
        return None
    getter = getattr(guild, "get_channel", None)
    if not callable(getter):
        return None
    try:
        chan = getter(int(channel_id))
    except (TypeError, ValueError, Exception):
        return None
    return chan


CHANNEL_OBFUSCATED_FLAG = 1 << 17


def is_obfuscated_channel(channel: Any) -> bool:
    """Detect obfuscated/redacted channel objects under Discord's Nov-16 Private Channel Obfuscation.

    Matches strictly via the ``CHANNEL_OBFUSCATED`` flag bit (``1 << 17``), an explicit
    ``obfuscated=True`` attribute, or a missing/blank name — never by matching literal
    channel names such as ``"___hidden___"``.
    """
    if channel is None:
        return True
    if bool(getattr(channel, "obfuscated", False)):
        return True
    raw_flags = getattr(channel, "flags", None)
    if raw_flags is not None:
        flags_val = getattr(raw_flags, "value", raw_flags)
        if (
            isinstance(flags_val, int)
            and not isinstance(flags_val, bool)
            and (flags_val & CHANNEL_OBFUSCATED_FLAG)
        ):
            return True
    if not hasattr(channel, "name"):
        return False
    name = getattr(channel, "name", None)
    return not isinstance(name, str) or not name.strip()


def safe_display_channel_name(channel: Any, *, fallback: str = "Voice Channel") -> str:
    """Return a non-obfuscated display name for a guild channel, falling back cleanly."""
    if is_obfuscated_channel(channel):
        return fallback
    raw = getattr(channel, "name", None)
    if isinstance(raw, str) and raw.strip():
        return raw.strip()
    return fallback


def is_accessible_guild_channel(channel: Any, bot_member: Any | None = None) -> bool:
    """Return True when a guild channel is non-obfuscated and viewable by bot_member (if provided)."""
    if is_obfuscated_channel(channel):
        return False
    if bot_member is None:
        return True
    perms_fn = getattr(channel, "permissions_for", None)
    if not callable(perms_fn):
        return True
    try:
        perms = perms_fn(bot_member)
    except Exception:
        return False
    return bool(getattr(perms, "view_channel", True))


def has_voice_permissions(channel: Any, bot_member: Any) -> bool:
    """Verify the bot has View Channel, Connect, and Speak (or Request/Speak) permissions."""
    if channel is None or bot_member is None:
        return False
    perms_fn = getattr(channel, "permissions_for", None)
    if not callable(perms_fn):
        return True
    try:
        perms = perms_fn(bot_member)
    except Exception:
        return False
    can_view = bool(getattr(perms, "view_channel", True))
    can_connect = bool(getattr(perms, "connect", True))
    can_speak = bool(getattr(perms, "speak", True))
    if not can_view:
        return False
    if isinstance(channel, discord.StageChannel):
        # Stage channels allow joining as speaker or requesting to speak.
        return can_connect and (can_speak or bool(getattr(perms, "request_to_speak", False)))
    return can_connect and can_speak


def should_rejoin_session(
    sess: Any,
    *,
    channel: Any,
    bot_member: Any,
    stay_24_7: bool,
    restore_enabled: bool = True,
) -> tuple[bool, str]:
    """Evaluate all safety guards before auto-rejoining a persisted guild session.

    Returns ``(allowed, reason)`` where ``reason`` is a short diagnostic tag.
    """
    if not restore_enabled:
        return False, "restore_disabled"
    if bool(getattr(sess, "destroyed", False)):
        return False, "destroyed"
    if bool(getattr(sess, "was_kicked", False)):
        return False, "was_kicked"
    if getattr(sess, "voice_channel_id", None) is None:
        return False, "no_channel"
    if channel is None or not isinstance(channel, (discord.VoiceChannel, discord.StageChannel)):
        return False, "channel_missing"
    if is_obfuscated_channel(channel):
        return False, "channel_obfuscated"
    if not has_voice_permissions(channel, bot_member):
        return False, "missing_permissions"
    effective_24_7 = bool(stay_24_7 or getattr(sess, "stay_24_7", False))
    humans = count_human_listeners(channel)
    if humans == 0 and not effective_24_7:
        return False, "no_humans_present"
    return True, "ok"


def serialize_filter_profile(fp: Any) -> str:
    """Serialize a FilterProfile object into JSON suitable for guild_sessions.filter_json."""
    return json.dumps(
        {
            "key": getattr(fp, "key", "off"),
            "label": getattr(fp, "label", "Off"),
            "speed": getattr(fp, "speed", 1.0),
            "pitch": getattr(fp, "pitch", 1.0),
            "bass": getattr(fp, "bass", 0.0),
            "treble": getattr(fp, "treble", 0.0),
            "loudnorm": bool(getattr(fp, "loudnorm", False)),
            "compressor": bool(getattr(fp, "compressor", False)),
            "stereo_width": float(getattr(fp, "stereo_width", 1.0)),
            "mono": bool(getattr(fp, "mono", False)),
            "vocal_boost": bool(getattr(fp, "vocal_boost", False)),
            "reverb": float(getattr(fp, "reverb", 0.0)),
            "echo": bool(getattr(fp, "echo", False)),
            "eq_bands": list(getattr(fp, "eq_bands", (0.0,) * 10)),
        }
    )


class DebouncedSessionPersister:
    """Coalesces rapid queue mutations into a single debounced SQLite snapshot write."""

    def __init__(
        self,
        flush_fn: Callable[[], Awaitable[None]],
        *,
        debounce_seconds: float = 2.0,
    ) -> None:
        self._flush_fn = flush_fn
        self._debounce_seconds = max(0.05, float(debounce_seconds))
        self._pending_task: asyncio.Task[None] | None = None
        self._closed = False

    def schedule(self) -> None:
        """Schedule a debounced snapshot flush if not already pending."""
        if self._closed:
            return
        if self._pending_task is not None and not self._pending_task.done():
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        self._pending_task = loop.create_task(self._run_delayed())

    async def _run_delayed(self) -> None:
        try:
            await asyncio.sleep(self._debounce_seconds)
            if not self._closed:
                await self._flush_fn()
        except asyncio.CancelledError:
            return
        except Exception as exc:
            logger.debug("Debounced session snapshot failed: %s", exc)

    async def flush_now(self) -> None:
        """Cancel any pending timer and persist immediately."""
        if self._pending_task is not None and not self._pending_task.done():
            self._pending_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._pending_task
        self._pending_task = None
        await self._flush_fn()

    def close(self) -> None:
        self._closed = True
        if self._pending_task is not None and not self._pending_task.done():
            self._pending_task.cancel()
