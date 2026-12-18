"""Time, progress bar, seek, and queue-range formatting helpers."""

from __future__ import annotations

import re


def format_duration(seconds: int | float | None) -> str:
    if seconds is None:
        return "LIVE"
    total = max(0, int(seconds))
    hours, rem = divmod(total, 3600)
    minutes, secs = divmod(rem, 60)
    if hours > 0:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes:02d}:{secs:02d}"


def format_progress_bar(elapsed: float, total: int | None, width: int = 16) -> str:
    if total is None or total <= 0:
        return f"`{'▬' * width}` `{format_duration(elapsed)} / LIVE`"
    ratio = max(0.0, min(1.0, elapsed / float(total)))
    knob_idx = min(width - 1, round(ratio * (width - 1)))
    bar = "".join("🔘" if i == knob_idx else "▬" for i in range(width))
    return f"`{bar}` `{format_duration(elapsed)} / {format_duration(total)}`"


def parse_seek_timestamp(raw: str, current_pos: float, duration: int | None) -> float:
    """Parse mm:ss, hh:mm:ss, seconds, or relative +15/-15 offsets into seconds."""
    text = raw.strip()
    if not text:
        raise ValueError("Timestamp cannot be empty.")

    if text.startswith(("+", "-")):
        try:
            delta = float(text)
        except ValueError as exc:
            raise ValueError(f"Invalid relative offset: {raw!r}") from exc
        target = max(0.0, current_pos + delta)
        if duration and target >= duration:
            target = max(0.0, float(duration - 1))
        return target

    if re.fullmatch(r"\d+(?:\.\d+)?", text):
        val = float(text)
        if duration and val >= duration:
            return max(0.0, float(duration - 1))
        return max(0.0, val)

    parts = text.split(":")
    if len(parts) not in {2, 3} or not all(p.isdigit() for p in parts):
        raise ValueError("Use seconds (e.g. `90`), `mm:ss`, `hh:mm:ss`, or relative `+15` / `-15`.")

    nums = [int(p) for p in parts]
    if len(nums) == 2:
        minutes, secs = nums
        if secs >= 60:
            raise ValueError("Seconds component must be less than 60.")
        total_sec = float(minutes * 60 + secs)
    else:
        hours, minutes, secs = nums
        if minutes >= 60 or secs >= 60:
            raise ValueError("Minutes and seconds components must be less than 60.")
        total_sec = float(hours * 3600 + minutes * 60 + secs)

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
