#!/usr/bin/env python3
"""Simulated-guild control-plane benchmark for Szeckbot.

This measures in-process queue/control-plane costs for 1, 10, and 50 simulated
guilds. It does NOT connect to Discord, FFmpeg, Lavalink, or play audio; it is a
synthetic control-plane benchmark, not a live N-guild voice benchmark.
"""

from __future__ import annotations

import argparse
import asyncio
import gc
import json
import math
import platform
import resource
import statistics
import sys
import time
import tracemalloc
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from types import SimpleNamespace

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "src"))

from szeckbot.audio.player import GuildPlayer  # noqa: E402
from szeckbot.audio.queue import QueuedTrack  # noqa: E402
from szeckbot.providers.models import TrackMetadata  # noqa: E402


@dataclass(slots=True)
class GuildScenarioResult:
    guilds: int
    tracks_per_guild: int
    operations: int
    elapsed_seconds: float
    ops_per_second: float
    p50_ms: float
    p95_ms: float
    max_ms: float
    event_loop_max_lag_ms: float
    peak_tracemalloc_mb: float
    peak_rss_mb: float


def _make_track(guild_id: int, index: int) -> QueuedTrack:
    requester_id = 1000 + (index % 50)
    return QueuedTrack(
        metadata=TrackMetadata(
            track_id=f"bench:{guild_id}:{index}",
            title=f"Benchmark Track {index}",
            artist=f"Artist {index % 40}",
            webpage_url=f"https://example.com/g{guild_id}/t{index}",
            provider="youtube",
            duration=180 + (index % 120),
            thumbnail_url="https://example.com/thumb.jpg",
        ),
        requester_id=requester_id,
        requester_name=f"Listener {requester_id}",
        request_channel_id=guild_id,
    )


async def _run_guild_round(
    players: list[GuildPlayer],
    *,
    guild_count: int,
    tracks_per_guild: int,
) -> list[float]:
    sleep_lags: list[float] = []
    stop_monitor = asyncio.Event()

    async def _monitor() -> None:
        while not stop_monitor.is_set():
            before = time.perf_counter()
            await asyncio.sleep(0.005)
            if stop_monitor.is_set():
                break
            sleep_lags.append((time.perf_counter() - before - 0.005) * 1000.0)

    monitor = asyncio.create_task(_monitor())
    op_ms: list[float] = []
    try:
        for round_index in range(5):
            for guild_index in range(guild_count):
                guild_id = 10_000 + guild_index
                player = players[guild_index]
                queue = player.queue
                base = (round_index * guild_count + guild_index) * tracks_per_guild
                batch = [_make_track(guild_id, base + i) for i in range(tracks_per_guild)]
                operations = (
                    ("add_many", partial(queue.add_many, batch)),
                    ("search", partial(queue.search, "Track 1")),
                    ("count", partial(queue.count_for_requester, 1001)),
                    ("shuffle", partial(queue.shuffle)),
                    ("reverse", partial(queue.reverse)),
                    ("dedupe", partial(queue.dedupe)),
                    ("export", partial(queue.export_tracks, current=player.current)),
                    ("duration", partial(queue.total_duration_seconds)),
                    ("remove_range", partial(queue.remove_range, 1, 5)),
                    ("undo", partial(queue.undo)),
                )
                for label, fn in operations:
                    started = time.perf_counter()
                    result = fn()
                    elapsed_ms = (time.perf_counter() - started) * 1000.0
                    op_ms.append(elapsed_ms)
                    del label, result
                await asyncio.sleep(0)
    finally:
        stop_monitor.set()
        await monitor
    if sleep_lags:
        op_ms.append(max(sleep_lags))
    return op_ms


