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

## Phase 1: Known problems 1–8 (in progress)
- [ ] 1. Docker Compose optional Lavalink validation + CI config check
- [ ] 2. Configurable message content intent + PrivilegedIntentsRequired handling + request-channel diagnostics
- [ ] 3. Last.fm end-to-end (link, now-playing, scrobble, unlink, encrypted session key)
- [ ] 4. Clock-dependent test fix
- [ ] 5. (Phase 2) coverage & cog tests
- [ ] 6. npm only: commit package-lock, delete bun.lock, CI npm ci + audit
- [ ] 7. Remove unused deps, rename package, resolve/assess zod advisory
- [ ] 8. Self-host fonts

## Phase 2: Systematic bug hunt
Pending

## Phase 3: Feature gaps
Pending

## Phase 4: UX/perf/code health (incl. splitting >3k-line files)
Pending

## Phase 5: Final verification
Pending
