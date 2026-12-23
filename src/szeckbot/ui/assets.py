"""Pillow-generated minimal vector icons and smooth progress-bar Application Emojis."""

from __future__ import annotations

import io
import logging
from dataclasses import dataclass, field
from typing import Any

from szeckbot.utils.formatting import parse_progress_emojis

logger = logging.getLogger(__name__)

# Supersampled canvas size for crisp anti-aliased Discord emojis (downscaled to 128x128).
_ICON_SRC_SIZE = 512
_ICON_OUT_SIZE = 128
_BAR_SRC_W = 512
_BAR_SRC_H = 512
_BAR_OUT_SIZE = 128


@dataclass(slots=True)
class UiEmojiRegistry:
    """Resolved runtime emojis for the sleek Components V2 player card."""

    shuffle: str = "🔀"
    prev: str = "⏮"
    play: str = "▶"
    pause: str = "⏸"
    next: str = "⏭"
    more: str = "⋯"
    progress_bar: dict[str, str] | None = None
    _loaded: bool = field(default=False, repr=False)

    def as_progress_map(self) -> dict[str, str] | None:
        return parse_progress_emojis() or self.progress_bar


_GLOBAL_EMOJI_REGISTRY = UiEmojiRegistry()


def get_ui_emojis() -> UiEmojiRegistry:
    """Return the active runtime UI emoji registry."""
    return _GLOBAL_EMOJI_REGISTRY


def reset_ui_emojis() -> None:
    """Reset runtime emoji registry back to clean Unicode defaults (used in tests)."""
    global _GLOBAL_EMOJI_REGISTRY
    _GLOBAL_EMOJI_REGISTRY = UiEmojiRegistry()


def _new_canvas(size: int = _ICON_SRC_SIZE) -> tuple[Any, Any]:
    from PIL import Image, ImageDraw

    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    return img, ImageDraw.Draw(img)


def _export_png(img: Any, out_size: int = _ICON_OUT_SIZE) -> bytes:
    from PIL import Image

    resampling = getattr(Image, "Resampling", Image).LANCZOS
    scaled = img.resize((out_size, out_size), resampling)
    buf = io.BytesIO()
    scaled.save(buf, format="PNG", optimize=True)
    return buf.getvalue()


def _draw_arrow_head(
    draw: Any, tip: tuple[float, float], size: float, color: tuple[int, int, int, int]
) -> None:
    tx, ty = tip
    draw.polygon(
        [(tx, ty), (tx - size, ty - size * 0.85), (tx - size, ty + size * 0.85)],
        fill=color,
    )


def render_icon_png(name: str, *, color: tuple[int, int, int, int] = (242, 243, 245, 255)) -> bytes:
    """Render a minimal monochrome white vector button icon as a 128x128 transparent PNG."""
    img, draw = _new_canvas(_ICON_SRC_SIZE)
    s = _ICON_SRC_SIZE
    stroke = int(s * 0.075)

    if name == "sz_ic_play":
        pts = [(s * 0.28, s * 0.18), (s * 0.28, s * 0.82), (s * 0.80, s * 0.50)]
        draw.polygon(pts, fill=color)
        for p in pts:
            r = s * 0.042
            draw.ellipse((p[0] - r, p[1] - r, p[0] + r, p[1] + r), fill=color)
    elif name == "sz_ic_pause":
        r = int(s * 0.045)
        draw.rounded_rectangle((s * 0.25, s * 0.20, s * 0.42, s * 0.80), radius=r, fill=color)
        draw.rounded_rectangle((s * 0.58, s * 0.20, s * 0.75, s * 0.80), radius=r, fill=color)
    elif name == "sz_ic_next":
        r = int(s * 0.035)
        draw.polygon([(s * 0.20, s * 0.22), (s * 0.20, s * 0.78), (s * 0.62, s * 0.50)], fill=color)
        draw.rounded_rectangle((s * 0.68, s * 0.22, s * 0.79, s * 0.78), radius=r, fill=color)
    elif name == "sz_ic_prev":
        r = int(s * 0.035)
        draw.rounded_rectangle((s * 0.21, s * 0.22, s * 0.32, s * 0.78), radius=r, fill=color)
        draw.polygon([(s * 0.80, s * 0.22), (s * 0.80, s * 0.78), (s * 0.38, s * 0.50)], fill=color)
    elif name == "sz_ic_more":
        r = s * 0.072
        cy = s * 0.50
        for cx in (s * 0.22, s * 0.50, s * 0.78):
            draw.ellipse((cx - r, cy - r, cx + r, cy + r), fill=color)
    elif name == "sz_ic_shuffle":
        # Two smooth crossing paths with arrowheads
        p1 = [
            (s * 0.14, s * 0.32),
            (s * 0.36, s * 0.32),
            (s * 0.62, s * 0.68),
            (s * 0.78, s * 0.68),
        ]
        p2 = [
            (s * 0.14, s * 0.68),
            (s * 0.36, s * 0.68),
            (s * 0.62, s * 0.32),
            (s * 0.78, s * 0.32),
        ]
        draw.line(p1, fill=color, width=stroke, joint="curve")
        draw.line(p2, fill=color, width=stroke, joint="curve")
        _draw_arrow_head(draw, (s * 0.88, s * 0.32), s * 0.11, color)
        _draw_arrow_head(draw, (s * 0.88, s * 0.68), s * 0.11, color)
    else:
        raise ValueError(f"Unknown icon asset name: {name}")

    return _export_png(img, _ICON_OUT_SIZE)


