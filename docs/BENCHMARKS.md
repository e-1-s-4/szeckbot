# Benchmarks (`docs/BENCHMARKS.md`)

**Repository:** https://github.com/e-1-s-4/szeckbot  
**Status:** **Simulated control-plane benchmark executed; no live N-guild voice/audio benchmark has been executed yet.**

## Simulated Control-Plane Benchmark (2026-12-25)

Command (repo root, `.venv` Python 3.12.3):

```bash
.venv/bin/python scripts/benchmark_simulated_guilds.py
```

Environment reported by the script: Python `3.12.3`, `Linux-6.8.0-1073-azure-x86_64-with-glibc2.39`, CPUs=4 (container). The benchmark creates in-process `GuildPlayer` instances and exercises only queue/control-plane operations (`add_many`, `search`, `count_for_requester`, `shuffle`, `reverse`, `dedupe`, `export_tracks`, `total_duration_seconds`, `remove_range`, `undo`) across 5 rounds per guild, with 200 tracks inserted per guild per round. Timed and `tracemalloc` passes are separate so allocation tracking does not distort latency.

| Simulated guilds | Tracks/guild | Ops | Wall ms | Ops/s | p50 op ms | p95 op ms | Loop lag ms | Peak tracemalloc MB | Peak RSS MB |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 200 | 50 | 21.1 | 2,369 | 0.0319 | 1.9961 | 9.27 | 1.30 | 68.9 |
| 10 | 200 | 500 | 169.3 | 2,953 | 0.0305 | 1.9946 | 14.80 | 10.37 | 98.7 |
| 50 | 200 | 2500 | 996.4 | 2,509 | 0.0333 | 1.9884 | 85.47 | 50.76 | 237.6 |

**How to read these numbers honestly:**
- This is a **synthetic control-plane benchmark**, not a Discord voice, FFmpeg, Lavalink, or DAVE E2EE benchmark. It does **not** include Discord gateway events, Opus encoding/streaming, FFmpeg startup, network delay, or live playback.
- The 50-guild max event-loop lag (85.47 ms) includes Python garbage-collection pauses while accumulating ~50k `QueuedTrack`/`TrackMetadata` objects in one process; it is a worst-observed pause for this workload, not steady-state per-operation latency.
- p50/p95 operation timings are queue-data-structure measurements only. Re-run on target hardware before capacity planning.

## Live N-Guild Audio Benchmark (Not Yet Executed)

No live N-guild audio benchmark has been executed in this workspace because no Discord token, live voice guild, Lavalink v4 node, or `.env` is available. Reporting estimated latency/RAM as live audio benchmarks would be misleading.

### Methodology to Run on a Staging Host
Before promoting any non-FFmpeg backend to the default, run identical workloads for **N = 5, 25, and 50 concurrent guilds** (both **passthrough / no filter** and **`nightcore` + 10-band EQ**):

1. **Hardware baseline:** Record CPU model/vCPUs, RAM, OS kernel, Docker limits, FFmpeg version, Python version, Deno version, Java version, and Lavalink version (`4.2.0`+).
2. **Metrics to capture:**
   - Peak and steady-state RSS memory (bot process + audio node(s) combined)
   - Average and p95 CPU utilization
   - Track-start latency (command dispatch → first Opus frame sent)
   - Filter-change audio gap (ms)
   - Error / drop / stutter count over a 30-minute run
   - DAVE E2EE handshake success rate across reconnects and channel moves
3. **Decision Gate:** Promote Lavalink (or another backend) to default **only** if it clearly beats `FFmpegAudioBackend` on RAM/CPU at N ≥ 25, passes DAVE E2EE reconnect testing, and has zero regressions on core playback features.
