# Szeckbot Technical Decisions (`docs/DECISIONS.md`)

## 1. Python Runtime Version: `>=3.12,<3.14` (Pinned `3.12` in Docker/CI)
- **Decision:** Target Python 3.12 as the primary runtime (`requires-python = ">=3.12,<3.14"`, `python:3.12-slim` in `Dockerfile`).
- **Rationale:**
  - `discord.py[voice]` native extensions (`davey` for DAVE E2EE and `PyNaCl` for voice packet encryption) ship prebuilt wheels reliably for Python 3.12 and 3.13.
  - Python 3.12 keeps standard-library `audioop` intact (`audioop-lts` conditional dependency covers 3.13).

## 2. Discord Voice Stack: In-Process `discord.py >= 2.7.1` + `davey >= 0.1.2` + `pynacl >= 1.6.2`
- **Decision:** Use in-process `discord.py >= 2.7.1` with explicit `davey >= 0.1.2` and `pynacl >= 1.6.2` instead of external Lavalink/Java or Node.js voice stacks.
- **Rationale:**
  - `discord.py >= 2.7.1` natively integrates `davey` (Discord's required DAVE E2EE protocol) and `PyNaCl >= 1.6.2` (fixing `PYSEC-2026-1448` and `PYSEC-2026-3002` in `1.5.0`) without a separate JVM server.
  - Direct FFmpeg PCM control enables seek/pause-safe filtergraphs, crossfade fade-ins, stream expiry recovery, and zero-dependency synth soundboard cues.

## 3. Embedded Web/Activity Backend: `aiohttp.web` Over FastAPI
- **Decision:** Use `aiohttp.web` (already a transitive dependency of `discord.py`) inside the main Python bot process rather than introducing FastAPI + Uvicorn/Starlette.
- **Rationale:**
  - **Shared Event Loop, Zero IPC Lag:** `GuildPlayer`, `PlayerManager`, `OrchestraCoordinator`, and `aiosqlite` repositories live inside the same asyncio loop as `discord.py`, allowing millisecond WebSocket `state_update` pushes with zero Redis/gRPC serialization hop.
  - **Minimal Footprint & Single Process:** Avoids adding FastAPI/Pydantic/Uvicorn dependencies and runs natively alongside `discord.ClientSession` HTTP pooling.
  - **Proxy Separation:** Next.js exposes a server-side catch-all `/api/bot/[...path]` proxy (`SZECKBOT_API_INTERNAL_URL`) forwarding cookies and Bearer headers without exposing internal Python ports directly.

## 4. Media Extraction & JS Runtime: `yt-dlp[default]` + `Deno >= 2.3.0` + Resilience Layer
- **Decision:** Use isolated per-call `YoutubeDL` instances behind an `asyncio.Semaphore(4)` and `ProcessPoolExecutor` / `ThreadPoolExecutor` helpers (`src/szeckbot/executors.py`), guarded by circuit breakers and exponential backoff (`src/szeckbot/providers/resilience.py`).
- **Rationale:**
  - Never blocks the Discord gateway heartbeat loop, never disables TLS verification, and caches search queries in a bounded TTL cache.

## 5. Persistence: SQLite via `aiosqlite` + Forward Versioned Migrations (v1 → v5)
- **Decision:** Use SQLite (`aiosqlite`) with `PRAGMA journal_mode=WAL` and `PRAGMA foreign_keys=ON`.
- **Rationale:** Zero external database runtime, safe concurrent writes, and idempotent forward migrations supporting playlists, share codes, favorites, history, analytics privacy opt-out, early-skip signals, moderation policies, audit channel, and guild locale.

## 6. Provider Compliance & Discord Activity Listen-Along Gating
- **Decision:**
  - Spotify, Apple Music, Deezer, and Tidal are strictly **metadata-only** resolvers matched to open playable sources.
  - Discord Activity (`/activity`) browser `<audio>` streaming (`/guilds/{id}/stream`) is permitted **only** when `track.browser_playable` is `True` (`radio`, `direct`, `attachment`); third-party/`yt-dlp` streams return HTTP `403 source_restricted` and remain voice-channel-only.
- **Rationale:** Eliminates DRM circumvention, stream re-hosting, and ToS violations while offering genuine synchronized browser listen-along for open radio/audio streams.

## 7. Smart DJ (`plan_smart_dj`) Determinism & SSRF Fallback
- **Decision:** Implement `/dj <prompt>` with a zero-dependency deterministic mood/era/tempo parser and an *optional* OpenAI-compatible JSON endpoint (`SZECKBOT_DJ_LLM_ENDPOINT`) validated through `validate_http_url_async` (SSRF check) with automatic deterministic fallback on private-IP blocks or network errors.
- **Rationale:** Works out-of-the-box offline with zero API keys while supporting optional local or remote LLM prompt expansion safely.

## 8. Companion Console & Discord Activity (Next.js 15 App Router)
- **Decision:** Retain Next.js 15 TypeScript UI strictly for the Companion Console (`/`) and Discord Embedded App Activity (`/activity`) with pure client logic decoupled into `lib/` (`filter-engine.ts`, `i18n.ts`, `commands-catalog.ts`) tested with `tsx --test`.
- **Rationale:** `@discord/embedded-app-sdk` requires a JavaScript browser runtime inside Discord's iframe, while all audio, permissions, OAuth tokens, and database state remain in Python.

## 9. Pluggable `AudioBackend` Abstraction (FFmpeg Default, Lavalink v4.2+ Opt-In)
- **Decision:** Introduce `src/szeckbot/audio/backend.py` defining `AudioBackend` and `FilterRoutingDecision`, keeping `FFmpegAudioBackend` as the default backend and shipping an opt-in thin Lavalink v4.2+ REST/WebSocket contract adapter (`LavalinkAudioBackend`) with automatic FFmpeg routing for filters/features Lavalink cannot represent identically (e.g. `loudnorm`, `lofi`, `compressor`, `slowed_reverb`, crossfade, clip-accurate quiz seeking, and soundboard interrupts).
- **Alternatives Considered:**
  - *Full switch to Lavalink/Java 17+*: Adds a JVM runtime, higher base RAM, separate container orchestration, and breaks FFmpeg-only DSP filters unless custom Kotlin plugins are maintained.
  - *`NodeLink` (Node.js) / `Lavende` (Rust)*: Promising alternatives, but neither has been live-benchmarked against Discord DAVE voice in this repo yet.
- **Decision Gate:** FFmpeg remains the default until live N-guild benchmarks and DAVE handshake tests against real Lavalink v4.2+ nodes prove a clear win. See `docs/BACKEND_RESEARCH.md` and `docs/BENCHMARKS.md`.
- **Repository:** `https://github.com/e-1-s-4/szeckbot`

