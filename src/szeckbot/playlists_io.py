"""Shared lossless JSON and plain-text playlist import/export helpers."""

from __future__ import annotations

import json
from typing import Any
from urllib.parse import urlsplit


def _is_valid_http_url(raw: str) -> bool:
    try:
        parsed = urlsplit(raw.strip())
    except ValueError:
        return False
    return parsed.scheme.lower() in {"http", "https"} and bool(parsed.netloc)


def parse_playlist_import_payload(
    raw_bytes: bytes,
    *,
    max_items: int = 100,
) -> tuple[str | None, list[dict[str, Any]]]:
    """Parse a Szeckbot JSON playlist export or plain-text newline URL list.

    Returns ``(suggested_name, tracks)`` where each track dict has ``url``, ``title``,
    ``artist``, ``duration``, and ``provider``. Raises ``ValueError`` on malformed input.
    """
    text = raw_bytes.decode("utf-8", errors="strict").strip()
    if not text:
        raise ValueError("Playlist import payload is empty.")

    cap = max(1, min(1000, int(max_items)))
    if text.startswith("{") or text.startswith("["):
        try:
            data = json.loads(text)
        except json.JSONDecodeError as exc:
            raise ValueError(f"Invalid playlist JSON: {exc}") from exc

        suggested_name: str | None = None
        if isinstance(data, dict):
            raw_name = str(data.get("name") or "").strip()
            suggested_name = raw_name[:60] if raw_name else None
            raw_items = data.get("items") or data.get("tracks")
            if not isinstance(raw_items, list):
                raise ValueError("Playlist JSON must contain an 'items' or 'tracks' array.")
        elif isinstance(data, list):
            raw_items = data
        else:
            raise ValueError("Playlist JSON must be an object or array.")

        parsed: list[dict[str, Any]] = []
        for entry in raw_items:
            if not isinstance(entry, dict):
                continue
            url = str(entry.get("url") or "").strip()
            if not _is_valid_http_url(url):
                continue
            title = str(entry.get("title") or url).strip()[:160]
            artist = str(entry.get("artist") or "Unknown").strip()[:120]
            raw_dur = entry.get("duration")
            dur = int(raw_dur) if isinstance(raw_dur, (int, float)) and raw_dur > 0 else None
            provider = str(entry.get("provider") or "direct").strip()[:32] or "direct"
            parsed.append(
                {
                    "url": url[:500],
                    "title": title,
                    "artist": artist,
                    "duration": dur,
                    "provider": provider,
                }
            )
            if len(parsed) >= cap:
                break
        if not parsed:
            raise ValueError("No valid HTTP(S) track entries found in playlist JSON.")
        return suggested_name, parsed

    # Plain-text URL list (skip blank lines and '#' comments)
    tracks: list[dict[str, Any]] = []
    for line in text.splitlines():
        candidate = line.strip()
        if not candidate or candidate.startswith("#"):
            continue
        if not _is_valid_http_url(candidate):
            continue
        tracks.append(
            {
                "url": candidate[:500],
                "title": candidate[:160],
                "artist": "Imported URL",
                "duration": None,
                "provider": "direct",
            }
        )
        if len(tracks) >= cap:
            break
    if not tracks:
        raise ValueError("No valid HTTP(S) URLs found in playlist text.")
    return None, tracks


def format_playlist_export_text(items: list[Any]) -> str:
    """Render playlist items as a plain-text newline-separated URL list."""
    urls: list[str] = []
    for item in items:
        raw_url = item.get("url") if isinstance(item, dict) else getattr(item, "url", "")
        clean = str(raw_url or "").strip()
        if clean:
            urls.append(clean)
    return ("\n".join(urls) + "\n") if urls else ""
