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
- [x] 5. (Phase 2) coverage & cog tests — completed in Phase 2 (final coverage 79% total; every cog 81–92%)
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

## Phase 3: Feature gaps (done, committed on `fix/complete-audit`)
Research completed against public feature pages/docs (Green-bot, FlaviBot, Hade, Cloudy, Nekotina, Lara, Lavamusic OSS, JMusicBot, Jockie Music, Hydra removed music in 2023) and Spotify/Discord API docs. Parity table added to `FEATURE_MATRIX.md`.
- [x] Spotify optional own-account linking (metadata-only; never downloads/streams Spotify audio): `/spotify link|unlink|status|playlists|play` cog, signed user-bound OAuth state (`security/oauth_state.py`), encrypted-at-rest token storage (`spotify_accounts`; PyNaCl SecretBox), OAuth callback `/api/auth/spotify/callback` (publicly proxied at `/api/bot/auth/spotify/callback`), token refresh, playlist metadata via current `/playlists/{id}/items` endpoint, privacy export/delete integration, preflight warnings, docs/env vars (`SPOTIFY_CLIENT_ID/SECRET/REDIRECT_URI`). Dev-mode/Premium/5-user quota limits documented in command text and docs. **Test verified**; no live Spotify credentials.
- [x] Per-server bot profile: `/setup botprofile` sets/clears server nickname/avatar/banner/bio via `guild.me.edit(...)` with Manage Server permission, image validation (PNG/JPEG/WEBP/GIF ≤5 MiB ≤4096px), audit log, and actionable errors. **Test verified**; Discord endpoint not live-verified.
- [x] Metadata-only Qobuz and JioSaavn OpenGraph resolvers plus provider registry entries (with YouTube Music URL matching to `youtube`). **Test verified**.
- [x] `DiskAudioCache` wired into `/tts` synthesis cache (cache hit skips subprocess; cached WAV persisted; temp files cleaned). **Test verified**.
- [x] 24/7 session persistence/restore + empty-channel hold tests (`tests/test_phase3_features.py`); orphan session cleanup when 24/7 is off or channel is gone.
- [x] Explicit Orchestra `/play` routing test proving a second voice-channel request auto-selects the free worker while primary stays free (`tests/test_orchestra.py`).
- [x] Localization pass wiring existing 5-locale keys into core playback, queue, filter, favorites, setup, and `/start` responses via `resolve_user_locale`; user locale overrides guild locale. **Test verified**; full command/localization coverage remains partial (many error/detail strings remain English).
- [x] Verified existing core feature tests cover request channel (intent guard, cooldown, on_message), vote skip, synced lyrics, quiz, playlists/import/share, Now-Playing panels/voice status. **Test verified** only; live Discord/Lavalink/Spotify/Last.fm flows remain **Not verified**.

## Phase 4: UX/perf/code health (done — test verified; simulated benchmark only)
- [x] Zero-setup first playback: default Compose/FFmpeg path requires only `DISCORD_TOKEN`; Docker preflight emoji path bug fixed (`diagnostics.check_emoji_pack` now resolves `SZECKBOT_ASSETS_DIR`, repo assets, and process cwd like `ui/assets.py`; verified in built image); minimal-env config test; actionable `/play`/`/playnext`/Add-to-Queue failure embeds for not-found, bot-check, age-restricted, rate-limit, unavailable, invalid URL, and unexpected errors.
- [x] Frontend accessibility/UX: shortcut scoping (`lib/a11y.ts` + tests; ignores inputs/buttons/links/dialogs so Space activates focused controls), modal focus trap/restore + Escape (`hooks/use-modal-focus.ts`), `MotionConfig reducedMotion="user"`, reduced-motion lyric scrolling, ARIA labels/tabs/tabpanels/pressed states, `role="alert"` error notices, distinct lyrics/search/loading/empty/error/retry states, top-level boot/guild error retry banner, no-guilds refresh/invite actions, mobile-safe footer/mini-player spacing, larger touch targets, one-column settings on narrow screens, higher-contrast metadata text.
- [x] Code health: split all >3k-line files one at a time with tests green:
  - `audio/player.py` 3264 -> 2770 lines (`player_lastfm.py` 142, `player_voice.py` 414).
  - `web/routes.py` 3503 -> 2839 lines (`route_helpers.py` 132, `routes_lavalink.py` 157, `routes_settings_quiz.py` 472).
  - `components/activity/ActivityApp.tsx` 3726 -> 2512 lines (`ActivityQueueTab.tsx` 855, `ActivityInfoTabs.tsx` 583, `activityShared.tsx` 155).
  - `components/dashboard/LivePlayerConsole.tsx` 3081 -> 2834 lines (`GuildSettingsPanel.tsx` 287, `ShortcutsDialog.tsx` 74).
