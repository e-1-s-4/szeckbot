# Changelog

## [Unreleased]

## [2.8.0] - 2026-12-30

### Added
- **Podcast RSS/Atom playback (`docs/podcasts.md`):** `/podcast episodes|play|latest|progress|reset` with SSRF-safe RSS 2.0/RSS 1.0/Atom parsing, per-user SQLite resume positions (`podcast_progress`), privacy export/delete integration, source/moderation/queue/DJ enforcement, and browser listen-along eligibility.
- **ListenBrainz scrobbling (`docs/listenbrainz.md`):** `/listenbrainz link|unlink|status|scrobbling` with private-modal user token linking, encrypted SecretBox storage and relink detection, listener-aware Now Playing/listens reusing scrobble eligibility, privacy export/delete support, and strict `api.listenbrainz.org` SSRF checks.
- **Opt-in weekly server recaps (`docs/weekly-recap.md`):** `/setup weeklyrecap` and dashboard **Weekly Recap Channel ID** setting, Monday 09:00 UTC delivery with a 48-hour catch-up window, idempotent per-guild/week tracking, quiet-week skipping, localized embeds, and audit logging.
- **Dynamic bot presence & custom text status (`src/szeckbot/presence.py`, `src/szeckbot/bot.py`):** Rate-limit-safe presence controller rotating every 45 seconds between dynamic **Listening** activity and a **Custom Status** text line (active track/artist for a single player without leaking guild/channel names, aggregate counts across multiple servers, and idle feature highlights).
- **Discord Embedded Activity Rich Presence (`lib/discord-activity-presence.ts`, `lib/discord-activity.ts`, `components/activity/ActivityApp.tsx`):** Requests `rpc.activities.write` (falling back gracefully to `identify` + `guilds`), updates `setActivity` with track metadata, HTTPS artwork, synced timestamps, active filter/provider label, and party listener count (omitted for obfuscated channels), deduplicated and throttled to every 3 seconds.
- **README demo GIF:** Added centered Discord Activity/playback demo GIF before **Why Szeckbot?** in `README.md`.

### Fixed
- **Round 6 audit & hardening (`A-37`–`A-45`):** Guarded `POST /api/guilds/{guild_id}/dj` `applyFilter` with `can_control_track` and returned `filterApplied` (+ dashboard/Activity notices); normalized `_proxy_to_next()` `raw_path` and preserved multi-value headers via `CIMultiDict`; included custom `config.web_port` in REST/WS origin allowlists and timed out initial WS snapshot sends; changed `SessionManager._prune_expired()` to evict the earliest-expiring session; reset stale loop fields in `GuildQueue.pop_next()`; closed SQLite connections if `Database.initialize()` fails in `connect()`; cleaned up leftover active FFmpeg sources unconditionally in `play_soundboard_clip()`; rejected non-list `blockedWords`, verified `auditChannelId` is sendable, and broadcast `settings_patch()` to all active orchestra `bot_index`es; normalized decimal/hex/octal IPv4 literals via `socket.inet_aton()` and stripped `x-api-key`, `x-csrf-token`, and `x-szeckbot-proxy-token` on cross-origin redirects; capped Smart DJ LLM JSON reads at 64 KiB; and fixed the `TestWebSocketOverlaySafety` stub in `tests/test_principal_audit_unittest.py`.
- Fixed the cross-server listening-history and host-diagnostics leak in `app/api/status/route.ts` and `components/dashboard/TelemetryPanel.tsx` (`lib/status-access.ts`, `lib/status-access.test.ts`): host diagnostics (`env`, `binaries`, DB counts/path, full heartbeat timestamps) are now bot-owner only; `SZECKBOT_PUBLIC_STATUS=true` never includes listening history; listening history uses Python's guild-scoped `GET /api/top-songs?limit=5`.
- Hardened `/metrics` (`src/szeckbot/web/routes.py`) to reject loopback bypasses with proxy forwarding headers and require the bot owner remotely; redacted internal node fields (`uri`, `players`, `playingPlayers`, `assignedGuilds`, `lastError`) from `/api/lavalink` (`src/szeckbot/web/routes_lavalink.py`) for non-owner viewers.
- Hardened `DirectStreamProvider` (`src/szeckbot/providers/direct_provider.py`) so `_probe_audio_headers` raises `TrackUnavailableError` immediately on `SSRFError` without retrying `GET` (keeping direct `SSRFError` propagation on `from_attachment`), hardened `RadioProvider` (`src/szeckbot/providers/radio_provider.py`) bitrate parsing and `SSRFError` handling, switched `MoreMenuView._on_favorite` (`src/szeckbot/ui/player_card.py`) to atomic `toggle_favorite` with `ValueError` cap feedback, preserved playback position on empty-VC pause failure in `GuildPlayer.evaluate_voice_presence` (`src/szeckbot/audio/player.py`), and cleared the ESLint warning in `app/page.tsx:405` (`tests/test_mission_security_unittest.py`).
- Fixed the five reproduced mission bugs (sleep-timer self-cancel, queue undo corrupting later modifications, vote precedence/fair-queue reordering, blank/insecure `/api/now-playing`, and loopback auth bypass) and hardened lockdown parity, view follow-ups/permissions, yt-dlp error classification, locale CHECK migrations, corrupt snapshot/settings recovery, privacy playlist/session deletion, playlist SSRF validation, and proxy client-IP token forwarding.

