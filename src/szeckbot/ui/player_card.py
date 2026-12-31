"""Sleek Discord Components V2 Now-Playing card, More menu, Effects picker/modals & Session recap."""

from __future__ import annotations

import contextlib
import io
import time
from collections import OrderedDict
from typing import TYPE_CHECKING, Any

import discord

from szeckbot.audio.filters import FILTER_PRESETS
from szeckbot.audio.queue import LoopMode
from szeckbot.audio.state import PlayerState
from szeckbot.db.models import GuildSettings
from szeckbot.db.repositories import TrackInput
from szeckbot.i18n import resolve_interaction_locale, translate
from szeckbot.providers.models import LyricsResult
from szeckbot.ui.assets import get_ui_emojis
from szeckbot.ui.embeds import (
    build_queue_embed,
    error_embed,
    info_embed,
    success_embed,
)
from szeckbot.ui.views import QueuePaginationView
from szeckbot.utils.formatting import (
    escape_discord_md,
    format_compact_duration,
    format_sleek_progress_bar,
    parse_seek_timestamp,
)
from szeckbot.utils.permissions import (
    can_control_track,
    ensure_same_voice,
    is_dj_or_admin,
)

if TYPE_CHECKING:
    from szeckbot.audio.player import GuildPlayer
    from szeckbot.bot import Szeckbot

# Complete 27-preset catalog grouped into 4 sleek categories (matches FILTER_PRESETS 100%).
EFFECT_CATALOG: tuple[tuple[str, str, str, str], ...] = (
    # Core & Bass
    ("off", "Off (Clean)", "Disable all audio effects", "core"),
    ("bassboost", "Bass boost", "Punchy warm low-end boost", "core"),
    ("bassboost_high", "Heavy bass", "Sub-heavy club bass boost", "core"),
    ("treble", "Treble boost", "Bright sparkling high frequencies", "core"),
    ("loudnorm", "Loudness norm", "EBU R128 balanced volume", "core"),
    ("compressor", "Compressor", "Smooth even dynamic range", "core"),
    ("soft", "Soft / warm", "Gentle smooth easy listening", "core"),
    # Tempo & Mood
    ("slowed_reverb", "Slowed + reverb", "Dreamy slowed tempo with hall reverb", "tempo"),
    ("nightcore", "Nightcore", "Faster tempo with higher pitch", "tempo"),
    ("daycore", "Daycore", "Relaxed slower tempo and lower pitch", "tempo"),
    ("vaporwave", "Vaporwave", "Lo-fi slowed stereo aesthetic", "tempo"),
    ("chipmunk", "Chipmunk", "Playful high-pitched vocals", "tempo"),
    ("lofi", "Lo-fi radio", "Warm vintage filtered texture", "tempo"),
    ("party", "Party mode", "Energetic punch + wide stereo", "tempo"),
    # Space & Voice
    ("8d", "8D audio", "Rotating spatial surround pan", "space"),
    ("vocal_boost", "Vocal boost", "Crisp forward lead vocals", "space"),
    ("karaoke", "Karaoke", "Reduce center-panned vocals", "space"),
    ("echo", "Concert echo", "Spacious stereo hall echo", "space"),
    ("wide", "Stereo wide", "Expanded soundstage width", "space"),
    ("mono", "Mono mode", "Centered dual-mono mixdown", "space"),
    ("tremolo", "Tremolo", "Rhythmic volume pulsing", "space"),
    ("vibrato", "Vibrato", "Subtle pitch modulation", "space"),
    # Genre EQ
    ("electronic", "Electronic punch", "Tight highs and deep lows", "eq"),
    ("pop", "Pop EQ", "Crisp modern pop curve", "eq"),
    ("rock", "Rock EQ", "Punchy guitars and drums", "eq"),
    ("jazz", "Jazz EQ", "Warm acoustic midrange", "eq"),
    ("classical", "Classical EQ", "Natural orchestral clarity", "eq"),
)

EFFECT_CATEGORY_LABELS: dict[str, str] = {
    "core": "Core & Bass",
    "tempo": "Tempo & Mood",
    "space": "Space & Voice",
    "eq": "Genre EQ",
}

# Discord Select allows at most 25 options per single Select menu.
# The full 27-preset catalog is exposed with zero omissions via EffectsPickerView.
EFFECT_MODAL_OPTIONS: tuple[tuple[str, str, str], ...] = tuple(
    (key, label, desc) for key, label, desc, _ in EFFECT_CATALOG[:25]
)

ALL_EFFECT_OPTIONS: tuple[tuple[str, str, str], ...] = tuple(
    (key, label, desc) for key, label, desc, _ in EFFECT_CATALOG
)

DEFAULT_ACCENT_COLOR = 0x6366F1
LIVE_ACCENT_COLOR = 0xF43F5E
_ACCENT_CACHE_MAX = 128
_ACCENT_CACHE: OrderedDict[str, int] = OrderedDict()

SLEEP_PRESET_OPTIONS: tuple[tuple[str, str, str], ...] = (
    ("off", "Off", "Cancel any active sleep timer"),
    ("track", "After current track", "Stop playback when this track ends"),
    ("15", "15 minutes", "Pause and stop in 15 minutes"),
    ("30", "30 minutes", "Pause and stop in 30 minutes"),
    ("45", "45 minutes", "Pause and stop in 45 minutes"),
    ("60", "60 minutes", "Pause and stop in 1 hour"),
    ("90", "90 minutes", "Pause and stop in 1 hour 30 minutes"),
    ("120", "120 minutes", "Pause and stop in 2 hours"),
)


def get_effect_presets_by_category(category: str) -> list[tuple[str, str, str]]:
    """Return (key, label, description) tuples for a preset category."""
    return [(k, lbl, desc) for k, lbl, desc, cat in EFFECT_CATALOG if cat == category]


def supports_components_v2() -> bool:
    """Return True if the installed discord.py supports Components V2 LayoutView."""
    return all(
        hasattr(discord.ui, attr)
        for attr in ("LayoutView", "Container", "Section", "TextDisplay", "ActionRow", "Thumbnail")
    )


def supports_modal_select() -> bool:
    """Return True if the installed discord.py supports Label + Select inside Modals."""
    return hasattr(discord.ui, "Label") and hasattr(discord.ui, "Select")


def _sanitize_text(text: str, *, max_len: int = 96) -> str:
    """Strip newlines, neutralize mass-mention pings, and clamp safely."""
    cleaned = " ".join((text or "").replace("\r", " ").replace("\n", " ").split())
    cleaned = cleaned.replace("@everyone", "@\u200beveryone").replace("@here", "@\u200bhere")
    if len(cleaned) > max_len:
        cleaned = cleaned[: max_len - 1].rstrip() + "…"
    return cleaned


def _escape_md_link(text: str, *, max_len: int = 96) -> str:
    return escape_discord_md(text, fallback="Untitled Track", max_len=max_len)


def _format_title_link(title: str, url: str) -> str:
    safe_title = _escape_md_link(title.strip() or "Untitled Track", max_len=92)
    if url.startswith(("http://", "https://")):
        return f"[{safe_title}]({url})"
    return safe_title


def _format_requester(requester_id: int, requester_name: str) -> str:
    if requester_id > 0:
        return f"<@{requester_id}>"
    return _sanitize_text(requester_name or "Auto-DJ", max_len=40)


