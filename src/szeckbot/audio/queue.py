"""Per-guild queue data structure with fair-play interleaving, smart shuffle, loop modes, and history."""

from __future__ import annotations

import random
import re
from collections import Counter, deque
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
    play_next: bool = False
    pending_resume_position: float = 0.0


@dataclass(slots=True)
class _UndoEntry:
    label: str
    kind: str  # "reorder" | "restore"
    order: list[QueuedTrack] = field(default_factory=list)
    restores: list[tuple[int, QueuedTrack, QueuedTrack | None, QueuedTrack | None]] = field(
        default_factory=list
    )


def _normalized_artist_key(artist: str) -> str:
    cleaned = re.sub(r"\s*-\s*topic$", "", artist.strip(), flags=re.IGNORECASE)
    return re.sub(r"[^a-z0-9]+", " ", cleaned.lower()).strip()


def _normalized_track_key(meta: TrackMetadata) -> str:
    title = re.sub(r"[^a-z0-9]+", " ", meta.title.lower()).strip()
    artist = _normalized_artist_key(meta.artist)
    return f"{artist}|{title}"


def _is_fair_order(items: list[QueuedTrack]) -> bool:
    """Return True when requester tracks are round-robin interleaved as evenly as possible.

    A requester that has more tracks than another is allowed to have extra tracks
    once the other requester has run out; no requester may get two ahead of another
    requester that still has tracks remaining.
    """
    if len({t.requester_id for t in items}) <= 1:
        return True
    totals = Counter(t.requester_id for t in items)
    counts: Counter[int] = Counter()
    for item in items:
        counts[item.requester_id] += 1
        for other_id, other_total in totals.items():
            if other_id == item.requester_id:
                continue
            # The other requester still has tracks queued, so fairness must hold.
            if counts[other_id] < other_total and counts[item.requester_id] - counts[other_id] > 1:
                return False
    return True


