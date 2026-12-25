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

## Phase 2: Systematic bug hunt (done)
Coverage: **78% total**; every cog **80–92%** (discovery 85, lastfm 83, playback 80, playlists 88, queue 84, settings 92, social 90, utility 90); routes 80%, views 87%, player card 89%.
Fixed defects (each with regression tests):
- Queue: `dedupe`/`leavecleanup` missing permission checks; import/snapshot duration bool/negative validation; non-list snapshot data crash; snapshot/import SSRF/moderation/quota checks covered.
- Interaction lifecycle: dangling deferred skip/previous handlers on NowPlayingView + Components V2 card; dislike/filter handlers now defer before slow work and always follow up; duplicate response guard on `/activity` launch failure; `SearchSelectView` enforces text-channel allowlist; empty search/mood/decade results no longer send invalid empty Select components; card Auto-Mix requires Manage Server; API autoplay validates mode before mutating and requires Manage Server for mode changes; unknown filter preset returns 400.
- Onboarding buttons enforce text-channel whitelist, DJ-only queue, source policy, blocklist and queue quotas; fixed `/settings djrole` hint typo.
- Playback: `on_voice_state_update` no longer creates phantom players for every guild voice event; `/join` resolves the orchestra player by voice channel; request-channel messages enforce play cooldown; corrupt filter preset numeric fields fall back safely (API + `/filter load`); idle fallback PATCH cannot save empty value; OAuth login/callback raise `HTTPFound` (no aiohttp deprecation warnings).
- Forward migration test against legacy DB copy confirms `lastfm_accounts` table creation/preservation; privacy export omits session key and delete purges Last.fm link.

## Phase 3: Feature gaps (in progress, committed on `fix/complete-audit`)
Research completed against public feature pages/docs (Green-bot, FlaviBot, Hade, Cloudy, Nekotina, Lara, Lavamusic OSS, JMusicBot, Jockie Music, Hydra removed music in 2023) and Spotify/Discord API docs. Parity table added to `FEATURE_MATRIX.md`.
- [x] Spotify optional own-account linking (metadata-only; never downloads/streams Spotify audio): `/spotify link|unlink|status|playlists|play` cog, signed user-bound OAuth state (`security/oauth_state.py`), encrypted-at-rest token storage (`spotify_accounts`; PyNaCl SecretBox), OAuth callback `/api/auth/spotify/callback` (publicly proxied at `/api/bot/auth/spotify/callback`), token refresh, playlist metadata via current `/playlists/{id}/items` endpoint, privacy export/delete integration, preflight warnings, docs/env vars (`SPOTIFY_CLIENT_ID/SECRET/REDIRECT_URI`). Dev-mode/Premium/5-user quota limits documented in command text and docs. **Test verified**; no live Spotify credentials.
- [x] Per-server bot profile: `/setup botprofile` sets/clears server nickname/avatar/banner/bio via `guild.me.edit(...)` with Manage Server permission, image validation (PNG/JPEG/WEBP/GIF ≤5 MiB ≤4096px), audit log, and actionable errors. **Test verified**; Discord endpoint not live-verified.
- [x] Metadata-only Qobuz and JioSaavn OpenGraph resolvers plus provider registry entries (with YouTube Music URL matching to `youtube`). **Test verified**.
- [x] `DiskAudioCache` wired into `/tts` synthesis cache (cache hit skips subprocess; cached WAV persisted; temp files cleaned). **Test verified**.
- [x] 24/7 session persistence/restore + empty-channel hold tests (`tests/test_phase3_features.py`); orphan session cleanup when 24/7 is off or channel is gone.
- [x] Explicit Orchestra `/play` routing test proving a second voice-channel request auto-selects the free worker while primary stays free (`tests/test_orchestra.py`).
- [x] Localization pass wiring existing 5-locale keys into core playback, queue, filter, favorites, setup, and `/start` responses via `resolve_user_locale`; user locale overrides guild locale. **Test verified**; full command/localization coverage remains partial (many error/detail strings remain English).
- [x] Verified existing core feature tests cover request channel (intent guard, cooldown, on_message), vote skip, synced lyrics, quiz, playlists/import/share, Now-Playing panels/voice status. **Test verified** only; live Discord/Lavalink/Spotify/Last.fm flows remain **Not verified**.

## Phase 4: UX/perf/code health (incl. splitting >3k-line files)
Pending

## Phase 5: Final verification
Pending
