# Szeckbot Master Plan Progress (`PROGRESS.md`)

## Current Branch Status (`fix/complete-audit`) — Mission Phases 0–5 (2026-12-26)

**Verification labels:** **Test verified** = automated offline checks passed in this container; **Live verified** = requires a real Discord/Spotify/Last.fm/Lavalink deployment and was **not** performed here; **Not verified** = no live evidence.

| Phase | Status | Summary |
| --- | --- | --- |
| Phase 0: Baseline | Complete | Python 3.12.3 `.venv`, FFmpeg 6.1.1, libopus 1.4, Deno 2.9.10, Node 24.22.2/npm 11.19.1, Docker 29.9.2 available; baseline checks recorded below. |
| Phase 1: Known defects | Complete (test verified) | Compose default starts without Lavalink secrets; `lavalink/entrypoint.sh` rejects missing/default `LAVALINK_SERVER_PASSWORD`/`YT_CIPHER_PASSWORD`; configurable `SZECKBOT_MESSAGE_CONTENT_INTENT=false` with clear privileged-intent and request-channel guidance; Last.fm complete; clock-dependent recap test fixed; npm-only lockfile, removed unused deps, zod override/clean audit; self-hosted fonts. |
| Phase 2: Systematic bug hunt | Complete (test verified) | Coverage raised from 58% to **79% total** (every cog 81–92%); fixed queue/snapshot/import permission/validation gaps, interaction deferral/empty-select/search-select/onboarding guards, phantom voice-state players, request-channel cooldown, filter/autoplay/idle-fallback validation/OAuth redirect issues, migration coverage. |
| Phase 3: Feature gaps | Complete (test verified; live integrations not verified) | Optional encrypted own-Spotify metadata linking (`/spotify`), per-server bot profile (`/setup botprofile`), Qobuz/JioSaavn metadata resolvers, TTS disk caching, actionable `/play` error guidance, 24/7 persistence/restore tests, explicit Orchestra `/play` free-worker routing test, core 5-locale localization wiring. Competitor parity table updated. |
| Phase 4: UX, performance & code health | Complete (test verified; simulated benchmark only) | Split oversized modules (`player.py`, `routes.py`, `ActivityApp.tsx`, `LivePlayerConsole.tsx` all now <3,000 lines); accessibility (shortcuts do not hijack inputs/buttons/modals, focus-trapped/restored modals, accessible names/tabs/pressed states, reduced motion), loading/empty/error/retry states, mobile layout fixes; 1/10/50 simulated-guild benchmark script and documented results; Docker emoji asset resolution fix. |
| Phase 5: Final verification | Complete (offline); live items not verified | Full checks passed: `szeckbot --check` 9/9 OK, pytest **456 passed** / **79%** coverage, ruff + format + mypy clean, sync/registry checks 0 drift, audio harness passed, pip-audit clean (1 ignored CVE), npm test 26/26 + tsc + eslint + production build + npm audit 0, Docker image build passed and in-image `--check` 9/9 OK, Compose config valid for default and lavalink profiles. |

**Not verified live in this environment:** Discord login/voice/DAVE E2EE audio, request-channel gateway intent, OAuth callbacks (Discord/Spotify) against real accounts, Last.fm API, Spotify Web API, Lavalink v4 nodes/DAVE handshake, Discord Activity iframe SDK, and real N-guild voice latency/RSS benchmarks. Follow `docs/MANUAL_TEST_PLAN.md` on a staging host.

**Last Updated:** 2026-12-25  
**Environment Note:** Full Python `3.12.16` dev venv (`.venv/`) and `deno 2.9.10` are installed in user space alongside Node.js `22.24.0`, npm `10.9.9`, FFmpeg `4.4.2`, and `libopus 1.3.1`. No `.git`, Docker daemon, `.env`, `DISCORD_TOKEN`, or `SZECKBOT_DEV_GUILD_ID` is present in this workspace. Items requiring Docker, Lavalink v4, or a live Discord bot token/Activity iframe are explicitly marked **Not Verified** below.

## Phase Status

