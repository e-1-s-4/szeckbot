"""Rate-limit-safe Discord Voice Channel Status updater."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from typing import Any

import discord

logger = logging.getLogger(__name__)

MAX_VOICE_STATUS_LEN = 500
MIN_UPDATE_INTERVAL_SECONDS = 3.0


def format_voice_status_text(
    *,
    title: str | None,
    artist: str | None = None,
    paused: bool = False,
    is_live: bool = False,
) -> str:
    """Format a compact, safe Voice Channel Status string (empty string clears status)."""
    if not title or not title.strip():
        return ""
    clean_title = " ".join(title.split())
    clean_artist = " ".join((artist or "").split())
    if clean_artist and clean_artist.lower() not in {"unknown", "unknown artist"}:
        body = f"{clean_artist} — {clean_title}"
    else:
        body = clean_title

    if paused:
        prefix = "Paused • "
    elif is_live:
        prefix = "LIVE • "
    else:
        prefix = "♫ "

    full = f"{prefix}{body}"
    return full[: MAX_VOICE_STATUS_LEN - 1] + "…" if len(full) > MAX_VOICE_STATUS_LEN else full


class VoiceStatusController:
    """Deduplicated, permission-safe Voice Channel Status controller."""

    def __init__(self, *, min_interval_seconds: float = MIN_UPDATE_INTERVAL_SECONDS) -> None:
        self._min_interval = max(0.5, float(min_interval_seconds))
        self._last_text: dict[int, str] = {}
        self._last_updated_at: dict[int, float] = {}
        self._lock = asyncio.Lock()

    def _can_edit_channel(self, channel: Any) -> bool:
        if channel is None:
            return False
        # Stage channels do not support Voice Channel Status.
        stage_cls = getattr(discord, "StageChannel", ())
        if stage_cls and isinstance(channel, stage_cls):
            return False
        channel_type = getattr(channel, "type", None)
        if channel_type is not None and str(channel_type).lower().endswith("stage_voice"):
            return False
        guild = getattr(channel, "guild", None)
        me = getattr(guild, "me", None) if guild is not None else None
        perms_for = getattr(channel, "permissions_for", None)
        if me is not None and callable(perms_for):
            with contextlib.suppress(Exception):
                perms = perms_for(me)
                if hasattr(perms, "set_voice_channel_status"):
                    return bool(perms.set_voice_channel_status)
        return True

    async def set_status(self, channel: Any, text: str, *, force: bool = False) -> bool:
        """Update voice channel status if supported, permitted, changed, and not throttled."""
        if not self._can_edit_channel(channel):
            return False
        cid = int(getattr(channel, "id", 0) or 0)
        if cid <= 0:
            return False
        clean = text.strip()[:MAX_VOICE_STATUS_LEN]

        async with self._lock:
            now = time.monotonic()
            prev = self._last_text.get(cid)
            last_at = self._last_updated_at.get(cid, 0.0)
            if not force and prev == clean:
                return False
            if not force and clean and (now - last_at) < self._min_interval:
                return False

            edit_fn = getattr(channel, "edit", None)
            if not callable(edit_fn):
                return False
            try:
                await edit_fn(status=clean or None)
            except (discord.Forbidden, discord.NotFound):
                logger.debug("Skipping voice status update for channel %s (no permission)", cid)
                return False
            except discord.HTTPException as exc:
                logger.debug("Voice status HTTP error for channel %s: %s", cid, exc)
                return False
            except TypeError:
                # Older discord.py channel.edit signature without status kwarg
                return False
            except Exception as exc:
                logger.debug("Unexpected voice status error for channel %s: %s", cid, exc)
                return False

            self._last_text[cid] = clean
            self._last_updated_at[cid] = now
            return True

    async def clear(self, channel: Any) -> bool:
        """Clear any previously set Voice Channel Status cleanly."""
        return await self.set_status(channel, "", force=True)

    def forget(self, channel_id: int) -> None:
        self._last_text.pop(channel_id, None)
        self._last_updated_at.pop(channel_id, None)