- [x] Performance: added `scripts/benchmark_simulated_guilds.py`; ran 1/10/50 simulated-guild control-plane workloads (200 tracks/guild x 5 rounds). Recorded in `docs/BENCHMARKS.md`: 2,369 / 2,953 / 2,509 ops/s; p95 op ~2.0ms; peak RSS 68.9 / 98.7 / 237.6 MB; max event-loop lag 9.3 / 14.8 / 85.5 ms (50-guild max includes Python GC pauses). **Synthetic control-plane only — not live voice/DAVE/Lavalink.**

## Phase 5: Final verification (done — offline checks; live items not verified)
Environment: Python 3.12.3 `.venv`, FFmpeg 6.1.1, libopus 1.4, Deno 2.9.10, Node 24.22.2/npm 11.19.1, Docker 29.9.2, Linux x86_64 container.
- `PATH="$HOME/.deno/bin:$PATH" .venv/bin/szeckbot --check`: **9/9 [OK]**.
- `ruff check src tests scripts`: pass; `ruff format --check src tests scripts`: 151 files formatted.
- `mypy src/szeckbot`: success (83 source files).
- `python scripts/check_sync.py`: ALL SYNC CHECKS PASSED (0 drift; 5 locales / 60 keys); `generate_command_registry.py --check`: OK.
- `python scripts/verify_audio_harness.py`: ALL PASSED (27 presets clip=0, latency 96.1 ms, SSRF redirect blocked, 403/429 rejected, truncated/stalled bounded, 15 rapid cycles, 0 orphan ffmpeg).
- `pytest --cov=szeckbot`: **456 passed** (1 upstream `audioop` deprecation warning, 2 subtests), **79% total coverage**; cogs 81–92%.
- `pip-audit --ignore-vuln CVE-2026-137940`: no known vulnerabilities (1 ignored); local `szeckbot` wheel skipped as not on PyPI.
- Frontend: `npm test` **26/26**, `npx tsc --noEmit`, `npm run lint`, `NODE_ENV=production npm run build`, `npm audit --omit=dev --audit-level=high` (0 vulnerabilities) all pass.
- Docker: `docker build -t szeckbot:verify .` succeeded; `docker run --rm szeckbot:verify --check` **9/9 [OK]** (Python 3.12.16, FFmpeg 7.1.6, libopus 1.5.2, davey 0.1.7+PyNaCl, Deno 2.3.6, SQLite, yt-dlp+ejs, 83 emojis, 5 locales); `docker compose config` validated with temporary `.env` for default and lavalink profiles (temporary `.env` removed; `.env` stays untracked).
- **Live verification NOT performed (no credentials/hosts):** Discord gateway login/voice/DAVE E2EE audio, request-channel Message Content intent, Discord OAuth callback, Spotify OAuth/Web API, Last.fm API, Lavalink v4 nodes/migration, Discord Activity iframe SDK, real N-guild voice latency/RSS benchmark. Manual steps in `docs/MANUAL_TEST_PLAN.md`.

