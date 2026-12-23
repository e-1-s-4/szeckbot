#!/usr/bin/env python3
"""Deterministic SVG + 128x128 PNG + Animated GIF + Contact Sheet generator for Szeckbot emojis.

Generates:
  - assets/emojis/svg/*.svg         (editable vector sources, 24x24 viewBox)
  - assets/emojis/png/*.png         (128x128 anti-aliased RGBA PNGs)
  - assets/emojis/png/*.gif         (animated sz_eq_live.gif & sz_loading.gif)
  - assets/emojis/manifest.json     (name -> file, sha256, animated, category)
  - assets/emojis/preview.png       (dark/light split contact sheet)

Uses pure Pillow supersampled rendering (512->128 Lanczos) for zero OS-library fragility.
"""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont

REPO_ROOT = Path(__file__).resolve().parent.parent
OUT_DIR = REPO_ROOT / "assets" / "emojis"
SVG_DIR = OUT_DIR / "svg"
PNG_DIR = OUT_DIR / "png"
MANIFEST_PATH = OUT_DIR / "manifest.json"
PREVIEW_PATH = OUT_DIR / "preview.png"

SRC_SIZE = 512
OUT_SIZE = 128

# Szeckbot cohesive brand palette (crisp contrast on both Dark/Ash/Onyx and Light Discord themes)
INDIGO = (99, 102, 241, 255)  # #6366F1
VIOLET = (167, 139, 250, 255)  # #A78BFA
CYAN = (56, 189, 248, 255)  # #38BDF8
GREEN = (34, 197, 94, 255)  # #22C55E
AMBER = (245, 158, 11, 255)  # #F59E0B
ROSE = (244, 63, 94, 255)  # #F43F5E
LIGHT = (248, 250, 252, 255)  # #F8FAFC
OUTLINE_SLATE = (51, 65, 85, 240)  # #334155 — crisp on Light, seamless on Dark
MUTED = (100, 116, 139, 255)  # #64748B
TRACK_EMPTY = (71, 85, 105, 255)  # #475569

# Icons that typically render on Discord ButtonStyle.secondary / neutral surfaces
# and need crisp dual-theme contrast across Light, Dark, Ash, and Onyx themes.
_DUAL_THEME_OUTLINE_ICONS: frozenset[str] = frozenset(
    {
        "sz_shuffle",
        "sz_prev",
        "sz_next",
        "sz_more",
        "sz_rewind_10",
        "sz_forward_10",
        "sz_vol_mute",
        "sz_vol_low",
        "sz_vol_mid",
        "sz_vol_high",
        "sz_vol_down",
        "sz_vol_up",
        "sz_queue",
        "sz_lyrics",
        "sz_heart_empty",
        "sz_history",
        "sz_search",
        "sz_settings",
        "sz_first_page",
        "sz_prev_page",
        "sz_next_page",
        "sz_last_page",
        "sz_close",
        "sz_play",
        "sz_pause",
    }
)


@dataclass(frozen=True, slots=True)
class EmojiSpec:
    name: str
    category: str
    color: tuple[int, int, int, int] = LIGHT
    svg_body: str = ""
    animated: bool = False


def _hex(c: tuple[int, int, int, int]) -> str:
    return f"#{c[0]:02x}{c[1]:02x}{c[2]:02x}"


def _wrap_svg(body: str) -> str:
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" width="128" height="128" '
        'viewBox="0 0 24 24" fill="none" stroke-linecap="round" stroke-linejoin="round">'
        f"{body}</svg>\n"
    )


def _new_canvas() -> tuple[Image.Image, ImageDraw.ImageDraw]:
    img = Image.new("RGBA", (SRC_SIZE, SRC_SIZE), (0, 0, 0, 0))
    return img, ImageDraw.Draw(img)


def _downscale(img: Image.Image) -> Image.Image:
    return img.resize((OUT_SIZE, OUT_SIZE), Image.Resampling.LANCZOS)


def _apply_dual_theme_outline(
    img: Image.Image,
    *,
    outline_color: tuple[int, int, int, int] = OUTLINE_SLATE,
    radius: int = 18,
) -> Image.Image:
    """Add a crisp rounded slate edge around light glyphs so they read cleanly on Light AND Dark Discord themes."""
    alpha = img.getchannel("A")
    dilated = Image.new("L", img.size, 0)
    # 16-direction circular stamp produces a smooth rounded stroke ~100x faster than MaxFilter(37).
    for step in range(16):
        ang = (step / 16.0) * math.tau
        dx = round(math.cos(ang) * radius)
        dy = round(math.sin(ang) * radius)
        shifted = alpha.transform(img.size, Image.Transform.AFFINE, (1, 0, -dx, 0, 1, -dy))
        dilated.paste(shifted, (0, 0), shifted)
    # Also fill an inner ring so thin strokes never leave pinholes at high radius.
    if radius >= 14:
        inner_r = radius // 2
        for step in range(8):
            ang = (step / 8.0) * math.tau
            dx = round(math.cos(ang) * inner_r)
            dy = round(math.sin(ang) * inner_r)
            shifted = alpha.transform(img.size, Image.Transform.AFFINE, (1, 0, -dx, 0, 1, -dy))
            dilated.paste(shifted, (0, 0), shifted)
    halo = Image.new("RGBA", img.size, outline_color)
    scale = outline_color[3] / 255.0
    halo.putalpha(dilated.point(lambda p: int(p * scale)))
    return Image.alpha_composite(halo, img)


def _draw_arrow_head(
    draw: ImageDraw.ImageDraw,
    tip: tuple[float, float],
    size: float,
    color: tuple[int, int, int, int],
    direction: str = "right",
) -> None:
    tx, ty = tip
    if direction == "right":
        pts = [(tx, ty), (tx - size, ty - size * 0.8), (tx - size, ty + size * 0.8)]
    elif direction == "left":
        pts = [(tx, ty), (tx + size, ty - size * 0.8), (tx + size, ty + size * 0.8)]
    elif direction == "down":
        pts = [(tx, ty), (tx - size * 0.8, ty - size), (tx + size * 0.8, ty - size)]
    else:
        pts = [(tx, ty), (tx - size * 0.8, ty + size), (tx + size * 0.8, ty + size)]
    draw.polygon(pts, fill=color)


def _rounded_tri(
    draw: ImageDraw.ImageDraw,
    pts: list[tuple[float, float]],
    color: tuple[int, int, int, int],
    corner_r: float = 20.0,
) -> None:
    draw.polygon(pts, fill=color)
    for px, py in pts:
        draw.ellipse((px - corner_r, py - corner_r, px + corner_r, py + corner_r), fill=color)


