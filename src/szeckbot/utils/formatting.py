"""Time, progress bar, seek, and queue-range formatting helpers."""

from __future__ import annotations

import json
import math
import os
import re
from collections.abc import Mapping


def escape_discord_md(text: str | None, *, fallback: str = "Unknown", max_len: int = 200) -> str:
    """Sanitize untrusted track metadata for safe inline Discord Markdown display.

    Collapses newlines/control whitespace, neutralizes ``@everyone``/``@here`` and raw
    mention/link syntax (``[``, ``]``, ``(``, ``)``), and clips cleanly to ``max_len``.
    """
    raw = (text or "").replace("\r", " ").replace("\n", " ").replace("\t", " ")
    collapsed = re.sub(r"\s+", " ", raw).strip()
    if not collapsed:
        return fallback
    safe = (
        collapsed.replace("@everyone", "@\u200beveryone")
        .replace("@here", "@\u200bhere")
        .replace("\\", "\\\\")
        .replace("[", "\\[")
        .replace("]", "\\]")
        .replace("`", "'")
    )
    if len(safe) > max_len:
        return safe[: max(1, max_len - 1)].rstrip() + "…"
    return safe


def format_duration(seconds: int | float | None) -> str:
    if seconds is None:
        return "LIVE"
    total = max(0, int(seconds))
    hours, rem = divmod(total, 3600)
    minutes, secs = divmod(rem, 60)
    if hours > 0:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes:02d}:{secs:02d}"


def format_compact_duration(seconds: int | float | None) -> str:
    """Format duration cleanly without leading zero on minutes < 10 (e.g. 0:23, 2:37)."""
    if seconds is None:
        return "LIVE"
    total = max(0, int(seconds))
    hours, rem = divmod(total, 3600)
    minutes, secs = divmod(rem, 60)
    if hours > 0:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes}:{secs:02d}"


def parse_progress_emojis(raw: str | None = None) -> dict[str, str] | None:
    """Parse optional custom Discord progress bar emojis from JSON or comma-separated tokens.

    Supports either a JSON mapping with keys ``left_filled``, ``center_filled``, ``empty``,
    ``right_empty`` (plus optional ``left_empty``, ``right_filled``) or 4/6 comma-separated
    Discord emoji strings (e.g. ``<:left:1>,<:center:2>,<:empty:3>,<:right:4>``).
    """
    source = os.getenv("SZECKBOT_PROGRESS_EMOJIS", "") if raw is None else raw
    text = source.strip()
    if not text:
        return None
    if text.startswith("{"):
        try:
            loaded = json.loads(text)
        except ValueError:
            return None
        if isinstance(loaded, Mapping):
            cleaned = {str(k): str(v).strip() for k, v in loaded.items() if str(v).strip()}
            if {"left_filled", "center_filled", "empty", "right_empty"}.issubset(cleaned):
                return cleaned
        return None

    parts = [p.strip() for p in text.split(",") if p.strip()]
    if len(parts) == 4:
        return {
            "left_filled": parts[0],
            "center_filled": parts[1],
            "empty": parts[2],
            "right_empty": parts[3],
        }
    if len(parts) >= 6:
        return {
            "left_filled": parts[0],
            "center_filled": parts[1],
            "right_filled": parts[2],
            "left_empty": parts[3],
            "empty": parts[4],
            "right_empty": parts[5],
        }
    return None


