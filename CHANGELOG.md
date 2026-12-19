# Changelog

## [2.3.0] - 2026-12-19

### AudioBackend Abstraction, Hardening, Operations & Repo Standardization
- **Added** `src/szeckbot/audio/backend.py` defining the `AudioBackend` protocol, `BackendHealth`, `BackendStats`, `FilterRoutingDecision`, Lavalink v4.2+ filter mapper (`map_filter_to_lavalink`), and `FFmpegAudioBackend` descriptor (keeping FFmpeg as the default backend).
- **Added** optional Phase 3/5 configuration fields (`SZECKBOT_AUDIO_BACKEND`, `SZECKBOT_LAVALINK_NODES`, `SZECKBOT_ALERT_WEBHOOK_URL`) in `src/szeckbot/config.py`, `.env.example`, and an opt-in internal-only `lavalink` profile in `docker-compose.yml`.
- **Added** Phase 3–5 documentation: `docs/PLAN.md`, `docs/BACKEND_RESEARCH.md`, `docs/FILTER_MATRIX.md`, `docs/BENCHMARKS.md`, `docs/HARDENING_REPORT.md`, `docs/RUNBOOK.md`, `docs/PRIVACY.md`, and `docs/TERMS.md`.
- **Added** a `frontend` CI job in `.github/workflows/ci.yml` (`npm ci`, `npm run lint`, `npx tsx --test lib/*.test.ts`, `npm run build`, `npm audit --omit=dev`).
- **Fixed** repository URL drift across `pyproject.toml`, `tests/conftest.py`, `tests/test_providers_and_ux.py`, `docs/AUDIT.md`, `components/dashboard/DeploymentGuide.tsx`, and `README.md` to consistently reference `https://github.com/e-1-s-4/szeckbot`.
- **Fixed** SQLite migration version drift in docs and UI (`v1 → v6` / `v3` corrected to actual `v1 → v5`).

## [2.2.0] - 2026-12-19

### Orchestra, Live Web Player, Discord Activity, Discovery, Social & Moderation
- **Added** Multi-Bot Orchestra (`src/szeckbot/orchestra.py`) allowing Primary + Worker bots (`SZECKBOT_WORKER_TOKENS`) to join separate voice channels in the same server simultaneously, plus `/instances` inspection command.
- **Added** embedded `aiohttp.web` REST + WebSocket backend (`src/szeckbot/web/`) with Discord OAuth2, Discord Activity `/auth/activity` exchange, HMAC-signed cookies, CSRF validation, and RBAC parity across Discord, Web Console, and Activity.
- **Added** Live Web Player (`/`) and Discord Embedded App Activity (`/activity`) in Next.js (`@discord/embedded-app-sdk`) featuring live Canvas spectrum visualizer, collaborative queue drag-and-drop, synced karaoke lyrics, emoji reaction bursts, live quiz integration, and compliance-gated browser listen-along strictly for `browserPlayable` open audio sources (`403 source_restricted` for third-party/`yt-dlp` streams).
- **Added** expanded provider registry (`src/szeckbot/providers/registry.py`) adding SomaFM & custom live internet `/radio`, Deezer & Tidal metadata-only resolvers, Vimeo, Mixcloud, Twitch streams, provider resilience circuit breaker + backoff, and off-loop `ProcessPoolExecutor`/`ThreadPoolExecutor` helpers (`src/szeckbot/executors.py`).
- **Added** Social, Game & Personalization commands (`src/szeckbot/cogs/social.py`, `src/szeckbot/ui/wrapped.py`): `/wrapped` PNG card generator, `/leaderboard`, `/quiz` music trivia, `/soundboard` synthesized FFmpeg cues, `/playlist share|join` collaborative invite codes, `/queue import`, `/privacy` analytics opt-out, and `Message → Apps → Add to Queue` context menu.
- **Added** `/dj <prompt>` natural-language Smart DJ (`src/szeckbot/providers/smart_dj.py`) with optional SSRF-guarded OpenAI-compatible JSON enhancer (`SZECKBOT_DJ_LLM_ENDPOINT`), plus early-skip downweighting (`SkipSignalRepository`) in Autoplay.
- **Added** server moderation & audit logging (`src/szeckbot/security/moderation.py`): `/settings sources`, `/settings blocklist`, `/settings command_channels`, `/settings audit_channel`, `/settings soundboard`, and `/settings language` across 5 locales (`en`, `es`, `pt-BR`, `fr`, `de`), mirrored into the Companion Console and Activity UI (`lib/i18n.ts`).
- **Added** SQLite forward migrations v4–v5 covering orchestra assignments, playlist share codes, user privacy flags, early-skip signals, moderation settings, audit channel, and guild locale.