def _render_icon(spec: EmojiSpec) -> Image.Image:
    img, d = _new_canvas()
    s = SRC_SIZE
    sw = int(s * 0.08)
    c = spec.color
    name = spec.name

    # Progress bar segments (seamless pill edges!)
    if name.startswith("sz_pb_"):
        top = int(s * 0.36)
        bottom = int(s * 0.64)
        rad = (bottom - top) // 2
        is_live = "live" in name
        fill_l = ROSE if is_live else INDIGO
        fill_r = ROSE if is_live else INDIGO
        mid_c = ROSE if is_live else INDIGO

        if name in {"sz_pb_lf", "sz_pb_live_lf"}:
            d.rounded_rectangle((0, top, s + rad, bottom), radius=rad, fill=fill_l)
        elif name in {"sz_pb_cf", "sz_pb_live_cf"}:
            d.rectangle((0, top, s, bottom), fill=mid_c)
        elif name in {"sz_pb_rf", "sz_pb_live_rf"}:
            d.rounded_rectangle((-rad, top, s, bottom), radius=rad, fill=fill_r)
        elif name == "sz_pb_hf":
            d.rectangle((0, top, s, bottom), fill=TRACK_EMPTY)
            d.rounded_rectangle((-rad, top, int(s * 0.65), bottom), radius=rad, fill=fill_r)
        elif name == "sz_pb_le":
            d.rounded_rectangle((0, top, s + rad, bottom), radius=rad, fill=TRACK_EMPTY)
        elif name == "sz_pb_ce":
            d.rectangle((0, top, s, bottom), fill=TRACK_EMPTY)
        elif name == "sz_pb_re":
            d.rounded_rectangle((-rad, top, s, bottom), radius=rad, fill=TRACK_EMPTY)
        elif name == "sz_pb_head":
            d.rectangle((0, top, int(s * 0.5), bottom), fill=VIOLET)
            d.rectangle((int(s * 0.5), top, s, bottom), fill=TRACK_EMPTY)
            r = int(s * 0.24)
            d.ellipse((s * 0.5 - r, s * 0.5 - r, s * 0.5 + r, s * 0.5 + r), fill=LIGHT)
            r2 = int(s * 0.12)
            d.ellipse((s * 0.5 - r2, s * 0.5 - r2, s * 0.5 + r2, s * 0.5 + r2), fill=INDIGO)
        return _downscale(img)

    # Transport
    if name == "sz_play":
        _rounded_tri(d, [(s * 0.28, s * 0.18), (s * 0.28, s * 0.82), (s * 0.80, s * 0.50)], c, 22)
    elif name == "sz_pause":
        d.rounded_rectangle((s * 0.24, s * 0.20, s * 0.42, s * 0.80), radius=24, fill=c)
        d.rounded_rectangle((s * 0.58, s * 0.20, s * 0.76, s * 0.80), radius=24, fill=c)
    elif name == "sz_stop":
        d.rounded_rectangle((s * 0.22, s * 0.22, s * 0.78, s * 0.78), radius=48, fill=c)
    elif name == "sz_next":
        _rounded_tri(d, [(s * 0.18, s * 0.22), (s * 0.18, s * 0.78), (s * 0.62, s * 0.50)], c, 16)
        d.rounded_rectangle((s * 0.68, s * 0.22, s * 0.80, s * 0.78), radius=18, fill=c)
    elif name == "sz_prev":
        d.rounded_rectangle((s * 0.20, s * 0.22, s * 0.32, s * 0.78), radius=18, fill=c)
        _rounded_tri(d, [(s * 0.82, s * 0.22), (s * 0.82, s * 0.78), (s * 0.38, s * 0.50)], c, 16)
    elif name == "sz_rewind_10":
        d.arc((s * 0.18, s * 0.20, s * 0.82, s * 0.84), start=-110, end=200, fill=c, width=sw)
        _draw_arrow_head(d, (s * 0.22, s * 0.32), s * 0.13, c, "left")
        _draw_center_badge_text(d, "10", c, s * 0.52)
    elif name == "sz_forward_10":
        d.arc((s * 0.18, s * 0.20, s * 0.82, s * 0.84), start=-20, end=290, fill=c, width=sw)
        _draw_arrow_head(d, (s * 0.78, s * 0.32), s * 0.13, c, "right")
        _draw_center_badge_text(d, "10", c, s * 0.52)
    elif name == "sz_restart":
        d.arc((s * 0.18, s * 0.18, s * 0.82, s * 0.82), start=45, end=330, fill=c, width=sw)
        _draw_arrow_head(d, (s * 0.78, s * 0.34), s * 0.14, c, "down")
    # Modes & Controls
    elif name in {"sz_loop_off", "sz_loop_track", "sz_loop_queue"}:
        lc = MUTED if name == "sz_loop_off" else (CYAN if name == "sz_loop_track" else GREEN)
        d.rounded_rectangle(
            (s * 0.16, s * 0.26, s * 0.84, s * 0.74), radius=96, outline=lc, width=sw
        )
        _draw_arrow_head(d, (s * 0.74, s * 0.26), s * 0.11, lc, "right")
        _draw_arrow_head(d, (s * 0.26, s * 0.74), s * 0.11, lc, "left")
        if name == "sz_loop_track":
            _draw_center_badge_text(d, "1", lc, s * 0.50)
        elif name == "sz_loop_queue":
            d.ellipse((s * 0.43, s * 0.43, s * 0.57, s * 0.57), fill=lc)
    elif name in {"sz_shuffle", "sz_smart_shuffle"}:
        sc = VIOLET if name == "sz_smart_shuffle" else c
        d.line(
            [
                (s * 0.14, s * 0.32),
                (s * 0.34, s * 0.32),
                (s * 0.64, s * 0.68),
                (s * 0.78, s * 0.68),
            ],
            fill=sc,
            width=sw,
            joint="curve",
        )
        d.line(
            [
                (s * 0.14, s * 0.68),
                (s * 0.34, s * 0.68),
                (s * 0.64, s * 0.32),
                (s * 0.78, s * 0.32),
            ],
            fill=sc,
            width=sw,
            joint="curve",
        )
        _draw_arrow_head(d, (s * 0.88, s * 0.32), s * 0.11, sc)
        _draw_arrow_head(d, (s * 0.88, s * 0.68), s * 0.11, sc)
        if name == "sz_smart_shuffle":
            _draw_sparkle(d, s * 0.80, s * 0.16, s * 0.11, CYAN)
    elif name == "sz_autoplay":
        d.arc((s * 0.14, s * 0.18, s * 0.86, s * 0.82), start=25, end=310, fill=INDIGO, width=sw)
        _rounded_tri(
            d, [(s * 0.42, s * 0.36), (s * 0.42, s * 0.64), (s * 0.64, s * 0.50)], LIGHT, 12
        )
    elif name == "sz_mode_247":
        d.rounded_rectangle(
            (s * 0.10, s * 0.24, s * 0.90, s * 0.76), radius=70, fill=(99, 102, 241, 220)
        )
        _draw_center_badge_text(d, "24/7", LIGHT, s * 0.50, font_ratio=0.25)
    elif name == "sz_dj":
        d.ellipse((s * 0.16, s * 0.16, s * 0.84, s * 0.84), outline=INDIGO, width=sw)
        d.ellipse((s * 0.36, s * 0.36, s * 0.64, s * 0.64), outline=VIOLET, width=int(sw * 0.7))
        d.ellipse((s * 0.46, s * 0.46, s * 0.54, s * 0.54), fill=LIGHT)
    elif name == "sz_lock":
        d.arc((s * 0.30, s * 0.16, s * 0.70, s * 0.56), start=180, end=360, fill=c, width=sw)
        d.rounded_rectangle((s * 0.20, s * 0.42, s * 0.80, s * 0.84), radius=48, fill=AMBER)
        d.ellipse((s * 0.44, s * 0.56, s * 0.56, s * 0.68), fill=(15, 23, 42, 255))
    # Volume
    elif name in {
        "sz_vol_mute",
        "sz_vol_low",
        "sz_vol_mid",
        "sz_vol_high",
        "sz_vol_down",
        "sz_vol_up",
    }:
        d.rounded_rectangle((s * 0.14, s * 0.38, s * 0.32, s * 0.62), radius=14, fill=c)
        d.polygon(
            [
                (s * 0.28, s * 0.38),
                (s * 0.48, s * 0.22),
                (s * 0.48, s * 0.78),
                (s * 0.28, s * 0.62),
            ],
            fill=c,
        )
        if name == "sz_vol_mute":
            d.line([(s * 0.60, s * 0.36), (s * 0.84, s * 0.64)], fill=ROSE, width=sw)
            d.line([(s * 0.84, s * 0.36), (s * 0.60, s * 0.64)], fill=ROSE, width=sw)
        elif name == "sz_vol_down":
            d.line([(s * 0.62, s * 0.50), (s * 0.86, s * 0.50)], fill=CYAN, width=sw)
        elif name == "sz_vol_up":
            d.line([(s * 0.62, s * 0.50), (s * 0.86, s * 0.50)], fill=GREEN, width=sw)
            d.line([(s * 0.74, s * 0.38), (s * 0.74, s * 0.62)], fill=GREEN, width=sw)
        else:
            d.arc((s * 0.44, s * 0.36, s * 0.66, s * 0.64), start=-55, end=55, fill=c, width=sw)
            if name in {"sz_vol_mid", "sz_vol_high"}:
                d.arc((s * 0.38, s * 0.26, s * 0.78, s * 0.74), start=-55, end=55, fill=c, width=sw)
            if name == "sz_vol_high":
                d.arc(
                    (s * 0.32, s * 0.16, s * 0.90, s * 0.84), start=-55, end=55, fill=CYAN, width=sw
                )
    # Features & Navigation
    elif name == "sz_queue":
        for idx, y in enumerate((0.28, 0.50, 0.72)):
            x0 = s * 0.18
            x1 = s * (0.82 if idx < 2 else 0.58)
            d.line([(x0, s * y), (x1, s * y)], fill=c, width=sw)
        _rounded_tri(
            d, [(s * 0.68, s * 0.60), (s * 0.68, s * 0.84), (s * 0.88, s * 0.72)], INDIGO, 8
        )
    elif name == "sz_lyrics":
        d.rounded_rectangle((s * 0.36, s * 0.14, s * 0.64, s * 0.58), radius=64, fill=VIOLET)
        d.arc((s * 0.24, s * 0.30, s * 0.76, s * 0.72), start=0, end=180, fill=c, width=sw)
        d.line([(s * 0.50, s * 0.72), (s * 0.50, s * 0.86)], fill=c, width=sw)
        d.line([(s * 0.34, s * 0.86), (s * 0.66, s * 0.86)], fill=c, width=sw)
    elif name in {"sz_heart_empty", "sz_heart_filled"}:
        filled = name == "sz_heart_filled"
        hc = ROSE if filled else c
        pts = [
            (s * 0.50, s * 0.82),
            (s * 0.18, s * 0.50),
            (s * 0.16, s * 0.34),
            (s * 0.30, s * 0.20),
            (s * 0.50, s * 0.34),
            (s * 0.70, s * 0.20),
            (s * 0.84, s * 0.34),
            (s * 0.82, s * 0.50),
        ]
        if filled:
            d.polygon(pts, fill=hc)
            d.ellipse((s * 0.16, s * 0.20, s * 0.50, s * 0.54), fill=hc)
            d.ellipse((s * 0.50, s * 0.20, s * 0.84, s * 0.54), fill=hc)
        else:
            d.line([*pts, pts[0]], fill=hc, width=sw, joint="curve")
    elif name in {"sz_filter", "sz_eq"}:
        bars = [(0.24, 0.34, 0.78, 0.48), (0.50, 0.20, 0.78, 0.62), (0.76, 0.26, 0.78, 0.36)]
        for bx, top, bot, knob in bars:
            d.line([(s * bx, s * top), (s * bx, s * bot)], fill=MUTED, width=int(sw * 0.85))
            d.ellipse(
                (s * bx - 36, s * knob - 36, s * bx + 36, s * knob + 36),
                fill=INDIGO if name == "sz_filter" else CYAN,
                outline=LIGHT,
                width=10,
            )
    elif name == "sz_radio":
        d.ellipse((s * 0.42, s * 0.42, s * 0.58, s * 0.58), fill=VIOLET)
        for rad, col in ((0.22, VIOLET), (0.36, INDIGO)):
            box = (s * (0.5 - rad), s * (0.5 - rad), s * (0.5 + rad), s * (0.5 + rad))
            d.arc(box, start=-45, end=45, fill=col, width=sw)
            d.arc(box, start=135, end=225, fill=col, width=sw)
    elif name == "sz_playlist":
        d.rounded_rectangle(
            (s * 0.16, s * 0.18, s * 0.84, s * 0.82), radius=52, outline=INDIGO, width=sw
        )
        for y in (0.36, 0.50, 0.64):
            d.line([(s * 0.30, s * y), (s * 0.70, s * y)], fill=LIGHT, width=int(sw * 0.75))
    elif name == "sz_history":
        d.arc((s * 0.18, s * 0.18, s * 0.82, s * 0.82), start=-60, end=210, fill=c, width=sw)
        _draw_arrow_head(d, (s * 0.22, s * 0.34), s * 0.12, c, "left")
        d.line(
            [(s * 0.50, s * 0.34), (s * 0.50, s * 0.52), (s * 0.64, s * 0.60)], fill=CYAN, width=sw
        )
    elif name == "sz_search":
        d.ellipse((s * 0.18, s * 0.18, s * 0.68, s * 0.68), outline=c, width=sw)
        d.line([(s * 0.62, s * 0.62), (s * 0.84, s * 0.84)], fill=CYAN, width=sw)
    elif name == "sz_sparkle_dj":
        _draw_sparkle(d, s * 0.46, s * 0.52, s * 0.34, VIOLET)
        _draw_sparkle(d, s * 0.78, s * 0.24, s * 0.14, CYAN)
    elif name == "sz_sleep_timer":
        d.arc((s * 0.20, s * 0.18, s * 0.82, s * 0.80), start=30, end=290, fill=VIOLET, width=sw)
        d.ellipse((s * 0.46, s * 0.20, s * 0.76, s * 0.50), fill=(0, 0, 0, 0))
        _draw_sparkle(d, s * 0.72, s * 0.28, s * 0.10, CYAN)
    elif name == "sz_soundboard":
        for gx in (0.20, 0.52):
            for gy in (0.20, 0.52):
                col = INDIGO if (gx == 0.20 and gy == 0.20) else (CYAN if gx != gy else VIOLET)
                d.rounded_rectangle(
                    (s * gx, s * gy, s * (gx + 0.28), s * (gy + 0.28)), radius=30, fill=col
                )
    elif name == "sz_quiz":
        d.polygon(
            [
                (s * 0.50, s * 0.14),
                (s * 0.86, s * 0.36),
                (s * 0.72, s * 0.82),
                (s * 0.28, s * 0.82),
                (s * 0.14, s * 0.36),
            ],
            fill=AMBER,
        )
        _draw_center_badge_text(d, "?", (15, 23, 42, 255), s * 0.52)
    elif name == "sz_wrapped":
        d.rounded_rectangle((s * 0.16, s * 0.16, s * 0.84, s * 0.84), radius=64, fill=INDIGO)
        d.rounded_rectangle((s * 0.30, s * 0.50, s * 0.42, s * 0.72), radius=14, fill=CYAN)
        d.rounded_rectangle((s * 0.46, s * 0.32, s * 0.58, s * 0.72), radius=14, fill=LIGHT)
        d.rounded_rectangle((s * 0.62, s * 0.42, s * 0.74, s * 0.72), radius=14, fill=VIOLET)
    elif name == "sz_settings":
        d.ellipse((s * 0.24, s * 0.24, s * 0.76, s * 0.76), outline=c, width=int(sw * 1.15))
        d.ellipse((s * 0.40, s * 0.40, s * 0.60, s * 0.60), fill=INDIGO)
        for ang in range(0, 360, 45):
            rad = math.radians(ang)
            x = s * 0.5 + math.cos(rad) * s * 0.31
            y = s * 0.5 + math.sin(rad) * s * 0.31
            d.ellipse((x - 28, y - 28, x + 28, y + 28), fill=c)
    elif name == "sz_activity":
        _rounded_tri(
            d, [(s * 0.50, s * 0.14), (s * 0.82, s * 0.68), (s * 0.18, s * 0.68)], INDIGO, 22
        )
        d.rounded_rectangle((s * 0.38, s * 0.68, s * 0.62, s * 0.84), radius=16, fill=CYAN)
    elif name == "sz_web":
        d.ellipse((s * 0.16, s * 0.16, s * 0.84, s * 0.84), outline=CYAN, width=sw)
        d.ellipse((s * 0.34, s * 0.16, s * 0.66, s * 0.84), outline=CYAN, width=int(sw * 0.7))
        d.line([(s * 0.16, s * 0.50), (s * 0.84, s * 0.50)], fill=CYAN, width=int(sw * 0.7))
    elif name == "sz_bot_orchestra":
        for bx, col in ((0.28, VIOLET), (0.72, CYAN)):
            d.ellipse((s * (bx - 0.12), s * 0.24, s * (bx + 0.12), s * 0.48), fill=col)
            d.rounded_rectangle(
                (s * (bx - 0.14), s * 0.52, s * (bx + 0.14), s * 0.76), radius=30, fill=col
            )
        d.ellipse((s * 0.36, s * 0.16, s * 0.64, s * 0.44), fill=INDIGO)
        d.rounded_rectangle((s * 0.32, s * 0.48, s * 0.68, s * 0.82), radius=40, fill=INDIGO)
    elif name == "sz_first_page":
        d.rounded_rectangle((s * 0.24, s * 0.24, s * 0.34, s * 0.76), radius=12, fill=c)
        d.line(
            [(s * 0.72, s * 0.26), (s * 0.44, s * 0.50), (s * 0.72, s * 0.74)],
            fill=c,
            width=sw,
            joint="curve",
        )
    elif name == "sz_prev_page":
        d.line(
            [(s * 0.64, s * 0.24), (s * 0.34, s * 0.50), (s * 0.64, s * 0.76)],
            fill=c,
            width=sw,
            joint="curve",
        )
    elif name == "sz_next_page":
        d.line(
            [(s * 0.36, s * 0.24), (s * 0.66, s * 0.50), (s * 0.36, s * 0.76)],
            fill=c,
            width=sw,
            joint="curve",
        )
    elif name == "sz_last_page":
        d.line(
            [(s * 0.28, s * 0.26), (s * 0.56, s * 0.50), (s * 0.28, s * 0.74)],
            fill=c,
            width=sw,
            joint="curve",
        )
        d.rounded_rectangle((s * 0.66, s * 0.24, s * 0.76, s * 0.76), radius=12, fill=c)
    elif name == "sz_jump":
        d.line(
            [(s * 0.22, s * 0.68), (s * 0.22, s * 0.36), (s * 0.76, s * 0.36)],
            fill=CYAN,
            width=sw,
            joint="curve",
        )
        _draw_arrow_head(d, (s * 0.86, s * 0.36), s * 0.13, CYAN)
    elif name == "sz_close":
        d.line([(s * 0.26, s * 0.26), (s * 0.74, s * 0.74)], fill=c, width=sw)
        d.line([(s * 0.74, s * 0.26), (s * 0.26, s * 0.74)], fill=c, width=sw)
    elif name == "sz_trash":
        d.line([(s * 0.22, s * 0.30), (s * 0.78, s * 0.30)], fill=ROSE, width=sw)
        d.rounded_rectangle(
            (s * 0.38, s * 0.18, s * 0.62, s * 0.30), radius=12, outline=ROSE, width=int(sw * 0.8)
        )
        d.rounded_rectangle(
            (s * 0.28, s * 0.30, s * 0.72, s * 0.82), radius=32, outline=ROSE, width=sw
        )
    elif name == "sz_edit":
        d.line([(s * 0.24, s * 0.76), (s * 0.72, s * 0.28)], fill=CYAN, width=int(sw * 1.4))
        d.polygon([(s * 0.20, s * 0.80), (s * 0.24, s * 0.64), (s * 0.36, s * 0.76)], fill=LIGHT)
    elif name == "sz_more":
        r = s * 0.08
        for cx in (0.22, 0.50, 0.78):
            d.ellipse((s * cx - r, s * 0.5 - r, s * cx + r, s * 0.5 + r), fill=c)
    # Source Badges (clean rounded geometric tiles with distinct brand hues)
    elif name.startswith("sz_src_"):
        d.rounded_rectangle((s * 0.10, s * 0.10, s * 0.90, s * 0.90), radius=96, fill=c)
        glyph_map = {
            "sz_src_youtube": "play",
            "sz_src_soundcloud": "SC",
            "sz_src_spotify": "waves",
            "sz_src_apple": "AM",
            "sz_src_deezer": "DZ",
            "sz_src_tidal": "diamond",
            "sz_src_bandcamp": "BC",
            "sz_src_vimeo": "V",
            "sz_src_mixcloud": "MC",
            "sz_src_twitch": "TW",
            "sz_src_radio": "FM",
            "sz_src_direct": "URL",
            "sz_src_file": "MP3",
        }
        g = glyph_map.get(name, "♪")
        if g == "play":
            _rounded_tri(
                d, [(s * 0.40, s * 0.32), (s * 0.40, s * 0.68), (s * 0.70, s * 0.50)], LIGHT, 12
            )
        elif g == "waves":
            for y, xpad in ((0.38, 0.28), (0.52, 0.32), (0.66, 0.36)):
                d.arc(
                    (s * xpad, s * (y - 0.10), s * (1 - xpad), s * (y + 0.14)),
                    start=200,
                    end=340,
                    fill=(15, 23, 42, 255),
                    width=28,
                )
        elif g == "diamond":
            for cx, cy in ((0.34, 0.44), (0.50, 0.44), (0.66, 0.44), (0.50, 0.62)):
                r = s * 0.075
                d.polygon(
                    [
                        (s * cx, s * cy - r),
                        (s * cx + r, s * cy),
                        (s * cx, s * cy + r),
                        (s * cx - r, s * cy),
                    ],
                    fill=LIGHT,
                )
        else:
            _draw_center_badge_text(
                d,
                g,
                LIGHT if name != "sz_src_spotify" else (15, 23, 42, 255),
                s * 0.50,
                font_ratio=0.25 if len(g) >= 3 else 0.32,
            )
    # Status indicators
    elif name == "sz_live_dot":
        d.ellipse((s * 0.16, s * 0.16, s * 0.84, s * 0.84), fill=(244, 63, 94, 70))
        d.ellipse((s * 0.28, s * 0.28, s * 0.72, s * 0.72), fill=ROSE)
    elif name == "sz_ok":
        d.ellipse((s * 0.14, s * 0.14, s * 0.86, s * 0.86), fill=GREEN)
        d.line(
            [(s * 0.32, s * 0.52), (s * 0.45, s * 0.66), (s * 0.70, s * 0.36)],
            fill=LIGHT,
            width=sw,
            joint="curve",
        )
    elif name == "sz_warn":
        _rounded_tri(
            d, [(s * 0.50, s * 0.14), (s * 0.86, s * 0.82), (s * 0.14, s * 0.82)], AMBER, 24
        )
        d.line([(s * 0.50, s * 0.36), (s * 0.50, s * 0.58)], fill=(15, 23, 42, 255), width=sw)
        d.ellipse((s * 0.45, s * 0.66, s * 0.55, s * 0.76), fill=(15, 23, 42, 255))
    elif name == "sz_error":
        d.ellipse((s * 0.14, s * 0.14, s * 0.86, s * 0.86), fill=ROSE)
        d.line([(s * 0.34, s * 0.34), (s * 0.66, s * 0.66)], fill=LIGHT, width=sw)
        d.line([(s * 0.66, s * 0.34), (s * 0.34, s * 0.66)], fill=LIGHT, width=sw)
    elif name == "sz_info":
        d.ellipse((s * 0.14, s * 0.14, s * 0.86, s * 0.86), fill=INDIGO)
        d.ellipse((s * 0.45, s * 0.28, s * 0.55, s * 0.38), fill=LIGHT)
        d.line([(s * 0.50, s * 0.46), (s * 0.50, s * 0.72)], fill=LIGHT, width=sw)
    elif name == "sz_dot_sep":
        d.ellipse((s * 0.40, s * 0.40, s * 0.60, s * 0.60), fill=MUTED)
    if name in _DUAL_THEME_OUTLINE_ICONS:
        # Slimmer subtle rim for sz_play/sz_pause (which sit on blurple primary buttons),
        # bold crisp rim for secondary-button icons (shuffle/prev/next/more/nav/vol).
        radius = 12 if name in {"sz_play", "sz_pause"} else 18
        img = _apply_dual_theme_outline(img, radius=radius)
    return _downscale(img)


