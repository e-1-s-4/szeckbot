"""Per-application-isolated Discord Application Emoji registry & asset loader."""

from __future__ import annotations

import asyncio
import hashlib
import io
import json
import logging
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from szeckbot.utils.formatting import parse_progress_emojis

logger = logging.getLogger(__name__)

_ICON_SRC_SIZE = 512
_ICON_OUT_SIZE = 128
_BAR_SRC_W = 512
_BAR_SRC_H = 512
_BAR_OUT_SIZE = 128


def _resolve_emoji_assets_dir() -> Path:
    env_override = os.getenv("SZECKBOT_ASSETS_DIR", "").strip()
    candidates = [
        Path(env_override) / "emojis" if env_override else None,
        Path(__file__).resolve().parents[3] / "assets" / "emojis",
        Path.cwd() / "assets" / "emojis",
    ]
    for candidate in candidates:
        if candidate is not None and (candidate / "manifest.json").is_file():
            return candidate
    return Path(__file__).resolve().parents[3] / "assets" / "emojis"


_EMOJI_ASSETS_DIR = _resolve_emoji_assets_dir()
_MANIFEST_PATH = _EMOJI_ASSETS_DIR / "manifest.json"


@dataclass(slots=True)
class UiEmojiRegistry:
    """Resolved runtime emojis with clean Unicode fallbacks & per-app Orchestra isolation."""

    shuffle: str = "🔀"
    prev: str = "⏮"
    play: str = "▶"
    pause: str = "⏸"
    stop: str = "⏹"
    next: str = "⏭"
    rewind_10: str = "⏪"
    forward_10: str = "⏩"
    more: str = "⋯"
    loop_off: str = "🔁"
    loop_track: str = "🔂"
    loop_queue: str = "🔁"
    favorite_empty: str = "🤍"
    favorite_filled: str = "❤️"
    queue: str = "📜"
    lyrics: str = "🎤"
    filter: str = "🎛️"
    live_dot: str = "🔴"
    eq_live: str = "🎶"
    loading: str = "⏳"
    ok: str = "✅"
    warn: str = "⚠️"
    error: str = "❌"
    info: str = "ℹ️"  # noqa: RUF001
    sleep_timer: str = "🌙"
    sources: dict[str, str] = field(default_factory=dict)
    progress_bar: dict[str, str] | None = None
    progress_bar_live: dict[str, str] | None = None
    _all: dict[str, str] = field(default_factory=dict, repr=False)
    _loaded: bool = field(default=False, repr=False)

    def as_progress_map(self, *, live: bool = False) -> dict[str, str] | None:
        env_override = parse_progress_emojis()
        if env_override is not None:
            return env_override
        if live and self.progress_bar_live is not None:
            return self.progress_bar_live
        return self.progress_bar

    def source_badge(self, provider: str | None) -> str:
        key = (provider or "direct").strip().lower()
        return self.sources.get(key, "")

    def get(self, name: str, fallback: str = "") -> str:
        return self._all.get(name, fallback)


_GLOBAL_EMOJI_REGISTRY = UiEmojiRegistry()
_REGISTRIES_BY_APP_ID: dict[int, UiEmojiRegistry] = {}


def get_ui_emojis(app_id: int | None = None) -> UiEmojiRegistry:
    """Return the active runtime UI emoji registry (isolated per bot app_id for Orchestra)."""
    if app_id is not None and app_id in _REGISTRIES_BY_APP_ID:
        return _REGISTRIES_BY_APP_ID[app_id]
    return _GLOBAL_EMOJI_REGISTRY


