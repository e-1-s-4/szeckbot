"""Off-loop Pillow PNG card generator for Szeckbot Wrapped listening summaries."""

from __future__ import annotations

import io
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont

from szeckbot.db.models import AnalyticsSummary
from szeckbot.utils.formatting import format_duration

_FONT_CANDIDATES = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
)


def _load_font(size: int, *, bold: bool = False) -> Any:
    candidates = _FONT_CANDIDATES if bold else _FONT_CANDIDATES[1:]
    for path in candidates:
        if Path(path).exists():
            try:
                return ImageFont.truetype(path, size=size)
            except OSError:
                continue
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def _clip_text(text: str, max_chars: int) -> str:
    clean = " ".join(text.split())
    if len(clean) <= max_chars:
        return clean
    return clean[: max(1, max_chars - 1)] + "…"


def render_wrapped_card(
    *,
    subject_name: str,
    period_label: str,
    summary: AnalyticsSummary,
    top_provider: str,
    streak_days: int = 0,
) -> bytes:
    """Render a crisp 960x540 dark Wrapped summary PNG (run via ExecutorPool.run_cpu)."""
    width, height = 960, 540
    img = Image.new("RGB", (width, height), "#090B12")
    draw = ImageDraw.Draw(img)

    # Subtle layered gradient blocks
    draw.rectangle([(0, 0), (width, 118)], fill="#111528")
    draw.rounded_rectangle(
        [(28, 134), (242, 238)], radius=14, fill="#141826", outline="#28304D", width=2
    )
    draw.rounded_rectangle(
        [(258, 134), (472, 238)], radius=14, fill="#141826", outline="#28304D", width=2
    )
    draw.rounded_rectangle(
        [(488, 134), (702, 238)], radius=14, fill="#141826", outline="#28304D", width=2
    )
    draw.rounded_rectangle(
        [(718, 134), (932, 238)], radius=14, fill="#141826", outline="#28304D", width=2
    )

    draw.rounded_rectangle(
        [(28, 256), (472, 508)], radius=16, fill="#101421", outline="#232A42", width=2
    )
    draw.rounded_rectangle(
        [(488, 256), (932, 508)], radius=16, fill="#101421", outline="#232A42", width=2
    )

    f_badge = _load_font(14, bold=True)
    f_title = _load_font(30, bold=True)
    f_sub = _load_font(16)
    f_metric_lbl = _load_font(13, bold=True)
    f_metric_val = _load_font(26, bold=True)
    f_sec = _load_font(17, bold=True)
    f_row = _load_font(15)

    # Accent bar + header
    draw.rectangle([(0, 0), (8, height)], fill="#6366F1")
    draw.text(
        (28, 22), f"SZECKBOT WRAPPED  •  {period_label.upper()}", fill="#818CF8", font=f_badge
    )
    draw.text((28, 48), _clip_text(subject_name, 34), fill="#F8FAFC", font=f_title)
    draw.text((28, 88), "100% Free Multi-Server Audio Telemetry", fill="#94A3B8", font=f_sub)

    metrics = [
        ("TOTAL PLAYS", str(summary.total_plays), "#F8FAFC"),
        ("LISTEN TIME", format_duration(summary.total_duration_seconds), "#34D399"),
        ("TOP SOURCE", top_provider.upper(), "#818CF8"),
        ("STREAK", f"{streak_days}d" if streak_days > 0 else "LIVE", "#FBBF24"),
    ]
    xs = [44, 274, 504, 734]
    for x, (lbl, val, col) in zip(xs, metrics, strict=True):
        draw.text((x, 152), lbl, fill="#94A3B8", font=f_metric_lbl)
        draw.text((x, 182), _clip_text(val, 14), fill=col, font=f_metric_val)

    # Left panel: Top Tracks
    draw.text((48, 274), "TOP TRACKS", fill="#E2E8F0", font=f_sec)
    if summary.top_tracks:
        max_cnt = max(1, summary.top_tracks[0].count)
        for idx, entry in enumerate(summary.top_tracks[:5]):
            y = 312 + idx * 38
            bar_w = max(8, int((entry.count / max_cnt) * 110))
            draw.rounded_rectangle([(336, y + 6), (336 + bar_w, y + 20)], radius=4, fill="#6366F1")
            draw.text(
                (48, y),
                f"{idx + 1}. {_clip_text(entry.label, 28)}",
                fill="#F1F5F9",
                font=f_row,
            )
            draw.text((446 - 42, y), f"{entry.count}x", fill="#94A3B8", font=f_row)
    else:
        draw.text((48, 320), "No tracks played in this period yet.", fill="#64748B", font=f_row)

    # Right panel: Top Artists
    draw.text((508, 274), "TOP ARTISTS", fill="#E2E8F0", font=f_sec)
    if summary.top_artists:
        max_art = max(1, summary.top_artists[0].count)
        for idx, entry in enumerate(summary.top_artists[:5]):
            y = 312 + idx * 38
            bar_w = max(8, int((entry.count / max_art) * 110))
            draw.rounded_rectangle([(796, y + 6), (796 + bar_w, y + 20)], radius=4, fill="#10B981")
            draw.text(
                (508, y),
                f"{idx + 1}. {_clip_text(entry.label, 28)}",
                fill="#F1F5F9",
                font=f_row,
            )
            draw.text((906 - 42, y), f"{entry.count}x", fill="#94A3B8", font=f_row)
    else:
        draw.text((508, 320), "No artist history recorded yet.", fill="#64748B", font=f_row)

    buf = io.BytesIO()
    img.save(buf, format="PNG", optimize=True)
    return buf.getvalue()