## Round 2: Security, Correctness & Feature Pass (2026-12-26)
- **Git status note:** Imported workspace has no `.git` directory or remote; changes are applied directly on disk (no branch/PR created).
- **Security & correctness fixes (Fixes 1–7):**
  - [x] 1 & 2. **Spotify & Last.fm OAuth hijack protection:** Added `security/pending_links.py` (`PendingLinkStore`, 8-char `XXXX-XXXX` one-time code, 10-min TTL, constant-time compare, bound to `(user_id, provider)`). Callback routes (`/api/auth/spotify/callback` and new `/api/auth/lastfm/callback`) never save links directly; users must redeem the code via `/spotify link code:<CODE>` or `/lastfm link code:<CODE>` (Last.fm also keeps username-matching fallback when no public web callback is enabled).
  - [x] 3. **Listener-aware Last.fm scrobbling:** Rewrote `audio/player_lastfm.py` to update Now Playing and scrobble only for undeafened human members currently in voice (never an absent requester), with per-user `/lastfm scrobbling <enabled>` opt-out persisted in `user_preferences.scrobble_enabled`.
  - [x] 4. **Accurate scrobble metadata:** Added `clean_track_title`, `parse_artist_title`, and `resolve_scrobble_metadata` in `providers/lastfm.py`; `ytdlp_provider.py` prefers structured `track`/artist fields, parses `"Artist - Title"`, strips video noise tags, and marks unsure uploader fallbacks and live streams `scrobble_eligible=False`; radio, TTS, soundboard, and quiz tracks are never scrobbled.
  - [x] 5. **Encryption key decoupling & migration:** `LastFmRepository` and `SpotifyRepository` now use `SZECKBOT_SESSION_SECRET` with legacy `DISCORD_TOKEN` fallback only for automatic migration (`migrate_legacy_accounts()`). Unreadable rows after rotation are flagged `needs_relink = 1`, skipped on playback/API calls, and surfaced in `/lastfm status` and `/spotify status`. Documented in `docs/RUNBOOK.md` and flagged by `diagnostics.py`.
  - [x] 6. **Offline test isolation:** `tests/conftest.py` autouse fixture blocks outbound network sockets (allowing loopback) and stubs DNS resolution across the entire pytest suite.
  - [x] 7. **Expanded 5-locale i18n & AST guard:** Expanded `en`, `es`, `pt-BR`, `fr`, and `de` catalogs with full parity; localized `lastfm`, `spotify`, `SetupCog`, `PrivacyCog`, and `PrivacyDeleteConfirmView`; added an AST check in `scripts/check_sync.py` to prevent hardcoded embed strings in migrated targets.
- **Fresh merge review & hardening:**
  - Enforced `@app_commands.default_permissions(manage_guild=True)` on `SetupCog` (covering `/setup botprofile` multi-server use).
  - Completed `export_user_data()` with `playlist_votes`, `quiz_scores` (canonical columns), `scrobble_enabled`, `lastfm_needs_relink`, and `spotify_needs_relink`.
- **MIT-safe Round 2 features (inspired by competitor research in `FEATURE_MATRIX.md` Section 4; zero non-MIT code copied):**
  - `/queue sort <field> [reverse]`, `/queue moveuser <member> [to_top]`, `/queue lockdown <minutes|off>`, and `/playlist play` `first`/`last` head/tail slicing (mutually exclusive). Lockdown enforced across `/play`, `/queue`, and `/playlist play`.
- **Ops & CI:** Added `scripts/smoke_test_live.py`, `.github/dependabot.yml`, and `.github/workflows/ytdlp-check.yml`. Regenerated `lib/commands-catalog.ts` and `package-lock.json` (removed `bun.lock`).
- **Live items still Not verified (no `.env`/credentials in container):** Discord gateway login/voice/DAVE E2EE, `/setup botprofile` live endpoint, request-channel Message Content intent, Spotify OAuth/Web API, Last.fm API/scrobbling, Lavalink v4 nodes, Discord Activity iframe SDK.