| Phase | Status | Summary |
| --- | --- | --- |
| **Phase 0: Baseline & Audit** | Complete | Audited source files, configs, CI, docs, and frontend. Ran `szeckbot --check`, `pytest`, `ruff check`/`format`, `mypy`, `pip-audit`, `verify_audio_harness.py`, `check_sync.py`, `generate_command_registry.py --check`, `npm test`, `tsc --noEmit`, `npm run lint`, and `NODE_ENV=production npm run build`. Created `FEATURE_MATRIX.md`, `AUDIT.md`, and `PROGRESS.md`. |
| **Phase 1: Urgent Platform Checks** | Complete (offline) | Pinned `davey>=0.1.7,<0.2` and declared `yt-dlp-ejs>=0.9.0` in `pyproject.toml`; verified `davey 0.1.7`, `yt-dlp 2026.12.12`, `yt-dlp-ejs 0.9.0`, `deno 2.9.10` via `szeckbot --check`; added `check_davey_compatibility()` startup warning (`PR #10548`) and `yt-dlp-ejs` diagnostic check; updated `test_dave_compat.py` to test both the pinned `0.1.7` no-op guard and mocked `0.2.x` transitions; extended `yt-dlp` error classification (SABR, PO token, JS runtime, geo-block); fixed Spotify playlist/album silent oEmbed title fallback; added `GET Range` fallback for audio header probes (`direct_provider.py`). Live source playback is **Not Verified**. |
| **Phase 2: Bug Hunt & Hardening** | Complete (offline) | Fixed `web/server.py` security middleware to apply CORS/`nosniff`/`Referrer-Policy` headers on `web.HTTPException` and re-raise (eliminating 17 `aiohttp` deprecation warnings) plus explicit `client_max_size=1024 * 1024`; tightened `is_origin_allowed()` RFC 1123 label check in `web/auth.py`; fixed bool/float coercion in `_bot_index_param()` (`web/routes.py`); added missing return type annotation to `_playlist_auth` (`web/routes.py`); routed `ensure_stream_ready()` consistently through `search_best_match()` (`providers/resolver.py`); fixed `ruff` warnings in `autoplay_ranker.py` and `test_queue_bulk_unittest.py`; updated stale `NowPlayingView` count assertions (`16 -> 17`) with Discord 5×5 row-limit checks in `test_overhaul_phase4.py` and `test_ux_guards.py`; fixed missing stub in `test_principal_audit_unittest.py`; added `tests/test_platform_guards_unittest.py`. |
| **Phase 3: UI & UX** | Verified (Offline) | Next.js Companion Console, Discord Activity, 5-locale i18n, Components V2 Now Playing panel, `NowPlayingView` (17 items within 5×5 row limits), `/help`, `/start`, and `/settings` verified (`check_sync.py` 0 drift; Next.js build/lint/test pass). Live browser/Discord iframe rendering is **Not Verified**. |
| **Phase 4: Feature Parity** | Documented | Added competitor comparison table (Rythm, FlaviBot, Jockie Music, Lavamusic, jagrosh/MusicBot) to `FEATURE_MATRIX.md`. Most parity items are already implemented free/MIT. |
| **Phase 5: Quality & Operations** | Complete (offline) | Updated `.github/workflows/ci.yml` to test Python `3.12–3.14`, replaced missing `bun.lock` install with `npm`, added `NODE_ENV: production` on Next.js build, and added a Docker build job. Made `/api/status` read `appVersion` dynamically from `pyproject.toml`. Formatted 14 files with `ruff format`. |
| **Live Testing** | Not Verified | No `.env`, `DISCORD_TOKEN`, `SZECKBOT_DEV_GUILD_ID`, Lavalink v4 node, or Docker daemon is present in this workspace. |

## Verification Checklist (What Ran & Passed Here)

- `szeckbot --check` — **PASSED** (9/9 `[OK]`: Python `3.12.16`, `ffmpeg 4.4.2`, `libopus 1.3.1`, `davey 0.1.7 + PyNaCl`, `deno 2.9.10`, SQLite writable, `yt-dlp 2026.12.12 + yt-dlp-ejs`, 83 emojis, 5 locales / 60 keys)
- `pytest --tb=short` — **PASSED** (`352 passed, 1 warning, 2 subtests passed in 95.94s`; only warning is upstream `discord.py` `audioop` deprecation on Python 3.12; 0 `aiohttp` warnings)
- `ruff check src tests scripts` — **PASSED** (`All checks passed!`)
- `ruff format --check src tests scripts` — **PASSED** (`117 files already formatted`)
- `mypy src/szeckbot` — **PASSED** (`Success: no issues found in 73 source files`)
- `pip-audit --ignore-vuln CVE-2026-137940` — **PASSED** (`No known vulnerabilities found, 1 ignored`)
- `python scripts/verify_audio_harness.py` — **PASSED** (27 FFmpeg DSP presets, speed scaling, 103.5 ms HTTP first-frame latency, SSRF `file://` redirect block, 403/429 rejection, truncated/stalled stream handling, 15 rapid start/stop cycles, 0 orphan FFmpeg processes)
- `python scripts/check_sync.py` — **PASSED** (0 drift across 27 presets, 50 commands, 95 subcommands, 1 context menu, 49 env vars, 5 locales / 60 keys)
- `python scripts/generate_command_registry.py --check` — **PASSED**
- `npm test` — **PASSED** (22/22)
- `npx tsc --noEmit` — **PASSED**
- `npm run lint` — **PASSED**
- `NODE_ENV=production npm run build` — **PASSED** (plain `npm run build` fails in this container because shell sets `NODE_ENV=development`)

