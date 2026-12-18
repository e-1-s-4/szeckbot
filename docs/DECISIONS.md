# Szeckbot Technical Decisions (`docs/DECISIONS.md`)

## 1. Python Runtime Version: `>=3.12,<3.14` (Pinned `3.12` in Docker/CI)
- **Decision:** Target Python 3.12 as the primary runtime (`requires-python = ">=3.12,<3.14"`, `python:3.12-slim` in `Dockerfile`).
- **Rationale:**
  - `discord.py[voice]` native extensions (`davey` for DAVE E2EE and `PyNaCl` for voice packet encryption) ship prebuilt wheels reliably for Python 3.12 and 3.13.
  - Unpinned `python:3-slim` tracks Python 3.14/3.15+, where native wheels (`davey`, `PyNaCl`, `aiohttp`) frequently lack binary distributions or hit C-API/PEP breaks.
  - Python 3.12 also keeps standard-library `audioop` intact (while 3.13 compatibility is preserved via `audioop-lts` conditional dependency if deployed on 3.13).

## 2. Discord Voice Stack: In-Process `discord.py >= 2.7.1` + `davey >= 0.1.2` + `pynacl >= 1.6.2`
- **Decision:** Use in-process `discord.py >= 2.7.1` with explicit `davey >= 0.1.2` and `pynacl >= 1.6.2` instead of an external Lavalink server or the `discord.py[voice]` extra alone (which caps `PyNaCl<1.6` on vulnerable `1.5.0`).
- **Rationale:**
  - `discord.py >= 2.7.1` natively integrates `davey` (Discord's required DAVE end-to-end encryption protocol for voice gateways) and `PyNaCl` (`Aead`, `SecretBox`, `utils.random`) without requiring a separate JVM container (`Lavalink >= 4.2.0`) or external plugin maintenance.
  - Pinning `pynacl >= 1.6.2` directly resolves `PYSEC-2026-1448` and `PYSEC-2026-3002` found by `pip-audit` in `1.5.0` while remaining API-compatible with `discord.voice_client`.
  - Keeps deployment single-container (`szeckbot` + SQLite volume) with minimal memory footprint and full control over FFmpeg filtergraphs (`bassboost`, `nightcore`, `vaporwave`, `8d`, `karaoke`, `loudnorm`, 10-band EQ, DSP compression/reverb/stereo width) and timestamp-accurate seeking/pausing.
  - If future scale exceeds ~500 concurrent voice players on a single process, the `GuildPlayer` / `AudioProvider` boundary allows swapping in a distributed Lavalink backend without rewriting slash commands or DB repositories.

## 3. Media Extraction & JS Runtime: `yt-dlp[default]` + `Deno >= 2.3.0`
- **Decision:** Depend on `yt-dlp[default]` (including `yt-dlp-ejs`) and require `deno >= 2.3.0` on `PATH` (bundled in `Dockerfile`).
- **Rationale:**
  - Modern YouTube extraction relies on external JavaScript challenge/player solvers (`yt-dlp-ejs`), with Deno enabled by default by `yt-dlp`.
  - Without Deno, YouTube extraction falls back to degraded/partial formats or fails on signature-protected streams. Startup diagnostics explicitly check `deno` availability and surface a clear degraded-mode warning if absent, rather than failing silently.
  - `YoutubeDL` is instantiated cleanly per isolated extraction task inside an `asyncio.Semaphore(4)` worker—never shared globally across threads, never disabling TLS (`nocheckcertificate`), and never using broken `player_client` typos (`android_embedo`) or unconditional `noplaylist: True`.

## 4. Audio Pipeline: Direct FFmpeg PCM + Explicit Process Lifecycle & Recovery
- **Decision:** Stream decoded 48 kHz stereo PCM into `discord.PCMVolumeTransformer` via `FFmpegPCMAudio` with explicit subprocess tracking/termination, bounded stderr tail capture, and single-retry stream URL recovery.
- **Rationale:**
  - Removing legacy `-probesize 25M -analyzeduration 25M` eliminates multi-second track-start lag while preserving `-reconnect 1 -reconnect_streamed 1 -reconnect_delay_max 5` **strictly** for HTTP(S) inputs and sanitizing `http_headers`.
  - Seeking (`-ss`), crossfade fade-ins (`afade`), and real-time audio filters (`-af`, strictly character-validated against injection) are composed cleanly inside `FFmpegPipelineSpec`, tracking `elapsed_seconds` across pauses, seeks, and live filter switches so playback position stays accurate.
  - When a remote stream URL expires mid-track or FFmpeg exits abnormally early, `GuildPlayer` performs one transparent stream refresh and resumes from `_base_position` before failing over.

## 5. Persistence: SQLite via `aiosqlite` + Forward Versioned Migrations (v3)
- **Decision:** Store guild settings, playlists, community votes, queue snapshots, user preferences, favorites, listening history/analytics, and user filter presets in SQLite (`aiosqlite`) using `PRAGMA journal_mode=WAL` and `PRAGMA foreign_keys=ON`.
- **Rationale:**
  - Zero external database server required; `/data/szeckbot.db` mounts cleanly in Docker.
  - Forward-only `schema_migrations` table (v1 → v2 → v3) guarantees idempotent schema upgrades on boot.
  - Parameterized queries and strict length/count limits prevent SQL injection and unbounded storage growth.

## 6. Metadata-Only Resolvers & Legal Compliance
- **Decision:** External DRM-protected services (Spotify, Apple Music) are supported **strictly** as public metadata-only resolvers (extracting track title, artist, album, duration via public oEmbed / OpenGraph / embed `__NEXT_DATA__` metadata) and matched against playable open/supported sources (YouTube, SoundCloud, Bandcamp) using scored candidate ranking.
- **Rationale:** Never circumvents DRM, never bypasses paywalls, and requires no proprietary user credentials.

## 7. Next.js Companion Console Architecture
- **Decision:** Retain the Next.js App Router frontend as a stateless, secret-free companion dashboard exposing interactive FFmpeg filter/EQ generation, a searchable command directory, read-only SQLite & runtime binary telemetry (`/api/status`), and deployment guidance.
- **Rationale:** Never stores or returns `DISCORD_TOKEN`, uses read-only SQLite URI queries, and reports real host probe results cleanly without mock telemetry.