def render_progress_segment_png(
    name: str,
    *,
    fill_left: tuple[int, int, int, int] = (88, 101, 242, 255),
    fill_right: tuple[int, int, int, int] = (140, 152, 255, 255),
    empty_color: tuple[int, int, int, int] = (63, 66, 74, 255),
) -> bytes:
    """Render a seamless rounded horizontal pill progress-bar segment emoji (128x128 PNG)."""
    from PIL import Image, ImageDraw

    img = Image.new("RGBA", (_BAR_SRC_W, _BAR_SRC_H), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    # Centered sleek pill track height matching Discord UI proportion
    top = int(_BAR_SRC_H * 0.36)
    bottom = int(_BAR_SRC_H * 0.64)
    radius = (bottom - top) // 2

    def _lerp_color(t: float) -> tuple[int, int, int, int]:
        return (
            int(fill_left[0] + (fill_right[0] - fill_left[0]) * t),
            int(fill_left[1] + (fill_right[1] - fill_left[1]) * t),
            int(fill_left[2] + (fill_right[2] - fill_left[2]) * t),
            255,
        )

    if name == "sz_pb_lf":
        draw.rounded_rectangle((0, top, _BAR_SRC_W + radius, bottom), radius=radius, fill=fill_left)
    elif name == "sz_pb_cf":
        draw.rectangle((0, top, _BAR_SRC_W, bottom), fill=_lerp_color(0.45))
    elif name == "sz_pb_rf":
        draw.rounded_rectangle((-radius, top, _BAR_SRC_W, bottom), radius=radius, fill=fill_right)
    elif name == "sz_pb_le":
        draw.rounded_rectangle(
            (0, top, _BAR_SRC_W + radius, bottom), radius=radius, fill=empty_color
        )
    elif name == "sz_pb_ce":
        draw.rectangle((0, top, _BAR_SRC_W, bottom), fill=empty_color)
    elif name == "sz_pb_re":
        draw.rounded_rectangle((-radius, top, _BAR_SRC_W, bottom), radius=radius, fill=empty_color)
    elif name == "sz_pb_hf":
        # Half-filled transition segment for smooth sub-slot progress precision
        draw.rectangle((0, top, _BAR_SRC_W, bottom), fill=empty_color)
        draw.rounded_rectangle(
            (-radius, top, int(_BAR_SRC_W * 0.65), bottom), radius=radius, fill=fill_right
        )
    else:
        raise ValueError(f"Unknown progress segment asset name: {name}")

    return _export_png(img, _BAR_OUT_SIZE)


ICON_ASSET_NAMES: tuple[str, ...] = (
    "sz_ic_shuffle",
    "sz_ic_prev",
    "sz_ic_play",
    "sz_ic_pause",
    "sz_ic_next",
    "sz_ic_more",
)

PROGRESS_ASSET_MAP: dict[str, str] = {
    "left_filled": "sz_pb_lf",
    "center_filled": "sz_pb_cf",
    "right_filled": "sz_pb_rf",
    "half_filled": "sz_pb_hf",
    "left_empty": "sz_pb_le",
    "empty": "sz_pb_ce",
    "right_empty": "sz_pb_re",
}


def build_asset_payloads() -> dict[str, bytes]:
    """Build all PNG payloads for Szeckbot's minimal monochrome icons and progress segments."""
    payloads: dict[str, bytes] = {}
    for name in ICON_ASSET_NAMES:
        payloads[name] = render_icon_png(name)
    for asset_name in PROGRESS_ASSET_MAP.values():
        payloads[asset_name] = render_progress_segment_png(asset_name)
    return payloads


async def ensure_ui_application_emojis(bot: Any) -> UiEmojiRegistry:
    """Ensure crisp vector icons & smooth progress bar emojis exist as Discord Application Emojis.

    Gracefully falls back to clean Unicode glyphs if Pillow is missing, the bot client does not
    support Application Emojis, or Discord returns an API error.
    """
    registry = get_ui_emojis()
    fetch_fn = getattr(bot, "fetch_application_emojis", None)
    create_fn = getattr(bot, "create_application_emoji", None)
    if not callable(fetch_fn) or not callable(create_fn):
        return registry

    try:
        import PIL  # noqa: F401
    except Exception:
        logger.debug("Pillow unavailable; skipping Application Emoji generation")
        return registry

    try:
        existing_list = await fetch_fn()
        by_name: dict[str, Any] = {str(e.name): e for e in existing_list}
    except Exception as exc:
        logger.debug("Could not fetch application emojis: %s", exc)
        return registry

    desired = build_asset_payloads()
    for name, png_bytes in desired.items():
        if name in by_name:
            continue
        try:
            created = await create_fn(name=name, image=png_bytes)
            by_name[name] = created
            logger.info("Created Application Emoji %s", name)
        except Exception as exc:
            logger.debug("Could not create application emoji %s: %s", name, exc)

    if "sz_ic_shuffle" in by_name:
        registry.shuffle = str(by_name["sz_ic_shuffle"])
    if "sz_ic_prev" in by_name:
        registry.prev = str(by_name["sz_ic_prev"])
    if "sz_ic_play" in by_name:
        registry.play = str(by_name["sz_ic_play"])
    if "sz_ic_pause" in by_name:
        registry.pause = str(by_name["sz_ic_pause"])
    if "sz_ic_next" in by_name:
        registry.next = str(by_name["sz_ic_next"])
    if "sz_ic_more" in by_name:
        registry.more = str(by_name["sz_ic_more"])

    progress_tokens: dict[str, str] = {}
    for key, asset_name in PROGRESS_ASSET_MAP.items():
        if asset_name in by_name:
            progress_tokens[key] = str(by_name[asset_name])
    if {"left_filled", "center_filled", "empty", "right_empty"}.issubset(progress_tokens):
        registry.progress_bar = progress_tokens

    registry._loaded = True
    return registry