## [2.1.0] - 2026-12-18

### Audio Engine, Discovery & Reliability Upgrade
- **Added** 10-band Graphic EQ (`/filter eq`), extended DSP filters (`vocal_boost`, `compressor`, `wide`, `mono`, `echo`, `lofi`, `electronic`), crossfade fade-ins (`/settings crossfade`), FFmpeg filtergraph injection validation, and bounded FFmpeg stderr tail diagnostics.
- **Added** automatic single-retry stream URL refresh on FFmpeg failure or premature EOF, loop infinite-retry protection on track errors, pause-aware SponsorBlock scheduling, and bounded `YtDlpProvider` extraction concurrency + TTL search cache.
- **Added** scored candidate matching (`score_candidate_match`, `search_best_match`) across YouTube & SoundCloud, Spotify embed playlist/album parsing (`MetadataCollection`), and `/discover` (`recommendations`, `radio`, `mood`, `decade`) plus Bandcamp search support.
- **Added** SQLite Migration v3 (`queue_snapshots`, `user_preferences`, `playlist_votes`, `autoplay_mode`, `crossfade_seconds`, `dj_only_queue`, `max_user_queue_items`, preset `extra_json`), queue snapshots & JSON export (`/queue snapshot-save`, `snapshot-load`, `export`, `smartshuffle`, `search`, `removeuser`), playlist voting & export, and `/session` overview.
- **Added** LRCLIB live lyrics sync offset persistence (`-1s`, `+1s`, `Reset`), alternate lyrics match switcher, and `OperationalMetrics` telemetry surfaced in `/stats bot` and `/diagnostics`.
- **Added** Next.js Companion Web Console (`Filter Studio`, `Command Explorer`, `Live Telemetry & Preflight`, `Setup Guide`).

## [2.0.0] - 2026-12-18

### Complete Overhaul (Szeckbot)
- **Removed** legacy monolithic root scripts (`vc.py`, `new_vc.py`, `2026_new.py`), dead `WELCOME_CHANNEL_ID` / `intents.members` block, global `TCPConnector` SSL disable monkey-patch, `'nocheckcertificate': True`, `'android_embedo'` typo, hardcoded guild/channel IDs, and infinite `os.execv` crash loops.
- **Added** clean PEP 621 Python `3.12–3.13` package under `src/szeckbot/` with `discord.py[voice]>=2.7.1` (**DAVE E2EE** via `davey`), `yt-dlp[default]` + **Deno >= 2.3.0**, **FFmpeg**, and **SQLite** (`aiosqlite` WAL mode + versioned migrations).
- **Added** multi-guild `PlayerManager` & `GuildPlayer` state machine (`IDLE -> LOADING -> PLAYING <-> PAUSED -> STOPPING -> IDLE`) guarded by per-guild `asyncio.Lock`, background next-track pre-resolution, stale stream URL refresh, and explicit FFmpeg subprocess termination.
- **Added** security hardening (SSRF IP/DNS/redirect validation, token redaction log filter, per-user cooldowns, `shell=False` argument lists), CI workflow (`.github/workflows/ci.yml`), `Dockerfile`, `docker-compose.yml`, and comprehensive offline `pytest` suite.