def _draw_sparkle(
    draw: ImageDraw.ImageDraw, cx: float, cy: float, r: float, color: tuple[int, int, int, int]
) -> None:
    inner = r * 0.28
    pts = [
        (cx, cy - r),
        (cx + inner, cy - inner),
        (cx + r, cy),
        (cx + inner, cy + inner),
        (cx, cy + r),
        (cx - inner, cy + inner),
        (cx - r, cy),
        (cx - inner, cy - inner),
    ]
    draw.polygon(pts, fill=color)


def _draw_center_badge_text(
    draw: ImageDraw.ImageDraw,
    text: str,
    color: tuple[int, int, int, int],
    cy: float,
    *,
    font_ratio: float = 0.28,
) -> None:
    size = int(SRC_SIZE * font_ratio)
    font: Any
    try:
        font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", size)
    except OSError:
        font = ImageFont.load_default()
    bbox = draw.textbbox((0, 0), text, font=font)
    tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
    draw.text(((SRC_SIZE - tw) / 2 - bbox[0], cy - th / 2 - bbox[1]), text, fill=color, font=font)


def _render_animated_eq_gif() -> bytes:
    frames: list[Image.Image] = []
    n_frames = 12
    bar_x = (0.14, 0.36, 0.58, 0.80)
    phases = (0.0, 1.3, 2.5, 0.7)
    colors = (INDIGO, VIOLET, CYAN, INDIGO)
    for f in range(n_frames):
        img, d = _new_canvas()
        t = (f / n_frames) * math.tau
        for idx, bx in enumerate(bar_x):
            h = 0.24 + 0.52 * (0.5 + 0.5 * math.sin(t + phases[idx]))
            top = SRC_SIZE * (0.86 - h)
            x0 = SRC_SIZE * (bx - 0.065)
            x1 = SRC_SIZE * (bx + 0.065)
            d.rounded_rectangle((x0, top, x1, SRC_SIZE * 0.86), radius=28, fill=colors[idx])
        frames.append(_downscale(img).convert("RGBA"))
    return _save_gif(frames, duration_ms=85)


