# Benchmarks (`docs/BENCHMARKS.md`)

**Repository:** https://github.com/e-1-s-4/szeckbot  
**Status:** **No live N-guild audio benchmarks have been executed yet.**

## Why Numbers Are Not Reported Yet
This workspace is a Linux container with Node.js 22 and Python 3.11 (no Python 3.12 virtualenv, no FFmpeg/libopus/Deno benchmark harness, no Java 17+, and no Docker daemon). Reporting estimated or synthetic latency/RAM figures as real benchmarks would violate the project's honesty rule.

## Methodology to Run on a Staging Host
Before promoting any non-FFmpeg backend to the default, run identical workloads for **N = 5, 25, and 50 concurrent guilds** (both **passthrough / no filter** and **`nightcore` + 10-band EQ**):

1. **Hardware baseline:** Record CPU model/vCPUs, RAM, OS kernel, Docker limits, FFmpeg version, Python version, Deno version, Java version, and Lavalink version (`4.2.0`).
2. **Metrics to capture:**
   - Peak and steady-state RSS memory (bot process + audio node(s) combined)
   - Average and p95 CPU utilization
   - Track-start latency (command dispatch → first Opus frame sent)
   - Filter-change audio gap (ms)
   - Error / drop / stutter count over a 30-minute run
   - DAVE E2EE handshake success rate across reconnects and channel moves
3. **Decision Gate:** Promote Lavalink (or another backend) to default **only** if it clearly beats `FFmpegAudioBackend` on RAM/CPU at N ≥ 25, passes DAVE E2EE reconnect testing, and has zero regressions on core playback features.