def reset_ui_emojis() -> None:
    """Reset runtime emoji registries back to clean Unicode defaults (used in tests)."""
    global _GLOBAL_EMOJI_REGISTRY
    _GLOBAL_EMOJI_REGISTRY = UiEmojiRegistry()
    _REGISTRIES_BY_APP_ID.clear()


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

    if name in {"sz_ic_play", "sz_play"}:
        pts = [(s * 0.28, s * 0.18), (s * 0.28, s * 0.82), (s * 0.80, s * 0.50)]
        draw.polygon(pts, fill=color)
        for p in pts:
            r = s * 0.042
            draw.ellipse((p[0] - r, p[1] - r, p[0] + r, p[1] + r), fill=color)
    elif name in {"sz_ic_pause", "sz_pause"}:
        r = int(s * 0.045)
        draw.rounded_rectangle((s * 0.25, s * 0.20, s * 0.42, s * 0.80), radius=r, fill=color)
        draw.rounded_rectangle((s * 0.58, s * 0.20, s * 0.75, s * 0.80), radius=r, fill=color)
    elif name in {"sz_ic_next", "sz_next"}:
        r = int(s * 0.035)
        draw.polygon([(s * 0.20, s * 0.22), (s * 0.20, s * 0.78), (s * 0.62, s * 0.50)], fill=color)
        draw.rounded_rectangle((s * 0.68, s * 0.22, s * 0.79, s * 0.78), radius=r, fill=color)
    elif name in {"sz_ic_prev", "sz_prev"}:
        r = int(s * 0.035)
        draw.rounded_rectangle((s * 0.21, s * 0.22, s * 0.32, s * 0.78), radius=r, fill=color)
        draw.polygon([(s * 0.80, s * 0.22), (s * 0.80, s * 0.78), (s * 0.38, s * 0.50)], fill=color)
    elif name in {"sz_ic_more", "sz_more"}:
        r = s * 0.072
        cy = s * 0.50
        for cx in (s * 0.22, s * 0.50, s * 0.78):
            draw.ellipse((cx - r, cy - r, cx + r, cy + r), fill=color)
    elif name in {"sz_ic_shuffle", "sz_shuffle"}:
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

    import math

    from PIL import Image

    alpha = img.getchannel("A")
    radius = 12 if name in {"sz_ic_play", "sz_play", "sz_ic_pause", "sz_pause"} else 18
    dilated = Image.new("L", img.size, 0)
    for step in range(16):
        ang = (step / 16.0) * math.tau
        dx = round(math.cos(ang) * radius)
        dy = round(math.sin(ang) * radius)
        shifted = alpha.transform(img.size, Image.Transform.AFFINE, (1, 0, -dx, 0, 1, -dy))
        dilated.paste(shifted, (0, 0), shifted)
    halo = Image.new("RGBA", img.size, (51, 65, 85, 240))
    halo.putalpha(dilated.point(lambda p: int(p * (240 / 255.0))))
    img = Image.alpha_composite(halo, img)
    return _export_png(img, _ICON_OUT_SIZE)


