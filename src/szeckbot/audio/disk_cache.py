"""Size-capped, TTL-expiring local disk audio cache with atomic writes and LRU eviction."""

from __future__ import annotations

import hashlib
import os
import shutil
import tempfile
import threading
import time
from dataclasses import dataclass
from pathlib import Path

DEFAULT_MAX_CACHE_BYTES = 256 * 1024 * 1024  # 256 MiB
DEFAULT_TTL_SECONDS = 7 * 86_400.0  # 7 days
_SAFE_SUFFIX_CHARS = frozenset(".abcdefghijklmnopqrstuvwxyz0123456789")


@dataclass(frozen=True, slots=True)
class DiskCacheStats:
    entry_count: int
    total_bytes: int
    max_bytes: int


def _normalize_suffix(suffix: str) -> str:
    cleaned = suffix.strip().lower()
    if not cleaned:
        return ".audio"
    if not cleaned.startswith("."):
        cleaned = f".{cleaned}"
    if len(cleaned) > 12 or not all(ch in _SAFE_SUFFIX_CHARS for ch in cleaned):
        return ".audio"
    return cleaned


class DiskAudioCache:
    """Thread-safe LRU disk cache keyed by SHA-256 hash of the canonical track identifier.

    Eviction strictly enforces ``max_bytes`` using file modification times touched
    on reads. All writes go through a temporary file in ``cache_dir`` and are
    atomically moved into place with ``os.replace``.
    """

    def __init__(
        self,
        cache_dir: Path,
        *,
        max_bytes: int = DEFAULT_MAX_CACHE_BYTES,
        ttl_seconds: float = DEFAULT_TTL_SECONDS,
    ) -> None:
        if max_bytes < 0:
            raise ValueError("max_bytes must be non-negative.")
        if ttl_seconds <= 0:
            raise ValueError("ttl_seconds must be positive.")
        self._root = cache_dir.expanduser().resolve()
        self._max_bytes = int(max_bytes)
        self._ttl_seconds = float(ttl_seconds)
        self._lock = threading.Lock()

    @property
    def root(self) -> Path:
        return self._root

    @property
    def max_bytes(self) -> int:
        return self._max_bytes

    def _entry_path(self, key: str, suffix: str = ".audio") -> Path:
        digest = hashlib.sha256(key.encode("utf-8")).hexdigest()
        safe_suffix = _normalize_suffix(suffix)
        candidate = (self._root / f"{digest}{safe_suffix}").resolve()
        if candidate.parent != self._root:
            raise ValueError("Invalid cache entry path.")
        return candidate

    def _iter_entries_unlocked(self) -> list[tuple[Path, os.stat_result]]:
        if not self._root.exists():
            return []
        entries: list[tuple[Path, os.stat_result]] = []
        for path in self._root.iterdir():
            if not path.is_file() or path.name.endswith(".part"):
                continue
            try:
                st = path.stat()
            except OSError:
                continue
            entries.append((path, st))
        return entries

    def _prune_unlocked(self, *, reserve_bytes: int = 0) -> int:
        now = time.time()
        removed = 0
        kept: list[tuple[Path, os.stat_result]] = []
        for path, st in self._iter_entries_unlocked():
            if (now - st.st_mtime) > self._ttl_seconds:
                try:
                    path.unlink(missing_ok=True)
                    removed += 1
                except OSError:
                    pass
            else:
                kept.append((path, st))

        total = sum(st.st_size for _, st in kept)
        target = max(0, self._max_bytes - max(0, reserve_bytes))
        if total > target:
            # Evict oldest mtime first (LRU).
            kept.sort(key=lambda item: item[1].st_mtime)
            for path, st in kept:
                if total <= target:
                    break
                try:
                    path.unlink(missing_ok=True)
                    total -= st.st_size
                    removed += 1
                except OSError:
                    continue
        return removed

    def get(self, key: str, *, suffix: str = ".audio") -> Path | None:
        if self._max_bytes == 0 or not key.strip():
            return None
        path = self._entry_path(key, suffix)
        with self._lock:
            if not path.is_file():
                return None
            try:
                st = path.stat()
            except OSError:
                return None
            now = time.time()
            if (now - st.st_mtime) > self._ttl_seconds:
                path.unlink(missing_ok=True)
                return None
            try:
                os.utime(path, (now, now))
            except OSError:
                pass
            return path

    def put_bytes(self, key: str, payload: bytes, *, suffix: str = ".audio") -> Path | None:
        if self._max_bytes == 0 or not key.strip() or not payload:
            return None
        if len(payload) > self._max_bytes:
            return None
        dest = self._entry_path(key, suffix)
        with self._lock:
            self._root.mkdir(parents=True, exist_ok=True)
            self._prune_unlocked(reserve_bytes=len(payload))
            fd, tmp_name = tempfile.mkstemp(prefix=".szeck_", suffix=".part", dir=self._root)
            tmp_path = Path(tmp_name)
            try:
                with os.fdopen(fd, "wb") as handle:
                    handle.write(payload)
                    handle.flush()
                    os.fsync(handle.fileno())
                os.replace(tmp_path, dest)
            except Exception:
                tmp_path.unlink(missing_ok=True)
                raise
            return dest

    def put_file(self, key: str, source_path: Path, *, suffix: str = ".audio") -> Path | None:
        if self._max_bytes == 0 or not key.strip() or not source_path.is_file():
            return None
        size = source_path.stat().st_size
        if size <= 0 or size > self._max_bytes:
            return None
        dest = self._entry_path(key, suffix)
        with self._lock:
            self._root.mkdir(parents=True, exist_ok=True)
            self._prune_unlocked(reserve_bytes=size)
            fd, tmp_name = tempfile.mkstemp(prefix=".szeck_", suffix=".part", dir=self._root)
            os.close(fd)
            tmp_path = Path(tmp_name)
            try:
                shutil.copyfile(source_path, tmp_path)
                os.replace(tmp_path, dest)
            except Exception:
                tmp_path.unlink(missing_ok=True)
                raise
            return dest

    def remove(self, key: str, *, suffix: str = ".audio") -> bool:
        path = self._entry_path(key, suffix)
        with self._lock:
            existed = path.exists()
            path.unlink(missing_ok=True)
            return existed

    def prune(self) -> int:
        with self._lock:
            return self._prune_unlocked()

    def clear(self) -> int:
        with self._lock:
            removed = 0
            for path, _ in self._iter_entries_unlocked():
                try:
                    path.unlink(missing_ok=True)
                    removed += 1
                except OSError:
                    continue
            return removed

    def stats(self) -> DiskCacheStats:
        with self._lock:
            entries = self._iter_entries_unlocked()
            total = sum(st.st_size for _, st in entries)
            return DiskCacheStats(
                entry_count=len(entries),
                total_bytes=total,
                max_bytes=self._max_bytes,
            )