def _render_animated_loading_gif() -> bytes:
    frames: list[Image.Image] = []
    n_frames = 12
    for f in range(n_frames):
        img, d = _new_canvas()
        start = f * (360 / n_frames)
        d.ellipse((72, 72, SRC_SIZE - 72, SRC_SIZE - 72), outline=(99, 102, 241, 60), width=46)
        d.arc(
            (72, 72, SRC_SIZE - 72, SRC_SIZE - 72),
            start=start,
            end=start + 120,
            fill=CYAN,
            width=46,
        )
        frames.append(_downscale(img).convert("RGBA"))
    return _save_gif(frames, duration_ms=70)


def _save_gif(frames: list[Image.Image], *, duration_ms: int) -> bytes:
    import io

    buf = io.BytesIO()
    frames[0].save(
        buf,
        format="GIF",
        save_all=True,
        append_images=frames[1:],
        duration=duration_ms,
        loop=0,
        disposal=2,
        transparency=0,
    )
    return buf.getvalue()


EMOJI_SPECS: tuple[EmojiSpec, ...] = (
    # Transport
    EmojiSpec("sz_play", "transport", LIGHT, '<path fill="#f1f5f9" d="M7 4.5v15l12-7.5L7 4.5z"/>'),
    EmojiSpec(
        "sz_pause",
        "transport",
        LIGHT,
        '<rect x="6" y="5" width="4" height="14" rx="1.5" fill="#f1f5f9"/><rect x="14" y="5" width="4" height="14" rx="1.5" fill="#f1f5f9"/>',
    ),
    EmojiSpec(
        "sz_stop",
        "transport",
        ROSE,
        '<rect x="5" y="5" width="14" height="14" rx="3" fill="#f43f5e"/>',
    ),
    EmojiSpec(
        "sz_next",
        "transport",
        LIGHT,
        '<path fill="#f1f5f9" d="M5 5v14l10-7L5 5z"/><rect x="16" y="5" width="3" height="14" rx="1" fill="#f1f5f9"/>',
    ),
    EmojiSpec(
        "sz_prev",
        "transport",
        LIGHT,
        '<rect x="5" y="5" width="3" height="14" rx="1" fill="#f1f5f9"/><path fill="#f1f5f9" d="M19 5v14L9 12l10-7z"/>',
    ),
    EmojiSpec(
        "sz_rewind_10",
        "transport",
        LIGHT,
        '<path stroke="#f1f5f9" stroke-width="2" d="M4 12a8 8 0 1 0 3-6.2L4 8"/>',
    ),
    EmojiSpec(
        "sz_forward_10",
        "transport",
        LIGHT,
        '<path stroke="#f1f5f9" stroke-width="2" d="M20 12a8 8 0 1 1-3-6.2L20 8"/>',
    ),
    EmojiSpec(
        "sz_restart",
        "transport",
        CYAN,
        '<path stroke="#38bdf8" stroke-width="2" d="M20 12a8 8 0 1 1-2.3-5.6"/>',
    ),
    # Modes
    EmojiSpec(
        "sz_loop_off",
        "modes",
        MUTED,
        '<rect x="4" y="6" width="16" height="12" rx="4" stroke="#64748b" stroke-width="2"/>',
    ),
    EmojiSpec(
        "sz_loop_track",
        "modes",
        CYAN,
        '<rect x="4" y="6" width="16" height="12" rx="4" stroke="#38bdf8" stroke-width="2"/>',
    ),
    EmojiSpec(
        "sz_loop_queue",
        "modes",
        GREEN,
        '<rect x="4" y="6" width="16" height="12" rx="4" stroke="#22c55e" stroke-width="2"/>',
    ),
    EmojiSpec(
        "sz_shuffle",
        "modes",
        LIGHT,
        '<path stroke="#f1f5f9" stroke-width="2" d="M4 8h4l8 8h4M4 16h4l8-8h4"/>',
    ),
    EmojiSpec(
        "sz_smart_shuffle",
        "modes",
        VIOLET,
        '<path stroke="#a78bfa" stroke-width="2" d="M4 8h4l8 8h4M4 16h4l8-8h4"/>',
    ),
    EmojiSpec(
        "sz_autoplay",
        "modes",
        INDIGO,
        '<circle cx="12" cy="12" r="8" stroke="#6366f1" stroke-width="2"/>',
    ),
    EmojiSpec(
        "sz_mode_247",
        "modes",
        INDIGO,
        '<rect x="2" y="6" width="20" height="12" rx="4" fill="#6366f1"/>',
    ),
    EmojiSpec(
        "sz_dj",
        "modes",
        INDIGO,
        '<circle cx="12" cy="12" r="8" stroke="#6366f1" stroke-width="2"/><circle cx="12" cy="12" r="2" fill="#f1f5f9"/>',
    ),
    EmojiSpec(
        "sz_lock",
        "modes",
        AMBER,
        '<rect x="5" y="10" width="14" height="10" rx="2.5" fill="#f59e0b"/>',
    ),
    # Volume
    EmojiSpec(
        "sz_vol_mute",
        "volume",
        LIGHT,
        '<path fill="#f1f5f9" d="M4 9h4l4-4v14l-4-4H4z"/><path stroke="#f43f5e" stroke-width="2" d="M16 9l5 6m0-6l-5 6"/>',
    ),
    EmojiSpec("sz_vol_low", "volume", LIGHT, '<path fill="#f1f5f9" d="M4 9h4l4-4v14l-4-4H4z"/>'),
    EmojiSpec("sz_vol_mid", "volume", LIGHT, '<path fill="#f1f5f9" d="M4 9h4l4-4v14l-4-4H4z"/>'),
    EmojiSpec("sz_vol_high", "volume", LIGHT, '<path fill="#f1f5f9" d="M4 9h4l4-4v14l-4-4H4z"/>'),
    EmojiSpec(
        "sz_vol_down",
        "volume",
        LIGHT,
        '<path fill="#f1f5f9" d="M4 9h4l4-4v14l-4-4H4z"/><path stroke="#38bdf8" stroke-width="2" d="M15 12h6"/>',
    ),
    EmojiSpec(
        "sz_vol_up",
        "volume",
        LIGHT,
        '<path fill="#f1f5f9" d="M4 9h4l4-4v14l-4-4H4z"/><path stroke="#22c55e" stroke-width="2" d="M15 12h6M18 9v6"/>',
    ),
    # Features & Navigation
    EmojiSpec(
        "sz_queue",
        "features",
        LIGHT,
        '<path stroke="#f1f5f9" stroke-width="2" d="M4 7h16M4 12h16M4 17h10"/>',
    ),
    EmojiSpec(
        "sz_lyrics",
        "features",
        LIGHT,
        '<rect x="9" y="3" width="6" height="10" rx="3" fill="#a78bfa"/>',
    ),
    EmojiSpec(
        "sz_heart_empty",
        "features",
        LIGHT,
        '<path stroke="#f1f5f9" stroke-width="2" d="M12 20l-7-7a4.5 4.5 0 0 1 6.5-6.5L12 7l.5-.5A4.5 4.5 0 0 1 19 13l-7 7z"/>',
    ),
    EmojiSpec(
        "sz_heart_filled",
        "features",
        ROSE,
        '<path fill="#f43f5e" d="M12 20l-7-7a4.5 4.5 0 0 1 6.5-6.5L12 7l.5-.5A4.5 4.5 0 0 1 19 13l-7 7z"/>',
    ),
    EmojiSpec(
        "sz_filter",
        "features",
        INDIGO,
        '<path stroke="#6366f1" stroke-width="2" d="M6 5v14M12 5v14M18 5v14"/>',
    ),
    EmojiSpec(
        "sz_eq",
        "features",
        CYAN,
        '<path stroke="#38bdf8" stroke-width="2" d="M6 5v14M12 5v14M18 5v14"/>',
    ),
    EmojiSpec("sz_radio", "features", VIOLET, '<circle cx="12" cy="12" r="2" fill="#a78bfa"/>'),
    EmojiSpec(
        "sz_playlist",
        "features",
        INDIGO,
        '<rect x="4" y="4" width="16" height="16" rx="3" stroke="#6366f1" stroke-width="2"/>',
    ),
    EmojiSpec(
        "sz_history",
        "features",
        LIGHT,
        '<circle cx="12" cy="12" r="8" stroke="#f1f5f9" stroke-width="2"/>',
    ),
    EmojiSpec(
        "sz_search",
        "features",
        LIGHT,
        '<circle cx="10.5" cy="10.5" r="6" stroke="#f1f5f9" stroke-width="2"/><path stroke="#38bdf8" stroke-width="2" d="M15 15l5 5"/>',
    ),
    EmojiSpec(
        "sz_sparkle_dj",
        "features",
        VIOLET,
        '<path fill="#a78bfa" d="M11 3l2 6 6 2-6 2-2 6-2-6-6-2 6-2 2-6z"/>',
    ),
    EmojiSpec(
        "sz_sleep_timer",
        "features",
        VIOLET,
        '<path stroke="#a78bfa" stroke-width="2" d="M16 4a8 8 0 1 0 4 12"/>',
    ),
    EmojiSpec(
        "sz_soundboard",
        "features",
        INDIGO,
        '<rect x="4" y="4" width="7" height="7" rx="2" fill="#6366f1"/><rect x="13" y="4" width="7" height="7" rx="2" fill="#38bdf8"/>',
    ),
    EmojiSpec("sz_quiz", "features", AMBER, '<circle cx="12" cy="12" r="9" fill="#f59e0b"/>'),
    EmojiSpec(
        "sz_wrapped",
        "features",
        INDIGO,
        '<rect x="4" y="4" width="16" height="16" rx="4" fill="#6366f1"/>',
    ),
    EmojiSpec(
        "sz_settings",
        "features",
        LIGHT,
        '<circle cx="12" cy="12" r="5" stroke="#f1f5f9" stroke-width="2.5"/>',
    ),
    EmojiSpec("sz_activity", "features", INDIGO, '<path fill="#6366f1" d="M12 3l8 13H4L12 3z"/>'),
    EmojiSpec(
        "sz_web",
        "features",
        CYAN,
        '<circle cx="12" cy="12" r="8" stroke="#38bdf8" stroke-width="2"/>',
    ),
    EmojiSpec(
        "sz_bot_orchestra", "features", INDIGO, '<circle cx="12" cy="8" r="4" fill="#6366f1"/>'
    ),
    EmojiSpec(
        "sz_first_page",
        "nav",
        LIGHT,
        '<path stroke="#f1f5f9" stroke-width="2" d="M6 6v12M17 6l-6 6 6 6"/>',
    ),
    EmojiSpec(
        "sz_prev_page", "nav", LIGHT, '<path stroke="#f1f5f9" stroke-width="2" d="M15 6l-6 6 6 6"/>'
    ),
    EmojiSpec(
        "sz_next_page", "nav", LIGHT, '<path stroke="#f1f5f9" stroke-width="2" d="M9 6l6 6-6 6"/>'
    ),
    EmojiSpec(
        "sz_last_page",
        "nav",
        LIGHT,
        '<path stroke="#f1f5f9" stroke-width="2" d="M7 6l6 6-6 6M18 6v12"/>',
    ),
    EmojiSpec("sz_jump", "nav", CYAN, '<path stroke="#38bdf8" stroke-width="2" d="M5 17V9h12"/>'),
    EmojiSpec(
        "sz_close",
        "nav",
        LIGHT,
        '<path stroke="#f1f5f9" stroke-width="2" d="M6 6l12 12M18 6L6 18"/>',
    ),
    EmojiSpec(
        "sz_trash",
        "nav",
        ROSE,
        '<rect x="7" y="7" width="10" height="12" rx="2" stroke="#f43f5e" stroke-width="2"/>',
    ),
    EmojiSpec("sz_edit", "nav", CYAN, '<path stroke="#38bdf8" stroke-width="2.5" d="M6 18L18 6"/>'),
    EmojiSpec(
        "sz_more",
        "nav",
        LIGHT,
        '<circle cx="6" cy="12" r="1.8" fill="#f1f5f9"/><circle cx="12" cy="12" r="1.8" fill="#f1f5f9"/><circle cx="18" cy="12" r="1.8" fill="#f1f5f9"/>',
    ),
    # Sources
    EmojiSpec(
        "sz_src_youtube",
        "sources",
        (239, 68, 68, 255),
        '<rect x="2" y="2" width="20" height="20" rx="5" fill="#ef4444"/>',
    ),
    EmojiSpec(
        "sz_src_soundcloud",
        "sources",
        (249, 115, 22, 255),
        '<rect x="2" y="2" width="20" height="20" rx="5" fill="#f97316"/>',
    ),
    EmojiSpec(
        "sz_src_spotify",
        "sources",
        (34, 197, 94, 255),
        '<rect x="2" y="2" width="20" height="20" rx="5" fill="#22c55e"/>',
    ),
    EmojiSpec(
        "sz_src_apple",
        "sources",
        (244, 63, 94, 255),
        '<rect x="2" y="2" width="20" height="20" rx="5" fill="#f43f5e"/>',
    ),
    EmojiSpec(
        "sz_src_deezer",
        "sources",
        (168, 85, 247, 255),
        '<rect x="2" y="2" width="20" height="20" rx="5" fill="#a855f7"/>',
    ),
    EmojiSpec(
        "sz_src_tidal",
        "sources",
        (30, 41, 59, 255),
        '<rect x="2" y="2" width="20" height="20" rx="5" fill="#1e293b"/>',
    ),
    EmojiSpec(
        "sz_src_bandcamp",
        "sources",
        (6, 182, 212, 255),
        '<rect x="2" y="2" width="20" height="20" rx="5" fill="#06b6d4"/>',
    ),
    EmojiSpec(
        "sz_src_vimeo",
        "sources",
        (14, 165, 233, 255),
        '<rect x="2" y="2" width="20" height="20" rx="5" fill="#0ea5e9"/>',
    ),
    EmojiSpec(
        "sz_src_mixcloud",
        "sources",
        (80, 70, 229, 255),
        '<rect x="2" y="2" width="20" height="20" rx="5" fill="#5046e5"/>',
    ),
    EmojiSpec(
        "sz_src_twitch",
        "sources",
        (145, 70, 255, 255),
        '<rect x="2" y="2" width="20" height="20" rx="5" fill="#9146ff"/>',
    ),
    EmojiSpec(
        "sz_src_radio",
        "sources",
        (139, 92, 246, 255),
        '<rect x="2" y="2" width="20" height="20" rx="5" fill="#8b5cf6"/>',
    ),
    EmojiSpec(
        "sz_src_direct",
        "sources",
        (71, 85, 105, 255),
        '<rect x="2" y="2" width="20" height="20" rx="5" fill="#475569"/>',
    ),
    EmojiSpec(
        "sz_src_file",
        "sources",
        (99, 102, 241, 255),
        '<rect x="2" y="2" width="20" height="20" rx="5" fill="#6366f1"/>',
    ),
    # Status
    EmojiSpec("sz_live_dot", "status", ROSE, '<circle cx="12" cy="12" r="5" fill="#f43f5e"/>'),
    EmojiSpec("sz_ok", "status", GREEN, '<circle cx="12" cy="12" r="9" fill="#22c55e"/>'),
    EmojiSpec("sz_warn", "status", AMBER, '<path fill="#f59e0b" d="M12 3l10 18H2L12 3z"/>'),
    EmojiSpec("sz_error", "status", ROSE, '<circle cx="12" cy="12" r="9" fill="#f43f5e"/>'),
    EmojiSpec("sz_info", "status", INDIGO, '<circle cx="12" cy="12" r="9" fill="#6366f1"/>'),
    EmojiSpec("sz_dot_sep", "status", MUTED, '<circle cx="12" cy="12" r="2.5" fill="#64748b"/>'),
    # Progress Bar Segments
    EmojiSpec(
        "sz_pb_lf",
        "progress",
        INDIGO,
        '<rect x="0" y="9" width="24" height="6" rx="3" fill="#6366f1"/>',
    ),
    EmojiSpec(
        "sz_pb_cf", "progress", VIOLET, '<rect x="0" y="9" width="24" height="6" fill="#8276f5"/>'
    ),
    EmojiSpec(
        "sz_pb_rf",
        "progress",
        VIOLET,
        '<rect x="0" y="9" width="24" height="6" rx="3" fill="#a78bfa"/>',
    ),
    EmojiSpec(
        "sz_pb_hf",
        "progress",
        VIOLET,
        '<rect x="0" y="9" width="24" height="6" fill="#475569"/><rect x="0" y="9" width="14" height="6" rx="3" fill="#a78bfa"/>',
    ),
    EmojiSpec(
        "sz_pb_le",
        "progress",
        TRACK_EMPTY,
        '<rect x="0" y="9" width="24" height="6" rx="3" fill="#475569"/>',
    ),
    EmojiSpec(
        "sz_pb_ce",
        "progress",
        TRACK_EMPTY,
        '<rect x="0" y="9" width="24" height="6" fill="#475569"/>',
    ),
    EmojiSpec(
        "sz_pb_re",
        "progress",
        TRACK_EMPTY,
        '<rect x="0" y="9" width="24" height="6" rx="3" fill="#475569"/>',
    ),
    EmojiSpec("sz_pb_head", "progress", LIGHT, '<circle cx="12" cy="12" r="5" fill="#f1f5f9"/>'),
    EmojiSpec(
        "sz_pb_live_lf",
        "progress",
        ROSE,
        '<rect x="0" y="9" width="24" height="6" rx="3" fill="#f43f5e"/>',
    ),
    EmojiSpec(
        "sz_pb_live_cf",
        "progress",
        ROSE,
        '<rect x="0" y="9" width="24" height="6" fill="#f85871"/>',
    ),
    EmojiSpec(
        "sz_pb_live_rf",
        "progress",
        ROSE,
        '<rect x="0" y="9" width="24" height="6" rx="3" fill="#fb7185"/>',
    ),
    # Animated GIFs
    EmojiSpec(
        "sz_eq_live",
        "status",
        INDIGO,
        '<rect x="3" y="8" width="3" height="12" rx="1" fill="#6366f1"/>',
        animated=True,
    ),
    EmojiSpec(
        "sz_loading",
        "status",
        CYAN,
        '<circle cx="12" cy="12" r="8" stroke="#38bdf8" stroke-width="2.5"/>',
        animated=True,
    ),
)