def format_modern_progress_bar(
    elapsed: float,
    total: int | None,
    width: int = 12,
    *,
    custom_emojis: Mapping[str, str] | None = None,
) -> str:
    """Render a clean modern Discord progress bar (e.g. ``0:23  ▰▰▰▱▱▱▱▱▱▱▱▱  2:37``)."""
    safe_width = max(4, width)
    emojis = custom_emojis if custom_emojis is not None else parse_progress_emojis()

    if total is None or total <= 0:
        if emojis is not None:
            left_f = emojis.get("left_filled", "▰")
            center_f = emojis.get("center_filled", "▰")
            right_f = emojis.get("right_filled") or center_f
            bar = left_f + (center_f * max(0, safe_width - 2)) + right_f
        else:
            bar = "▰" * safe_width
        return f"{format_compact_duration(elapsed)}  {bar}  🔴 LIVE"

    ratio = max(0.0, min(1.0, elapsed / float(total)))
    if elapsed <= 0:
        filled = 0
    elif ratio >= 0.995:
        filled = safe_width
    else:
        filled = max(1, min(safe_width, round(ratio * safe_width)))

    if emojis is not None:
        left_f = emojis.get("left_filled", "▰")
        center_f = emojis.get("center_filled", "▰")
        right_f = emojis.get("right_filled") or center_f
        empty = emojis.get("empty", "▱")
        left_e = emojis.get("left_empty") or empty
        right_e = emojis.get("right_empty") or empty

        slots: list[str] = []
        for idx in range(safe_width):
            is_filled = idx < filled
            if idx == 0:
                slots.append(left_f if is_filled else left_e)
            elif idx == safe_width - 1:
                slots.append(right_f if is_filled else right_e)
            else:
                slots.append(center_f if is_filled else empty)
        bar = "".join(slots)
    else:
        bar = ("▰" * filled) + ("▱" * (safe_width - filled))

    return f"{format_compact_duration(elapsed)}  {bar}  {format_compact_duration(total)}"


def format_sleek_progress_bar(
    elapsed: float,
    total: int | None,
    width: int = 12,
    *,
    custom_emojis: Mapping[str, str] | None = None,
) -> str:
    """Render an ultra-clean horizontal progress bar matching Discord Components V2 cards."""
    safe_width = max(4, width)
    emojis = custom_emojis if custom_emojis is not None else parse_progress_emojis()

    if total is None or total <= 0:
        if emojis is not None:
            left_f = emojis.get("left_filled", "━")
            center_f = emojis.get("center_filled", "━")
            right_f = emojis.get("right_filled") or center_f
            bar = left_f + (center_f * max(0, safe_width - 2)) + right_f
        else:
            bar = "━" * safe_width
        return f"{format_compact_duration(elapsed)}  {bar}  LIVE"

    ratio = max(0.0, min(1.0, elapsed / float(total)))
    exact = ratio * safe_width
    filled_full = int(exact)
    has_half = (exact - filled_full) >= 0.35 and filled_full < safe_width

    if emojis is not None:
        left_f = emojis.get("left_filled", "━")
        center_f = emojis.get("center_filled", "━")
        right_f = emojis.get("right_filled") or center_f
        half_f = emojis.get("half_filled")
        empty = emojis.get("empty", "─")
        left_e = emojis.get("left_empty") or empty
        right_e = emojis.get("right_empty") or empty

        slots: list[str] = []
        for idx in range(safe_width):
            if idx < filled_full:
                if idx == 0:
                    slots.append(left_f)
                elif idx == safe_width - 1:
                    slots.append(right_f)
                else:
                    slots.append(center_f)
            elif idx == filled_full and has_half and half_f and idx > 0 and idx < safe_width - 1:
                slots.append(half_f)
            elif idx == 0:
                slots.append(left_e if elapsed <= 0 else (left_f if ratio > 0 else left_e))
            elif idx == safe_width - 1:
                slots.append(right_f if ratio >= 0.98 else right_e)
            else:
                slots.append(empty)
        bar = "".join(slots)
    else:
        filled = 0 if elapsed <= 0 else max(1, min(safe_width, round(ratio * safe_width)))
        bar = ("━" * filled) + ("─" * (safe_width - filled))

    return f"{format_compact_duration(elapsed)}  {bar}  {format_compact_duration(total)}"


def format_progress_bar(elapsed: float, total: int | None, width: int = 16) -> str:
    if total is None or total <= 0:
        return f"`{'▬' * width}` `{format_duration(elapsed)} / LIVE`"
    ratio = max(0.0, min(1.0, elapsed / float(total)))
    knob_idx = min(width - 1, round(ratio * (width - 1)))
    bar = "".join("🔘" if i == knob_idx else "▬" for i in range(width))
    return f"`{bar}` `{format_duration(elapsed)} / {format_duration(total)}`"