async def run_scenario(*, guild_count: int, tracks_per_guild: int) -> GuildScenarioResult:
    gc.collect()
    bot = SimpleNamespace(user=SimpleNamespace(id=1))
    players = [
        GuildPlayer(bot, guild_id=10_000 + i)  # type: ignore[arg-type]
        for i in range(guild_count)
    ]
    started = time.perf_counter()
    samples = await _run_guild_round(
        players,
        guild_count=guild_count,
        tracks_per_guild=tracks_per_guild,
    )
    elapsed = max(time.perf_counter() - started, 1e-9)

    # Separate pass so tracemalloc overhead does not distort timing/lag metrics.
    gc.collect()
    tracemalloc.start()
    mem_players = [
        GuildPlayer(bot, guild_id=20_000 + i)  # type: ignore[arg-type]
        for i in range(guild_count)
    ]
    await _run_guild_round(
        mem_players,
        guild_count=guild_count,
        tracks_per_guild=tracks_per_guild,
    )
    _, peak_bytes = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    ops = guild_count * 5 * 10
    # Last sample is the maximum event-loop sleep lag, not an operation latency.
    latency_samples = sorted(samples[:-1])
    p95_index = max(0, math.ceil(0.95 * len(latency_samples)) - 1)
    rss_kb = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return GuildScenarioResult(
        guilds=guild_count,
        tracks_per_guild=tracks_per_guild,
        operations=ops,
        elapsed_seconds=elapsed,
        ops_per_second=ops / elapsed,
        p50_ms=statistics.median(latency_samples) if latency_samples else 0.0,
        p95_ms=latency_samples[p95_index] if latency_samples else 0.0,
        max_ms=max(latency_samples) if latency_samples else 0.0,
        event_loop_max_lag_ms=samples[-1] if samples else 0.0,
        peak_tracemalloc_mb=peak_bytes / (1024 * 1024),
        peak_rss_mb=rss_kb / 1024.0,
    )


async def _run_all(
    guild_counts: tuple[int, ...], tracks_per_guild: int
) -> list[GuildScenarioResult]:
    results: list[GuildScenarioResult] = []
    for guild_count in guild_counts:
        results.append(
            await run_scenario(
                guild_count=guild_count,
                tracks_per_guild=tracks_per_guild,
            )
        )
    return results


def _format_table(results: list[GuildScenarioResult]) -> str:
    lines = [
        "| Simulated guilds | Tracks/guild | Ops | Wall ms | Ops/s | p50 op ms | p95 op ms | Loop lag ms | Peak tracemalloc MB | Peak RSS MB |",
        "| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for r in results:
        lines.append(
            f"| {r.guilds} | {r.tracks_per_guild} | {r.operations} | {r.elapsed_seconds * 1000:.1f} | "
            f"{r.ops_per_second:,.0f} | {r.p50_ms:.4f} | {r.p95_ms:.4f} | "
            f"{r.event_loop_max_lag_ms:.2f} | {r.peak_tracemalloc_mb:.2f} | {r.peak_rss_mb:.1f} |"
        )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--guilds",
        default="1,10,50",
        help="Comma-separated simulated guild counts (default: 1,10,50)",
    )
    parser.add_argument(
        "--tracks",
        type=int,
        default=200,
        help="Tracks added per guild per round (default: 200)",
    )
    parser.add_argument("--json", action="store_true", help="Print JSON instead of Markdown")
    args = parser.parse_args(argv)
    guild_counts = tuple(int(part.strip()) for part in args.guilds.split(",") if part.strip())
    if not guild_counts or any(g <= 0 for g in guild_counts) or args.tracks <= 0:
        print("Guild counts and tracks must be positive integers.", file=sys.stderr)
        return 2
    max_guilds = max(guild_counts)
    if max_guilds > 500:
        print("Refusing to simulate more than 500 guilds in one process.", file=sys.stderr)
        return 2

    results = asyncio.run(_run_all(guild_counts, args.tracks))
    meta = {
        "python": platform.python_version(),
        "platform": platform.platform(),
        "cpu_count": __import__("os").cpu_count(),
        "note": "Synthetic in-process control-plane benchmark; no Discord gateway, FFmpeg, Lavalink, or DAVE audio.",
    }
    if args.json:
        print(
            json.dumps(
                {
                    "meta": meta,
                    "results": [r.__dict__ for r in results],
                },
                indent=2,
            )
        )
    else:
        print(
            f"Environment: Python {meta['python']}, {meta['platform']}, CPUs={meta['cpu_count']}\n"
            f"Note: {meta['note']}\n"
        )
        print(_format_table(results))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
