"""Per-guild queue data structure with fair-play interleaving, smart shuffle, loop modes, and history."""

from __future__ import annotations

import random
import re
from collections import deque
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from szeckbot.providers.models import SponsorSegment, TrackMetadata


class LoopMode(StrEnum):
    OFF = "off"
    TRACK = "track"
    QUEUE = "queue"

    def next_mode(self) -> LoopMode:
        order = (LoopMode.OFF, LoopMode.TRACK, LoopMode.QUEUE)
        idx = order.index(self)
        return order[(idx + 1) % len(order)]


@dataclass(slots=True)
class QueuedTrack:
    metadata: TrackMetadata
    requester_id: int
    requester_name: str
    request_channel_id: int
    sponsor_segments: list[SponsorSegment] = field(default_factory=list)
    retry_count: int = 0
    recovery_attempts: int = 0
    upvotes: set[int] = field(default_factory=set)


def _normalized_artist_key(artist: str) -> str:
    cleaned = re.sub(r"\s*-\s*topic$", "", artist.strip(), flags=re.IGNORECASE)
    return re.sub(r"[^a-z0-9]+", " ", cleaned.lower()).strip()


def _normalized_track_key(meta: TrackMetadata) -> str:
    title = re.sub(r"[^a-z0-9]+", " ", meta.title.lower()).strip()
    artist = _normalized_artist_key(meta.artist)
    return f"{artist}|{title}"


