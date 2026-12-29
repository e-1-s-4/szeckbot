"""Size-capped, TTL-expiring local disk audio cache with atomic writes and LRU eviction."""

from __future__ import annotations

import contextlib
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
        self._play_counts: dict[str, int] = {}
        self._checksums: dict[str, str] = {}
        self._pinned_names: set[str] = set()
        self._meta_loaded = False

    def _meta_path(self) -> Path:
        return self._root / ".cache_meta.json"

    def _load_meta_unlocked(self) -> None:
        if self._meta_loaded:
            return
        self._meta_loaded = True
        import json

        meta_path = self._meta_path()
        if not meta_path.is_file():
            return
        with contextlib.suppress(OSError, ValueError, TypeError):
            data = json.loads(meta_path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                counts = data.get("counts", {})
                if isinstance(counts, dict):
                    self._play_counts = {
                        str(k): max(0, int(v)) for k, v in counts.items() if isinstance(v, int)
                    }
                checksums = data.get("checksums", {})
                if isinstance(checksums, dict):
                    self._checksums = {
                        str(k): str(v)
                        for k, v in checksums.items()
                        if isinstance(v, str) and len(v) == 64
                    }

    def _save_meta_unlocked(self) -> None:
        import json

        try:
            self._root.mkdir(parents=True, exist_ok=True)
            tmp = self._root / ".cache_meta.json.tmp"
            tmp.write_text(
                json.dumps({"counts": self._play_counts, "checksums": self._checksums}),
                encoding="utf-8",
            )
            os.replace(tmp, self._meta_path())
        except OSError:
            pass

    @staticmethod
    def _sha256_file(path: Path) -> str:
        digest = hashlib.sha256()
        with path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(65536), b""):
                digest.update(chunk)
        return digest.hexdigest()

    def pin(self, key: str, *, suffix: str = ".audio") -> None:
        """Protect an active or queued track from eviction until unpinned."""
        if not key.strip():
            return
        name = self._entry_path(key, suffix).name
        with self._lock:
            self._pinned_names.add(name)

    def unpin(self, key: str, *, suffix: str = ".audio") -> None:
        """Release an eviction pin previously acquired via ``pin()``."""
        if not key.strip():
            return
        name = self._entry_path(key, suffix).name
        with self._lock:
            self._pinned_names.discard(name)

    def top_entries(self, limit: int = 10) -> list[tuple[str, int]]:
        """Return the highest play-count cached entry filenames (up to ``limit``)."""
        with self._lock:
            self._load_meta_unlocked()
            items = sorted(self._play_counts.items(), key=lambda kv: kv[1], reverse=True)
            return items[: max(0, limit)]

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
            if (
                not path.is_file()
                or path.name.endswith(".part")
                or path.name.startswith(".cache_meta.")
            ):
                continue
            try:
                st = path.stat()
            except OSError:
                continue
            entries.append((path, st))
        return entries

    def _prune_unlocked(self, *, reserve_bytes: int = 0) -> int:
        self._load_meta_unlocked()
        now = time.time()
        removed = 0
        kept: list[tuple[Path, os.stat_result]] = []
        for path, st in self._iter_entries_unlocked():
            if path.name not in self._pinned_names and (now - st.st_mtime) > self._ttl_seconds:
                try:
                    path.unlink(missing_ok=True)
                    self._play_counts.pop(path.name, None)
                    self._checksums.pop(path.name, None)
                    removed += 1
                except OSError:
                    pass
            else:
                kept.append((path, st))

        total = sum(st.st_size for _, st in kept)
        target = max(0, self._max_bytes - max(0, reserve_bytes))
        if total > target:
            # Play-count-weighted LRU: frequently played entries retain effective freshness
            # (each play grants 12h effective recency credit, capped at 14 days).
            def _eviction_score(item: tuple[Path, os.stat_result]) -> float:
                p, s = item
                plays = self._play_counts.get(p.name, 0)
                bonus = min(14 * 86_400.0, plays * 43_200.0)
                return s.st_mtime + bonus

            evictable = [item for item in kept if item[0].name not in self._pinned_names]
            evictable.sort(key=_eviction_score)
            for path, st in evictable:
                if total <= target:
                    break
                try:
                    path.unlink(missing_ok=True)
                    self._play_counts.pop(path.name, None)
                    self._checksums.pop(path.name, None)
                    total -= st.st_size
                    removed += 1
                except OSError:
                    continue
        if removed:
            self._save_meta_unlocked()
        return removed

    def get(self, key: str, *, suffix: str = ".audio") -> Path | None:
        if self._max_bytes == 0 or not key.strip():
            return None
        path = self._entry_path(key, suffix)
        with self._lock:
            self._load_meta_unlocked()
            if not path.is_file():
                return None
            try:
                st = path.stat()
            except OSError:
                return None
            now = time.time()
            if path.name not in self._pinned_names and (now - st.st_mtime) > self._ttl_seconds:
                path.unlink(missing_ok=True)
                self._play_counts.pop(path.name, None)
                self._checksums.pop(path.name, None)
                self._save_meta_unlocked()
                return None
            expected_sha = self._checksums.get(path.name)
            if expected_sha:
                try:
                    actual_sha = self._sha256_file(path)
                except OSError:
                    return None
                if actual_sha != expected_sha:
                    path.unlink(missing_ok=True)
                    self._play_counts.pop(path.name, None)
                    self._checksums.pop(path.name, None)
                    self._save_meta_unlocked()
                    return None
            with contextlib.suppress(OSError):
                os.utime(path, (now, now))
            self._play_counts[path.name] = self._play_counts.get(path.name, 0) + 1
            self._save_meta_unlocked()
            return path

    def put_bytes(self, key: str, payload: bytes, *, suffix: str = ".audio") -> Path | None:
        if self._max_bytes == 0 or not key.strip() or not payload:
            return None
        if len(payload) > self._max_bytes:
            return None
        dest = self._entry_path(key, suffix)
        payload_sha = hashlib.sha256(payload).hexdigest()
        with self._lock:
            self._load_meta_unlocked()
            self._root.mkdir(parents=True, exist_ok=True)
            existing_size = 0
            with contextlib.suppress(OSError):
                if dest.is_file():
                    existing_size = dest.stat().st_size
            self._prune_unlocked(reserve_bytes=max(0, len(payload) - existing_size))
            fd, tmp_name = tempfile.mkstemp(prefix=".szeck_", suffix=".part", dir=self._root)
            tmp_path = Path(tmp_name)
            try:
                with os.fdopen(fd, "wb") as handle:
                    handle.write(payload)
                    handle.flush()
                    os.fsync(handle.fileno())
                os.replace(tmp_path, dest)
                self._checksums[dest.name] = payload_sha
                self._save_meta_unlocked()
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
            self._load_meta_unlocked()
            self._root.mkdir(parents=True, exist_ok=True)
            existing_size = 0
            with contextlib.suppress(OSError):
                if dest.is_file():
                    existing_size = dest.stat().st_size
            self._prune_unlocked(reserve_bytes=max(0, size - existing_size))
            fd, tmp_name = tempfile.mkstemp(prefix=".szeck_", suffix=".part", dir=self._root)
            os.close(fd)
            tmp_path = Path(tmp_name)
            try:
                shutil.copyfile(source_path, tmp_path)
                file_sha = self._sha256_file(tmp_path)
                os.replace(tmp_path, dest)
                self._checksums[dest.name] = file_sha
                self._save_meta_unlocked()
            except Exception:
                tmp_path.unlink(missing_ok=True)
                raise
            return dest

    def remove(self, key: str, *, suffix: str = ".audio") -> bool:
        path = self._entry_path(key, suffix)
        with self._lock:
            self._load_meta_unlocked()
            existed = path.exists()
            path.unlink(missing_ok=True)
            removed_count = self._play_counts.pop(path.name, None)
            removed_sha = self._checksums.pop(path.name, None)
            if removed_count is not None or removed_sha is not None:
                self._save_meta_unlocked()
            return existed

    def prune(self) -> int:
        with self._lock:
            return self._prune_unlocked()

    def clear(self) -> int:
        with self._lock:
            self._load_meta_unlocked()
            removed = 0
            for path, _ in self._iter_entries_unlocked():
                try:
                    path.unlink(missing_ok=True)
                    removed += 1
                except OSError:
                    continue
            if self._play_counts or self._checksums:
                self._play_counts.clear()
                self._checksums.clear()
                self._save_meta_unlocked()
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
