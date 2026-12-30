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
- Verification (offline):
  - `ruff check .`, `ruff format --check src tests`, `mypy src/szeckbot` pass.
  - `python scripts/validate_i18n.py` (8 locales / 263 keys), `scripts/check_sync.py`, `generate_command_registry.py --check` pass.
  - `pytest --cov=szeckbot`: 577 passed, 79% coverage (all cogs covered); `verify_audio_harness.py` all checks pass; `szeckbot --check --offline` 9/9 OK.
  - Frontend: `npm test` 29/29, `npx tsc --noEmit`, `npm run lint`, `npm run build`, `npm audit --omit=dev --audit-level=high` (0 vulnerabilities) pass.
  - `pip-audit --ignore-vuln CVE-2026-137940` clean (1 ignored, Pillow CVE without fix; `ImageMath` unused).
  - Docker: image build succeeded; `check-config --offline` 9/9 OK; embedded Next.js console `/` + `/activity` smoke test passed; Compose default and Lavalink profiles validated via `docker compose config -q`.
- Not verified live (no Discord token/credentials/test guild): real Discord voice/DAVE audio, slash-command sync, OAuth/API calls for Last.fm/Spotify/ListenBrainz, live podcast feed hosts, live LLM/Activity iframe, Lavalink v4 nodes, and real scheduled weekly recap delivery. Native-speaker review still pending for 7 machine-translated locales.