## [2.7.0] - 2026-12-30

### Added
- **YouTube resilience (`docs/youtube.md`):**
  - `SZECKBOT_COOKIES_FILE` (alias over legacy `SZECKBOT_YTDLP_COOKIES_FILE`) with mtime/size hot-reload, POSIX `0600` permission warning, and zero content logging.
  - PO-token support via `SZECKBOT_POT_PROVIDER_URL` (`bgutil-ytdlp-pot-provider` sidecar) and/or static `SZECKBOT_YOUTUBE_PO_TOKEN` wired through `yt-dlp` `extractor_args`, redacted from logs, plus optional commented `bgutil-pot` service in `docker-compose.yml`.
  - `SZECKBOT_PROXY_URL` comma-separated proxy pool with round-robin rotation, retry-next-on-failure, and `ssrf.py` validation on every URL before use.
  - Alternate `yt-dlp` client ladder (`android_vr`, `web_safari`, `tv_embedded`, `ios`) and SoundCloud fallback (`SZECKBOT_YT_FALLBACK`, default `true`) announced in the Now-Playing embed while respecting server source policy.
  - Managed `yt-dlp` binary auto-updater (`SZECKBOT_YTDLP_AUTOUPDATE`, `SZECKBOT_YTDLP_UPDATE_INTERVAL_HOURS`) downloading releases under `<data_dir>/bin/yt-dlp` with `SHA2-256SUMS` verification, `.prev` rollback copy, atomic swap, idle-only updates, and `szeckbot --check` reporting.
- **Player/queue persistence & auto-rejoin (`docs/persistence.md`):**
  - Extended `guild_sessions` with `stay_24_7`, `was_kicked`, and `destroyed` columns plus idempotent column migrations.
  - Added `src/szeckbot/audio/persistence.py` (`should_rejoin_session`, `compute_reconnect_backoff`, `has_voice_permissions`, `count_human_listeners`, `serialize_filter_profile`, `DebouncedSessionPersister`).
  - Wired debounced mutation writes, 30s periodic snapshots, graceful shutdown flush, explicit disconnect/idle-leave cleanup, involuntary kick flagging, `SZECKBOT_RESTORE_PLAYERS` gating, exponential reconnect backoff, FFmpeg `-ss` resume, and skip-and-notify on dead tracks.
- **Prebuilt multi-arch Docker image (`docs/deployment.md`):**
  - Added `.github/workflows/docker-publish.yml` building `linux/amd64,linux/arm64` images for `ghcr.io/e-1-s-4/szeckbot` with GHA cache, semver/SHA tags, SLSA provenance, and SBOM.
  - Upgraded `Dockerfile` to multi-stage (Node 22 Next.js standalone build + Deno 2.3.6 + Python 3.12 non-root UID `10001`), seeded `yt-dlp` path, and `/api/health` + heartbeat fallback `HEALTHCHECK`.
  - Updated `docker-compose.yml` to pull `ghcr.io/e-1-s-4/szeckbot:${SZECKBOT_IMAGE_TAG:-latest}` by default with `build` fallback profile, optional read-only cookie mount, and commented `bgutil-pot` sidecar.
