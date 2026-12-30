"""Pure, zero-dependency autoplay taste steering and variety ranking helpers."""

from __future__ import annotations

import random
import re
from collections.abc import Iterable, Sequence
from typing import Any, TypeVar

T = TypeVar("T")

_TOPIC_SUFFIX_RE = re.compile(r"\s*[-\u2013\u2014]\s*topic\s*$", re.IGNORECASE)
_ARTIST_NOISE_RE = re.compile(
    r"\b(?:official(?:\s+(?:channel|music|audio))?|vevo)\b", re.IGNORECASE
)
_BRACKET_NOISE_RE = re.compile(
    r"[\(\[\{][^)\]\}]*\b("
    r"official|video|audio|lyric|lyrics|visualizer|hd|4k|mv|remaster(?:ed)?|"
    r"live|acoustic|edit|radio\s+edit|clean|explicit|full\s+song|hq|topic"
    r")\b[^)\]\}]*[\)\]\}]",
    re.IGNORECASE,
)
_FEAT_RE = re.compile(r"\s+(?:feat\.?|ft\.?|featuring)\s+.*$", re.IGNORECASE)
_NON_ALNUM_RE = re.compile(r"[^a-z0-9]+")
_MULTISPACE_RE = re.compile(r"\s+")


def normalize_artist_key(artist: str | None) -> str:
    """Normalize an artist label so topic channels and punctuation variants match."""
    raw = (artist or "").strip()
    if not raw:
        return ""
    cleaned = _TOPIC_SUFFIX_RE.sub("", raw)
    cleaned = _ARTIST_NOISE_RE.sub("", cleaned)
    cleaned = _NON_ALNUM_RE.sub(" ", cleaned.lower())
    cleaned = _MULTISPACE_RE.sub(" ", cleaned).strip()
    if cleaned in {"", "unknown", "unknown artist", "various artists"}:
        return ""
    return cleaned


def normalize_title_key(title: str | None) -> str:
    """Normalize a track title to deduplicate re-uploads, lyric videos, and edits."""
    raw = (title or "").strip()
    if not raw:
        return ""
    cleaned = _BRACKET_NOISE_RE.sub("", raw)
    cleaned = _FEAT_RE.sub("", cleaned)
    cleaned = _NON_ALNUM_RE.sub(" ", cleaned.lower())
    cleaned = _MULTISPACE_RE.sub(" ", cleaned).strip()
    return cleaned


def _attr(item: Any, name: str) -> str:
    val = getattr(item, name, "")
    return str(val or "").strip()


def _score_autoplay_candidates(
    candidates: Sequence[T],
    *,
    seed_artist: str = "",
    mode: str = "balanced",
    exclude_urls: Iterable[str] = (),
    exclude_track_ids: Iterable[str] = (),
    skipped_artists: Iterable[str] = (),
    recent_titles: Iterable[str] = (),
    recent_artists: Sequence[str] = (),
    preferred_artists: Iterable[str] = (),
) -> list[tuple[float, int, T]]:
    if not candidates:
        return []

    norm_mode = (mode or "balanced").strip().lower()
    if norm_mode not in {"balanced", "discovery", "artist", "chill"}:
        norm_mode = "balanced"

    excluded_url_set = {u.strip() for u in exclude_urls if u and u.strip()}
    excluded_id_set = {tid.strip() for tid in exclude_track_ids if tid and tid.strip()}

    filtered: list[tuple[int, T]] = []
    for idx, cand in enumerate(candidates):
        url = _attr(cand, "webpage_url")
        tid = _attr(cand, "track_id")
        if (url and url in excluded_url_set) or (tid and tid in excluded_id_set):
            continue
        filtered.append((idx, cand))

    if not filtered:
        filtered = list(enumerate(candidates))

    seed_artist_norm = normalize_artist_key(seed_artist)
    skipped_norm = {normalize_artist_key(a) for a in skipped_artists} - {""}
    recent_titles_norm = {normalize_title_key(t) for t in recent_titles} - {""}
    preferred_norm = {normalize_artist_key(a) for a in preferred_artists} - {""}

    recent_artist_list = [normalize_artist_key(a) for a in recent_artists]
    recent_artist_list = [a for a in recent_artist_list if a]
    immediate_artist = recent_artist_list[-1] if recent_artist_list else seed_artist_norm
    recent_artist_set = set(recent_artist_list)

    scored: list[tuple[float, int, T]] = []
    seen_title_keys: set[str] = set()

    for idx, cand in filtered:
        artist_key = normalize_artist_key(_attr(cand, "artist"))
        raw_title = _attr(cand, "title")
        title_key = normalize_title_key(raw_title)

        # Preserve subtle provider relevance ordering (earlier = slightly higher).
        score = max(0.0, 6.0 - (idx * 0.6))

        # Suppress disliked / early-skipped artists across Topic/VEVO/case variants.
        if artist_key and artist_key in skipped_norm:
            score -= 100.0

        # Suppress duplicate titles already played this session or repeated in batch.
        if title_key:
            if title_key in recent_titles_norm:
                score -= 50.0
            elif title_key in seen_title_keys:
                score -= 25.0
            else:
                seen_title_keys.add(title_key)

        # Apply mode-specific artist affinity and cooldown.
        if norm_mode == "artist":
            if seed_artist_norm and artist_key == seed_artist_norm:
                score += 16.0
        elif norm_mode == "discovery":
            if artist_key and artist_key == immediate_artist:
                score -= 22.0
            elif artist_key and artist_key in recent_artist_set:
                score -= 12.0
            else:
                score += 6.0
        elif norm_mode == "chill":
            if artist_key and artist_key == immediate_artist:
                score -= 16.0
            elif artist_key and artist_key in recent_artist_set:
                score -= 8.0
            lower_title = raw_title.lower()
            if any(
                hint in lower_title
                for hint in ("acoustic", "chill", "lofi", "lo-fi", "ambient", "piano", "soft")
            ):
                score += 5.0
            if any(
                hint in lower_title for hint in ("bass boost", "nightcore", "hardstyle", "sped up")
            ):
                score -= 12.0
        else:  # balanced
            if artist_key and artist_key == immediate_artist:
                score -= 16.0
            elif artist_key and artist_key in recent_artist_set:
                score -= 8.0

        # Positive steering from cleanly played / server-preferred artists.
        if artist_key and artist_key in preferred_norm and artist_key not in skipped_norm:
            if norm_mode == "discovery":
                score += 2.0
            elif norm_mode == "artist":
                score += 8.0
            else:
                score += 10.0

        scored.append((score, idx, cand))

    scored.sort(key=lambda entry: (-entry[0], entry[1]))
    return scored