def _render_preview_sheet(rendered: list[tuple[EmojiSpec, Image.Image]]) -> None:
    cols = 8
    cell_w, cell_h = 132, 92
    rows = math.ceil(len(rendered) / cols)
    pad = 24
    header_h = 68
    panel_w = cols * cell_w + pad * 2
    sheet_h = header_h + rows * cell_h + pad * 2

    # Every icon is rendered side-by-side on Dark (#2B2D31) AND Light (#F2F3F5) button chips
    sheet = Image.new("RGBA", (panel_w, sheet_h), (24, 26, 32, 255))
    d = ImageDraw.Draw(sheet)

    try:
        title_font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 22)
        label_font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 11)
    except OSError:
        title_font = ImageFont.load_default()
        label_font = ImageFont.load_default()

    d.text(
        (pad, 20),
        f"Szeckbot Application Emoji Pack  ({len(rendered)} icons  ·  Dark | Light button swatches)",
        fill=LIGHT,
        font=title_font,
    )

    for idx, (spec, icon) in enumerate(rendered):
        r, c = divmod(idx, cols)
        x = pad + c * cell_w
        y = header_h + pad + r * cell_h
        thumb = icon.resize((34, 34), Image.Resampling.LANCZOS)
        # Dark secondary button chip
        d.rounded_rectangle((x + 8, y + 6, x + 58, y + 52), radius=10, fill=(43, 45, 49, 255))
        sheet.alpha_composite(thumb, (x + 16, y + 12))
        # Light secondary button chip
        d.rounded_rectangle(
            (x + 66, y + 6, x + 116, y + 52),
            radius=10,
            fill=(242, 243, 245, 255),
            outline=(210, 213, 219, 255),
            width=1,
        )
        sheet.alpha_composite(thumb, (x + 74, y + 12))
        lbl = spec.name.removeprefix("sz_")
        if spec.animated:
            lbl += "*"
        d.text(
            (x + 8, y + 60),
            lbl[:16],
            fill=(203, 213, 225, 255),
            font=label_font,
        )

    sheet.convert("RGB").save(PREVIEW_PATH, format="PNG", optimize=True)


