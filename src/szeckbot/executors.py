"""Bounded thread executors for off-loop CPU, yt-dlp, and Pillow rendering work."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from typing import ParamSpec, TypeVar

P = ParamSpec("P")
T = TypeVar("T")


class ExecutorPool:
    """Separates blocking extraction work from lightweight CPU rendering."""

    def __init__(self, *, extract_workers: int = 4, cpu_workers: int = 2) -> None:
        self._extract_pool = ThreadPoolExecutor(
            max_workers=max(1, extract_workers),
            thread_name_prefix="szeckbot-extract",
        )
        self._cpu_pool = ThreadPoolExecutor(
            max_workers=max(1, cpu_workers),
            thread_name_prefix="szeckbot-cpu",
        )
        self._closed = False

    async def run_extract(self, func: Callable[P, T], *args: P.args, **kwargs: P.kwargs) -> T:
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(self._extract_pool, lambda: func(*args, **kwargs))

    async def run_cpu(self, func: Callable[P, T], *args: P.args, **kwargs: P.kwargs) -> T:
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(self._cpu_pool, lambda: func(*args, **kwargs))

    def shutdown(self, *, wait: bool = False) -> None:
        if self._closed:
            return
        self._closed = True
        self._extract_pool.shutdown(wait=wait, cancel_futures=True)
        self._cpu_pool.shutdown(wait=wait, cancel_futures=True)
