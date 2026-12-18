"""Embed builders for Szeckbot Now Playing, Queue, Lyrics, and Notifications."""

from __future__ import annotations

import time
from typing import TYPE_CHECKING

import discord

from szeckbot.audio.queue import LoopMode
from szeckbot.audio.state import PlayerState
from szeckbot.db.models import GuildSettings
from szeckbot.providers.models import LyricsResult
from szeckbot.utils.formatting import format_duration, format_progress_bar

if TYPE_CHECKING:
    from szeckbot.audio.player import GuildPlayer

PRIMARY_COLOR = 0x5865F2
SUCCESS_COLOR = 0x57F287
WARN_COLOR = 0xFEE75C
ERROR_COLOR = 0xED4245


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
            title="Szeckbot Player — Idle",
            description=(
                "No track is currently playing.\n"
                "Use `/play` or type a song name/URL in the request channel to start listening."
            ),
            color=PRIMARY_COLOR,
        )
        embed.add_field(name="Volume", value=f"{player.volume}%", inline=True)
        embed.add_field(name="Loop", value=player.loop_mode.value.title(), inline=True)
        embed.add_field(
            name="Autoplay",
            value="On" if player.autoplay else "Off",
            inline=True,
        )
        embed.set_footer(text="Szeckbot • Ready")
        return embed

    meta = current.metadata
    status_label = "Paused" if player.state == PlayerState.PAUSED else "Now Playing"
    fav_badge = " ♥" if is_favorited else ""
    embed = discord.Embed(
        title=f"{status_label}{fav_badge}",
        description=f"**[{meta.title}]({meta.webpage_url})**"
        if meta.webpage_url.startswith("http")
        else f"**{meta.title}**",
        color=WARN_COLOR if player.state == PlayerState.PAUSED else PRIMARY_COLOR,
    )

    if meta.thumbnail_url:
        embed.set_thumbnail(url=meta.thumbnail_url)

    embed.add_field(name="Artist / Channel", value=meta.artist or "Unknown", inline=True)
    if meta.album:
        embed.add_field(name="Album", value=meta.album, inline=True)
    embed.add_field(name="Requester", value=current.requester_name, inline=True)

    elapsed = player.playback_position()
    embed.add_field(
        name="Progress",
        value=format_progress_bar(elapsed, meta.duration),
        inline=False,
    )

    loop_map = {
        LoopMode.OFF: "Off",
        LoopMode.TRACK: "Track",
        LoopMode.QUEUE: "Queue",
    }
    embed.add_field(name="Loop", value=loop_map[player.loop_mode], inline=True)
    embed.add_field(name="Volume", value=f"{player.volume}%", inline=True)
    embed.add_field(
        name="Filter",
        value=player.filter_profile.label if player.filter_profile.is_active else "Off",
        inline=True,
    )

    if player.sleep_after_current:
        embed.add_field(name="Sleep Timer", value="Stops after this track", inline=True)
    elif player.sleep_deadline is not None:
        rem = max(0, int(player.sleep_deadline - time.monotonic()))
        embed.add_field(name="Sleep Timer", value=format_duration(rem), inline=True)

    upcoming = player.queue.peek_next()
    if upcoming is not None:
        up_dur = format_duration(upcoming.metadata.duration)
        embed.add_field(
            name="Up Next",
            value=f"**{upcoming.metadata.title}** ({up_dur}) • {upcoming.requester_name}",
            inline=False,
        )
    elif player.autoplay:
        embed.add_field(
            name="Up Next",
            value=f"Autoplay Radio ({settings.autoplay_mode.title()})",
            inline=False,
        )

    footer_bits = [f"Provider: {meta.provider.title()}", f"Queue: {len(player.queue)}"]
    if settings.crossfade_seconds > 0:
        footer_bits.append(f"Fade: {settings.crossfade_seconds:.1f}s")
    if settings.fair_queue:
        footer_bits.append("Fair-Play")
    if settings.stay_24_7:
        footer_bits.append("24/7")
    if player.session_tracks_played > 0:
        footer_bits.append(f"Session: {player.session_tracks_played} played")
    embed.set_footer(text="Szeckbot • " + " | ".join(footer_bits))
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

    embed = discord.Embed(title="Szeckbot Queue", color=PRIMARY_COLOR)

    if player.current is not None:
        cur = player.current
        cur_dur = format_duration(cur.metadata.duration)
        cur_pos = format_duration(player.playback_position())
        embed.add_field(
            name="Now Playing",
            value=f"**{cur.metadata.title}** (`{cur_pos} / {cur_dur}`)\nRequested by {cur.requester_name}",
            inline=False,
        )

    if slice_items:
        lines: list[str] = []
        for idx, track in enumerate(slice_items, start=start + 1):
            dur = format_duration(track.metadata.duration)
            lines.append(f"`{idx}.` **{track.metadata.title}** (`{dur}`) — {track.requester_name}")
        embed.add_field(name="Up Next", value="\n".join(lines), inline=False)
    else:
        embed.add_field(
            name="Up Next",
            value="Queue is empty. Use `/play` to add tracks.",
            inline=False,
        )

    remaining = player.queue.total_duration_seconds()
    embed.add_field(name="Queued Tracks", value=str(len(items)), inline=True)
    embed.add_field(name="Remaining Time", value=format_duration(remaining), inline=True)
    embed.add_field(name="Loop", value=player.loop_mode.value.title(), inline=True)

    flags: list[str] = [f"Page {safe_page}/{total_pages}"]
    if settings.fair_queue:
        flags.append("Fair-Play: On")
    if player.autoplay:
        flags.append("Autoplay: On")
    embed.set_footer(text="Szeckbot • " + " | ".join(flags))
    return embed, safe_page, total_pages


def build_lyrics_embed(
    result: LyricsResult,
    *,
    page: int = 0,
    synced: bool = False,
    position_seconds: float = 0.0,
    offset_seconds: float = 0.0,
) -> tuple[discord.Embed, int]:
    header = f"**{result.track_name}** — {result.artist_name}"
    if result.album_name:
        header += f"\n*{result.album_name}*"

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
        offset_note = f" | Offset {offset_seconds:+.1f}s" if abs(offset_seconds) >= 0.05 else ""
        embed.set_footer(
            text=(
                f"Szeckbot • Powered by {result.source} • "
                f"Position {format_duration(effective_pos)}{offset_note}"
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
    embed.set_footer(
        text=f"Szeckbot • Powered by {result.source} • Page {safe_page + 1}/{total_pages}"
    )
    return embed, total_pages


def build_session_embed(player: GuildPlayer, settings: GuildSettings) -> discord.Embed:
    """Build a summary embed of the current listening session for the guild."""
    elapsed_session = (
        max(0, int(time.monotonic() - player.session_started_at))
        if player.session_started_at is not None
        else 0
    )
    embed = discord.Embed(title="Listening Session Overview", color=PRIMARY_COLOR)
    embed.add_field(
        name="Active Track",
        value=player.current.metadata.title if player.current else "Idle",
        inline=False,
    )
    embed.add_field(name="Session Length", value=format_duration(elapsed_session), inline=True)
    embed.add_field(name="Tracks Played", value=str(player.session_tracks_played), inline=True)
    embed.add_field(name="Participants", value=str(len(player.session_listeners)), inline=True)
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
            f"Autoplay: {'On (' + settings.autoplay_mode + ')' if player.autoplay else 'Off'} | "
            f"Crossfade: {settings.crossfade_seconds:.1f}s | Volume: {player.volume}%"
        )
    )
    return embed