def rank_autoplay_candidates(
    candidates: Sequence[T],
    *,
    seed_artist: str = "",
    mode: str = "balanced",
    exclude_urls: Iterable[str] = (),
    exclude_track_ids: Iterable[str] = (),
    skipped_artists: Iterable[str] = (),
    recent_titles: Iterable[str] = (),
    recent_artists: Sequence[str] = (),
    preferred_artists: Iterable[str] = (),
) -> list[T]:
    """Rank autoplay candidates with taste steering, artist cooldown, and deduplication.

    Candidates matching excluded URLs/track IDs are removed when alternatives exist.
    Normalized disliked/early-skipped artists and recently played normalized titles
    are heavily downweighted so re-uploads and ``Artist - Topic`` variants do not slip
    past user taste signals.
    """
    return [
        entry[2]
        for entry in _score_autoplay_candidates(
            candidates,
            seed_artist=seed_artist,
            mode=mode,
            exclude_urls=exclude_urls,
            exclude_track_ids=exclude_track_ids,
            skipped_artists=skipped_artists,
            recent_titles=recent_titles,
            recent_artists=recent_artists,
            preferred_artists=preferred_artists,
        )
    ]


def choose_autoplay_candidate(
    candidates: Sequence[T],
    *,
    seed_artist: str = "",
    mode: str = "balanced",
    exclude_urls: Iterable[str] = (),
    exclude_track_ids: Iterable[str] = (),
    skipped_artists: Iterable[str] = (),
    recent_titles: Iterable[str] = (),
    recent_artists: Sequence[str] = (),
    preferred_artists: Iterable[str] = (),
    top_k: int = 3,
    rng: random.Random | None = None,
) -> T | None:
    """Rank autoplay candidates and select among the top non-disliked matches for variety."""
    scored = _score_autoplay_candidates(
        candidates,
        seed_artist=seed_artist,
        mode=mode,
        exclude_urls=exclude_urls,
        exclude_track_ids=exclude_track_ids,
        skipped_artists=skipped_artists,
        recent_titles=recent_titles,
        recent_artists=recent_artists,
        preferred_artists=preferred_artists,
    )
    if not scored:
        return None

    skipped_norm = {normalize_artist_key(a) for a in skipped_artists} - {""}
    recent_titles_norm = {normalize_title_key(t) for t in recent_titles} - {""}

    clean_pool = [
        (score, cand)
        for score, _, cand in scored
        if (normalize_artist_key(_attr(cand, "artist")) not in skipped_norm)
        and (normalize_title_key(_attr(cand, "title")) not in recent_titles_norm)
    ]
    pool = (
        clean_pool
        if clean_pool
        else [
            (score, cand)
            for score, _, cand in scored
            if normalize_artist_key(_attr(cand, "artist")) not in skipped_norm
        ]
    )
    if not pool:
        pool = [(score, cand) for score, _, cand in scored]

    # Do not let the variety window pull in heavily penalized recent/duplicate artists
    # when markedly stronger candidates exist.
    best_score = pool[0][0]
    strong_pool = [cand for score, cand in pool if score >= best_score - 10.0]
    if not strong_pool:
        strong_pool = [pool[0][1]]

    window_size = max(1, min(top_k, len(strong_pool)))
    top_slice = strong_pool[:window_size]
    if len(top_slice) == 1:
        return top_slice[0]

    chooser = rng if rng is not None else random
    # Front-weighted selection: top match favored while keeping genuine variety.
    weights = [window_size - i for i in range(window_size)]
    return chooser.choices(top_slice, weights=weights, k=1)[0]