def _parse_timecode_seconds(text: str) -> float:
    """Parse non-negative seconds, mm:ss, or hh:mm:ss (with optional decimals) into finite seconds."""
    if re.fullmatch(r"\d+(?:\.\d+)?", text):
        val = float(text)
        if not math.isfinite(val):
            raise ValueError("Timestamp must be a finite number.")
        return val

    parts = text.split(":")
    if len(parts) not in {2, 3}:
        raise ValueError("Use seconds (e.g. `90`), `mm:ss`, `hh:mm:ss`, or relative `+15` / `-15`.")
    if not all(p.isdigit() for p in parts[:-1]):
        raise ValueError("Use seconds (e.g. `90`), `mm:ss`, `hh:mm:ss`, or relative `+15` / `-15`.")
    if not re.fullmatch(r"\d+(?:\.\d+)?", parts[-1]):
        raise ValueError("Use seconds (e.g. `90`), `mm:ss`, `hh:mm:ss`, or relative `+15` / `-15`.")

    secs = float(parts[-1])
    if not math.isfinite(secs) or secs >= 60:
        raise ValueError("Seconds component must be finite and less than 60.")

    if len(parts) == 2:
        minutes = int(parts[0])
        total_sec = float(minutes * 60) + secs
    else:
        hours = int(parts[0])
        minutes = int(parts[1])
        if minutes >= 60:
            raise ValueError("Minutes and seconds components must be less than 60.")
        total_sec = float(hours * 3600 + minutes * 60) + secs

    if not math.isfinite(total_sec):
        raise ValueError("Timestamp must be a finite number.")
    return total_sec


def parse_seek_timestamp(raw: str, current_pos: float, duration: int | None) -> float:
    """Parse mm:ss, hh:mm:ss, seconds, or relative +15/-15/+1:30/-1:30 offsets into seconds."""
    if not math.isfinite(current_pos):
        raise ValueError("Current playback position is not finite.")
    text = raw.strip()
    if not text:
        raise ValueError("Timestamp cannot be empty.")

    if text.startswith(("+", "-")):
        sign = -1.0 if text[0] == "-" else 1.0
        body = text[1:]
        if not body:
            raise ValueError(f"Invalid relative offset: {raw!r}")
        if ":" in body:
            try:
                magnitude = _parse_timecode_seconds(body)
            except ValueError as exc:
                raise ValueError(f"Invalid relative offset: {raw!r}") from exc
            delta = sign * magnitude
        else:
            if not re.fullmatch(r"\d+(?:\.\d+)?", body):
                raise ValueError(f"Invalid relative offset: {raw!r}")
            delta = sign * float(body)
        if not math.isfinite(delta):
            raise ValueError(f"Invalid relative offset: {raw!r}")
        target = max(0.0, current_pos + delta)
        if duration and target >= duration:
            target = max(0.0, float(duration - 1))
        return target

    total_sec = _parse_timecode_seconds(text)
    if duration and total_sec >= duration:
        return max(0.0, float(duration - 1))
    return total_sec


def parse_range_spec(spec: str, max_len: int) -> tuple[int, int]:
    """Parse a 1-based single index ('3') or inclusive range ('2-5')."""
    text = spec.strip()
    if not text:
        raise ValueError("Position or range cannot be empty.")
    if "-" in text:
        parts = text.split("-", 1)
        if not (parts[0].strip().isdigit() and parts[1].strip().isdigit()):
            raise ValueError("Range must look like `2-5`.")
        start, end = int(parts[0].strip()), int(parts[1].strip())
    elif text.isdigit():
        start = end = int(text)
    else:
        raise ValueError("Provide a queue number (e.g. `3`) or range (e.g. `2-5`).")

    if start < 1 or end < start or end > max_len:
        raise IndexError(f"Position `{spec}` is out of range (1..{max_len}).")
    return start, end