- **Internationalization (`docs/i18n.md`):**
  - Extracted bot strings from `src/szeckbot/i18n/__init__.py` to `src/szeckbot/locales/{en,de,es,fr,pt-BR,tr,ja,ru}.json` (218 keys, `en` verified baseline `_meta.reviewed: true`, 7 machine-translated locales `_meta.reviewed: false` logged at startup, per-key fallback to English).
  - Added top-level `/language` slash command (alongside `/settings language`), updated `guild_settings.locale` CHECK constraint and Web API locale allowlist to all 8 locales, and added `tr`, `ja`, `ru` to `lib/i18n.ts` for Web Console & Activity.
  - Added `scripts/validate_i18n.py` (placeholders, markdown `**` and `` ` `` counts, command/env tokens, review status) and wired it into CI and `scripts/check_sync.py`.
- **Native saved playlists (`docs/playlists.md`):**
  - Configurable `SZECKBOT_MAX_PLAYLISTS_PER_USER` (default `10`) and `SZECKBOT_MAX_TRACKS_PER_PLAYLIST` (default `100`).
  - Added `/playlist addqueue`, lossless JSON / plain-text URL list export (`format` option on `/playlist export`, `GET /api/guilds/{guild_id}/playlists/{name}/export?format=json|txt`, Export JSON/TXT buttons in `PlaylistEditorModal.tsx`), file-attachment & API import (`POST /api/guilds/{guild_id}/playlists/import`) validated through `ssrf.py`, source policy, and moderation filter, and real-time `playlist_updated` WebSocket broadcasts.

### Hardening
- Extended `.gitignore` and `.dockerignore` to exclude `cookies.txt`, `*cookies*.txt`, `*.cookies`, `*.pot`, and `secrets/`.
- Redacted `SZECKBOT_YOUTUBE_PO_TOKEN` alongside bot/session/worker secrets in logging.
- Preserved `davey>=0.1.7,<0.2` and `typescript@5.9.3` pins, SSRF protections, source policy enforcement, SecretBox encryption, and owner RBAC.

### Verification Status
- **Live-verified (reported 2026-12-30):** Maintainer confirmed live Discord verification passed.
- **Offline-verified:** i18n JSON validator (`scripts/validate_i18n.py`), command registry sync, `ruff`, `mypy`, `pytest` (Python 3.12), TypeScript `tsc`, ESLint, `npm test`, and Next.js production build.
- **Pending external/optional sign-off:** Multi-arch `docker buildx` push to GHCR via GitHub Actions, native-speaker review of the 7 non-English locales, `package-lock.json` sync in git/CI, and any unconfigured optional integrations (e.g., Spotify/Last.fm/ListenBrainz/PO-token sidecar).

## [2.6.0] - 2026-12-26

### Added
- **Persistent Web & Activity sessions:** Signed sessions are persisted in a new `web_sessions` SQLite table and restored on restart whenever `SZECKBOT_SESSION_SECRET` is configured (ephemeral in-memory fallback remains when unset).
- **Atomic SQLite backup & restore CLI:** `szeckbot --backup <path>` and `szeckbot --restore <path>` perform WAL-safe online backups with `PRAGMA integrity_check` verification and keep a `.pre-restore.bak` safety copy.
- **Health metrics:** `/api/health` now exposes non-sensitive `activePlayers` and `uptimeSeconds` counters.
- **Last.fm integration:** `/lastfm link|status|unlink`, encrypted-at-rest session-key storage (PyNaCl SecretBox), Now Playing updates, eligible scrobbling, privacy export/delete integration, and preflight diagnostics.
- **Optional Spotify playlist linking (metadata-only):** `/spotify link|status|unlink|playlists|play`, HMAC-signed user-bound OAuth state, encrypted access/refresh tokens, token refresh, current `/playlists/{id}/items` metadata reads, callback route, privacy integration, and clear Spotify Premium/development-mode quota guidance. Spotify audio is never downloaded or streamed.
- **Per-server bot profile:** `/setup botprofile` sets/clears server nickname, avatar, banner, and bio with image validation, Manage Server guard, audit logging, and actionable Discord errors.
- **More metadata-only providers:** Qobuz and JioSaavn link resolution alongside Spotify, Apple Music, Deezer, Tidal, and Amazon Music.
- **GitHub community health & accessibility docs:** Added `SECURITY.md`, `SUPPORT.md`, `GOVERNANCE.md`, `ACCESSIBILITY.md`, `.github/CODEOWNERS`, `.github/pull_request_template.md`, and `.github/ISSUE_TEMPLATE/` (`config.yml`, `bug_report.yml`, `feature_request.yml`, `accessibility.yml`, `documentation.yml`).
- **Localization & onboarding:** Expanded user/guild locale wiring for core playback, queue, filter, favorites, setup, and `/start` responses; per-server cleanup and zero-setup defaults covered by tests.

### Fixed & Hardened
- **CI & dependency stability:** Regenerated `package-lock.json`, pinned `typescript@5.9.3` (for `typescript-eslint` compatibility), removed deprecated `baseUrl` from `tsconfig.json`, restored `davey>=0.1.7,<0.2` (avoiding `davey 0.2.x` breaking key transitions with `discord.py 2.7.1`), grouped Dependabot updates while holding back breaking majors, and cleared Next.js Turbopack tracing and ESLint warnings.
- **Security & SSRF:** Blocked non-canonical IPv4 literals in thumbnail SSRF checks, added fast-fail `Content-Length` enforcement in `safe_fetch_bytes`, verified HMAC signatures before evicting expired sessions, bounded `SlidingWindowRateLimiter` memory per bucket window, validated URL-shaped radio idle fallbacks against SSRF, aligned blocked-content checks on playlist/favorite playback with `/play`, and rejected non-string WebSocket reaction emojis.
- **Playback, DB & deployment:** Cleaned up FFmpeg subprocesses if reader thread creation fails, locked `DatabaseManager.close()`, reset retry/recovery budgets on normal looped track completion, enforced source policy on idle-fallback playlists, and aligned `docker-compose.yml` to default `SZECKBOT_AUDIO_BACKEND` to `ffmpeg`.
- **Compose & packaging:** default Compose startup no longer requires Lavalink secrets; `lavalink/entrypoint.sh` rejects missing/default passwords; CI validates both Compose profiles; npm is the sole lockfile/package manager with unused dependencies removed, `zod` overridden, clean audit, and self-hosted fonts. Docker preflight now resolves bundled emoji assets from `SZECKBOT_ASSETS_DIR`/process cwd (fixing installed-wheel Docker layouts).
- **Message Content Intent:** configurable `SZECKBOT_MESSAGE_CONTENT_INTENT` (default `false`), clear `PrivilegedIntentsRequired` exit message, request-channel refusal with portal/env instructions, and startup warnings for existing request channels.
- **Phase 2 bug sweep:** queue dedupe/leave-cleanup permissions, snapshot/import validation and SSRF/moderation/quota checks, interaction deferral edge cases, search/onboarding request-channel guards, phantom voice-state players, request-channel cooldown, corrupt filter preset fallbacks, autoplay mode validation, idle-fallback validation, OAuth redirect handling, and forward migration coverage.
- **Reliability:** wired `DiskAudioCache` to `/tts` cached synthesis; actionable `/play` queue error guidance; 24/7 session persistence/restore and empty-channel hold tests; explicit Orchestra `/play` free-worker routing test.

### UX, Accessibility & Code Health
- Added a keyboard-visible **Skip to main content** link in `app/layout.tsx`, `id="main-content"` landmarks in `app/page.tsx` and `components/activity/ActivityApp.tsx`, and `aria-hidden="true"` on the Activity emoji burst overlay.
- Split oversized modules: `audio/player.py` (Last.fm/voice diagnostics mixins), `web/routes.py` (route helpers + Lavalink/settings-quiz mixins), `components/activity/ActivityApp.tsx` (shared/queue/info tab components), and `components/dashboard/LivePlayerConsole.tsx` (settings panel + shortcuts dialog).
- Fixed keyboard shortcuts firing while typing/focusing controls or behind modals; added modal focus traps/restoration, Escape handling, accessible labels/tabs/pressed states, reduced-motion handling, loading/empty/error/retry states for lyrics/search/library/settings, clearer error alerts, retry recovery screens, mobile-safe footer spacing, and larger touch targets.
- Added `scripts/benchmark_simulated_guilds.py` for repeatable 1/10/50 simulated-guild control-plane measurements; results recorded in `docs/BENCHMARKS.md`.
- Raised coverage across weak modules (`security/ssrf.py` 90%, `web/server.py` 96%, `web/ws.py` 89%) and added Phase 2, Phase 3, and community/accessibility regression tests.


## [2.5.1] - 2026-12-25

### Security, Audio, Queue & Parity Hardening
- **Security**: Replaced naive `.discordsays.com` suffix checks with strict `urlsplit`-based `is_origin_allowed()` (`src/szeckbot/web/auth.py`, `server.py`, `routes.py`), added WebSocket Origin (CSWSH) checks and live session expiry enforcement (`src/szeckbot/web/ws.py`), enforced origin checks on cookie-authenticated `auth_logout`, validated Discord CDN avatar/icon hashes, hardened `settings_patch` (`auditChannelId` guild channel check, sanitized `enabledSources`/`disabledSources`), expanded `redact_secrets()` and `TokenRedactingFilter` to cover `Basic`/raw `Authorization` headers, URL query secrets, and formatted tracebacks, dropped spoofable `x-forwarded-for` forwarding in `app/api/bot/[...path]/route.ts`, and required every hop to be loopback in `app/api/status/route.ts`.
- **Audio & Queue**: Closed `CrossfadeAudioSource.terminate_process()` concurrent-read race by setting `_cleaned = True` first, added undo snapshots to `GuildQueue.remove()`, `remove_range()`, `move()`, and `swap()`, prevented repeat-artist collisions across the `smart_shuffle()` fresh/recent seam, added combined-boost `alimiter` protection in both `src/szeckbot/audio/filters.py` and `lib/filter-engine.ts`, and clamped `LavalinkManager.play_track()` volume to `0..200`.
- **Parity & Discovery**: Added `"chill"` autoplay mode parity across `routes.py`, `cogs/settings.py`, `providers/ytdlp_provider.py`, `lib/bot-api.ts`, and `LivePlayerConsole.tsx`; honored configured `default_search_source` / `disable_youtube` / guild source policies in `resolver.py`, `routes.py`, and `cogs/discovery.py`; added word-boundary keyword matching and `party`/`rock`/`hip-hop`/`classical`/`chill` presets to `providers/smart_dj.py`; made `player_dislike(undo=True)` return `state` consistently.
- **Tests**: Added `tests/test_mission_audit_unittest.py` and a combined-boost limiter test in `lib/filter-engine.test.ts`.

## [2.5.0] - 2026-12-25

### Overhaul — Reliability Fixes, Safe DB Migrations, Onboarding & New Controls
- **Fixed** 4 runtime crashes: `on_guild_remove` `.pop()` on a `set[int]` (`bot.py`), `_QueueJumpModal.on_submit` calling missing `player.play_immediately` (`ui/views.py`), `NowPlayingView.all_effects_btn` passing unsupported `active_key` kwarg (`ui/views.py`), and `LavalinkVoiceClient._try_dispatch_voice` referencing undefined `logger` (`audio/lavalink.py`).
- **Fixed** `NowPlayingView.pause_resume_btn` losing the user's favorite indicator on edit, `on_guild_remove` alert cooldown eviction (`ll_exc:{gid}`, `ll_stuck:{gid}`), and 4 offline/CI test failures.
- **Added** idempotent SQLite migrations (`src/szeckbot/db/migrations.py`) applied automatically on startup, safely preserving existing `guild_settings` and `skip_signals` data while adding `idle_fallback_type`, `idle_fallback_value`, `np_controls`, `tts_enabled`, and `signal_type`.
- **Added** `/start` onboarding command with live server setup check (voice Connect/Speak, text Send/Embed, DJ role, 24/7, idle fallback, source status) and 4 one-click curated radio starter buttons.
- **Added** Idle Fallback (`/setup idlefallback`): automatically plays a configured radio station or **shared** server playlist when the queue and Autoplay empty (with loop-prevention cooldown).
- **Added** "Not for me" feedback (`/notforme`, `MoreMenuView` button, `POST /api/guilds/{guild_id}/player/dislike`) reusing `skip_signals` (`signal_type='dislike'`) to steer Autoplay away from disliked tracks and artists.
- **Added** server-customizable Now-Playing controls (`/setup controls`, `parse_np_controls`, `NowPlayingView.apply_custom_controls`) and Web API settings fields (`idleFallbackType`, `idleFallbackValue`, `npControls`, `ttsEnabled`).
- **Added** Amazon Music metadata-only link detection via SSRF-safe OpenGraph extraction (`providers/metadata_resolver.py`, `providers/registry.py`).
- **Added** optional `/tts <text>` command (off by default via `/setup tts`, 200-char limit, blocklist & permission checks, temp WAV synthesis via local `espeak-ng`/`espeak`/`pico2wave`/`say`, cleanup in `finally`).
- **Added** `SZECKBOT_DISABLE_YOUTUBE` operator switch enforced across `BotConfig`, `ProviderRegistry`, `YtDlpProvider`, and `MediaResolver` (including `ensure_stream_ready`), falling back to SoundCloud for search and metadata-only links.
- **Synced** 6 new i18n keys across all 5 locales in `src/szeckbot/i18n/__init__.py`, `notForMe` in `lib/i18n.ts`, `HelpView`, `commands_registry.py`, `lib/commands-catalog.ts`, and `.env.example`.

## [2.4.0] - 2026-12-23

### Clean-Slate Canonical Schema, Custom Emoji System, Audio & Player UI Upgrades
- **Removed** legacy SQLite migration runner (`src/szeckbot/db/migrations.py`), `schema_migrations` table, `get_schema_version()`, legacy `data/szeckbot.heartbeat` fallback check in `/api/status`, and legacy column-existence dict fallbacks in `repositories.py`.
- **Added** single canonical normalized SQLite schema (`src/szeckbot/db/schema.py`) with `WAL` mode, foreign keys with `ON DELETE CASCADE`, `CHECK` constraints (including `play_history.status IN ('played', 'skipped')`), composite `idx_history_guild_id_desc` index, and new `guild_settings` columns (`voice_channel_status`, `voice_ducking`, `duck_volume_pct`, `message_pruning`).
- **Added** custom **83-emoji** Discord Application Emoji system (`81` PNGs + `2` animated GIFs `sz_eq_live.gif` and `sz_loading.gif`) built via `scripts/build_emojis.py` (`assets/emojis/svg/`, `assets/emojis/png/`, `assets/emojis/manifest.json`, `assets/emojis/preview.png`), synced via `scripts/sync_emojis.py` (`--dry-run`, `--prune`, `--force`), gated by `SZECKBOT_AUTO_SYNC_EMOJIS`, and isolated per `application_id` for Multi-Bot Orchestra safety.
- **Upgraded** audio reliability: bounded LRU/TTL + circuit-breaker `SponsorBlockClient` across all 8 SponsorBlock categories with finite-bounds validation; private `0600` temp cookie copy in `YtDlpProvider` for safe concurrent/read-only Docker mounts; pure `can_passthrough_opus()` decision helper; rate-limited deduplicated `VoiceStatusController` (`src/szeckbot/audio/voice_status.py`); and hysteresis-protected `VoiceDuckingController` (`src/szeckbot/audio/ducking.py`).
- **Fixed & Upgraded** Discord Components V2 player UI (`src/szeckbot/ui/player_card.py`): grouped `EffectsPickerView` exposing **all 27** `FILTER_PRESETS` (fixing dropped `compressor` and `mono`), preserved `is_favorited` across Pause/Resume and Lyrics toggles, `@everyone`/`@here` & newline sanitization, same-voice guards before opening modals, quick `-10s`/`+10s` seek buttons (disabled on live streams), `SeekModal`, `SleepTimerModal`, dynamic album-art dominant accent color caching, live rose progress bar support, and `SessionRecapView` on stop/end.
- **Expanded** Python i18n dictionary (`src/szeckbot/i18n/__init__.py`) from 12 to 54 keys with 100% parity across `en`, `es`, `pt-BR`, `fr`, and `de`, enforced automatically by `scripts/check_sync.py`.
- **Updated** `/api/status` and `TelemetryPanel` to surface `schemaReady` / `tableCount` cleanly instead of legacy migration versions.
- **Documented** optional Lavalink v4.2+/v4.3+ `sponsorblock-plugin` and `lavasrc-plugin` entries in `lavalink/application.yml` and `lavalink/application.docker.yml`, and added `docs/EMOJI_SYSTEM.md`.

### Audit, Resilience, Security & Ergonomics Pass
- **Fixed** soundboard FFmpeg subprocess leak in `GuildPlayer.play_soundboard_clip` when `ensure_prefilled`, DAVE wait, or `vc.play` raises inside the first lock block.
- **Fixed** source allow/blocklist bypasses across deferred metadata playlist resolution (`MediaResolver.ensure_stream_ready`), `SearchSelectView`, web `playlists_play` and `favorites_play`, and moderation/quota bypasses in `_HistoryReplaySelect.callback` and `discover recommendations`.
- **Hardened** web API input and SSRF checks: `_safe_int` on `player_volume` (rejecting booleans/floats), `validate_http_url_async` on `favorites_toggle` URL and thumbnail, and clamp parity between slash commands, `settings_patch`, and the Companion Console (`maxQueueSize` `10–2000`, `crossfadeSeconds` `0–5s`).
- **Upgraded** playback resilience and ergonomics: progress-aware mid-stream recovery budget reset (`>= 30s` sustained playback resets retry window up to 3 total recoveries), Stage channel auto-unsuppress with `request_to_speak()` fallback, `can_passthrough_opus()` telemetry exposed via WebSocket (`opusPassthrough` / `OPUS DIRECT` badge), shared-card favorite privacy (ephemeral confirmations instead of mutating the guild card), chronological `SessionRecapView` with `played`/`skipped` tracking snapshotted before disconnect, and persistent paginated `/history` `#ID` replay (`/play #45` or `/play 45 16 15`).
- **Added** `docs/CONVENTIONS.md` documenting concurrency, audio, security, UI, sync invariants, and DAVE-compatible voice-ducking feasibility, and extended `scripts/check_sync.py` with i18n `{placeholder}` parity checks across all 5 locales.

### Audit Pass 2 — Audio DSP, Session Lifecycle, Parity & Packaging
- **Fixed** 10-band → 15-band Lavalink ISO 1/3-octave EQ mapping (`EQ_TO_LAVALINK_BAND = (0, 2, 3, 5, 6, 8, 10, 11, 13, 14)`) and aligned `treble`, `party`, and custom treble shelf bands in `src/szeckbot/audio/backend.py`.
- **Fixed** `VoiceDuckingController` (`src/szeckbot/audio/ducking.py`) volume snap on interrupted attack via `_release_start_multiplier` tracking and unity short-circuit when no voice activity has occurred.
- **Fixed** `CrossfadeAudioSource` (`src/szeckbot/audio/crossfade.py`) missing `returncode` and `stderr_summary` properties used by crash diagnostics.
- **Fixed** `GuildPlayer` (`src/szeckbot/audio/player.py`) paused channel moves (avoiding redundant FFmpeg spawns), nested crossfade chaining on rapid double-skip, and missing `last_session_recap`/session state resets on `sleep_after_current` and inactivity disconnects.
- **Fixed** guild removal lock/dirty flag cleanup in `src/szeckbot/bot.py` (`on_guild_remove`) and guarded `LavalinkVoiceClient._try_dispatch_voice` (`src/szeckbot/audio/lavalink.py`) against transient voice update failures (logging with `self.guild.id`).
- **Fixed** missing i18n key `"dj_required"` → `"permission_dj_only"` in `src/szeckbot/cogs/discovery.py` and `src/szeckbot/cogs/playlists.py`.
- **Fixed** web API listener vote-skip voice channel verification in `src/szeckbot/web/routes.py` (`player_skip`) for Discord `/skip` parity.
- **Fixed** `NowPlayingCardView` favorite state preservation on pause/resume, `MoreMenuView` in-place favorite re-render, `launch_activity` `is_done()` guard, and same-voice guard on guild-wide inline lyrics toggle in `src/szeckbot/ui/player_card.py`.
- **Aligned** classic `NowPlayingView` seek step (`-10s`/`+10s`) and clarified the 25-of-27 Discord select cap in `src/szeckbot/ui/views.py`.
- **Fixed** Docker packaging of the 83-emoji Application Emoji pack (`COPY assets ./assets` in `Dockerfile` and multi-root `_resolve_emoji_assets_dir()` in `src/szeckbot/ui/assets.py`).
- **Polished** Activity queue drag-and-drop (`dragOverPos` drop indicator and `onDragEnd`/`onDragLeave` cleanup) and filtered-queue drag guard in `LivePlayerConsole.tsx`.

### UX & Community Polish Pass
- **Added** live queue voting (`QueuedTrack.upvotes`, `GuildQueue.toggle_upvote`, `POST /api/guilds/{guild_id}/queue/vote`, and real-time WebSocket overlays) with upvote buttons in both `LivePlayerConsole` and Discord Activity.
- **Added** live **Wrapped & Stats** tab (`components/dashboard/WrappedStatsPanel.tsx`) backed by `GET /api/guilds/{guild_id}/stats` (SQLite `play_history` and `quiz_scores`), with period switching (`7d`, `30d`, `90d`, `1y`, `all`), personal & server summaries, top tracks/artists bars, Top Listeners, and Music Trivia standings.
- **Upgraded** Companion Console & Activity ergonomics: enhanced persistent mini-player bar (artwork thumbnail, progress strip, mute/unmute toggle), one-click **Smart DJ mood chips**, inline **Clear queue** confirmation safeguards, queue search filter + global keyboard shortcuts (`Space`, `ArrowLeft`/`ArrowRight`, `M`) in Activity, and 5-locale translation parity (`lib/i18n.ts`).
- **Compacted** `MoreMenuView` in `src/szeckbot/ui/player_card.py` using `ActionRow`s (freeing ~16 CV2 component slots while keeping all handlers) and added **Reverse** and **Jump / Move** modal controls on `QueuePaginationView` in `src/szeckbot/ui/views.py`.
- **Added** `tests/test_queue_voting_unittest.py` covering queue voting stability/toggling, `MoreMenuView` CV2 compaction, `QueuePaginationView` row limits, and new API route registration.

### Forensic Audit Pass 3 — Queue Undo, Security Hardening, Orchestra Isolation & Parity
- **Added** bounded **Queue Undo** (`GuildQueue._undo_stack`, `max_undo=10`, `undo()`, `can_undo`, `last_undo_label`) snapshotting before `clear`, `shuffle`, `smart_shuffle`, `reverse`, `dedupe`, `leave_cleanup`, and `remove_by_requester`. Exposed across every surface: `/queue undo` slash command, `QueuePaginationView` **Undo** button, `POST /api/guilds/{guild_id}/queue/undo`, WebSocket `canUndo`/`lastUndoLabel` state, and **Undo** controls in both `LivePlayerConsole` and Discord Activity.
- **Added** shared `escape_discord_md()` (`src/szeckbot/utils/formatting.py`) and `prune_vote_skips()` (`src/szeckbot/utils/permissions.py`), unifying inline Markdown escaping (`@everyone`/`@here`, newlines, brackets, backticks) across embeds, player cards, playback, playlists, and discovery, and pruning departed/deafened/bot vote-skips across Discord commands, player card, classic view, web API, and WebSocket serializer.
- **Fixed** Multi-Bot Orchestra emoji registry isolation in `src/szeckbot/ui/assets.py` so worker bots (`bot_index > 0` / `is_orchestra_worker`) do not overwrite the primary bot's `_GLOBAL_EMOJI_REGISTRY`.
- **Fixed** Components V2 ↔ classic Request Channel panel switching in `src/szeckbot/bot.py` (`register_now_playing_message` tracking `prev_is_cv2`, `ensure_request_channel_panel` deleting and resending on flag mismatch instead of failing HTTP 400 edits, and `refresh_now_playing_panel` using `get_existing`).
- **Fixed** Lavalink volume cap alignment to `0–200` in both `src/szeckbot/audio/player.py` (`play_track`) and `src/szeckbot/audio/lavalink.py` (`set_volume`), and preserved `last_session_recap` in `handle_bot_disconnected` when tracks were played.
- **Hardened** security, moderation, and atomicity: atomic `FavoritesRepository.toggle_favorite()` under `self._db.lock`; stricter `_safe_int` rejecting booleans/floats/non-integers in `src/szeckbot/web/routes.py` (with `_select_player_for_vc` busy-worker routing and matching cookie attributes on `auth_callback` `del_cookie`); WebSocket reaction emoji sanitization in `src/szeckbot/web/ws.py`; re-checked `ensure_same_voice` + `can_control_track` inside `_QueueJumpModal.on_submit`; owner check on `PrivacyDeleteConfirmView.cancel_btn`; `is_text_channel_allowed` on `/quiz` and `/soundboard add`; `check_blocked_content` (with artist) and `is_source_allowed` across playlists, imports, radio, Smart DJ, and recommendations.
- **Completed** user-preference locale resolution (`resolve_locale(prefs.locale, settings.locale)`) across remaining `queue`, `playlists`, `discovery`, and `social` cog responses, added **All 27 Effects** button to classic `NowPlayingView`, and reset `selectedBotIndex` to `0` on logout/server switch in Web Console and Activity.
- **Upgraded** `src/szeckbot/diagnostics.py` preflight checks with `check_ytdlp_runtime()`, `check_emoji_pack()` (supporting canonical dict-shaped `manifest.json` + raster/SVG parity), and `check_locale_catalog()`.
- **Added** `tests/test_forensic_audit_unittest.py` (offline stdlib regression suite covering all new helpers, Undo stack, Orchestra emoji isolation, diagnostics, `_safe_int`, atomic favorites toggle, CV2/classic panel safety, WS serialization, and cog parity).

### Principal Audit Pass 4 — Lifecycle Concurrency, Auto-Pause, Redirect Safety & Lint Parity
- **Fixed** Lavalink `set_volume()` erroneously capping at `150` instead of `200` in `src/szeckbot/audio/player.py`, matching `play_track()`, `lavalink.py`, Discord commands, and the Web UI.
- **Fixed** soundboard clip concurrency race in `GuildPlayer.play_soundboard_clip` by guarding post-clip restoration with a generation counter and stopping Discord playback before terminating the FFmpeg process.
- **Fixed** Orchestra worker error message off-by-one (`bot_index=1` reported as `#2` instead of `#1`) in `GuildPlayer.ensure_voice_connected`.
- **Fixed** stale `session_log`, `_current_history_id`, and `_active_opus_passthrough` leaks in `GuildPlayer.handle_bot_disconnected`.
- **Fixed** Voice Channel Status cleanup timing so active statuses are cleared and forgotten *before* `vc.disconnect()` across `stop(disconnect=True)`, `sleep_after_current`, inactivity disconnects, and graceful `Szeckbot.close()`.
- **Added** smart empty-voice-channel auto-pause and auto-resume in `GuildPlayer.evaluate_voice_presence` (non-24/7 mode), preserving manual pauses cleanly.
- **Hardened** operational alert webhook posts (`allow_redirects=False` in `src/szeckbot/bot.py`), WebSocket `userUpvoted` overlay sequence matching (`src/szeckbot/web/ws.py`), and Discord OAuth identity/guild payload parsing (`src/szeckbot/web/auth.py`).
- **Updated** minimum `davey` dependency to `>=0.2.1` in `pyproject.toml`.
- **Fixed** frontend ESLint error in `components/dashboard/FilterStudio.tsx` (`useSyncExternalStore` for browser-saved presets) and cleared dynamic artwork image warnings in `components/dashboard/KaraokeStageModal.tsx`.
- **Added** `tests/test_principal_audit_unittest.py` covering all Pass 4 invariants and regression scenarios.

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
