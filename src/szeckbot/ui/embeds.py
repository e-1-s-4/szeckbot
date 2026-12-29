"""Embed builders for Szeckbot Now Playing, Queue, Lyrics, and Notifications."""

from __future__ import annotations

import time
from typing import TYPE_CHECKING

import discord

from szeckbot.audio.queue import LoopMode
from szeckbot.audio.state import PlayerState
from szeckbot.db.models import GuildSettings
from szeckbot.providers.models import LyricsResult
from szeckbot.utils.formatting import (
    escape_discord_md,
    format_compact_duration,
    format_duration,
    format_sleek_progress_bar,
)

if TYPE_CHECKING:
    from szeckbot.audio.player import GuildPlayer

PRIMARY_COLOR = 0x5865F2
SUCCESS_COLOR = 0x1DB954
WARN_COLOR = 0xFEE75C
ERROR_COLOR = 0xED4245

_PROVIDER_COLORS: dict[str, int] = {
    "spotify": 0x1DB954,
    "soundcloud": 0xFF5500,
    "apple": 0xFA243C,
    "applemusic": 0xFA243C,
    "youtube": 0x5865F2,
    "bandcamp": 0x1DA0C3,
    "radio": 0xA855F7,
}


def _escape_link_text(text: str) -> str:
    return escape_discord_md(text, fallback="Untitled Track")


def _format_title_link(title: str, url: str) -> str:
    safe_title = _escape_link_text(title)
    if url.startswith("http"):
        return f"[{safe_title}]({url})"
    return safe_title


def _format_requester(requester_id: int, requester_name: str) -> str:
    if requester_id > 0:
        return f"<@{requester_id}>"
    return requester_name or "Autoplay Radio"


def _accent_color(provider: str, state: PlayerState) -> int:
    if state == PlayerState.PAUSED:
        return WARN_COLOR
    return _PROVIDER_COLORS.get(provider.lower().strip(), PRIMARY_COLOR)


def info_embed(title: str, description: str) -> discord.Embed:
    return discord.Embed(title=title, description=description, color=PRIMARY_COLOR)


def success_embed(title: str, description: str) -> discord.Embed:
    return discord.Embed(title=title, description=description, color=SUCCESS_COLOR)


def error_embed(title: str, description: str) -> discord.Embed:
    return discord.Embed(title=title, description=description, color=ERROR_COLOR)


def build_now_playing_embed(
    player: GuildPlayer,
    settings: GuildSettings,
    *,
    is_favorited: bool = False,
) -> discord.Embed:
    current = player.current
    if current is None:
        embed = discord.Embed(
            title="Now Playing",
            description=(
                "### Nothing Playing\n"
                "-# Use `/play` or type a song name or link here to start listening.\n\n"
                f"-# Vol **{player.volume}%**  ·  Loop **{player.loop_mode.value.title()}**  ·  "
                f"Autoplay **{'On' if player.autoplay else 'Off'}**"
            ),
            color=PRIMARY_COLOR,
        )
        embed.set_footer(text="Szeckbot • Ready")
        return embed

    meta = current.metadata
    status_label = "Paused" if player.state == PlayerState.PAUSED else "Now Playing"
    fav_badge = " ♥" if is_favorited else ""

    title_line = f"### {_format_title_link(meta.title, meta.webpage_url)}"
    artist_text = meta.artist or "Unknown Artist"
    artist_line = f"**{artist_text}**"
    if meta.album:
        artist_line += f" · *{meta.album}*"

    requester_line = (
        f"-# Added by {_format_requester(current.requester_id, current.requester_name)}"
    )
    elapsed = player.playback_position()
    progress_line = format_sleek_progress_bar(
        elapsed,
        None if meta.is_live else meta.duration,
        width=13,
    )

    status_bits = [status_label]
    if player.filter_profile.is_active:
        status_bits.append(player.filter_profile.label)
    if player.loop_mode != LoopMode.OFF:
        status_bits.append(f"Loop {player.loop_mode.value.title()}")
    if player.sleep_after_current:
        status_bits.append("Sleep after track")
    elif player.sleep_deadline is not None:
        rem = max(0, int(player.sleep_deadline - time.monotonic()))
        status_bits.append(f"Sleep {format_compact_duration(rem)}")

    description_lines = [
        title_line,
        artist_line,
        requester_line,
        "",
        progress_line,
        f"-# {'  ·  '.join(status_bits)}",
    ]
    if getattr(meta, "fallback_from", None):
        src_name = str(meta.fallback_from).title()
        dst_name = str(meta.provider).title()
        description_lines.append(
            f"-# Fallback active: playing from **{dst_name}** ({src_name} unavailable)"
        )

    upcoming = player.queue.peek_next()
    if upcoming is not None:
        up_dur = format_compact_duration(
            None if upcoming.metadata.is_live else upcoming.metadata.duration
        )
        up_link = _format_title_link(upcoming.metadata.title, upcoming.metadata.webpage_url)
        description_lines.append(f"-# Up next: **{up_link}** ({up_dur})")
    elif player.autoplay:
        description_lines.append(f"-# Up next: Autoplay Radio ({settings.autoplay_mode.title()})")

    embed = discord.Embed(
        title=f"{status_label}{fav_badge}",
        description="\n".join(description_lines),
        color=_accent_color(meta.provider, player.state),
    )

    if meta.thumbnail_url:
        embed.set_thumbnail(url=meta.thumbnail_url)

    footer_bits = [meta.provider.title(), f"Queue: {len(player.queue)}"]
    if settings.crossfade_seconds > 0:
        footer_bits.append(f"Fade {settings.crossfade_seconds:.1f}s")
    if settings.fair_queue:
        footer_bits.append("Fair-Play")
    if settings.stay_24_7:
        footer_bits.append("24/7")
    if player.session_tracks_played > 0:
        footer_bits.append(f"{player.session_tracks_played} played")
    embed.set_footer(text="Szeckbot • " + "  ·  ".join(footer_bits))
    return embed