## Not Verified in This Environment

- `docker compose build` / `docker build` (Docker daemon not installed)
- Live Discord voice, DAVE E2EE audio over real voice gateway, Stage channels, OAuth2 callback, Activity iframe, Lavalink v4 live failover, and 50-server soak/latency benchmarks (no Discord token or live Lavalink/bot host)

## Follow-up Hardening Pass (2026-12-25, AI Studio Container)

- **Environment:** Node.js `22.24.0`, npm, FFmpeg `4.4.2`, `libopus 1.3.1`, and `uv`-provisioned Python `3.12.16` dev venv at `/tmp/szeckbot-venv` (no `deno` or `docker` in this container).
- **Changes Applied:** Aligned package version to `2.5.1` across `pyproject.toml`, `src/szeckbot/__init__.py`, `app/api/status/route.ts` fallback, and `README.md` (`A-10`); removed stale `bun.lock`; hardened `docker-compose.yml` (`LAVALINK_SERVER_PASSWORD:?...`) and `lavalink/application.docker.yml` (disabled client IP/query logging); hardened `src/szeckbot/security/ssrf.py` (6to4/Teredo IPv6 + cross-origin redirect header stripping); fixed Deezer collection silent OG fallback and validated thumbnail extraction in `src/szeckbot/providers/metadata_resolver.py`; fixed `_try_subscribe` lock race in `src/szeckbot/web/ws.py`, wildcard bind host `wsUrl` resolution via `ipaddress.ip_address(...).is_unspecified` in `src/szeckbot/web/routes.py` (and client-side in `lib/bot-api.ts`), and CORS `PUT` + `Access-Control-Max-Age` in `src/szeckbot/web/server.py`; added 25s WebSocket ping keepalives, `referrerPolicy="no-referrer"`, `<html lang>` sync, and vote-skip aria/title clarity in `app/page.tsx`, `components/activity/ActivityApp.tsx`, and `components/dashboard/LivePlayerConsole.tsx`; added regression tests in `tests/test_security.py`, `tests/test_providers_v2.py`, and `lib/bot-api.test.ts`.
- **Verified Here:**
  - `szeckbot --check` — **8/9 `[OK]`, 1 `[WARN]`** (`deno` not on PATH; Python `3.12.16`, `ffmpeg 4.4.2`, `libopus 1.3.1`, `davey 0.1.7 + PyNaCl`, SQLite writable, `yt-dlp 2026.12.12 + yt-dlp-ejs`, 83 emojis, 5 locales / 60 keys all `[OK]`)
  - `pytest --tb=short` — **PASSED** (`355 passed, 1 warning, 2 subtests passed in 97.63s`; only warning is upstream `discord.py` `audioop` deprecation)
  - `ruff check src tests scripts` — **PASSED** (`All checks passed!`)
  - `ruff format --check src tests scripts` — **PASSED** (`117 files already formatted`)
  - `mypy src/szeckbot` — **PASSED** (`Success: no issues found in 73 source files`)
  - `pip-audit --ignore-vuln CVE-2026-137940` — **PASSED** (`No known vulnerabilities found, 1 ignored`)
  - `python scripts/verify_audio_harness.py` — **PASSED** (27 FFmpeg DSP presets, speed scaling, 238.0 ms HTTP first-frame latency, SSRF `file://` redirect block, 403/429 rejection, truncated/stalled stream handling, 15 rapid start/stop cycles, 0 orphan FFmpeg processes)
  - `python scripts/generate_command_registry.py --check` — **PASSED**
  - `python scripts/check_sync.py` — **PASSED** (0 drift)
  - `npm test` (`23/23`), `npx tsc --noEmit`, `npm run lint`, and Next.js production build — **PASSED**
- **Not Verified Here:** `deno` runtime, Docker builds (`docker` not installed), and live Discord/Lavalink integrations (no `.env` / `DISCORD_TOKEN` / Lavalink host).
