# Worklog

## Branch
`fix/complete-audit` (from `main` @ `1bdc55a`). Never push to `main`.

## Phase 0: Baseline (done 2026-12-25)
Environment installed: Python 3.12.3 venv (`.venv`), FFmpeg 6.1.1, libopus 1.4, Deno 2.9.10, Node 24.22 / npm 11.19, Docker daemon available.
- `szeckbot --check`: 9/9 OK
- `ruff check src tests scripts`: pass; `ruff format --check`: 117 files formatted
- `mypy src/szeckbot`: pass (73 files)
- `check_sync.py` & `generate_command_registry.py --check`: pass
- `verify_audio_harness.py`: pass
- `pytest --cov`: 355 passed, **58% total coverage**; cogs 14–30% (known issue 5)
- Frontend: `npm test` 23/23, `tsc`, `eslint`, production build pass
- Reproduced: Compose `config` fails on missing `LAVALINK_SERVER_PASSWORD`; `npm audit --omit=dev` 2 high via zod; `package.json` name `ai-studio-applet`; `bun.lock` tracked; no tracked `package-lock.json`; Google fonts fetched at build.

## Phase 1: Known problems 1–8 (done)
- [x] 1. Compose omits Lavalink settings safely; `lavalink/entrypoint.sh` rejects missing/default passwords; CI runs `docker compose config` (default + lavalink profiles). Verified locally.
- [x] 2. `SZECKBOT_MESSAGE_CONTENT_INTENT` (default false), `PrivilegedIntentsRequired` caught with clear exit code 2 message, request-channel command refuses with portal/env steps when intent off, startup warns for existing request channels.
- [x] 3. Last.fm: `/lastfm link|status|unlink`, auth.getToken/getSession, encrypted session-key storage via PyNaCl SecretBox (`SZECKBOT_SESSION_SECRET` or token-derived key), Now Playing on track start + scrobble on end/skip/stop with Last.fm eligibility rules, privacy export/delete integration, preflight warning. **Test verified** (no live Last.fm credentials).
- [x] 4. Clock-dependent session recap test now uses fake monotonic clock and asserts duration.
- [ ] 5. (Phase 2) coverage & cog tests
- [x] 6. npm only: `package-lock.json` committed with package name `szeckbot` v2.5.1; removed `bun.lock`, `deno.lock`; CI uses strict `npm ci` + `npm audit --omit=dev --audit-level=high`.
- [x] 7. Removed unused `@google/genai`, `@hookform/resolvers`, `firebase-tools` (+ unused cva/typography/tw-animate-css); overrode `zod` to `^4.6.7` (SDK runtime bundles its own zod and only type-imports external zod; build+tsc+SDK import verified, audit 0).
- [x] 8. Self-hosted Plus Jakarta Sans & JetBrains Mono via `next/font/local` in `app/fonts/` with OFL licenses; production build verified.

## Phase 2: Systematic bug hunt
Pending

## Phase 3: Feature gaps
Pending

## Phase 4: UX/perf/code health (incl. splitting >3k-line files)
Pending

## Phase 5: Final verification
Pending