def build_queue_embed(
    player: GuildPlayer,
    settings: GuildSettings,
    *,
    page: int = 1,
    per_page: int = 10,
) -> tuple[discord.Embed, int, int]:
    items = player.queue.items
    total_pages = max(1, (len(items) + per_page - 1) // per_page)
    safe_page = max(1, min(page, total_pages))
    start = (safe_page - 1) * per_page
    slice_items = items[start : start + per_page]

    sections: list[str] = []

    if player.current is not None:
        cur = player.current
        cur_dur = format_compact_duration(None if cur.metadata.is_live else cur.metadata.duration)
        cur_pos = format_compact_duration(player.playback_position())
        cur_link = _format_title_link(cur.metadata.title, cur.metadata.webpage_url)
        sections.append(
            "### Now Playing\n"
            f"**{cur_link}**  ·  `{cur_pos} / {cur_dur}`\n"
            f"-# Added by {_format_requester(cur.requester_id, cur.requester_name)}"
        )

    if slice_items:
        lines: list[str] = ["### Up Next"]
        for idx, track in enumerate(slice_items, start=start + 1):
            dur = format_compact_duration(
                None if track.metadata.is_live else track.metadata.duration
            )
            t_link = _format_title_link(track.metadata.title, track.metadata.webpage_url)
            req = _format_requester(track.requester_id, track.requester_name)
            vote_badge = f" · `▲{len(track.upvotes)}`" if track.upvotes else ""
            lines.append(f"`{idx:02d}` **{t_link}** · `{dur}`{vote_badge} — {req}")
        sections.append("\n".join(lines))
    else:
        sections.append("### Up Next\n-# Queue is empty. Use `/play` to add tracks.")

    remaining = player.queue.total_duration_seconds()
    current_left = 0
    if (
        player.current is not None
        and not player.current.metadata.is_live
        and player.current.metadata.duration
    ):
        current_left = max(0, int(player.current.metadata.duration - player.playback_position()))
    total_wait = remaining + current_left
    wait_label = (
        f"**{format_compact_duration(total_wait)}** total"
        if current_left > 0
        else f"**{format_compact_duration(remaining)}** remaining"
    )
    summary = (
        f"-# **{len(items)}** queued  ·  {wait_label}  ·  Loop **{player.loop_mode.value.title()}**"
    )
    sections.append(summary)

    embed = discord.Embed(
        title="Szeckbot Queue",
        description="\n\n".join(sections)[:4000],
        color=PRIMARY_COLOR,
    )
    if player.current is not None and player.current.metadata.thumbnail_url:
        embed.set_thumbnail(url=player.current.metadata.thumbnail_url)

    flags: list[str] = [f"Page {safe_page}/{total_pages}"]
    if settings.fair_queue:
        flags.append("Fair-Play")
    if player.autoplay:
        flags.append("Autoplay")
    embed.set_footer(text="Szeckbot • " + "  ·  ".join(flags))
    return embed, safe_page, total_pages


def build_lyrics_embed(
    result: LyricsResult,
    *,
    page: int = 0,
    synced: bool = False,
    position_seconds: float = 0.0,
    offset_seconds: float = 0.0,
) -> tuple[discord.Embed, int]:
    header_lines = [f"### {result.track_name}", f"**{result.artist_name}**"]
    if result.album_name:
        header_lines.append(f"-# {result.album_name}")
    header = "\n".join(header_lines)

    if synced and result.synced_lyrics:
        lines = result.synced_lyrics
        effective_pos = max(0.0, position_seconds + offset_seconds)
        active_idx = 0
        for idx, line in enumerate(lines):
            if line.timestamp_seconds <= effective_pos + 0.4:
                active_idx = idx
            else:
                break

        window_start = max(0, active_idx - 4)
        window_end = min(len(lines), active_idx + 8)
        rendered: list[str] = []
        for idx in range(window_start, window_end):
            ts = format_duration(lines[idx].timestamp_seconds)
            if idx == active_idx:
                rendered.append(f"▶ **`[{ts}] {lines[idx].text}`**")
            else:
                rendered.append(f"`[{ts}]` {lines[idx].text}")

        embed = discord.Embed(
            title="Live Synced Lyrics",
            description=f"{header}\n\n" + "\n".join(rendered),
            color=PRIMARY_COLOR,
        )
        offset_note = f"  ·  Offset {offset_seconds:+.1f}s" if abs(offset_seconds) >= 0.05 else ""
        embed.set_footer(
            text=(
                f"Szeckbot • {result.source}  ·  "
                f"{format_compact_duration(effective_pos)}{offset_note}"
            )
        )
        return embed, 1

    text = result.plain_lyrics or "\n".join(line.text for line in result.synced_lyrics)
    raw_lines = text.splitlines()
    lines_per_page = 18
    total_pages = max(1, (len(raw_lines) + lines_per_page - 1) // lines_per_page)
    safe_page = max(0, min(page, total_pages - 1))
    chunk = "\n".join(raw_lines[safe_page * lines_per_page : (safe_page + 1) * lines_per_page])

    embed = discord.Embed(
        title="Lyrics",
        description=f"{header}\n\n{chunk[:3500]}",
        color=PRIMARY_COLOR,
    )
    embed.set_footer(text=f"Szeckbot • {result.source}  ·  Page {safe_page + 1}/{total_pages}")
    return embed, total_pages


def build_session_embed(player: GuildPlayer, settings: GuildSettings) -> discord.Embed:
    """Build a summary embed of the current listening session for the guild."""
    elapsed_session = (
        max(0, int(time.monotonic() - player.session_started_at))
        if player.session_started_at is not None
        else 0
    )
    if player.current is not None:
        cur = player.current.metadata
        active_desc = (
            f"### {_format_title_link(cur.title, cur.webpage_url)}\n"
            f"**{cur.artist or 'Unknown Artist'}**\n"
            f"-# Added by {_format_requester(player.current.requester_id, player.current.requester_name)}"
        )
    else:
        active_desc = "### Idle\n-# No track is currently active."

    embed = discord.Embed(
        title="Listening Session Overview",
        description=active_desc,
        color=PRIMARY_COLOR,
    )
    if player.current is not None and player.current.metadata.thumbnail_url:
        embed.set_thumbnail(url=player.current.metadata.thumbnail_url)
    embed.add_field(name="Session Length", value=format_duration(elapsed_session), inline=True)
    embed.add_field(name="Tracks Played", value=str(player.session_tracks_played), inline=True)
    embed.add_field(name="Listeners", value=str(len(player.session_listeners)), inline=True)
    embed.add_field(name="Queued Tracks", value=str(len(player.queue)), inline=True)
    embed.add_field(
        name="Queue Runtime",
        value=format_duration(player.queue.total_duration_seconds()),
        inline=True,
    )
    embed.add_field(
        name="Audio Profile",
        value=player.filter_profile.label if player.filter_profile.is_active else "Clean (Off)",
        inline=True,
    )
    embed.set_footer(
        text=(
            f"Autoplay: {'On (' + settings.autoplay_mode + ')' if player.autoplay else 'Off'}  ·  "
            f"Fade: {settings.crossfade_seconds:.1f}s  ·  Vol: {player.volume}%"
        )
    )
    return embed