class GuildQueue:
    """Thread-unsafe queue operated strictly under GuildPlayer.lock."""

    def __init__(self, *, max_history: int = 50, max_undo: int = 10) -> None:
        self._items: list[QueuedTrack] = []
        self._history: deque[QueuedTrack] = deque(maxlen=max_history)
        self._undo_stack: deque[tuple[str, list[QueuedTrack]]] = deque(maxlen=max_undo)

    @property
    def can_undo(self) -> bool:
        return bool(self._undo_stack)

    @property
    def last_undo_label(self) -> str | None:
        return self._undo_stack[-1][0] if self._undo_stack else None

    def _push_undo(self, label: str) -> None:
        self._undo_stack.append((label, list(self._items)))

    def undo(self) -> tuple[str, int] | None:
        """Restore the most recent destructive/reordering queue snapshot.

        Returns ``(action_label, restored_count)`` or ``None`` if no snapshot is available.
        """
        if not self._undo_stack:
            return None
        label, snapshot = self._undo_stack.pop()
        self._items = list(snapshot)
        return label, len(self._items)

    def __len__(self) -> int:
        return len(self._items)

    @property
    def items(self) -> list[QueuedTrack]:
        return list(self._items)

    @property
    def history(self) -> list[QueuedTrack]:
        return list(self._history)

    def peek_next(self) -> QueuedTrack | None:
        return self._items[0] if self._items else None

    def count_for_requester(self, requester_id: int) -> int:
        return sum(1 for item in self._items if item.requester_id == requester_id)

    def has_duplicate(self, meta: TrackMetadata) -> bool:
        norm = _normalized_track_key(meta)
        for item in self._items:
            if item.metadata.webpage_url == meta.webpage_url:
                return True
            if norm != "|" and _normalized_track_key(item.metadata) == norm:
                return True
        return False

    def add(self, track: QueuedTrack, *, play_next: bool = False, fair_queue: bool = False) -> int:
        """Add a track and return its 1-based position in the queue."""
        if play_next:
            self._items.insert(0, track)
            return 1
        if fair_queue and self._items:
            idx = self._find_fair_insert_index(track.requester_id)
            self._items.insert(idx, track)
            return idx + 1
        self._items.append(track)
        return len(self._items)

    def add_many(self, tracks: list[QueuedTrack], *, fair_queue: bool = False) -> list[int]:
        positions: list[int] = []
        for track in tracks:
            positions.append(self.add(track, fair_queue=fair_queue))
        return positions

    def _find_fair_insert_index(self, requester_id: int) -> int:
        """Compute round-robin insertion index so no single user monopolizes consecutive slots."""
        user_count = sum(1 for item in self._items if item.requester_id == requester_id)
        seen_per_user: dict[int, int] = {}
        for idx, item in enumerate(self._items):
            cnt = seen_per_user.get(item.requester_id, 0) + 1
            seen_per_user[item.requester_id] = cnt
            if cnt > user_count + 1:
                return idx
        return len(self._items)

    def remove(self, index: int) -> QueuedTrack:
        if not (1 <= index <= len(self._items)):
            raise IndexError(f"Queue position {index} is out of range (1..{len(self._items)}).")
        self._push_undo(f"remove #{index}")
        return self._items.pop(index - 1)

    def remove_range(self, start: int, end: int) -> list[QueuedTrack]:
        if start > end:
            raise ValueError("Start index must be less than or equal to end index.")
        if not (1 <= start <= len(self._items)) or not (1 <= end <= len(self._items)):
            raise IndexError(f"Range {start}-{end} is out of bounds (1..{len(self._items)}).")
        self._push_undo(f"remove #{start}-{end}")
        removed = self._items[start - 1 : end]
        del self._items[start - 1 : end]
        return removed

    def remove_by_requester(self, requester_id: int) -> int:
        before = len(self._items)
        kept = [item for item in self._items if item.requester_id != requester_id]
        removed = before - len(kept)
        if removed > 0:
            self._push_undo(f"remove {removed} track(s) by user")
            self._items = kept
        return removed

    def search(self, query: str) -> list[tuple[int, QueuedTrack]]:
        needle = query.strip().lower()
        if not needle:
            return []
        return [
            (idx, item)
            for idx, item in enumerate(self._items, start=1)
            if needle in item.metadata.title.lower() or needle in item.metadata.artist.lower()
        ]

    def filter_by_requester(self, requester_id: int) -> list[tuple[int, QueuedTrack]]:
        return [
            (idx, item)
            for idx, item in enumerate(self._items, start=1)
            if item.requester_id == requester_id
        ]

    def move(self, from_index: int, to_index: int) -> QueuedTrack:
        if not (1 <= from_index <= len(self._items)) or not (1 <= to_index <= len(self._items)):
            raise IndexError("Move index is out of range.")
        if from_index != to_index:
            self._push_undo(f"move #{from_index}→#{to_index}")
        track = self._items.pop(from_index - 1)
        self._items.insert(to_index - 1, track)
        return track

    def swap(self, index_a: int, index_b: int) -> tuple[QueuedTrack, QueuedTrack]:
        if not (1 <= index_a <= len(self._items)) or not (1 <= index_b <= len(self._items)):
            raise IndexError("Swap index is out of range.")
        if index_a != index_b:
            self._push_undo(f"swap #{index_a}↔#{index_b}")
        i, j = index_a - 1, index_b - 1
        self._items[i], self._items[j] = self._items[j], self._items[i]
        return self._items[i], self._items[j]

    def jump(self, index: int) -> QueuedTrack:
        return self.remove(index)

    def remove_positions(self, positions: set[int]) -> list[QueuedTrack]:
        """Remove multiple 1-based queue positions atomically with a single undo snapshot."""
        valid = {p for p in positions if 1 <= p <= len(self._items)}
        if not valid:
            return []
        self._push_undo(f"bulk remove ({len(valid)})")
        removed: list[QueuedTrack] = []
        kept: list[QueuedTrack] = []
        for idx, item in enumerate(self._items, start=1):
            if idx in valid:
                removed.append(item)
            else:
                kept.append(item)
        self._items = kept
        return removed

    def move_positions_to_top(self, positions: set[int]) -> int:
        """Move selected 1-based positions to the front, preserving their relative order."""
        valid = {p for p in positions if 1 <= p <= len(self._items)}
        if not valid:
            return 0
        self._push_undo(f"move {len(valid)} to top")
        selected: list[QueuedTrack] = []
        rest: list[QueuedTrack] = []
        for idx, item in enumerate(self._items, start=1):
            if idx in valid:
                selected.append(item)
            else:
                rest.append(item)
        self._items = selected + rest
        return len(selected)

    def toggle_upvote(self, position: int, user_id: int) -> tuple[QueuedTrack, bool, int]:
        """Toggle a listener's upvote on a queued track and stably sort higher-voted tracks up.

        Returns ``(track, is_now_upvoted, new_1based_position)``.
        """
        if not (1 <= position <= len(self._items)):
            raise IndexError(f"Queue position {position} is out of range (1..{len(self._items)}).")
        track = self._items[position - 1]
        if user_id in track.upvotes:
            track.upvotes.remove(user_id)
            upvoted = False
        else:
            track.upvotes.add(user_id)
            upvoted = True
        # Stable descending sort by vote count keeps ties in original queue order.
        self._items.sort(key=lambda item: len(item.upvotes), reverse=True)
        new_pos = next(idx for idx, item in enumerate(self._items, start=1) if item is track)
        return track, upvoted, new_pos

    def shuffle(self) -> None:
        if len(self._items) >= 2:
            self._push_undo("shuffle")
        random.shuffle(self._items)

    def reverse(self) -> int:
        """Reverse the upcoming queue order in place and return the item count."""
        if len(self._items) >= 2:
            self._push_undo("reverse")
        self._items.reverse()
        return len(self._items)

    def sort_by(self, field: str, *, reverse: bool = False) -> int:
        """Sort upcoming tracks by title, artist, duration, or requester (undo-aware)."""
        norm_field = (field or "title").strip().lower()
        if norm_field not in {"title", "artist", "duration", "requester"}:
            raise ValueError(f"Unsupported sort field: {field}")
        if len(self._items) < 2:
            return len(self._items)
        if norm_field == "duration":
            known = [t for t in self._items if t.metadata.duration and t.metadata.duration > 0]
            unknown = [
                t for t in self._items if not (t.metadata.duration and t.metadata.duration > 0)
            ]
            known.sort(
                key=lambda t: (
                    int(t.metadata.duration or 0),
                    (t.metadata.title or "").lower(),
                ),
                reverse=reverse,
            )
            reordered = known + unknown
        elif norm_field == "artist":
            reordered = sorted(
                self._items,
                key=lambda t: (
                    (t.metadata.artist or "").lower(),
                    (t.metadata.title or "").lower(),
                ),
                reverse=reverse,
            )
        elif norm_field == "requester":
            reordered = sorted(
                self._items,
                key=lambda t: (
                    (t.requester_name or "").lower(),
                    (t.metadata.title or "").lower(),
                ),
                reverse=reverse,
            )
        else:
            reordered = sorted(
                self._items,
                key=lambda t: (
                    (t.metadata.title or "").lower(),
                    (t.metadata.artist or "").lower(),
                ),
                reverse=reverse,
            )
        if reordered != self._items:
            self._push_undo(f"sort ({norm_field})")
            self._items = reordered
        return len(self._items)

    def move_user_tracks(self, user_id: int, *, to_top: bool = True) -> int:
        """Move all queued tracks requested by ``user_id`` to the top or bottom (undo-aware)."""
        target_uid = int(user_id)
        matching = [t for t in self._items if int(t.requester_id or 0) == target_uid]
        if not matching:
            return 0
        others = [t for t in self._items if int(t.requester_id or 0) != target_uid]
        reordered = matching + others if to_top else others + matching
        if reordered != self._items:
            self._push_undo(f"moveuser ({len(matching)} {'top' if to_top else 'bottom'})")
            self._items = reordered
        return len(matching)

    def smart_shuffle(self, *, recent_urls: set[str] | None = None) -> None:
        """Shuffle while spacing out identical artists and pushing recently played tracks later."""
        if len(self._items) < 2:
            return
        self._push_undo("smart shuffle")

        pool = list(self._items)
        random.shuffle(pool)

        recent = recent_urls or set()
        fresh = [t for t in pool if t.metadata.webpage_url not in recent]
        repeats = [t for t in pool if t.metadata.webpage_url in recent]

        def _spread_artists(
            items: list[QueuedTrack], *, prev_artist: str = ""
        ) -> list[QueuedTrack]:
            from collections import Counter

            remaining = list(items)
            artist_counts: Counter[str] = Counter(
                _normalized_artist_key(item.metadata.artist) for item in remaining
            )
            ordered: list[QueuedTrack] = []
            while remaining:
                last_artist = (
                    _normalized_artist_key(ordered[-1].metadata.artist) if ordered else prev_artist
                )
                best_idx = 0
                best_weight = -1
                for idx, cand in enumerate(remaining):
                    cand_artist = _normalized_artist_key(cand.metadata.artist)
                    differs = not last_artist or not cand_artist or cand_artist != last_artist
                    if not differs:
                        continue
                    weight = artist_counts.get(cand_artist, 0) if cand_artist else 0
                    if weight > best_weight:
                        best_weight = weight
                        best_idx = idx
                picked = remaining.pop(best_idx)
                picked_artist = _normalized_artist_key(picked.metadata.artist)
                if picked_artist:
                    artist_counts[picked_artist] -= 1
                ordered.append(picked)
            return ordered

        ordered_fresh = _spread_artists(fresh)
        seam_artist = (
            _normalized_artist_key(ordered_fresh[-1].metadata.artist) if ordered_fresh else ""
        )
        ordered_repeats = _spread_artists(repeats, prev_artist=seam_artist)
        self._items = ordered_fresh + ordered_repeats

    def clear(self) -> int:
        count = len(self._items)
        if count > 0:
            self._push_undo(f"clear ({count} tracks)")
        self._items.clear()
        return count

    def dedupe(self) -> int:
        seen_urls: set[str] = set()
        seen_norm: set[str] = set()
        kept: list[QueuedTrack] = []
        removed = 0
        for item in self._items:
            key = item.metadata.webpage_url
            norm = _normalized_track_key(item.metadata)
            if key in seen_urls or (norm != "|" and norm in seen_norm):
                removed += 1
            else:
                seen_urls.add(key)
                if norm != "|":
                    seen_norm.add(norm)
                kept.append(item)
        if removed > 0:
            self._push_undo(f"dedupe ({removed} removed)")
        self._items = kept
        return removed

    def leave_cleanup(self, present_member_ids: set[int]) -> int:
        kept = [item for item in self._items if item.requester_id in present_member_ids]
        removed = len(self._items) - len(kept)
        if removed > 0:
            self._push_undo(f"leave cleanup ({removed} removed)")
        self._items = kept
        return removed

    def total_duration_seconds(self) -> int:
        return sum(
            item.metadata.duration
            for item in self._items
            if item.metadata.duration and item.metadata.duration > 0
        )

    def export_tracks(self, current: QueuedTrack | None = None) -> list[dict[str, Any]]:
        rows: list[QueuedTrack] = []
        if current is not None:
            rows.append(current)
        rows.extend(self._items)
        return [
            {
                "track_id": t.metadata.track_id,
                "title": t.metadata.title,
                "artist": t.metadata.artist,
                "url": t.metadata.webpage_url,
                "provider": t.metadata.provider,
                "duration": t.metadata.duration,
                "thumbnail_url": t.metadata.thumbnail_url,
                "requester_id": t.requester_id,
                "requester_name": t.requester_name,
            }
            for t in rows
        ]

    def push_history(self, track: QueuedTrack) -> None:
        self._history.append(track)

    def pop_previous(self) -> QueuedTrack | None:
        if not self._history:
            return None
        return self._history.pop()

    def pop_next(self, current: QueuedTrack | None, loop_mode: LoopMode) -> QueuedTrack | None:
        if current is not None:
            if loop_mode == LoopMode.TRACK:
                return current
            self.push_history(current)
            if loop_mode == LoopMode.QUEUE:
                self._items.append(current)

        if not self._items:
            return None
        return self._items.pop(0)