def build_all() -> dict[str, Any]:
    SVG_DIR.mkdir(parents=True, exist_ok=True)
    PNG_DIR.mkdir(parents=True, exist_ok=True)

    manifest_entries: dict[str, dict[str, Any]] = {}
    preview_items: list[tuple[EmojiSpec, Image.Image]] = []

    for spec in EMOJI_SPECS:
        svg_path = SVG_DIR / f"{spec.name}.svg"
        svg_path.write_text(_wrap_svg(spec.svg_body), encoding="utf-8")

        if spec.animated:
            raw_bytes = (
                _render_animated_eq_gif()
                if spec.name == "sz_eq_live"
                else _render_animated_loading_gif()
            )
            out_path = PNG_DIR / f"{spec.name}.gif"
            out_path.write_bytes(raw_bytes)
            import io

            preview_img = Image.open(io.BytesIO(raw_bytes)).convert("RGBA")
        else:
            rendered = _render_icon(spec)
            out_path = PNG_DIR / f"{spec.name}.png"
            rendered.save(out_path, format="PNG", optimize=True)
            raw_bytes = out_path.read_bytes()
            preview_img = rendered

        digest = hashlib.sha256(raw_bytes).hexdigest()
        manifest_entries[spec.name] = {
            "file": f"png/{out_path.name}",
            "svg": f"svg/{svg_path.name}",
            "category": spec.category,
            "animated": spec.animated,
            "bytes": len(raw_bytes),
            "sha256": digest,
        }
        preview_items.append((spec, preview_img))

    _render_preview_sheet(preview_items)
    manifest = {
        "count": len(manifest_entries),
        "animatedCount": sum(1 for v in manifest_entries.values() if v["animated"]),
        "emojis": manifest_entries,
    }
    MANIFEST_PATH.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return manifest


def main() -> int:
    manifest = build_all()
    print(
        f"Built {manifest['count']} emojis ({manifest['animatedCount']} animated) "
        f"-> {PNG_DIR} | preview -> {PREVIEW_PATH}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
