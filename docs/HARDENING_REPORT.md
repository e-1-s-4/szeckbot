# Hardening & Reality-Check Report (`docs/HARDENING_REPORT.md`)

**Repository:** https://github.com/e-1-s-4/szeckbot  
**Audit Date:** 2026-12-19

## 1. Static Security Findings (from direct code review)

| Severity | Area | Finding | Status / Recommendation |
| --- | --- | --- | --- |
| **Medium** | `src/szeckbot/web/auth.py` | `_sessions` and `_oauth_states` live only in process memory (`MAX_ACTIVE_SESSIONS = 2500`). Restarting the bot invalidates all web/Activity sessions; unset `SZECKBOT_SESSION_SECRET` generates an ephemeral key per boot. | Documented in `RUNBOOK.md`. Require `SZECKBOT_SESSION_SECRET` in production; consider SQLite-backed sessions if restarts must preserve logins. |
| **Medium** | `src/szeckbot/security/ssrf.py` | `safe_fetch_bytes()` resolves DNS via `validate_http_url_async()`, opens the HTTP request, and checks connected socket `peername` via `_verify_response_peer_ip()`. This blocks data exfiltration from DNS rebinding, though a single TCP SYN/GET packet could still touch a rebinder unless resolved through a pinned custom `aiohttp.AbstractResolver`. | Recommend pinning resolved IPs in a custom `aiohttp` connector/resolver in a follow-up hardening pass. |
| **Low** | `src/szeckbot/security/ssrf.py` | `validate_thumbnail_url()` validates syntax and literal IPs without DNS resolution (acceptable since Discord's media proxy fetches embed thumbnails, not Szeckbot). | Accepted risk; keep documented. |
| **Low** | `src/szeckbot/audio/backend.py` | Lavalink equalizer negative band gain clamps at `-0.25`, while FFmpeg 10-band EQ supports `-12..+12` dB symmetrically. | Documented in `docs/FILTER_MATRIX.md`. |
| **Info** | `docs/AUDIT.md`, `tests/*`, `pyproject.toml` | Legacy `qylen/szeckbot` repository URLs remained in 4 files, and SQLite migration docs drifted (`v1 → v6` / `v3` vs actual `v1 → v5` in `migrations.py`). | **Fixed in 2.3.0.** |
| **Info** | `.github/workflows/ci.yml` | CI did not lint, test, build, or audit the Next.js/TypeScript frontend (`app/`, `components/`, `lib/`). | **Fixed in 2.3.0** (`frontend` job added). |

## 2. Verification Status Matrix (Honest)

| Surface | Verified by Running Here | Needs External Environment / Live Server |
| --- | --- | --- |
| Next.js ESLint (`npm run lint`) | Yes (passed) | — |
| TypeScript unit tests (`npx tsx --test lib/*.test.ts`) | Yes (6/6 passed) | — |
| Next.js production build (`npm run build`) | Yes (via `compile_applet`) | Live `/api/bot/*` proxy to running Python bot |
| Python syntax compilation (`python3 -m compileall -q src tests`) | Yes (Python 3.11) | Python 3.12 / 3.13 runtime checks |
| `AudioBackend` contract tests (`tests/test_audio_backend.py`) | Yes (`python3 -m unittest`) | Live Lavalink v4.2.0 node + DAVE handshake |
| `pytest`, `ruff`, `mypy`, `pip-audit` | **No** (not installed in this container) | Run in CI or Python 3.12 dev venv |
| Real Discord voice, DAVE E2EE, OAuth2, Activity iframe | **No** (no tokens/network) | See `docs/MANUAL_TEST_PLAN.md` |
| Concurrency fuzz & multi-hour soak tests | **No** | Run in staging host with FFmpeg/libopus |