def dominant_accent_from_image_bytes(raw: bytes) -> int | None:
    """Extract a readable vibrant accent RGB int from album-art bytes using 32x32 sampling."""
    if not raw or len(raw) > 8_000_000:
        return None
    try:
        from PIL import Image

        with Image.open(io.BytesIO(raw)) as img:
            rgb = img.convert("RGB").resize((32, 32))
            flatten = getattr(rgb, "get_flattened_data", None)
            raw_data: Any = flatten() if callable(flatten) else rgb.getdata()
            pixels: list[tuple[int, int, int]] = list(raw_data)
    except Exception:
        return None

    best_score = -1.0
    best_rgb: tuple[int, int, int] | None = None
    total_r = total_g = total_b = count = 0
    for r, g, b in pixels:
        mx = max(r, g, b)
        mn = min(r, g, b)
        sat = 0.0 if mx == 0 else (mx - mn) / mx
        lum = (0.299 * r + 0.587 * g + 0.114 * b) / 255.0
        if 0.18 <= lum <= 0.88:
            total_r += r
            total_g += g
            total_b += b
            count += 1
            score = sat * (1.0 - abs(lum - 0.52))
            if score > best_score and sat >= 0.22:
                best_score = score
                best_rgb = (r, g, b)

    if best_rgb is None:
        if count == 0:
            return DEFAULT_ACCENT_COLOR
        best_rgb = (total_r // count, total_g // count, total_b // count)

    r, g, b = best_rgb
    return (max(0, min(255, r)) << 16) | (max(0, min(255, g)) << 8) | max(0, min(255, b))


def cache_accent_color(url: str, color_value: int) -> None:
    """Store an extracted dominant accent color in a bounded LRU cache."""
    if not url:
        return
    if url in _ACCENT_CACHE:
        _ACCENT_CACHE.move_to_end(url)
    _ACCENT_CACHE[url] = color_value
    while len(_ACCENT_CACHE) > _ACCENT_CACHE_MAX:
        _ACCENT_CACHE.popitem(last=False)


def get_cached_accent_color(url: str | None, *, is_live: bool = False) -> int:
    if is_live:
        return LIVE_ACCENT_COLOR
    if url and url in _ACCENT_CACHE:
        _ACCENT_CACHE.move_to_end(url)
        return _ACCENT_CACHE[url]
    return DEFAULT_ACCENT_COLOR


_ACCENT_INFLIGHT: set[str] = set()


async def populate_accent_color(
    session: Any,
    url: str | None,
    *,
    max_bytes: int = 1_500_000,
    timeout_seconds: float = 4.0,
) -> int | None:
    """Fetch album art via SSRF-safe HTTP, extract dominant accent RGB, and cache it."""
    if not url or not url.startswith(("http://", "https://")):
        return None
    if url in _ACCENT_CACHE or url in _ACCENT_INFLIGHT or session is None:
        return _ACCENT_CACHE.get(url)
    _ACCENT_INFLIGHT.add(url)
    try:
        from szeckbot.security.ssrf import safe_fetch_bytes

        status, headers, body = await safe_fetch_bytes(
            session,
            url,
            timeout_seconds=timeout_seconds,
            max_bytes=max_bytes,
        )
        if status != 200 or not body:
            return None
        ct = str(headers.get("Content-Type") or "").lower()
        if ct and not ct.startswith("image/"):
            return None
        import asyncio

        color = await asyncio.to_thread(dominant_accent_from_image_bytes, body)
        if color is not None:
            cache_accent_color(url, color)
        return color
    except Exception:
        return None
    finally:
        _ACCENT_INFLIGHT.discard(url)


def format_inline_lyrics_snippet(
    result: LyricsResult | None,
    position_seconds: float,
    *,
    is_paused: bool = False,
    offset_seconds: float = 0.0,
    max_lines: int = 4,
) -> str | None:
    """Format a sleek 4-line lyric preview rendered directly inside the player card."""
    if result is None:
        return None
    if result.synced_lyrics:
        lines = [line for line in result.synced_lyrics if line.text.strip()]
        if not lines:
            return None
        effective_pos = max(0.0, position_seconds + offset_seconds)
        active_idx = 0
        for idx, line in enumerate(lines):
            if line.timestamp_seconds <= effective_pos + 0.4:
                active_idx = idx
            else:
                break
        half_before = 1
        start = max(0, active_idx - half_before)
        if start + max_lines > len(lines):
            start = max(0, len(lines) - max_lines)
        window = lines[start : start + max_lines]
        rendered: list[str] = []
        for offset, line in enumerate(window):
            abs_idx = start + offset
            text = _sanitize_text(line.text, max_len=92)
            if not is_paused and abs_idx == active_idx:
                rendered.append(f"**{text}**")
            else:
                rendered.append(f"-# {text}")
        return "\n".join(rendered)

    if result.plain_lyrics:
        plain = [
            _sanitize_text(ln, max_len=92) for ln in result.plain_lyrics.splitlines() if ln.strip()
        ]
        if not plain:
            return None
        return "\n".join(f"-# {ln}" for ln in plain[:max_lines])
    return None


def _build_status_line(
    player: GuildPlayer,
    settings: GuildSettings | None = None,
    *,
    app_id: int | None = None,
) -> str:
    """Keep status ultra-minimal: state + optional source badge + active non-default tweaks."""
    del settings
    emojis = get_ui_emojis(app_id)
    parts: list[str] = []
    if player.state == PlayerState.PAUSED:
        parts.append("Paused")
    elif player.state == PlayerState.PLAYING:
        if player.current and player.current.metadata.is_live:
            parts.append(f"{emojis.live_dot} Live")
        else:
            prefix = f"{emojis.eq_live} " if emojis._loaded else ""
            parts.append(f"{prefix}Playing")
    else:
        parts.append("Idle")

    if player.current is not None:
        badge = emojis.source_badge(player.current.metadata.provider)
        if badge:
            parts.append(badge)

    if player.filter_profile.is_active:
        parts.append(player.filter_profile.label)
    if player.loop_mode == LoopMode.TRACK:
        parts.append("Repeat: Track")
    elif player.loop_mode == LoopMode.QUEUE:
        parts.append("Repeat: Queue")
    if player.autoplay:
        parts.append("Auto-DJ")
    if player.sleep_after_current:
        parts.append("Sleep after track")
    elif player.sleep_deadline is not None:
        rem = max(0, int(player.sleep_deadline - time.monotonic()))
        parts.append(f"Sleep {format_compact_duration(rem)}")
    if len(player.queue) > 0:
        q_count = len(player.queue)
        parts.append(f"{q_count} up next")
    if player.active_backend == "lavalink":
        parts.append("LL·Bridge" if getattr(player, "_lavalink_used_http_bridge", False) else "LL")
    return "-# " + "  ·  ".join(parts)


async def _guard_same_voice(interaction: discord.Interaction) -> tuple[discord.Member, int] | None:
    vc = await ensure_same_voice(interaction, require_bot_connected=True)
    if vc is None or interaction.guild is None or not isinstance(interaction.user, discord.Member):
        return None
    return interaction.user, interaction.guild.id


def _resolve_player(bot: Szeckbot, interaction: discord.Interaction, guild_id: int) -> GuildPlayer:
    if interaction.guild is not None:
        return bot.players.for_interaction(interaction)
    return bot.players.get(guild_id)


def _create_action_button(
    *,
    label: str | None = None,
    emoji: str | None = None,
    style: discord.ButtonStyle = discord.ButtonStyle.secondary,
    custom_id: str | None = None,
    disabled: bool = False,
    handler: Any,
) -> discord.ui.Button[Any]:
    class _BoundButton(discord.ui.Button[Any]):
        async def callback(self, interaction: discord.Interaction) -> None:
            await handler(interaction)

    return _BoundButton(
        label=label,
        emoji=emoji,
        style=style,
        custom_id=custom_id,
        disabled=disabled,
    )


def _create_action_select(
    *,
    placeholder: str,
    options: list[discord.SelectOption],
    custom_id: str | None = None,
    disabled: bool = False,
    handler: Any,
) -> discord.ui.Select[Any]:
    class _BoundSelect(discord.ui.Select[Any]):
        async def callback(self, interaction: discord.Interaction) -> None:
            await handler(interaction, self.values)

    kwargs: dict[str, Any] = {
        "placeholder": placeholder,
        "options": options,
        "min_values": 1,
        "max_values": 1,
        "disabled": disabled,
    }
    if custom_id is not None:
        kwargs["custom_id"] = custom_id
    return _BoundSelect(**kwargs)


def _container_with_accent(items: list[Any], accent_int: int | None = None) -> Any:
    if accent_int is not None:
        with contextlib.suppress(TypeError):
            return discord.ui.Container(*items, accent_colour=discord.Colour(accent_int))
    return discord.ui.Container(*items)


class EffectsModal(discord.ui.Modal):
    """Sleek Effects selector modal matching Discord's native Label + Select design."""

    def __init__(self, bot: Szeckbot, guild_id: int, *, bot_index: int = 0) -> None:
        super().__init__(title="Effects", timeout=120)
        self.bot = bot
        self.guild_id = guild_id
        self.bot_index = bot_index
        player = bot.players.get(guild_id, bot_index=bot_index)
        active_key = player.filter_profile.key

        options = [
            discord.SelectOption(
                label=label,
                value=key,
                description=desc,
                default=(key == active_key),
            )
            for key, label, desc in EFFECT_MODAL_OPTIONS
        ]
        if not any(o.default for o in options):
            options[0].default = True

        self._use_label_select = supports_modal_select()
        self._select: Any = None
        self._fallback_input: discord.ui.TextInput[Any] | None = None

        if self._use_label_select:
            select: discord.ui.Select[Any] = discord.ui.Select(
                custom_id="szeckbot:effects:select",
                placeholder="Choose an audio effect...",
                min_values=1,
                max_values=1,
                options=options,
            )
            self._select = select
            label_cls = discord.ui.Label
            self.add_item(label_cls(text="Effects (25 quick presets)", component=select))
        else:
            txt: discord.ui.TextInput[Any] = discord.ui.TextInput(
                label="Effect preset name (all 27 supported)",
                placeholder="e.g. slowed_reverb, compressor, mono, off",
                default=active_key,
                max_length=40,
            )
            self._fallback_input = txt
            self.add_item(txt)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        loc = await resolve_interaction_locale(self.bot, interaction)
        guarded = await _guard_same_voice(interaction)
        if guarded is None:
            return
        member, guild_id = guarded
        player = self.bot.players.get(guild_id, bot_index=self.bot_index)
        settings = await self.bot.settings_repo.get_settings(guild_id)
        if not can_control_track(member, player, settings):
            await interaction.response.send_message(
                embed=error_embed(
                    translate("permission_required", locale=loc),
                    translate("ui_only_a_dj_or_track_e90c6d", locale=loc),
                ),
                ephemeral=True,
            )
            return

        if self._use_label_select and self._select is not None:
            values = getattr(self._select, "values", []) or ["off"]
            chosen_key = str(values[0]).strip().lower()
        else:
            raw = self._fallback_input.value if self._fallback_input is not None else "off"
            chosen_key = raw.strip().lower().replace(" ", "_").replace("+", "_")

        profile = FILTER_PRESETS.get(chosen_key)
        if profile is None:
            await interaction.response.send_message(
                embed=error_embed(
                    translate("ui_unknown_effect_c74a2a", locale=loc),
                    translate("ui_no_audio_effect_named_1773bc", locale=loc, chosen_key=chosen_key),
                ),
                ephemeral=True,
            )
            return

        await interaction.response.defer(ephemeral=True)
        await player.apply_filter(profile)
        await self.bot.refresh_now_playing_panel(guild_id, bot_index=self.bot_index)
        msg = (
            f"Applied **{profile.label}**."
            if profile.is_active
            else "Cleared all audio effects (**Off**)."
        )
        await interaction.followup.send(
            embed=success_embed(translate("ui_effects_updated_698b55", locale=loc), msg),
            ephemeral=True,
        )


class VolumeModal(discord.ui.Modal):
    """Compact modal for setting exact guild playback volume (0-200%)."""

    def __init__(self, bot: Szeckbot, guild_id: int, *, bot_index: int = 0) -> None:
        super().__init__(title="Volume", timeout=90)
        self.bot = bot
        self.guild_id = guild_id
        self.bot_index = bot_index
        current_vol = bot.players.get(guild_id, bot_index=bot_index).volume
        self.volume_input: discord.ui.TextInput[Any] = discord.ui.TextInput(
            label="Playback volume (0-200%)",
            default=str(current_vol),
            placeholder="80",
            min_length=1,
            max_length=3,
        )
        self.add_item(self.volume_input)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        loc = await resolve_interaction_locale(self.bot, interaction)
        guarded = await _guard_same_voice(interaction)
        if guarded is None:
            return
        member, guild_id = guarded
        player = self.bot.players.get(guild_id, bot_index=self.bot_index)
        settings = await self.bot.settings_repo.get_settings(guild_id)
        if not can_control_track(member, player, settings):
            await interaction.response.send_message(
                embed=error_embed(
                    translate("permission_required", locale=loc),
                    translate("ui_only_a_dj_or_track_b7ba56", locale=loc),
                ),
                ephemeral=True,
            )
            return
        raw = self.volume_input.value.strip().rstrip("%")
        if not raw.isdigit():
            await interaction.response.send_message(
                embed=error_embed(
                    translate("ui_invalid_volume_31763a", locale=loc),
                    translate("volume_invalid", locale=loc),
                ),
                ephemeral=True,
            )
            return
        new_vol = max(0, min(200, int(raw)))
        await player.set_volume(new_vol)
        await self.bot.refresh_now_playing_panel(guild_id, bot_index=self.bot_index)
        await interaction.response.send_message(
            embed=success_embed(
                translate("play_volume_updated_cd9e3b", locale=loc),
                translate("ui_volume_set_to_d59906", locale=loc, new_vol=new_vol),
            ),
            ephemeral=True,
        )


class SeekModal(discord.ui.Modal):
    """Modal for precise seeking (`mm:ss`, `hh:mm:ss`, seconds, or `+15` / `-15`)."""

    def __init__(self, bot: Szeckbot, guild_id: int, *, bot_index: int = 0) -> None:
        super().__init__(title="Seek", timeout=90)
        self.bot = bot
        self.guild_id = guild_id
        self.bot_index = bot_index
        player = bot.players.get(guild_id, bot_index=bot_index)
        cur_pos = format_compact_duration(player.playback_position())
        self.timestamp_input: discord.ui.TextInput[Any] = discord.ui.TextInput(
            label="Timestamp or offset",
            placeholder="e.g. 1:30, 90, +15, -15",
            default=cur_pos,
            min_length=1,
            max_length=16,
        )
        self.add_item(self.timestamp_input)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        loc = await resolve_interaction_locale(self.bot, interaction)
        guarded = await _guard_same_voice(interaction)
        if guarded is None:
            return
        member, guild_id = guarded
        player = self.bot.players.get(guild_id, bot_index=self.bot_index)
        settings = await self.bot.settings_repo.get_settings(guild_id)
        if not can_control_track(member, player, settings):
            await interaction.response.send_message(
                embed=error_embed(
                    translate("permission_required", locale=loc),
                    translate("ui_only_a_dj_or_track_39e939", locale=loc),
                ),
                ephemeral=True,
            )
            return
        if player.current is None or player.current.metadata.is_live:
            await interaction.response.send_message(
                embed=error_embed(
                    translate("ui_cannot_seek_b2cd0d", locale=loc),
                    translate("seek_live_unavailable", locale=loc),
                ),
                ephemeral=True,
            )
            return
        try:
            target = parse_seek_timestamp(
                self.timestamp_input.value,
                player.playback_position(),
                player.current.metadata.duration,
            )
        except ValueError as exc:
            await interaction.response.send_message(
                embed=error_embed(translate("play_invalid_timestamp_fa9c02", locale=loc), str(exc)),
                ephemeral=True,
            )
            return
        await interaction.response.defer(ephemeral=True)
        await player.seek(target)
        await self.bot.refresh_now_playing_panel(guild_id, bot_index=self.bot_index)
        await interaction.followup.send(
            embed=success_embed(
                translate("play_seeked_3c9d1b", locale=loc),
                translate("ui_jumped_to_452c4c", locale=loc, v0=format_compact_duration(target)),
            ),
            ephemeral=True,
        )


class SleepTimerModal(discord.ui.Modal):
    """Modal for configuring a sleep timer via native Label + Select or text fallback."""

    def __init__(self, bot: Szeckbot, guild_id: int, *, bot_index: int = 0) -> None:
        super().__init__(title="Sleep Timer", timeout=90)
        self.bot = bot
        self.guild_id = guild_id
        self.bot_index = bot_index
        self._use_label_select = supports_modal_select()
        self._select: Any = None
        self._fallback_input: discord.ui.TextInput[Any] | None = None

        if self._use_label_select:
            options = [
                discord.SelectOption(label=lbl, value=val, description=desc)
                for val, lbl, desc in SLEEP_PRESET_OPTIONS
            ]
            select: discord.ui.Select[Any] = discord.ui.Select(
                custom_id="szeckbot:sleep:select",
                placeholder="Stop playback automatically...",
                min_values=1,
                max_values=1,
                options=options,
            )
            self._select = select
            self.add_item(discord.ui.Label(text="Sleep Timer", component=select))
        else:
            txt: discord.ui.TextInput[Any] = discord.ui.TextInput(
                label="Minutes (0 = off, 'track' = end of track)",
                placeholder="30",
                default="30",
                max_length=8,
            )
            self._fallback_input = txt
            self.add_item(txt)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        loc = await resolve_interaction_locale(self.bot, interaction)
        guarded = await _guard_same_voice(interaction)
        if guarded is None:
            return
        member, guild_id = guarded
        player = self.bot.players.get(guild_id, bot_index=self.bot_index)
        settings = await self.bot.settings_repo.get_settings(guild_id)
        if not can_control_track(member, player, settings):
            await interaction.response.send_message(
                embed=error_embed(
                    translate("permission_required", locale=loc),
                    translate("ui_only_a_dj_or_track_957702", locale=loc),
                ),
                ephemeral=True,
            )
            return

        if self._use_label_select and self._select is not None:
            choice = str((getattr(self._select, "values", []) or ["off"])[0]).strip().lower()
        else:
            choice = (
                (self._fallback_input.value if self._fallback_input is not None else "off")
                .strip()
                .lower()
            )

        if choice in {"off", "0", ""}:
            await player.set_sleep_timer(minutes=None, end_of_track=False)
            msg = "Sleep timer disabled."
        elif choice == "track":
            await player.set_sleep_timer(end_of_track=True)
            msg = "Playback will stop after the current track finishes."
        elif choice.isdigit():
            minutes = max(1, min(720, int(choice)))
            await player.set_sleep_timer(minutes=minutes)
            msg = f"Sleep timer set for **{minutes} minutes**."
        else:
            await interaction.response.send_message(
                embed=error_embed(
                    translate("ui_invalid_timer_0ffb77", locale=loc),
                    translate("ui_choose_a_preset_or_enter_351c93", locale=loc),
                ),
                ephemeral=True,
            )
            return

        await self.bot.refresh_now_playing_panel(guild_id, bot_index=self.bot_index)
        await interaction.response.send_message(
            embed=success_embed(translate("ui_sleep_timer_updated_702a93", locale=loc), msg),
            ephemeral=True,
        )


if supports_components_v2():

    class EffectsPickerView(discord.ui.LayoutView):
        """Grouped Components V2 Effects browser exposing all 27 presets (zero omissions)."""

        def __init__(
            self,
            bot: Szeckbot,
            guild_id: int,
            *,
            category: str = "core",
            bot_index: int = 0,
        ) -> None:
            super().__init__(timeout=120)
            self.bot = bot
            self.guild_id = guild_id
            self.bot_index = bot_index
            self.category = category if category in EFFECT_CATEGORY_LABELS else "core"
            self._build()

        def _build(self) -> None:
            self.clear_items()
            player = self.bot.players.get(self.guild_id, bot_index=self.bot_index)
            active_key = player.filter_profile.key
            active_label = player.filter_profile.label
            cat_label = EFFECT_CATEGORY_LABELS[self.category]

            tab_buttons = [
                _create_action_button(
                    label=label,
                    style=(
                        discord.ButtonStyle.primary
                        if key == self.category
                        else discord.ButtonStyle.secondary
                    ),
                    handler=self._make_tab_handler(key),
                )
                for key, label in EFFECT_CATEGORY_LABELS.items()
            ]
            tab_buttons.append(
                _create_action_button(
                    label="Reset",
                    style=discord.ButtonStyle.danger,
                    disabled=not player.filter_profile.is_active,
                    handler=self._on_reset,
                )
            )

            presets = get_effect_presets_by_category(self.category)
            options = [
                discord.SelectOption(
                    label=label,
                    value=key,
                    description=desc,
                    default=(key == active_key),
                )
                for key, label, desc in presets
            ]
            select = _create_action_select(
                placeholder=f"Select from {cat_label}...",
                options=options,
                custom_id=f"szeckbot:fxcat:{self.category}",
                handler=self._on_select_preset,
            )

            header = (
                f"### Audio Effects  ·  {cat_label}\n"
                f"-# Active: **{active_label}**  ·  All {len(EFFECT_CATALOG)} presets available across 4 tabs."
            )
            children: list[Any] = [
                discord.ui.TextDisplay(header),
                discord.ui.ActionRow(*tab_buttons),
                discord.ui.ActionRow(select),
            ]
            self.add_item(_container_with_accent(children, DEFAULT_ACCENT_COLOR))

        def _make_tab_handler(self, cat_key: str) -> Any:
            async def _switch(interaction: discord.Interaction) -> None:
                self.category = cat_key
                self._build()
                await interaction.response.edit_message(view=self)

            return _switch

        async def _on_reset(self, interaction: discord.Interaction) -> None:
            await self._apply_key(interaction, "off")

        async def _on_select_preset(
            self, interaction: discord.Interaction, values: list[str]
        ) -> None:
            if not values:
                return
            await self._apply_key(interaction, values[0])

        async def _apply_key(self, interaction: discord.Interaction, chosen_key: str) -> None:
            loc = await resolve_interaction_locale(self.bot, interaction)
            guarded = await _guard_same_voice(interaction)
            if guarded is None:
                return
            member, guild_id = guarded
            player = self.bot.players.get(guild_id, bot_index=self.bot_index)
            settings = await self.bot.settings_repo.get_settings(guild_id)
            if not can_control_track(member, player, settings):
                await interaction.response.send_message(
                    embed=error_embed(
                        translate("permission_required", locale=loc),
                        translate("ui_only_a_dj_or_track_e90c6d", locale=loc),
                    ),
                    ephemeral=True,
                )
                return
            profile = FILTER_PRESETS.get(chosen_key)
            if profile is None:
                await interaction.response.send_message(
                    embed=error_embed(
                        translate("ui_unknown_effect_c74a2a", locale=loc),
                        translate(
                            "ui_no_audio_effect_named_1773bc", locale=loc, chosen_key=chosen_key
                        ),
                    ),
                    ephemeral=True,
                )
                return
            await interaction.response.defer(ephemeral=True)
            await player.apply_filter(profile)
            await self.bot.refresh_now_playing_panel(guild_id, bot_index=self.bot_index)
            self._build()
            with contextlib.suppress(Exception):
                await interaction.edit_original_response(view=self)

    class SessionRecapView(discord.ui.LayoutView):
        """Clean non-dead-button card displayed when a playback session ends or stops."""

        def __init__(
            self,
            bot: Szeckbot,
            *,
            tracks_played: int = 0,
            last_title: str | None = None,
            reason: str = "Session ended",
            entries: list[dict[str, Any]] | None = None,
            skipped_count: int = 0,
            listener_count: int = 0,
            duration_seconds: int = 0,
        ) -> None:
            super().__init__(timeout=None)
            self.bot = bot
            app_id = getattr(bot, "application_id", None)
            emojis = get_ui_emojis(app_id)
            safe_last = _sanitize_text(last_title, max_len=80) if last_title else None
            stat_parts = [f"Played: **{tracks_played}**"]
            if skipped_count > 0:
                stat_parts.append(f"Skipped: **{skipped_count}**")
            if listener_count > 0:
                stat_parts.append(f"Listeners: **{listener_count}**")
            if duration_seconds > 0:
                stat_parts.append(f"Duration: **{format_compact_duration(duration_seconds)}**")
            lines = [
                f"### {emojis.info} {reason}",
                "-# " + "  ·  ".join(stat_parts),
            ]
            if entries:
                lines.append("")
                tail = entries[-10:]
                start_num = max(1, len(entries) - len(tail) + 1)
                for offset, item in enumerate(tail):
                    num = start_num + offset
                    title = _sanitize_text(str(item.get("title") or "Unknown"), max_len=48)
                    status = str(item.get("status") or "played")
                    badge = " *(skipped)*" if status == "skipped" else ""
                    dur = format_compact_duration(item.get("duration"))
                    lines.append(f"- `{num:02d}` **{title}** · `{dur}`{badge}")
                if len(entries) > len(tail):
                    lines.append(f"-# *...and {len(entries) - len(tail)} earlier track(s).*")
            elif safe_last:
                lines.append(f"-# Last track: **{safe_last}**")
            lines.append("-# Use `/play` anytime to start a new session.")
            self.add_item(
                _container_with_accent(
                    [discord.ui.TextDisplay("\n".join(lines))],
                    0x475569,
                )
            )

    class NowPlayingCardView(discord.ui.LayoutView):
        """Ultra-clean Discord Components V2 Now-Playing player card."""

        def __init__(
            self,
            bot: Szeckbot,
            player: GuildPlayer | None = None,
            settings: GuildSettings | None = None,
            *,
            is_favorited: bool = False,
        ) -> None:
            super().__init__(timeout=None)
            self.bot = bot
            self.is_favorited = is_favorited
            self._build_layout(player, settings, is_favorited=is_favorited)

        def _build_layout(
            self,
            player: GuildPlayer | None,
            settings: GuildSettings | None,
            *,
            is_favorited: bool = False,
        ) -> None:
            self.clear_items()
            app_id = getattr(self.bot, "application_id", None)
            emojis = get_ui_emojis(app_id)
            container_items: list[Any] = []

            has_track = player is not None and player.current is not None
            is_paused = player is not None and player.state == PlayerState.PAUSED
            is_playing = player is not None and player.state == PlayerState.PLAYING
            accent_int = DEFAULT_ACCENT_COLOR

            if player is not None and player.current is not None:
                cur = player.current
                meta = cur.metadata
                accent_int = get_cached_accent_color(meta.thumbnail_url, is_live=meta.is_live)
                fav_mark = f"  {emojis.favorite_filled}" if is_favorited else ""
                safe_artist = _sanitize_text(meta.artist or "Unknown Artist", max_len=72)
                header_md = (
                    f"### {_format_title_link(meta.title, meta.webpage_url)}{fav_mark}\n"
                    f"**{safe_artist}**\n"
                    f"-# Added by {_format_requester(cur.requester_id, cur.requester_name)}"
                )

                lyrics_snippet = None
                if getattr(player, "inline_lyrics_enabled", False):
                    cached_lyrics = getattr(player, "inline_lyrics_result", None)
                    lyrics_snippet = format_inline_lyrics_snippet(
                        cached_lyrics,
                        player.playback_position(),
                        is_paused=is_paused,
                    )

                body_md = f"{header_md}\n\n{lyrics_snippet}" if lyrics_snippet else header_md

                if meta.thumbnail_url:
                    container_items.append(
                        discord.ui.Section(
                            discord.ui.TextDisplay(body_md),
                            accessory=discord.ui.Thumbnail(media=meta.thumbnail_url),
                        )
                    )
                else:
                    container_items.append(discord.ui.TextDisplay(body_md))

                progress_md = format_sleek_progress_bar(
                    player.playback_position(),
                    None if meta.is_live else meta.duration,
                    width=13,
                    custom_emojis=emojis.as_progress_map(live=meta.is_live),
                )
                container_items.append(discord.ui.TextDisplay(progress_md))
                container_items.append(
                    discord.ui.TextDisplay(_build_status_line(player, settings, app_id=app_id))
                )
            else:
                container_items.append(
                    discord.ui.TextDisplay(
                        "### Nothing playing\n"
                        "-# Use `/play` or type a song name or link here to start listening."
                    )
                )

            # Single sleek 5-button transport row (Shuffle · Prev · Play/Pause · Next · More)
            shuffle_disabled = player is not None and len(player.queue) < 2
            prev_disabled = player is not None and (not has_track or len(player.queue.history) == 0)
            skip_disabled = player is not None and not has_track
            toggle_disabled = player is not None and not (is_playing or is_paused)
            toggle_emoji = emojis.pause if is_playing else emojis.play
            toggle_style = (
                discord.ButtonStyle.primary
                if (is_playing or is_paused or player is None)
                else discord.ButtonStyle.secondary
            )

            action_row = discord.ui.ActionRow(
                _create_action_button(
                    emoji=emojis.shuffle,
                    style=discord.ButtonStyle.secondary,
                    custom_id="szeckbot:cv2:shuffle",
                    disabled=shuffle_disabled,
                    handler=self._on_shuffle,
                ),
                _create_action_button(
                    emoji=emojis.prev,
                    style=discord.ButtonStyle.secondary,
                    custom_id="szeckbot:cv2:prev",
                    disabled=prev_disabled,
                    handler=self._on_prev,
                ),
                _create_action_button(
                    emoji=toggle_emoji,
                    style=toggle_style,
                    custom_id="szeckbot:cv2:pause_resume",
                    disabled=toggle_disabled,
                    handler=self._on_pause_resume,
                ),
                _create_action_button(
                    emoji=emojis.next,
                    style=discord.ButtonStyle.secondary,
                    custom_id="szeckbot:cv2:skip",
                    disabled=skip_disabled,
                    handler=self._on_skip,
                ),
                _create_action_button(
                    emoji=emojis.more,
                    style=discord.ButtonStyle.secondary,
                    custom_id="szeckbot:cv2:more",
                    disabled=False,
                    handler=self._on_more,
                ),
            )
            container_items.append(action_row)
            self.add_item(_container_with_accent(container_items, accent_int))

        async def _on_shuffle(self, interaction: discord.Interaction) -> None:
            loc = await resolve_interaction_locale(self.bot, interaction)
            guarded = await _guard_same_voice(interaction)
            if guarded is None:
                return
            member, guild_id = guarded
            player = _resolve_player(self.bot, interaction, guild_id)
            settings = await self.bot.settings_repo.get_settings(guild_id)
            if not is_dj_or_admin(member, settings) and not can_control_track(
                member, player, settings
            ):
                await interaction.response.send_message(
                    embed=error_embed(
                        translate("permission_required", locale=loc),
                        translate("ui_dj_role_required_to_shuffle_9cefe2", locale=loc),
                    ),
                    ephemeral=True,
                )
                return
            async with player.lock:
                if len(player.queue) < 2:
                    await interaction.response.send_message(
                        embed=error_embed(
                            translate("queu_nothing_to_shuffle_5bed0a", locale=loc),
                            translate("ui_need_at_least_2_queued_92368b", locale=loc),
                        ),
                        ephemeral=True,
                    )
                    return
                player.queue.shuffle()
                player.schedule_preresolve()
            await self.bot.refresh_now_playing_panel(guild_id, bot_index=player.bot_index)
            await interaction.response.send_message(
                embed=success_embed(
                    translate("queu_queue_shuffled_e7fa85", locale=loc),
                    translate("ui_shuffled_tracks_816396", locale=loc, v0=len(player.queue)),
                ),
                ephemeral=True,
            )

        async def _on_prev(self, interaction: discord.Interaction) -> None:
            loc = await resolve_interaction_locale(self.bot, interaction)
            guarded = await _guard_same_voice(interaction)
            if guarded is None:
                return
            member, guild_id = guarded
            player = _resolve_player(self.bot, interaction, guild_id)
            settings = await self.bot.settings_repo.get_settings(guild_id)
            if not can_control_track(member, player, settings):
                await interaction.response.send_message(
                    embed=error_embed(
                        translate("permission_required", locale=loc),
                        translate("ui_only_a_dj_or_requester_801e04", locale=loc),
                    ),
                    ephemeral=True,
                )
                return
            await interaction.response.defer()
            prev = await player.previous()
            if prev is None:
                await interaction.followup.send(
                    embed=error_embed(
                        translate("ui_no_history_2dd054", locale=loc),
                        translate("no_history", locale=loc),
                    ),
                    ephemeral=True,
                )
                return
            await interaction.followup.send(
                embed=success_embed(
                    translate("play_playing_previous_dd08e1", locale=loc),
                    translate("ui_played_8a33e4", locale=loc, v0=prev.metadata.title),
                ),
                ephemeral=True,
            )

        async def _on_pause_resume(self, interaction: discord.Interaction) -> None:
            loc = await resolve_interaction_locale(self.bot, interaction)
            guarded = await _guard_same_voice(interaction)
            if guarded is None:
                return
            member, guild_id = guarded
            player = _resolve_player(self.bot, interaction, guild_id)
            settings = await self.bot.settings_repo.get_settings(guild_id)
            if not can_control_track(member, player, settings):
                await interaction.response.send_message(
                    embed=error_embed(
                        translate("permission_required", locale=loc),
                        translate("ui_only_a_dj_or_the_59e34f", locale=loc),
                    ),
                    ephemeral=True,
                )
                return

            if player.state == PlayerState.PLAYING:
                changed = await player.pause()
                if not changed:
                    await interaction.response.send_message(
                        embed=error_embed(
                            translate("play_not_playing_d5496a", locale=loc),
                            translate("ui_could_not_pause_right_now_467523", locale=loc),
                        ),
                        ephemeral=True,
                    )
                    return
            elif player.state == PlayerState.PAUSED:
                changed = await player.resume()
                if not changed:
                    await interaction.response.send_message(
                        embed=error_embed(
                            translate("play_not_paused_943a34", locale=loc),
                            translate("ui_could_not_resume_right_now_b2e4c0", locale=loc),
                        ),
                        ephemeral=True,
                    )
                    return
            else:
                await interaction.response.send_message(
                    embed=error_embed(
                        translate("disc_idle_cc1ebd", locale=loc), translate("idle", locale=loc)
                    ),
                    ephemeral=True,
                )
                return

            updated_view = NowPlayingCardView(
                self.bot, player, settings, is_favorited=self.is_favorited
            )
            await interaction.response.edit_message(view=updated_view)

        async def _on_skip(self, interaction: discord.Interaction) -> None:
            loc = await resolve_interaction_locale(self.bot, interaction)
            guarded = await _guard_same_voice(interaction)
            if guarded is None:
                return
            member, guild_id = guarded
            player = _resolve_player(self.bot, interaction, guild_id)
            settings = await self.bot.settings_repo.get_settings(guild_id)
            if player.current is None:
                await interaction.response.send_message(
                    embed=error_embed(
                        translate("disc_idle_cc1ebd", locale=loc),
                        translate("ui_nothing_is_playing_to_skip_4f0b6b", locale=loc),
                    ),
                    ephemeral=True,
                )
                return
            if can_control_track(member, player, settings):
                await interaction.response.defer()
                skipped = await player.skip()
                title = skipped.metadata.title if skipped else "Track"
                await interaction.followup.send(
                    embed=info_embed(
                        translate("play_skipped_5a000a", locale=loc),
                        translate("skipped", locale=loc, title=title),
                    ),
                    ephemeral=True,
                )
                return
            vc = player.get_voice_client()
            vc_channel = getattr(vc, "channel", None) if vc is not None else None
            await interaction.response.defer(ephemeral=True)
            passed, votes, threshold, target = await player.vote_skip(
                member.id, vc_channel, settings.vote_skip_ratio
            )
            title = target.metadata.title if target else "Track"
            if passed:
                await interaction.followup.send(
                    embed=info_embed(
                        translate("play_vote_skip_passed_e652b0", locale=loc),
                        translate(
                            "ui_skipped_votes_cbaa50",
                            locale=loc,
                            title=title,
                            votes=votes,
                            threshold=threshold,
                        ),
                    ),
                    ephemeral=True,
                )
            else:
                await interaction.followup.send(
                    embed=info_embed(
                        translate("play_vote_skip_recorded_1b84c9", locale=loc),
                        translate(
                            "ui_votes_to_skip_d0bb26",
                            locale=loc,
                            votes=votes,
                            threshold=threshold,
                            v2=_sanitize_text(title, max_len=80),
                        ),
                    ),
                    ephemeral=True,
                )

        async def _on_more(self, interaction: discord.Interaction) -> None:
            if interaction.guild is None:
                return
            player = _resolve_player(self.bot, interaction, interaction.guild.id)
            settings = await self.bot.settings_repo.get_settings(interaction.guild.id)
            is_fav = False
            if player.current is not None and getattr(self.bot, "favorites_repo", None) is not None:
                with contextlib.suppress(Exception):
                    is_fav = await self.bot.favorites_repo.is_favorite(
                        interaction.user.id, player.current.metadata.webpage_url
                    )
            menu = MoreMenuView(
                self.bot,
                interaction.guild.id,
                settings=settings,
                bot_index=player.bot_index,
                is_favorited=is_fav,
            )
            await interaction.response.send_message(view=menu, ephemeral=True)

    class MoreMenuView(discord.ui.LayoutView):
        """Ephemeral sleek Components V2 action menu opened by the ••• button."""

        def __init__(
            self,
            bot: Szeckbot,
            guild_id: int,
            *,
            settings: GuildSettings,
            bot_index: int = 0,
            is_favorited: bool = False,
        ) -> None:
            super().__init__(timeout=120)
            self.bot = bot
            self.guild_id = guild_id
            self.bot_index = bot_index
            self.is_favorited = is_favorited
            self._build_menu(settings)

        def _build_menu(self, settings: GuildSettings) -> None:
            self.clear_items()
            app_id = getattr(self.bot, "application_id", None)
            emojis = get_ui_emojis(app_id)
            player = self.bot.players.get(self.guild_id, bot_index=self.bot_index)
            has_track = player.current is not None
            is_live = bool(player.current and player.current.metadata.is_live)
            can_seek = has_track and not is_live
            upcoming = player.queue.peek_next()
            next_sub = (
                f"Next: {_sanitize_text(upcoming.metadata.title, max_len=52)}"
                if upcoming is not None
                else (f"{len(player.queue)} queued" if len(player.queue) else "Queue is empty")
            )
            lyrics_on = bool(getattr(player, "inline_lyrics_enabled", False))
            loop_label = {
                LoopMode.OFF: "Off",
                LoopMode.TRACK: "Track",
                LoopMode.QUEUE: "Queue",
            }[player.loop_mode]
            automix_on = settings.crossfade_seconds > 0.0
            autodj_on = bool(player.autoplay)

            status_parts = [next_sub, f"Vol {player.volume}%", f"Repeat: {loop_label}"]
            if player.filter_profile.is_active:
                status_parts.append(player.filter_profile.label)
            header_sub = " · ".join(status_parts)

            seek_row = discord.ui.ActionRow(
                _create_action_button(
                    label="-10s",
                    emoji=emojis.rewind_10,
                    style=discord.ButtonStyle.secondary,
                    disabled=not can_seek,
                    handler=self._on_rewind_10,
                ),
                _create_action_button(
                    label="Seek…",
                    style=discord.ButtonStyle.secondary,
                    disabled=not can_seek,
                    handler=self._on_seek,
                ),
                _create_action_button(
                    label="+10s",
                    emoji=emojis.forward_10,
                    style=discord.ButtonStyle.secondary,
                    disabled=not can_seek,
                    handler=self._on_forward_10,
                ),
                _create_action_button(
                    label="Sleep",
                    emoji=emojis.sleep_timer,
                    style=(
                        discord.ButtonStyle.primary
                        if (player.sleep_after_current or player.sleep_deadline is not None)
                        else discord.ButtonStyle.secondary
                    ),
                    disabled=not has_track,
                    handler=self._on_sleep,
                ),
            )

            mode_row = discord.ui.ActionRow(
                _create_action_button(
                    label="Hide Lyrics" if lyrics_on else "Lyrics",
                    style=discord.ButtonStyle.primary
                    if lyrics_on
                    else discord.ButtonStyle.secondary,
                    disabled=not has_track,
                    handler=self._on_toggle_lyrics,
                ),
                _create_action_button(
                    label=f"Repeat: {loop_label}",
                    style=discord.ButtonStyle.primary
                    if player.loop_mode != LoopMode.OFF
                    else discord.ButtonStyle.secondary,
                    handler=self._on_repeat,
                ),
                _create_action_button(
                    label="Auto-Mix: On" if automix_on else "Auto-Mix",
                    style=discord.ButtonStyle.success
                    if automix_on
                    else discord.ButtonStyle.secondary,
                    handler=self._on_toggle_automix,
                ),
                _create_action_button(
                    label="Auto-DJ: On" if autodj_on else "Auto-DJ",
                    style=discord.ButtonStyle.success
                    if autodj_on
                    else discord.ButtonStyle.secondary,
                    handler=self._on_toggle_autodj,
                ),
                _create_action_button(
                    label="Not for me",
                    style=discord.ButtonStyle.secondary,
                    disabled=not has_track,
                    handler=self._on_not_for_me,
                ),
            )

            client_id = str(
                getattr(getattr(self.bot, "config", None), "discord_client_id", "") or ""
            ).strip()
            utility_buttons: list[Any] = [
                _create_action_button(
                    label="Effects",
                    style=discord.ButtonStyle.primary
                    if player.filter_profile.is_active
                    else discord.ButtonStyle.secondary,
                    handler=self._on_effects,
                ),
                _create_action_button(
                    label=f"Vol {player.volume}%",
                    style=discord.ButtonStyle.secondary,
                    handler=self._on_volume,
                ),
                _create_action_button(
                    label="Saved" if self.is_favorited else "Save",
                    style=discord.ButtonStyle.success
                    if self.is_favorited
                    else discord.ButtonStyle.secondary,
                    disabled=not has_track,
                    handler=self._on_favorite,
                ),
            ]
            if client_id:
                utility_buttons.append(
                    _create_action_button(
                        label="Activity",
                        style=discord.ButtonStyle.secondary,
                        handler=self._on_activity,
                    )
                )
            utility_buttons.append(
                _create_action_button(
                    label="Stop",
                    style=discord.ButtonStyle.danger,
                    disabled=not has_track,
                    handler=self._on_stop,
                )
            )

            sep: Any = discord.ui.Separator() if hasattr(discord.ui, "Separator") else None
            children: list[Any] = [
                discord.ui.Section(
                    discord.ui.TextDisplay(f"**More Controls**\n-# {header_sub}"),
                    accessory=_create_action_button(
                        label="Queue",
                        style=discord.ButtonStyle.secondary,
                        handler=self._on_queue,
                    ),
                ),
                seek_row,
                mode_row,
            ]
            if sep is not None:
                children.append(sep)
            children.append(discord.ui.ActionRow(*utility_buttons))
            self.add_item(_container_with_accent(children, DEFAULT_ACCENT_COLOR))

        async def _rerender(self, interaction: discord.Interaction) -> None:
            settings = await self.bot.settings_repo.get_settings(self.guild_id)
            self._build_menu(settings)
            await interaction.response.edit_message(view=self)

        async def _quick_seek(self, interaction: discord.Interaction, delta: float) -> None:
            loc = await resolve_interaction_locale(self.bot, interaction)
            guarded = await _guard_same_voice(interaction)
            if guarded is None:
                return
            member, guild_id = guarded
            player = self.bot.players.get(guild_id, bot_index=self.bot_index)
            settings = await self.bot.settings_repo.get_settings(guild_id)
            if not can_control_track(member, player, settings):
                await interaction.response.send_message(
                    embed=error_embed(
                        translate("permission_required", locale=loc),
                        translate("ui_only_a_dj_or_track_39e939", locale=loc),
                    ),
                    ephemeral=True,
                )
                return
            if player.current is None or player.current.metadata.is_live:
                await interaction.response.send_message(
                    embed=error_embed(
                        translate("ui_cannot_seek_b2cd0d", locale=loc),
                        translate("seek_live_unavailable", locale=loc),
                    ),
                    ephemeral=True,
                )
                return
            target = max(0.0, player.playback_position() + delta)
            dur = player.current.metadata.duration
            if dur and target >= dur:
                target = max(0.0, float(dur - 1))
            await interaction.response.defer(ephemeral=True)
            await player.seek(target)
            await self.bot.refresh_now_playing_panel(guild_id, bot_index=self.bot_index)
            await interaction.followup.send(
                embed=success_embed(
                    translate("play_seeked_3c9d1b", locale=loc),
                    translate(
                        "ui_jumped_to_452c4c", locale=loc, v0=format_compact_duration(target)
                    ),
                ),
                ephemeral=True,
            )

        async def _on_rewind_10(self, interaction: discord.Interaction) -> None:
            await self._quick_seek(interaction, -10.0)

        async def _on_forward_10(self, interaction: discord.Interaction) -> None:
            await self._quick_seek(interaction, 10.0)

        async def _on_seek(self, interaction: discord.Interaction) -> None:
            guarded = await _guard_same_voice(interaction)
            if guarded is None:
                return
            await interaction.response.send_modal(
                SeekModal(self.bot, self.guild_id, bot_index=self.bot_index)
            )

        async def _on_sleep(self, interaction: discord.Interaction) -> None:
            guarded = await _guard_same_voice(interaction)
            if guarded is None:
                return
            await interaction.response.send_modal(
                SleepTimerModal(self.bot, self.guild_id, bot_index=self.bot_index)
            )

        async def _on_queue(self, interaction: discord.Interaction) -> None:
            player = self.bot.players.get(self.guild_id, bot_index=self.bot_index)
            settings = await self.bot.settings_repo.get_settings(self.guild_id)
            embed, _, total = build_queue_embed(player, settings, page=1)
            q_view = QueuePaginationView(
                self.bot,
                self.guild_id,
                page=1,
                total_pages=total,
                bot_index=self.bot_index,
            )
            await interaction.response.send_message(embed=embed, view=q_view, ephemeral=True)

        async def _on_toggle_lyrics(self, interaction: discord.Interaction) -> None:
            loc = await resolve_interaction_locale(self.bot, interaction)
            guarded = await _guard_same_voice(interaction)
            if guarded is None:
                return
            member, guild_id = guarded
            player = self.bot.players.get(guild_id, bot_index=self.bot_index)
            settings = await self.bot.settings_repo.get_settings(guild_id)
            if not can_control_track(member, player, settings):
                await interaction.response.send_message(
                    embed=error_embed(
                        translate("permission_required", locale=loc),
                        translate("ui_only_a_dj_or_track_b4fde1", locale=loc),
                    ),
                    ephemeral=True,
                )
                return
            next_state = not bool(getattr(player, "inline_lyrics_enabled", False))
            player.inline_lyrics_enabled = next_state
            if player.current is not None and getattr(self.bot, "favorites_repo", None) is not None:
                with contextlib.suppress(Exception):
                    self.is_favorited = await self.bot.favorites_repo.is_favorite(
                        member.id, player.current.metadata.webpage_url
                    )
            if next_state and player.current is not None:
                cached = getattr(player, "inline_lyrics_result", None)
                cached_tid = getattr(player, "inline_lyrics_track_id", None)
                meta = player.current.metadata
                if cached is None or cached_tid != meta.track_id:
                    await interaction.response.defer(ephemeral=True)
                    with contextlib.suppress(Exception):
                        res = await self.bot.lyrics_client.get_lyrics(
                            self.bot.http_session,
                            query=meta.title,
                            artist=meta.artist,
                            duration=meta.duration,
                        )
                        player.inline_lyrics_result = res
                        player.inline_lyrics_track_id = meta.track_id
                    await self.bot.refresh_now_playing_panel(
                        self.guild_id, bot_index=self.bot_index
                    )
                    settings = await self.bot.settings_repo.get_settings(self.guild_id)
                    self._build_menu(settings)
                    await interaction.edit_original_response(view=self)
                    return
            await self.bot.refresh_now_playing_panel(self.guild_id, bot_index=self.bot_index)
            await self._rerender(interaction)

        async def _on_repeat(self, interaction: discord.Interaction) -> None:
            loc = await resolve_interaction_locale(self.bot, interaction)
            guarded = await _guard_same_voice(interaction)
            if guarded is None:
                return
            member, guild_id = guarded
            player = self.bot.players.get(guild_id, bot_index=self.bot_index)
            settings = await self.bot.settings_repo.get_settings(guild_id)
            if not can_control_track(member, player, settings):
                await interaction.response.send_message(
                    embed=error_embed(
                        translate("permission_required", locale=loc),
                        translate("ui_only_a_dj_or_track_e9092e", locale=loc),
                    ),
                    ephemeral=True,
                )
                return
            await player.set_loop_mode(player.loop_mode.next_mode())
            await self.bot.refresh_now_playing_panel(guild_id, bot_index=self.bot_index)
            await self._rerender(interaction)

        async def _on_activity(self, interaction: discord.Interaction) -> None:
            loc = await resolve_interaction_locale(self.bot, interaction)
            launch_activity = getattr(interaction.response, "launch_activity", None)
            if callable(launch_activity):
                with contextlib.suppress(Exception):
                    await launch_activity()
                    return
                if interaction.response.is_done():
                    return
            public_url = str(
                getattr(getattr(self.bot, "config", None), "public_url", "") or ""
            ).rstrip("/")
            if public_url.startswith(("http://", "https://")):
                desc = (
                    "Launch the **Szeckbot Activity** inside your voice channel, "
                    f"or open [the companion]({public_url}/activity)."
                )
            else:
                desc = (
                    "Launch the **Szeckbot Activity** directly inside your Discord voice channel. "
                    "Set `SZECKBOT_PUBLIC_URL` to enable an external companion link."
                )
            await interaction.response.send_message(
                embed=info_embed(translate("ui_open_in_discord_5bbe38", locale=loc), desc),
                ephemeral=True,
            )

        async def _on_toggle_automix(self, interaction: discord.Interaction) -> None:
            loc = await resolve_interaction_locale(self.bot, interaction)
            guarded = await _guard_same_voice(interaction)
            if guarded is None:
                return
            member, guild_id = guarded
            self.bot.players.get(guild_id, bot_index=self.bot_index)
            settings = await self.bot.settings_repo.get_settings(guild_id)
            perms = getattr(member, "guild_permissions", None)
            if not (
                perms
                and (
                    getattr(perms, "administrator", False) or getattr(perms, "manage_guild", False)
                )
            ):
                await interaction.response.send_message(
                    embed=error_embed(
                        translate("permission_required", locale=loc),
                        translate("ui_you_need_the_manage_server_ba4e78", locale=loc),
                    ),
                    ephemeral=True,
                )
                return
            new_fade = 0.0 if settings.crossfade_seconds > 0.0 else 4.0
            await self.bot.settings_repo.update_settings(guild_id, crossfade_seconds=new_fade)
            await self.bot.refresh_now_playing_panel(guild_id, bot_index=self.bot_index)
            await self._rerender(interaction)

        async def _on_toggle_autodj(self, interaction: discord.Interaction) -> None:
            loc = await resolve_interaction_locale(self.bot, interaction)
            guarded = await _guard_same_voice(interaction)
            if guarded is None:
                return
            member, guild_id = guarded
            player = self.bot.players.get(guild_id, bot_index=self.bot_index)
            settings = await self.bot.settings_repo.get_settings(guild_id)
            if not can_control_track(member, player, settings):
                await interaction.response.send_message(
                    embed=error_embed(
                        translate("permission_required", locale=loc),
                        translate("ui_only_a_dj_or_requester_4a50a0", locale=loc),
                    ),
                    ephemeral=True,
                )
                return
            await player.set_autoplay(not player.autoplay)
            await self.bot.refresh_now_playing_panel(guild_id, bot_index=self.bot_index)
            await self._rerender(interaction)

        async def _on_not_for_me(self, interaction: discord.Interaction) -> None:
            loc = await resolve_interaction_locale(self.bot, interaction)
            guarded = await _guard_same_voice(interaction)
            if guarded is None:
                return
            member, guild_id = guarded
            player = self.bot.players.get(guild_id, bot_index=self.bot_index)
            settings = await self.bot.settings_repo.get_settings(guild_id)
            if not can_control_track(member, player, settings):
                await interaction.response.send_message(
                    embed=error_embed(
                        translate("permission_required", locale=loc),
                        translate("ui_only_a_dj_or_active_bc000a", locale=loc),
                    ),
                    ephemeral=True,
                )
                return
            if player.current is None:
                await interaction.response.send_message(
                    embed=error_embed(
                        translate("disc_idle_cc1ebd", locale=loc),
                        translate("play_no_track_is_currently_playing_fa26b7", locale=loc),
                    ),
                    ephemeral=True,
                )
                return
            skip_repo = getattr(self.bot, "skip_signal_repo", None)
            if skip_repo is None:
                await interaction.response.send_message(
                    embed=error_embed(
                        translate("disc_unavailable_2c9c1f", locale=loc),
                        translate(
                            "disc_autoplay_feedback_tracking_is_unavailable_d634d1", locale=loc
                        ),
                    ),
                    ephemeral=True,
                )
                return
            meta = player.current.metadata
            await skip_repo.record_dislike(
                guild_id=guild_id, track_key=meta.webpage_url, artist=meta.artist or ""
            )
            await interaction.response.send_message(
                embed=success_embed(
                    translate("disc_not_for_me_66944e", locale=loc),
                    translate(
                        "ui_autoplay_will_avoid_going_forward_891020",
                        locale=loc,
                        v0=_sanitize_text(meta.title, max_len=80),
                    ),
                ),
                ephemeral=True,
            )

        async def _on_effects(self, interaction: discord.Interaction) -> None:
            guarded = await _guard_same_voice(interaction)
            if guarded is None:
                return
            picker = EffectsPickerView(
                self.bot, self.guild_id, category="core", bot_index=self.bot_index
            )
            await interaction.response.send_message(view=picker, ephemeral=True)

        async def _on_volume(self, interaction: discord.Interaction) -> None:
            guarded = await _guard_same_voice(interaction)
            if guarded is None:
                return
            await interaction.response.send_modal(
                VolumeModal(self.bot, self.guild_id, bot_index=self.bot_index)
            )

        async def _on_favorite(self, interaction: discord.Interaction) -> None:
            loc = await resolve_interaction_locale(self.bot, interaction)
            player = self.bot.players.get(self.guild_id, bot_index=self.bot_index)
            if player.current is None:
                await interaction.response.send_message(
                    embed=error_embed(
                        translate("disc_idle_cc1ebd", locale=loc),
                        translate("play_no_track_is_currently_playing_fa26b7", locale=loc),
                    ),
                    ephemeral=True,
                )
                return
            meta = player.current.metadata
            track_in = TrackInput(
                title=meta.title,
                url=meta.webpage_url,
                artist=meta.artist,
                duration=meta.duration,
                thumbnail_url=meta.thumbnail_url,
                provider=meta.provider,
            )
            fav_repo = self.bot.favorites_repo
            toggle_fn = getattr(fav_repo, "toggle_favorite", None)
            try:
                if callable(toggle_fn):
                    added = bool(await toggle_fn(interaction.user.id, track_in))
                else:
                    added = await fav_repo.add_favorite(interaction.user.id, track_in)
                    if not added:
                        await fav_repo.remove_favorite(interaction.user.id, meta.webpage_url)
            except ValueError as exc:
                await interaction.response.send_message(
                    embed=error_embed(translate("ui_favorites_limit_0f2184", locale=loc), str(exc)),
                    ephemeral=True,
                )
                return
            self.is_favorited = bool(added)
            settings = await self.bot.settings_repo.get_settings(self.guild_id)
            self._build_menu(settings)
            await interaction.response.edit_message(view=self)
            feedback_embed = (
                success_embed(
                    translate("ui_added_to_favorites_b585c8", locale=loc),
                    translate("ui_saved_to_your_favorites_1cdddf", locale=loc, v0=meta.title),
                )
                if added
                else info_embed(
                    translate("ui_removed_from_favorites_5d16db", locale=loc),
                    translate("ui_removed_from_your_favorites_5f519c", locale=loc, v0=meta.title),
                )
            )
            with contextlib.suppress(Exception):
                await interaction.followup.send(embed=feedback_embed, ephemeral=True)

        async def _on_stop(self, interaction: discord.Interaction) -> None:
            loc = await resolve_interaction_locale(self.bot, interaction)
            guarded = await _guard_same_voice(interaction)
            if guarded is None:
                return
            member, guild_id = guarded
            player = self.bot.players.get(guild_id, bot_index=self.bot_index)
            settings = await self.bot.settings_repo.get_settings(guild_id)
            if not can_control_track(member, player, settings):
                await interaction.response.send_message(
                    embed=error_embed(
                        translate("permission_required", locale=loc),
                        translate("ui_only_a_dj_or_active_e89a9f", locale=loc),
                    ),
                    ephemeral=True,
                )
                return
            snap_fn = getattr(player, "snapshot_session_recap", None)
            recap_data: dict[str, Any] = (
                snap_fn(reason="Playback ended")
                if callable(snap_fn)
                else {
                    "tracks_played": len(player.queue.history) + (1 if player.current else 0),
                    "last_title": player.current.metadata.title if player.current else None,
                    "reason": "Playback ended",
                }
            )
            await interaction.response.defer(ephemeral=True)
            await player.stop(disconnect=True)
            # Disable stale controls on the ephemeral More menu so it cannot be re-clicked.
            for child in self.walk_children():
                if hasattr(child, "disabled"):
                    child.disabled = True  # type: ignore[attr-defined]
            with contextlib.suppress(discord.NotFound, discord.Forbidden, discord.HTTPException):
                if interaction.message is not None:
                    await interaction.message.edit(view=self)
            raw_last = recap_data.get("last_title")
            raw_entries = recap_data.get("entries")
            recap = SessionRecapView(
                self.bot,
                tracks_played=int(recap_data.get("tracks_played", 0) or 0),
                last_title=str(raw_last) if raw_last is not None else None,
                reason=str(recap_data.get("reason", "Playback ended")),
                entries=raw_entries if isinstance(raw_entries, list) else None,
                skipped_count=int(recap_data.get("skipped_count", 0) or 0),
                listener_count=int(recap_data.get("listener_count", 0) or 0),
                duration_seconds=int(recap_data.get("duration_seconds", 0) or 0),
            )
            await interaction.followup.send(view=recap, ephemeral=True)

else:  # pragma: no cover - fallback when running older discord.py without Components V2

    class EffectsPickerView(discord.ui.View):  # type: ignore[no-redef]
        def __init__(self, bot: Szeckbot, guild_id: int, *args: Any, **kwargs: Any) -> None:
            super().__init__(timeout=120)
            self.bot = bot
            self.guild_id = guild_id

    class SessionRecapView(discord.ui.View):  # type: ignore[no-redef]
        def __init__(self, bot: Szeckbot, *args: Any, **kwargs: Any) -> None:
            super().__init__(timeout=None)
            self.bot = bot

    class NowPlayingCardView(discord.ui.View):  # type: ignore[no-redef]
        def __init__(self, bot: Szeckbot, *args: Any, **kwargs: Any) -> None:
            super().__init__(timeout=None)
            self.bot = bot

    class MoreMenuView(discord.ui.View):  # type: ignore[no-redef]
        def __init__(self, bot: Szeckbot, guild_id: int, *args: Any, **kwargs: Any) -> None:
            super().__init__(timeout=120)
            self.bot = bot
            self.guild_id = guild_id