def render_progress_segment_png(
    name: str,
    *,
    fill_left: tuple[int, int, int, int] = (99, 102, 241, 255),
    fill_right: tuple[int, int, int, int] = (167, 139, 250, 255),
    empty_color: tuple[int, int, int, int] = (71, 85, 105, 255),
) -> bytes:
    """Render a seamless rounded horizontal pill progress-bar segment emoji (128x128 PNG)."""
    from PIL import Image, ImageDraw

    img = Image.new("RGBA", (_BAR_SRC_W, _BAR_SRC_H), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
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

LIVE_PROGRESS_ASSET_MAP: dict[str, str] = {
    "left_filled": "sz_pb_live_lf",
    "center_filled": "sz_pb_live_cf",
    "right_filled": "sz_pb_live_rf",
}

_SOURCE_NAMES: dict[str, str] = {
    "youtube": "sz_src_youtube",
    "soundcloud": "sz_src_soundcloud",
    "spotify": "sz_src_spotify",
    "apple": "sz_src_apple",
    "applemusic": "sz_src_apple",
    "deezer": "sz_src_deezer",
    "tidal": "sz_src_tidal",
    "bandcamp": "sz_src_bandcamp",
    "vimeo": "sz_src_vimeo",
    "mixcloud": "sz_src_mixcloud",
    "twitch": "sz_src_twitch",
    "radio": "sz_src_radio",
    "direct": "sz_src_direct",
    "attachment": "sz_src_file",
}


def build_asset_payloads() -> dict[str, bytes]:
    """Load prebuilt PNG/GIF payloads from assets/emojis/manifest.json, falling back to inline Pillow."""
    payloads: dict[str, bytes] = {}
    if _MANIFEST_PATH.is_file():
        try:
            manifest = json.loads(_MANIFEST_PATH.read_text(encoding="utf-8"))
            entries = manifest.get("emojis", {})
            if isinstance(entries, dict):
                for name, meta in entries.items():
                    file_rel = meta.get("file") if isinstance(meta, dict) else None
                    if isinstance(file_rel, str):
                        path = _EMOJI_ASSETS_DIR / file_rel
                        if path.is_file():
                            payloads[str(name)] = path.read_bytes()
        except Exception as exc:
            logger.debug("Could not read emoji manifest; falling back to inline Pillow: %s", exc)

    if not payloads:
        for name in ICON_ASSET_NAMES:
            payloads[name] = render_icon_png(name)
    for asset_name in PROGRESS_ASSET_MAP.values():
        if asset_name not in payloads:
            payloads[asset_name] = render_progress_segment_png(asset_name)
    return payloads


def _populate_registry(registry: UiEmojiRegistry, by_name: dict[str, Any]) -> None:
    str_map = {k: str(v) for k, v in by_name.items()}
    registry._all = str_map

    def _pick(*names: str, default: str) -> str:
        for n in names:
            if n in str_map:
                return str_map[n]
        return default

    registry.shuffle = _pick("sz_shuffle", "sz_ic_shuffle", default=registry.shuffle)
    registry.prev = _pick("sz_prev", "sz_ic_prev", default=registry.prev)
    registry.play = _pick("sz_play", "sz_ic_play", default=registry.play)
    registry.pause = _pick("sz_pause", "sz_ic_pause", default=registry.pause)
    registry.stop = _pick("sz_stop", default=registry.stop)
    registry.next = _pick("sz_next", "sz_ic_next", default=registry.next)
    registry.rewind_10 = _pick("sz_rewind_10", default=registry.rewind_10)
    registry.forward_10 = _pick("sz_forward_10", default=registry.forward_10)
    registry.more = _pick("sz_more", "sz_ic_more", default=registry.more)
    registry.loop_off = _pick("sz_loop_off", default=registry.loop_off)
    registry.loop_track = _pick("sz_loop_track", default=registry.loop_track)
    registry.loop_queue = _pick("sz_loop_queue", default=registry.loop_queue)
    registry.favorite_empty = _pick("sz_heart_empty", default=registry.favorite_empty)
    registry.favorite_filled = _pick("sz_heart_filled", default=registry.favorite_filled)
    registry.queue = _pick("sz_queue", default=registry.queue)
    registry.lyrics = _pick("sz_lyrics", default=registry.lyrics)
    registry.filter = _pick("sz_filter", default=registry.filter)
    registry.live_dot = _pick("sz_live_dot", default=registry.live_dot)
    registry.eq_live = _pick("sz_eq_live", default=registry.eq_live)
    registry.loading = _pick("sz_loading", default=registry.loading)
    registry.ok = _pick("sz_ok", default=registry.ok)
    registry.warn = _pick("sz_warn", default=registry.warn)
    registry.error = _pick("sz_error", default=registry.error)
    registry.info = _pick("sz_info", default=registry.info)
    registry.sleep_timer = _pick("sz_sleep_timer", default=registry.sleep_timer)

    registry.sources = {
        prov: str_map[ename] for prov, ename in _SOURCE_NAMES.items() if ename in str_map
    }

    progress_tokens = {
        key: str_map[asset_name]
        for key, asset_name in PROGRESS_ASSET_MAP.items()
        if asset_name in str_map
    }
    if {"left_filled", "center_filled", "empty", "right_empty"}.issubset(progress_tokens):
        registry.progress_bar = progress_tokens

    live_tokens = {
        key: str_map[asset_name]
        for key, asset_name in LIVE_PROGRESS_ASSET_MAP.items()
        if asset_name in str_map
    }
    if {"left_filled", "center_filled", "right_filled"}.issubset(live_tokens):
        registry.progress_bar_live = live_tokens

    registry._loaded = True


_PRIORITY_EMOJI_ORDER: tuple[str, ...] = (
    "sz_shuffle",
    "sz_prev",
    "sz_play",
    "sz_pause",
    "sz_next",
    "sz_more",
)


def _emoji_hash_state_path(bot: Any) -> Path | None:
    cfg = getattr(bot, "config", None)
    db_path = getattr(cfg, "db_path", None)
    if db_path is None or not str(db_path).strip():
        return None
    return Path(db_path).parent / ".emoji_synced_hashes.json"


def _load_hash_state(
    state_path: Path | None, app_key: str
) -> tuple[dict[str, Any], dict[str, str]]:
    if state_path is None or not state_path.is_file():
        return {}, {}
    try:
        raw = json.loads(state_path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            return {}, {}
        app_map = raw.get(app_key)
        if isinstance(app_map, dict):
            return raw, {str(k): str(v) for k, v in app_map.items()}
        return raw, {}
    except Exception as exc:
        logger.debug("Could not read emoji hash state %s: %s", state_path, exc)
        return {}, {}


def _save_hash_state(
    state_path: Path, full_state: dict[str, Any], app_key: str, app_hashes: dict[str, str]
) -> None:
    try:
        state_path.parent.mkdir(parents=True, exist_ok=True)
        full_state[app_key] = app_hashes
        tmp_path = state_path.with_suffix(".json.tmp")
        tmp_path.write_text(
            json.dumps(full_state, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
        tmp_path.replace(state_path)
    except Exception as exc:
        logger.debug("Could not save emoji hash state %s: %s", state_path, exc)


def _ordered_emoji_names(desired: dict[str, bytes]) -> list[str]:
    priority = [name for name in _PRIORITY_EMOJI_ORDER if name in desired]
    rest = [name for name in desired if name not in _PRIORITY_EMOJI_ORDER]
    return priority + rest


async def ensure_ui_application_emojis(bot: Any) -> UiEmojiRegistry:
    """Sync Szeckbot Application Emojis idempotently, updating changed assets by SHA-256."""
    raw_app_id = getattr(bot, "application_id", None)
    app_id = int(raw_app_id) if isinstance(raw_app_id, int) and raw_app_id > 0 else None
    app_key = str(app_id) if app_id is not None else "global"
    registry = (
        _REGISTRIES_BY_APP_ID.setdefault(app_id, UiEmojiRegistry())
        if app_id is not None
        else _GLOBAL_EMOJI_REGISTRY
    )

    fetch_fn = getattr(bot, "fetch_application_emojis", None)
    create_fn = getattr(bot, "create_application_emoji", None)
    if not callable(fetch_fn) or not callable(create_fn):
        return registry

    try:
        existing_list = await fetch_fn()
        by_name: dict[str, Any] = {str(e.name): e for e in existing_list}
    except Exception as exc:
        logger.debug("Could not fetch application emojis: %s", exc)
        return registry

    is_worker_bot = (
        bool(getattr(bot, "is_orchestra_worker", False))
        or int(getattr(bot, "bot_index", 0) or 0) > 0
    )
    update_global = not is_worker_bot

    # Populate immediately so active cards keep working while changed emojis sync.
    if by_name:
        _populate_registry(registry, by_name)
        if app_id is not None and (update_global or not _GLOBAL_EMOJI_REGISTRY._loaded):
            _populate_registry(_GLOBAL_EMOJI_REGISTRY, by_name)

    state_path = _emoji_hash_state_path(bot)
    full_state, saved_hashes = _load_hash_state(state_path, app_key)
    desired = build_asset_payloads()
    created_count = 0
    updated_count = 0
    unchanged_count = 0
    state_dirty = False

    try:
        for name in _ordered_emoji_names(desired):
            img_bytes = desired[name]
            digest = hashlib.sha256(img_bytes).hexdigest()
            existing = by_name.get(name)
            if existing is not None:
                if saved_hashes.get(name) == digest:
                    unchanged_count += 1
                    continue
                delete_fn = getattr(existing, "delete", None)
                if not callable(delete_fn):
                    unchanged_count += 1
                    continue
                try:
                    await delete_fn()
                    created = await create_fn(name=name, image=img_bytes)
                    by_name[name] = created
                    saved_hashes[name] = digest
                    state_dirty = True
                    updated_count += 1
                    if updated_count <= 6 or updated_count % 20 == 0:
                        _populate_registry(registry, by_name)
                        if app_id is not None and (
                            update_global or not _GLOBAL_EMOJI_REGISTRY._loaded
                        ):
                            _populate_registry(_GLOBAL_EMOJI_REGISTRY, by_name)
                    if state_path is not None:
                        await asyncio.sleep(0.25)
                except Exception as exc:
                    logger.debug("Could not update application emoji %s: %s", name, exc)
                continue
            try:
                created = await create_fn(name=name, image=img_bytes)
                by_name[name] = created
                saved_hashes[name] = digest
                state_dirty = True
                created_count += 1
                logger.info("Created Application Emoji %s", name)
                if state_path is not None:
                    await asyncio.sleep(0.25)
            except Exception as exc:
                logger.debug("Could not create application emoji %s: %s", name, exc)
    finally:
        if state_path is not None and state_dirty:
            _save_hash_state(state_path, full_state, app_key, saved_hashes)

    _populate_registry(registry, by_name)
    if app_id is not None and (update_global or not _GLOBAL_EMOJI_REGISTRY._loaded):
        _populate_registry(_GLOBAL_EMOJI_REGISTRY, by_name)

    if created_count or updated_count:
        logger.info(
            "Synced Application Emojis: created=%d updated=%d unchanged=%d",
            created_count,
            updated_count,
            unchanged_count,
        )
    return registry
