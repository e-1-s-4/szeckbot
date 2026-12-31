"""Multi-language i18n loader backed by per-locale JSON catalogs (8 locales, English fallback)."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

SUPPORTED_LOCALES: tuple[str, ...] = ("en", "de", "es", "fr", "pt-BR", "tr", "ja", "ru")

LOCALE_NAMES: dict[str, str] = {
    "en": "English",
    "de": "Deutsch",
    "es": "Español",
    "fr": "Français",
    "pt-BR": "Português (Brasil)",
    "tr": "Türkçe",
    "ja": "日本語",
    "ru": "Русский",
}

_LOCALES_DIR = Path(__file__).resolve().parent.parent / "locales"


def _load_locale_catalogs() -> tuple[dict[str, dict[str, str]], dict[str, dict[str, Any]]]:
    messages: dict[str, dict[str, str]] = {}
    meta: dict[str, dict[str, Any]] = {}
    for code in SUPPORTED_LOCALES:
        path = _LOCALES_DIR / f"{code}.json"
        if not path.is_file():
            messages[code] = {}
            meta[code] = {"locale": code, "reviewed": False, "source": "missing"}
            continue
        raw = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(raw, dict) and isinstance(raw.get("messages"), dict):
            raw_meta = raw.get("_meta")
            meta[code] = dict(raw_meta) if isinstance(raw_meta, dict) else {"locale": code}
            messages[code] = {str(k): str(v) for k, v in raw["messages"].items()}
        elif isinstance(raw, dict):
            meta[code] = {"locale": code, "reviewed": code == "en"}
            messages[code] = {str(k): str(v) for k, v in raw.items() if k != "_meta"}
        else:
            messages[code] = {}
            meta[code] = {"locale": code, "reviewed": False, "source": "invalid"}
    return messages, meta


MESSAGES: dict[str, dict[str, str]]
LOCALE_META: dict[str, dict[str, Any]]
MESSAGES, LOCALE_META = _load_locale_catalogs()


def unreviewed_locales() -> list[str]:
    """Return locale codes whose _meta.reviewed flag is not True."""
    return [
        code for code in SUPPORTED_LOCALES if not bool(LOCALE_META.get(code, {}).get("reviewed"))
    ]


def log_unreviewed_locales() -> list[str]:
    """Emit a startup INFO log summarizing locales awaiting native-speaker review."""
    pending = unreviewed_locales()
    if pending:
        logger.info(
            "Loaded %d locale(s); %d awaiting native review: %s",
            len(SUPPORTED_LOCALES),
            len(pending),
            ", ".join(pending),
        )
    return pending


def resolve_locale(*candidates: str | None) -> str:
    for cand in candidates:
        if not cand:
            continue
        norm = cand.strip().replace("_", "-")
        if norm in SUPPORTED_LOCALES:
            return norm
        lower = norm.lower()
        for supported in SUPPORTED_LOCALES:
            if lower == supported.lower() or lower.startswith(supported.split("-", 1)[0]):
                return supported
    return "en"


def translate(key: str, *, locale: str = "en", **kwargs: object) -> str:
    loc = resolve_locale(locale)
    en_map = MESSAGES.get("en", {})
    template = MESSAGES.get(loc, en_map).get(key) or en_map.get(key, key)
    if kwargs:
        try:
            return template.format(**kwargs)
        except Exception:
            return template
    return template


async def resolve_user_locale(bot: Any, user_id: int, guild_locale: str = "") -> str:
    """Resolve a user's personal locale with the guild locale as fallback."""
    repo = getattr(bot, "user_prefs_repo", None)
    if repo is None:
        return resolve_locale(guild_locale)
    try:
        prefs = await repo.get_preferences(user_id)
    except Exception:
        return resolve_locale(guild_locale)
    return resolve_locale(getattr(prefs, "locale", ""), guild_locale)


async def resolve_interaction_locale(bot: Any, interaction: Any, guild_locale: str = "") -> str:
    """Resolve locale for a Discord interaction (user pref > guild locale > 'en')."""
    loc_hint = guild_locale
    if not loc_hint:
        guild = getattr(interaction, "guild", None)
        if guild is not None:
            settings_repo = getattr(bot, "settings_repo", None)
            if settings_repo is not None:
                try:
                    settings = await settings_repo.get_settings(guild.id)
                    loc_hint = str(getattr(settings, "locale", "") or "")
                except Exception:
                    loc_hint = ""
    user = getattr(interaction, "user", None)
    uid = getattr(user, "id", None)
    if isinstance(uid, int):
        return await resolve_user_locale(bot, uid, loc_hint)
    return resolve_locale(loc_hint)
