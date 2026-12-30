"""Server moderation guards: allowed text channels, blocked content filters, and audit logging."""

from __future__ import annotations

import contextlib
import json
import logging
import re
from typing import TYPE_CHECKING, Any

import discord

from szeckbot.db.models import GuildSettings

if TYPE_CHECKING:
    from szeckbot.bot import Szeckbot

logger = logging.getLogger(__name__)


def parse_allowed_channel_ids(raw: str) -> set[int]:
    if not raw.strip():
        return set()
    ids: set[int] = set()
    for part in re.split(r"[\s,;]+", raw.strip()):
        if part.isdigit():
            ids.add(int(part))
    return ids


def parse_blocked_words(raw_json: str) -> list[str]:
    if not raw_json.strip():
        return []
    try:
        parsed = json.loads(raw_json)
    except json.JSONDecodeError:
        return []
    if not isinstance(parsed, list):
        return []
    out: list[str] = []
    seen: set[str] = set()
    for item in parsed:
        clean = str(item).strip().lower()
        if clean and clean not in seen:
            seen.add(clean)
            out.append(clean[:64])
    return out[:100]


def is_text_channel_allowed(channel_id: int | None, settings: GuildSettings) -> bool:
    """Return True when channel whitelist is empty or contains channel_id."""
    allowed = parse_allowed_channel_ids(settings.allowed_text_channel_ids)
    if not allowed or channel_id is None:
        return True
    return channel_id in allowed


def find_blocked_term(text: str | None, settings: GuildSettings) -> str | None:
    """Return matching blocked phrase/word if text hits the guild blocklist."""
    if not text:
        return None
    terms = parse_blocked_words(settings.blocked_words_json)
    if not terms:
        return None
    lowered = text.lower()
    for term in terms:
        if " " in term:
            if term in lowered:
                return term
        else:
            pattern = rf"(?<![a-z0-9]){re.escape(term)}(?![a-z0-9])"
            if re.search(pattern, lowered):
                return term
    return None


def check_blocked_content(text: str | None, settings: GuildSettings) -> None:
    """Raise ValueError when text matches the server's blocked word/phrase list."""
    hit = find_blocked_term(text, settings)
    if hit is not None:
        raise ValueError(f"Request blocked by server moderation filter (`{hit}`).")


async def log_audit_event(
    bot: Szeckbot,
    guild_id: int,
    title: str,
    detail: str,
    *,
    actor_id: int | None = None,
) -> None:
    """Post an optional moderation/admin audit log embed to the configured channel."""
    settings_repo = getattr(bot, "settings_repo", None)
    if settings_repo is None:
        return
    try:
        settings = await settings_repo.get_settings(guild_id)
    except Exception:
        return
    if not settings.audit_channel_id:
        return

    channel: Any = bot.get_channel(settings.audit_channel_id)
    if channel is None:
        with contextlib.suppress(Exception):
            channel = await bot.fetch_channel(settings.audit_channel_id)
    from szeckbot.audio.persistence import is_obfuscated_channel

    if not isinstance(channel, discord.abc.Messageable) or is_obfuscated_channel(channel):
        return

    from szeckbot.ui.embeds import info_embed

    body = detail if actor_id is None else f"{detail}\n**Actor:** <@{actor_id}>"
    embed = info_embed(f"Audit · {title}", body)
    with contextlib.suppress(Exception):
        await channel.send(embed=embed)
