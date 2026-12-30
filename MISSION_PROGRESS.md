# Mission Progress

- Branch: `fix/complete-audit-mission` (from main @ 4e971c5).
- Known bugs 1-5 fixed + regression tests in `tests/test_known_bugs_regression.py` (commit 75cdc14).
- Audit round 2 fixes (commit 053700c; `tests/test_audit_round2_fixes.py`): lockdown parity, view follow-ups/permissions, yt-dlp error classification, locale CHECK migration, corrupt settings/restore hardening, privacy playlists/sessions, playlist SSRF validation, proxy client-IP token forwarding, UI status hardening, Last.fm orchestra listeners, settings UI locales.
- Feature implementation (each with cog/UI, permissions, settings, 8-locale translations, tests, docs, graceful failure):
  - `ef7ab5e` Podcast RSS/Atom playback + per-user SQLite resume positions (`/podcast episodes|play|latest|progress|reset`, `docs/podcasts.md`, `tests/test_podcast.py`).
  - `6e09e33` ListenBrainz scrobbling (`/listenbrainz link|unlink|status|scrobbling`, private modal token binding, encrypted SecretBox storage/relink detection, listener-aware Now Playing/listens, privacy integration, `docs/listenbrainz.md`, `tests/test_listenbrainz.py`).
  - `9d2ca1a` Opt-in weekly server recaps (`/setup weeklyrecap`, dashboard channel field, Monday 09:00 UTC + 48h catch-up, idempotent week tracking, quiet-week skip, `docs/weekly-recap.md`, `tests/test_weekly_recap.py`).
  - `a292b22` / `6385529` small i18n and podcast duration polish fixes.
  - `docs/FEATURE_GAPS.md` records evaluated gaps (Navidrome/Subsonic/Jellyfin library playback and scheduled playback deferred with reasons).
- Round 3 security & reliability audit fixes (`lib/status-access.ts`, `lib/status-access.test.ts`, `tests/test_mission_security_unittest.py`):
  - Fixed cross-server data leak in `app/api/status/route.ts` and `components/dashboard/TelemetryPanel.tsx`: host diagnostics (`env`, `binaries`, DB counts/path, full heartbeat timestamps) are now bot-owner only; `SZECKBOT_PUBLIC_STATUS=true` never returns listening history; listening history uses Python's guild-scoped `GET /api/top-songs?limit=5` only.
  - Hardened `src/szeckbot/web/routes.py` `/metrics` (`_require_loopback_or_owner`): rejects loopback bypass when forwarding headers (`X-Forwarded-For`, `X-Real-IP`, `Forwarded`, `X-Szeckbot-Proxy-Token`) are present and requires bot owner for remote access.
  - Hardened `src/szeckbot/web/routes_lavalink.py` (`_lavalink_payload`): redacts `uri`, `players`, `playingPlayers`, `assignedGuilds`, and `lastError` for non-owner viewers (`canManage: false`).
  - Hardened `src/szeckbot/providers/direct_provider.py` (`_probe_audio_headers` raises `TrackUnavailableError` immediately on `SSRFError` without retrying `GET`; logs probe failures; `from_attachment` preserves direct `SSRFError` propagation).
  - Hardened `src/szeckbot/providers/radio_provider.py` (safe bitrate parsing with fallback `128`, explicit `SSRFError` logging and `TrackUnavailableError` wrapping).
  - Updated `src/szeckbot/ui/player_card.py` (`MoreMenuView._on_favorite`) to use atomic `toggle_favorite` with `ValueError` cap error handling.
  - Updated `src/szeckbot/audio/player.py` (`evaluate_voice_presence`) to preserve `_base_position`/`_started_monotonic` when pause fails and log Lavalink/voice pause/resume failures.
  - Resolved the ESLint warning in `app/page.tsx:405` (`@next/next/no-location-assign-relative-destination`).
- Verification (offline, Python 3.12.16 venv via `uv` + Node 22.24):
  - `ruff check .` (all checks passed), `ruff format --check src tests` (174 files formatted), `mypy src/szeckbot` (0 issues in 94 files).
  - `scripts/check_sync.py` (zero drift across 27 presets, 55 top-level + 119 subcommands, env vars, 8 locales / 263 keys).
  - `pytest`: full suite passed (585 tests, 79% coverage; includes `tests/test_mission_security_unittest.py` and fixed `from_attachment` + `package-lock.json` checks).
  - `scripts/verify_audio_harness.py` (all 27 presets + HTTP error/redirect/stall/orphan checks passed); `szeckbot --check --offline` (8/9 OK, 1 WARN: `deno` not installed).
  - `pip-audit`: 1 known advisory (`pillow 13.0.0 CVE-2026-137940`, no fix released; `ImageMath` unused).
  - Frontend: `npx tsc --noEmit`, `npm test` (35/35 incl. two-guild SQLite leak test), `npm run lint` (0 errors, 0 warnings), `npm run build`, `npm audit --omit=dev --audit-level=high` (0 vulnerabilities).
  - Docker Compose validation not run in this container (no Docker daemon).
- Not verified live (no Discord token/credentials/test guild): real Discord voice/DAVE audio, slash-command sync, OAuth/API calls for Last.fm/Spotify/ListenBrainz, live podcast feed hosts, live LLM/Activity iframe, Lavalink v4 nodes, and real scheduled weekly recap delivery. Native-speaker review still pending for 7 machine-translated locales.