class GuildQueue:
    """Thread-unsafe queue operated strictly under GuildPlayer.lock.

    Ordering precedence (highest first):

    1. Tracks added with ``play_next=True`` stay in a protected front lane
       (newest request first). Voting and fair-queue insertion never move a
       regular track ahead of them.
    2. Explicit queue edits (move/swap/sort/shuffle/reverse/moveuser/clear/undo)
       and fair-queue round-robin insertion establish the base order.
    3. Upvotes bubble only the voted regular track past neighbours with strictly
       fewer votes (or back down past neighbours with strictly more votes when
       unvoted). Equal votes keep existing order, other tracks are never
       reordered, and a fair-balanced queue is never made unfair by a vote.
    4. Normal arrival order (FIFO).
    """

    def __init__(self, *, max_history: int = 50, max_undo: int = 10) -> None:
        self._items: list[QueuedTrack] = []
        self._history: deque[QueuedTrack] = deque(maxlen=max_history)
        self._undo_stack: deque[_UndoEntry] = deque(maxlen=max_undo)
        self.fair_queue_enabled: bool = False

    @property
    def can_undo(self) -> bool:
        return bool(self._undo_stack)

    @property
    def last_undo_label(self) -> str | None:
        return self._undo_stack[-1].label if self._undo_stack else None

    def set_fair_queue(self, enabled: bool) -> None:
        """Track whether fair-queue ordering is active for vote/fairness precedence."""
        self.fair_queue_enabled = bool(enabled)

    def _push_reorder_undo(self, label: str) -> None:
        self._undo_stack.append(_UndoEntry(label=label, kind="reorder", order=list(self._items)))

    def _push_restore_undo(
        self,
        label: str,
        entries: list[tuple[int, QueuedTrack, QueuedTrack | None, QueuedTrack | None]],
    ) -> None:
        self._undo_stack.append(_UndoEntry(label=label, kind="restore", restores=entries))

    def _removal_entry(
        self, index: int
    ) -> tuple[int, QueuedTrack, QueuedTrack | None, QueuedTrack | None]:
        track = self._items[index]
        prev_track = self._items[index - 1] if index > 0 else None
        next_track = self._items[index + 1] if index + 1 < len(self._items) else None
        return index, track, prev_track, next_track

    def undo(self) -> tuple[str, int] | None:
        """Reverse only the most recent queue operation, preserving later changes.

        Removed tracks are reinserted relative to their surviving neighbours;
        reorders restore the old relative order of tracks that are still queued.
        Tracks added after the operation remain, and tracks that already started
        playing or were removed later are never resurrected.
        """
        if not self._undo_stack:
            return None
        entry = self._undo_stack.pop()
        if entry.kind == "reorder":
            present_ids = {id(t) for t in self._items}
            desired = [t for t in entry.order if id(t) in present_ids]
            if desired:
                old_ids = {id(t) for t in entry.order}
                iterator = iter(desired)
                self._items = [
                    next(iterator) if id(item) in old_ids else item for item in self._items
                ]
        else:
            for orig_idx, track, prev_ref, next_ref in entry.restores:
                if any(item is track for item in self._items):
                    continue
                insert_idx: int | None = None
                if prev_ref is not None:
                    for idx, item in enumerate(self._items):
                        if item is prev_ref:
                            insert_idx = idx + 1
                            break
                if insert_idx is None and next_ref is not None:
                    for idx, item in enumerate(self._items):
                        if item is next_ref:
                            insert_idx = idx
                            break
                if insert_idx is None:
                    insert_idx = min(orig_idx, len(self._items))
                self._items.insert(insert_idx, track)
        return entry.label, len(self._items)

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

    def _split_play_next(self) -> tuple[list[QueuedTrack], list[QueuedTrack]]:
        return (
            [item for item in self._items if item.play_next],
            [item for item in self._items if not item.play_next],
        )

    def add(self, track: QueuedTrack, *, play_next: bool = False, fair_queue: bool = False) -> int:
        """Add a track and return its 1-based position in the queue."""
        track.play_next = bool(play_next)
        if fair_queue:
            self.fair_queue_enabled = True
        if play_next:
            self._items.insert(0, track)
            return 1
        if fair_queue:
            front, normal = self._split_play_next()
            if normal:
                rel_idx = self._find_fair_insert_index(track.requester_id, normal)
                if rel_idx < len(normal):
                    abs_idx = next(
                        idx for idx, item in enumerate(self._items) if item is normal[rel_idx]
                    )
                    self._items.insert(abs_idx, track)
                else:
                    self._items.append(track)
            else:
                self._items = [*front, track]
            return self._items.index(track) + 1
        self._items.append(track)
        return len(self._items)

    def add_many(self, tracks: list[QueuedTrack], *, fair_queue: bool = False) -> list[int]:
        positions: list[int] = []
        for track in tracks:
            positions.append(self.add(track, fair_queue=fair_queue))
        return positions

    def _find_fair_insert_index(self, requester_id: int, items: list[QueuedTrack]) -> int:
        """Compute round-robin insertion index so no single user monopolizes consecutive slots."""
        user_count = sum(1 for item in items if item.requester_id == requester_id)
        seen_per_user: dict[int, int] = {}
        for idx, item in enumerate(items):
            cnt = seen_per_user.get(item.requester_id, 0) + 1
            seen_per_user[item.requester_id] = cnt
            if cnt > user_count + 1:
                return idx
        return len(items)

    def _pop_index(self, index: int) -> QueuedTrack:
        if not (1 <= index <= len(self._items)):
            raise IndexError(f"Queue position {index} is out of range (1..{len(self._items)}).")
        return self._items.pop(index - 1)

    def remove(self, index: int) -> QueuedTrack:
        if not (1 <= index <= len(self._items)):
            raise IndexError(f"Queue position {index} is out of range (1..{len(self._items)}).")
        entry = self._removal_entry(index - 1)
        self._push_restore_undo(f"remove #{index}", [entry])
        return self._items.pop(index - 1)

    def remove_range(self, start: int, end: int) -> list[QueuedTrack]:
        if start > end:
            raise ValueError("Start index must be less than or equal to end index.")
        if not (1 <= start <= len(self._items)) or not (1 <= end <= len(self._items)):
            raise IndexError(f"Range {start}-{end} is out of bounds (1..{len(self._items)}).")
        entries = [self._removal_entry(idx) for idx in range(start - 1, end)]
        self._push_restore_undo(f"remove #{start}-#{end}", entries)
        removed = self._items[start - 1 : end]
        del self._items[start - 1 : end]
        return removed

    def remove_by_requester(self, requester_id: int) -> int:
        entries = [
            self._removal_entry(idx)
            for idx, item in enumerate(self._items)
            if item.requester_id == requester_id
        ]
        if not entries:
            return 0
        removed_ids = {id(track) for _, track, _, _ in entries}
        self._push_restore_undo(
            f"remove {len(entries)} track(s) by user",
            entries,
        )
        self._items = [item for item in self._items if id(item) not in removed_ids]
        return len(entries)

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
            self._push_reorder_undo(f"move #{from_index}→#{to_index}")
        track = self._items.pop(from_index - 1)
        self._items.insert(to_index - 1, track)
        return track

    def swap(self, index_a: int, index_b: int) -> tuple[QueuedTrack, QueuedTrack]:
        if not (1 <= index_a <= len(self._items)) or not (1 <= index_b <= len(self._items)):
            raise IndexError("Swap index is out of range.")
        if index_a != index_b:
            self._push_reorder_undo(f"swap #{index_a}↔#{index_b}")
        i, j = index_a - 1, index_b - 1
        self._items[i], self._items[j] = self._items[j], self._items[i]
        return self._items[i], self._items[j]

    def jump(self, index: int) -> QueuedTrack:
        """Remove and return a track for immediate playback (not an undoable queue edit)."""
        return self._pop_index(index)

    def remove_positions(self, positions: set[int]) -> list[QueuedTrack]:
        """Remove multiple 1-based queue positions atomically with a single undo snapshot."""
        valid = {p for p in positions if 1 <= p <= len(self._items)}
        if not valid:
            return []
        entries = [self._removal_entry(pos - 1) for pos in sorted(valid)]
        self._push_restore_undo(f"bulk remove ({len(valid)})", entries)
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
        front, normal = self._split_play_next()
        selected_front = [
            item for idx, item in enumerate(self._items, start=1) if item.play_next and idx in valid
        ]
        selected_normal = [
            item
            for idx, item in enumerate(self._items, start=1)
            if not item.play_next and idx in valid
        ]
        if not selected_front and not selected_normal:
            return 0
        reordered_front = selected_front + [
            item for item in front if not any(item is s for s in selected_front)
        ]
        reordered_normal = selected_normal + [
            item for item in normal if not any(item is s for s in selected_normal)
        ]
        reordered = reordered_front + reordered_normal
        if [id(t) for t in reordered] == [id(t) for t in self._items]:
            return 0
        self._push_reorder_undo(f"move {len(selected_front) + len(selected_normal)} to top")
        self._items = reordered
        return len(selected_front) + len(selected_normal)

    def _swap_preserves_fairness(self, idx_a: int, idx_b: int) -> bool:
        if not self.fair_queue_enabled:
            return True
        normal_now = [item for item in self._items if not item.play_next]
        if not _is_fair_order(normal_now):
            # A manual reorder already established precedence; do not block votes on it.
            return True
        trial = list(self._items)
        trial[idx_a], trial[idx_b] = trial[idx_b], trial[idx_a]
        return _is_fair_order([item for item in trial if not item.play_next])

    def toggle_upvote(self, position: int, user_id: int) -> tuple[QueuedTrack, bool, int]:
        """Toggle a listener's upvote on a queued track and bubble it one step at a time.

        Play-next tracks keep their front lane and order. Regular tracks move only
        when they pass a neighbour with a strictly lower (on upvote) or strictly
        higher (when removing an upvote) vote count, preserving all other tracks'
        relative order and active fair-queue balance.

        Returns ``(track, is_now_upvoted, new_1based_position)``.
        """
        if not (1 <= position <= len(self._items)):
            raise IndexError(f"Queue position {position} is out of range (1..{len(self._items)}).")
        index = position - 1
        track = self._items[index]
        if user_id in track.upvotes:
            track.upvotes.remove(user_id)
            upvoted = False
        else:
            track.upvotes.add(user_id)
            upvoted = True
        if track.play_next:
            return track, upvoted, position

        if upvoted:
            while index > 0:
                neighbour_idx = index - 1
                neighbour = self._items[neighbour_idx]
                if neighbour.play_next:
                    break
                if len(neighbour.upvotes) >= len(track.upvotes):
                    break
                if not self._swap_preserves_fairness(index, neighbour_idx):
                    break
                self._items[index], self._items[neighbour_idx] = neighbour, track
                index = neighbour_idx
        else:
            while index < len(self._items) - 1:
                neighbour_idx = index + 1
                neighbour = self._items[neighbour_idx]
                if neighbour.play_next:
                    break
                if len(neighbour.upvotes) <= len(track.upvotes):
                    break
                if not self._swap_preserves_fairness(index, neighbour_idx):
                    break
                self._items[index], self._items[neighbour_idx] = neighbour, track
                index = neighbour_idx
        return track, upvoted, index + 1

    def shuffle(self) -> None:
        front, normal = self._split_play_next()
        if len(normal) >= 2:
            self._push_reorder_undo("shuffle")
            random.shuffle(normal)
            self._items = front + normal

    def reverse(self) -> int:
        """Reverse the order of upcoming regular tracks in place and return the item count."""
        front, normal = self._split_play_next()
        if len(normal) >= 2:
            self._push_reorder_undo("reverse")
            normal.reverse()
            self._items = front + normal
        return len(self._items)

    def sort_by(self, field: str, *, reverse: bool = False) -> int:
        """Sort upcoming regular tracks by title, artist, duration, or requester (undo-aware)."""
        norm_field = (field or "title").strip().lower()
        if norm_field not in {"title", "artist", "duration", "requester"}:
            raise ValueError(f"Unsupported sort field: {field}")
        front, normal = self._split_play_next()
        if len(normal) < 2:
            return len(self._items)
        if norm_field == "duration":
            known = [t for t in normal if t.metadata.duration and t.metadata.duration > 0]
            unknown = [t for t in normal if not (t.metadata.duration and t.metadata.duration > 0)]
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
                normal,
                key=lambda t: (
                    (t.metadata.artist or "").lower(),
                    (t.metadata.title or "").lower(),
                ),
                reverse=reverse,
            )
        elif norm_field == "requester":
            reordered = sorted(
                normal,
                key=lambda t: (
                    (t.requester_name or "").lower(),
                    (t.metadata.title or "").lower(),
                ),
                reverse=reverse,
            )
        else:
            reordered = sorted(
                normal,
                key=lambda t: (
                    (t.metadata.title or "").lower(),
                    (t.metadata.artist or "").lower(),
                ),
                reverse=reverse,
            )
        if reordered != normal:
            self._push_reorder_undo(f"sort ({norm_field})")
            self._items = front + reordered
        return len(self._items)

    def move_user_tracks(self, user_id: int, *, to_top: bool = True) -> int:
        """Move all queued regular tracks requested by ``user_id`` to the top or bottom."""
        target_uid = int(user_id)
        front, normal = self._split_play_next()
        matching = [t for t in normal if int(t.requester_id or 0) == target_uid]
        if not matching:
            return 0
        others = [t for t in normal if int(t.requester_id or 0) != target_uid]
        reordered = matching + others if to_top else others + matching
        if reordered != normal:
            self._push_reorder_undo(f"moveuser ({len(matching)} {'top' if to_top else 'bottom'})")
            self._items = front + reordered
        return len(matching)

    def smart_shuffle(self, *, recent_urls: set[str] | None = None) -> None:
        """Shuffle while spacing out identical artists and pushing recently played tracks later."""
        front, normal = self._split_play_next()
        if len(normal) < 2:
            return
        self._push_reorder_undo("smart shuffle")

        pool = list(normal)
        random.shuffle(pool)

        recent = recent_urls or set()
        fresh = [t for t in pool if t.metadata.webpage_url not in recent]
        repeats = [t for t in pool if t.metadata.webpage_url in recent]

        def _spread_artists(
            items: list[QueuedTrack], *, prev_artist: str = ""
        ) -> list[QueuedTrack]:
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
        self._items = front + ordered_fresh + ordered_repeats

    def clear(self, *, record_undo: bool = True) -> int:
        count = len(self._items)
        if count > 0:
            if record_undo:
                entries = [self._removal_entry(idx) for idx in range(count)]
                self._push_restore_undo(f"clear ({count} tracks)", entries)
            self._items.clear()
        return count

    def dedupe(self) -> int:
        seen_urls: set[str] = set()
        seen_norm: set[str] = set()
        kept: list[QueuedTrack] = []
        removed_entries: list[tuple[int, QueuedTrack, QueuedTrack | None, QueuedTrack | None]] = []
        for idx, item in enumerate(self._items):
            key = item.metadata.webpage_url
            norm = _normalized_track_key(item.metadata)
            if key in seen_urls or (norm != "|" and norm in seen_norm):
                removed_entries.append(self._removal_entry(idx))
            else:
                seen_urls.add(key)
                if norm != "|":
                    seen_norm.add(norm)
                kept.append(item)
        removed = len(removed_entries)
        if removed > 0:
            self._push_restore_undo(f"dedupe ({removed} removed)", removed_entries)
        self._items = kept
        return removed

    def leave_cleanup(self, present_member_ids: set[int]) -> int:
        kept = [item for item in self._items if item.requester_id in present_member_ids]
        removed = len(self._items) - len(kept)
        if removed > 0:
            entries = [
                self._removal_entry(idx)
                for idx, item in enumerate(self._items)
                if item.requester_id not in present_member_ids
            ]
            self._push_restore_undo(f"leave cleanup ({removed} removed)", entries)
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
                "play_next": bool(t.play_next),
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
                current.pending_resume_position = 0.0
                return current
            self.push_history(current)
            if loop_mode == LoopMode.QUEUE:
                current.play_next = False
                current.upvotes.clear()
                current.retry_count = 0
                current.recovery_attempts = 0
                current.pending_resume_position = 0.0
                self._items.append(current)

        if not self._items:
            return None
        return self._items.pop(0)
