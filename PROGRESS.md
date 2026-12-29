# Szeckbot Mission Progress

**Updated:** 2026-12-29  
**Current sandbox:** Node.js `v22.24.0`, Python `3.11.2` (no `pytest`/`ruff`/`mypy`), FFmpeg `4.4.2`, no Docker daemon, no `.git` remote, no live `DISCORD_TOKEN`.

## Completed (P0, P1, Audit, Research, Docs)

- **P0 — Docker Web Console:** `Dockerfile` now installs `libstdc++6`, copies `/usr/local/bin/node` from `web_builder`, configures `SZECKBOT_WEB_DIST=/opt/szeckbot/web`, and exposes `3000` + `8765`. `src/szeckbot/config.py` and `src/szeckbot/web/server.py` now supervise the standalone Next.js server and proxy unmatched UI routes (`/`, `/activity`, `/api/bot/*`) safely from aiohttp (blocking non-Next.js `/api/*` paths to prevent loops).
- **P0 — Reachable Ports with Secure Defaults:** `docker-compose.yml` publishes `127.0.0.1:3000:3000` and `127.0.0.1:8765:8765` (configurable via `SZECKBOT_WEB_BIND` / `SZECKBOT_API_BIND`). `deploy/unraid-template.xml`, `deploy/pterodactyl-egg.json`, and `deploy/kubernetes.yaml` now configure `SZECKBOT_API_HOST=0.0.0.0` and web console ports.
- **P0 — Voice Ducking Wiring & Honesty:** `VoiceDuckingController` is wired into `GuildPlayer` (`notify_speakers`, `voice_ducking_active`, synced from `settings.voice_ducking`), with `supports_dave_voice_receive()` honestly reporting that stock `discord.py` 2.7.1 lacks DAVE-compatible voice receive.
- **P0 — Album-Art Accent Tint:** Added SSRF-safe `populate_accent_color()` in `src/szeckbot/ui/player_card.py` and scheduled it asynchronously from `Szeckbot.refresh_now_playing_panel()`.
- **P0 — Track Disk Cache:** Added SHA-256 checksum storage and corruption eviction to `DiskAudioCache`, and wired `GuildPlayer` for lookup, eviction-pinning, cache metrics, and bounded background population (never caches live streams or radio).
- **P1 — `SafeIPResolver` Pre-Connect SSRF Guard:** Added `make_safe_http_session()` in `src/szeckbot/security/ssrf.py`, attached it to `Szeckbot.http_session`, and validated direct/attachment/radio URLs before spawning FFmpeg.
- **P1 — Lavalink Quick Start:** `deploy/quickstart.sh` (`--lavalink`) and `deploy/quickstart.ps1` (`-Lavalink`) now download `docker-compose.yml`, `.env.example`, `lavalink/application.docker.yml`, and `lavalink/entrypoint.sh` from an empty directory.
- **P1 — `check-config` Online Token & Intents Check:** Added `check_discord_token_online()` and `--offline` flag in `src/szeckbot/diagnostics.py` and `src/szeckbot/__main__.py`.
- **P1 — Relative `/activity` Link & Pipe Cleanup:** Avoids emitting relative `/activity` links when `SZECKBOT_PUBLIC_URL` is unset; explicitly closes FFmpeg `stdout`/`stderr`/`stdin` pipes in `ManagedFFmpegAudio`.
- **P1 — Production `MOCK_MODE` Guard:** `lib/mock-bot-api.ts` blocks `MOCK_MODE=true` when `NODE_ENV=production` unless `SZECKBOT_ALLOW_MOCK_IN_PROD=true` (covered by unit test).
- **CI/CD & Research:** `.github/workflows/docker-publish.yml` now runs Python + web gates before pushing images. `.github/workflows/ci.yml` uses `--offline` and smoke-tests the built Docker image + embedded Next.js console. Added `docs/COMPARISON.md` and `tests/test_mission_fixes.py`. Rewrote `README.md` (<150 lines) and removed duplicate root `AUDIT.md` and `WORKLOG.md` (historical audit lives in `docs/AUDIT.md`).

## Verification Status

| Check | Label | Result |
| --- | --- | --- |
| `npm run lint` + `npx tsc --noEmit` + `npm test` + `NODE_ENV=production npm run build` | `LOCALLY-VERIFIED` | See final summary |
| `python3 -m py_compile` on all edited/added Python files | `LOCALLY-VERIFIED` | Pass |
| `scripts/validate_i18n.py` | `LOCALLY-VERIFIED` | Pass (8 locales, 218 keys) |
| Real FFmpeg local HTTP stream decode (clean & bassboost) | `LOCALLY-VERIFIED` | Pass (192000 bytes, non-silent peak) |
| `DiskAudioCache` SHA-256 eviction, `VoiceDuckingController`, `check_discord_token_online` 401 | `LOCALLY-VERIFIED` | Pass |
| `pytest`, `ruff`, `mypy`, `scripts/check_sync.py` (requires Python 3.12+) | `UNVERIFIED` | Sandbox has Python 3.11.2 without dev tools |
| `docker build` (amd64/arm64) & Compose runtime startup | `UNVERIFIED` | No Docker daemon in sandbox |
| Real Discord voice, DAVE transitions, OAuth callbacks, Lavalink v4 node | `UNVERIFIED` | Needs throwaway bot token & test guild |

## Open Items Requiring Maintainer Action

1. Run Python 3.12+ CI checks (`pytest`, `ruff check`, `ruff format --check`, `mypy`, `check_sync.py`) and Docker build (`amd64` + `arm64`) on a machine/CI runner with Docker and Python 3.12+.
2. Execute the live checklist in `docs/LIVE_VERIFICATION.md` with a throwaway `DISCORD_TOKEN` (voice join, 30-min playback, filters, lyrics, restart/rejoin, Lavalink failover).
3. Push tag `v2.7.0` (only `v2.6.0` exists) after approval to publish `ghcr.io/e-1-s-4/szeckbot:v2.7.0`.
4. Capture real Discord screenshots/GIF for `README.md` once tested live.
5. Keep `davey>=0.1.7,<0.2` pinned until a `discord.py` release fixes [Rapptz/discord.py#10548](https://github.com/Rapptz/discord.py/issues/10548) and live audio is heard.
