# Szeckbot Feature Matrix (`FEATURE_MATRIX.md`)

**Updated:** 2026-12-30
**Source of Truth:** `src/szeckbot/commands_registry.py` (verified against `lib/commands-catalog.ts` and `src/szeckbot/cogs/*.py` via `scripts/check_sync.py` — 0 drift).
**Status Legend:** `Test verified` = checked offline via `pytest`, audio harness, sync checks, or Next.js build/tests (live credentials absent); `Live verified` = exercised against a real Discord/Spotify/Last.fm/Lavalink deployment; `Untested (Live)` = requires a live Discord token, OAuth2/Activity iframe, or Lavalink v4 node; `Partial` = implemented with documented gap.

## 1. Slash Commands & Context Menus

| Command / Group | Surface | Status | Evidence |
| --- | --- | --- | --- |
| `/play`, `/playnext`, `/pause`, `/resume`, `/skip`, `/forceskip`, `/previous`, `/seek`, `/restart`, `/volume`, `/loop`, `/autoplay`, `/notforme`, `/stop`, `/leave`, `/nowplaying`, `/session`, `/activity`, `/chapters`, `/sleeptimer`, `/tts` | `src/szeckbot/cogs/playback.py` | Test verified / Not verified (live Discord voice) | `pytest` behavior suites, `verify_audio_harness.py`, sync checks 0 drift; TTS cache tested |
| `Message → Apps → Add to Queue` | Context menu | Verified (Offline) / Untested (Live) | 1 context menu registered and synced |
| `/queue` (`view`, `remove`, `removeuser`, `move`, `swap`, `jump`, `search`, `shuffle`, `smartshuffle`, `reverse`, `clear`, `dedupe`, `leavecleanup`, `undo`, `snapshot-save`, `snapshot-load`, `export`, `import`) | `src/szeckbot/cogs/queue.py`, `audio/queue.py` | Verified (Offline) / Untested (Live) | `test_queue_bulk_unittest.py`, `test_queue_voting_unittest.py`, `test_forensic_audit_unittest.py`, `pytest` pass |
| `/playlist` (`create`, `delete`, `rename`, `visibility`, `list`, `view`, `add`, `remove`, `move`, `play`, `shuffle`, `share`, `join`, `save-queue`, `import`, `vote`, `export`) | `src/szeckbot/cogs/playlists.py` | Verified (Offline) / Untested (Live) | Synced across registry & `HelpView`; `aiosqlite` DB & repository tests pass in `pytest` |
| `/favorites` (`add`, `remove`, `list`, `play`, `shuffle`), `/history` | `src/szeckbot/cogs/playlists.py` | Verified (Offline) / Untested (Live) | Atomic toggle under `db.lock` & pagination verified in `pytest` |
| `/podcast` (`episodes`, `play`, `latest`, `progress`, `reset`) | `src/szeckbot/cogs/podcast.py`, `providers/podcast_provider.py` | Test verified / Not verified (live feeds) | SSRF-safe RSS 2.0/RSS 1.0/Atom parsing, per-user SQLite resume positions, privacy integration; `tests/test_podcast.py` |
| `/search`, `/discover` (`recommendations`, `radio`, `mood`, `decade`), `/radio`, `/dj` | `src/szeckbot/cogs/discovery.py` | Verified (Offline) / Untested (Live) | `test_autoplay_ranking_unittest.py`, `test_mission_audit_unittest.py`, `pytest` pass |
| `/lyrics` | `src/szeckbot/cogs/discovery.py`, `providers/lyrics.py` | Verified (Offline) / Untested (Live) | LRCLIB SSRF-safe fetch, LRU cache & retry tests pass in `pytest` |
| `/filter` (`preset`, `eq`, `custom`, `save`, `load`, `list`, `delete`) | `src/szeckbot/cogs/settings.py`, `audio/filters.py`, `lib/filter-engine.ts` | Verified (Offline) | 27 presets synced across Python, TS, FilterStudio, and `FILTER_MATRIX.md`; `verify_audio_harness.py` & `lib/filter-engine.test.ts` pass |
| `/settings` (`view`, `dj_role`, `request-channel`, `default_volume`, `max_queue_size`, `max_track_duration`, `autoplay_mode`, `crossfade`, `user_queue_limit`, `dj_only_queue`, `sources`, `blocklist`, `command_channels`, `audit_channel`, `soundboard`, `language`, etc.) | `src/szeckbot/cogs/settings.py` | Verified (Offline) / Untested (Live) | 5 locales / 60 keys synced across Python & TS; `pytest` passes |
| `/setup` (`idlefallback`, `controls`, `tts`, etc.), `/start` | `src/szeckbot/cogs/utility.py` / `settings.py` | Verified (Offline) / Untested (Live) | Onboarding & server setup checks pass in `pytest` |
| `/lastfm link|unlink|status`, `/spotify link|unlink|status|playlists|play` | `src/szeckbot/cogs/lastfm.py`, `cogs/spotify.py` | Test verified / Not verified (live OAuth/API) | Encrypted SQLite token storage, signed OAuth state, token refresh, metadata-only playlist matching; `tests/test_lastfm.py`, `tests/test_spotify.py` |
| `/listenbrainz link|unlink|status|scrobbling` | `src/szeckbot/cogs/listenbrainz.py`, `providers/listenbrainz.py` | Test verified / Not verified (live ListenBrainz API) | Private-modal token linking, encrypted SecretBox storage, relink flag, listener-aware Now Playing/listens; `tests/test_listenbrainz.py` |
| `/setup botprofile` | `src/szeckbot/cogs/settings.py` | Test verified / Not verified (live Discord endpoint) | Per-server nickname/avatar/banner/bio via `guild.me.edit`; image validation, permissions, audit log; `tests/test_settings_cog.py` |
| `/setup weeklyrecap` + dashboard setting | `src/szeckbot/cogs/settings.py`, `weekly_recap.py`, `web/routes_settings_quiz.py` | Test verified / Not verified (live scheduler) | Opt-in Monday 09:00 UTC recap with 48h catch-up, idempotent week tracking, quiet-week skip, permissions/audit; `tests/test_weekly_recap.py` |
| `/wrapped`, `/leaderboard`, `/quiz`, `/soundboard`, `/privacy` | `src/szeckbot/cogs/social.py` | Verified (Offline) / Untested (Live) | Registered & synced; Pillow card rendering & quiz/privacy tests pass in `pytest` |
| `/instances`, `/lavalink` (`status`, `nodes`, `drain`, `migrate`, `reconnect`, `clearcooldown`), `/stats`, `/help`, `/about`, `/ping`, `/diagnostics` | `src/szeckbot/cogs/utility.py` | Verified (Offline) / Untested (Live) | `szeckbot --check` (9/9 OK), `test_audio_backend.py`, and `test_platform_guards_unittest.py` pass |

## 2. Interactive Panels, REST API, WebSocket & Web UI

| Surface | Status | Evidence |
| --- | --- | --- |
| `NowPlayingCardView` (Components V2) & classic `NowPlayingView` + `MoreMenuView` + `EffectsPickerView` (27 presets) + `QueuePaginationView` + `SessionRecapView` | Verified (Offline) / Untested (Live) | `test_queue_voting_unittest.py`, `test_forensic_audit_unittest.py` pass |
| REST API (`/api/health`, `/api/artwork`, `/api/auth/*`, `/api/guilds`, `/api/guilds/{id}/state`, `/stream`, `/search`, `/lyrics`, `/play`, `/player/*`, `/queue/*`, `/stats`, `/playlists/*`, `/settings`) | Verified (Static/Unit) / Untested (Live) | CORS on `HTTPException` & 1 MiB limit fixed in `web/server.py`; `_bot_index_param` bool fix in `web/routes.py`; `is_origin_allowed` tightened in `web/auth.py` |
| WebSocket Hub (`/ws` — `subscribe`, `ping`, `reaction`, `state_update`, `error`) | Verified (Offline) / Untested (Live) | Origin CSWSH check, session expiry enforcement, and overlay safety tests fixed in `test_principal_audit_unittest.py` |
| Next.js Companion Console (`/`, `LivePlayerConsole`, `FilterStudio`, `WrappedStatsPanel`, `TelemetryPanel`, `CommandExplorer`, `DeploymentGuide`) | Verified (Build/Lint/Test) | `npm test` (29/29), `tsc --noEmit`, `npm run lint`, and `NODE_ENV=production npm run build` pass |
| Discord Activity (`/activity`, `ActivityApp`, `KaraokeStageModal`, `PlaylistEditorModal`, `DislikesManagerModal`) | Verified (Build/Lint/Test) / Untested (Discord iframe) | Builds cleanly; live Discord Embedded App SDK handshake requires Discord app registration |
| Next.js API Routes (`/api/bot/[...path]`, `/api/status`) | Verified (Build/Static) | `/api/status` now reads `appVersion` dynamically from `pyproject.toml` |

## 3. Feature Parity Comparison (Research Summary, 2026-12-25)

Research sources: official/public feature pages, docs, and support articles (checked 2026-12-25): Green-bot, FlaviBot, Hade, Cloudy, Nekotina, Lara, Lavamusic OSS, JMusicBot, Jockie Music, Hydra (music features removed Feb 2023). Spotify access rules checked against current Spotify developer docs: developer app registration requires Premium; development mode is limited to 5 test users (per Spotify docs/research); localhost redirect URIs are rejected (use `127.0.0.1` or a public URL).

| Feature | Competitor bots offering it | Szeckbot status (free, MIT) | Evidence / verification | Priority / next step |
| --- | --- | --- | --- | --- |
| Multi-channel multi-bot routing | Jockie Music (multi-bot), Nekotina, Hade (multiple instances) | Implemented | Orchestra routing; explicit `/play` worker auto-selection test (`tests/test_orchestra.py`) — **Test verified**; live multi-token gateway **Not verified** | Low |
| 24/7 mode, idle fallback, session restore | Green-bot (premium), FlaviBot, Hade, Cloudy, Nekotina, Lara, Lavamusic, JMusicBot | Implemented | Inactivity hold, shared-playlist/radio fallback, SQLite session persist/restore (`tests/test_phase3_features.py`, `tests/test_overhaul_phase4.py`) — **Test verified**; live reconnect **Not verified** | Low |
| Autoplay / artist radio / smart DJ | Green-bot, FlaviBot, Hade, Cloudy, Nekotina, Jockie | Implemented (skip-aware + dislike + Smart DJ) | Ranking/unit/behavior tests — **Test verified**; live recommendation quality **Not verified** | Low |
| Synced lyrics + search + offset | Green-bot, FlaviBot, Hade, Cloudy, Lavamusic | Implemented (LRCLIB live sync, offset, alt matches) | LRCLIB parser/embed/view tests — **Test verified**; live LRCLIB **Not verified** | Low |
| Vote skip / DJ mode / queue undo | Green-bot, FlaviBot, Hade, Cloudy, Lavamusic, JMusicBot | Implemented (vote threshold, DJ role, 10-step undo stack) | Voting/queue/behavior tests — **Test verified** | Low |
| Real-time filters / 10-band EQ | FlaviBot (paid tiers), Hade, Cloudy, Lavamusic, Nekotina | Implemented (27 presets + custom/EQ) | Audio harness + sync tests — **Test verified**; live FFmpeg/Lavalink **Not verified** | Low |
| Spotify/Apple/Deezer/Tidal/Amazon/Qobuz/JioSaavn metadata links | FlaviBot, Hade, Jockie, Cloudy | Implemented (metadata-only, DRM-compliant; public embed/OG/API lookups; explicit errors for restricted collections) | Provider tests — **Test verified**; live source pages **Not verified** | Low |
| Optional own-Spotify account linking | Green-bot/FlaviBot: Spotify login/playlists (proprietary integrations) | Implemented (self-hosted OAuth app; metadata-only; encrypted tokens; `/spotify link|playlists|play`) | `tests/test_spotify.py` — **Test verified**; live Spotify OAuth/API **Not verified**. Self-hosters must register their own Spotify app and comply with Premium/dev-mode quotas | Medium — document self-host setup |
| Last.fm linking & scrobbling | Cloudy, FlaviBot (companion features) | Implemented (`/lastfm link|status|unlink`, Now Playing + scrobble eligibility) | `tests/test_lastfm.py` — **Test verified**; live Last.fm API **Not verified** | Low |
| ListenBrainz linking & scrobbling | zoltrons/lbbot, self-hosted Navidrome/Jellyfin users | Implemented (`/listenbrainz link|unlink|status|scrobbling`, private modal token, encrypted storage, listener-aware Now Playing/listens) | `tests/test_listenbrainz.py` — **Test verified**; live ListenBrainz API **Not verified** | Low |
| Podcast RSS/Atom feeds + resume | General podcast bots / MEE6-style feeds | Implemented (`/podcast episodes|play|latest|progress|reset`, per-user resume positions) | `tests/test_podcast.py` — **Test verified** (offline XML/SSRF/resume); live feed hosts **Not verified** | Low |
| Opt-in weekly server recap | LucasSantana-Dev/Lucky idea | Implemented (`/setup weeklyrecap`, dashboard channel field, Monday 09:00 UTC with 48h catch-up) | `tests/test_weekly_recap.py` — **Test verified**; live Discord scheduled delivery **Not verified** | Low |
| Playlist import/export/share, favorites, history, stats/Wrapped | Green-bot, FlaviBot, Cloudy, Lavamusic, JMusicBot | Implemented (SQLite, JSON, share codes, snapshots, Wrapped PNG) | Playlist/social/API tests — **Test verified** | Low |
| Music quiz / trivia | Green-bot, JMusicBot (trivia), others vary | Implemented (`/quiz`, leaderboard, API) | `tests/test_social_cog.py`, `tests/test_social_and_quiz.py`, `tests/test_enhancements_v3.py` — **Test verified** | Low |
| Request channel | Green-bot, Cloudy, Nekotina (premium), FlaviBot | Implemented (dedicated channel panel, cooldown, moderation; requires Message Content Intent) | `tests/test_phase1_regressions.py`, `tests/test_playback_cog.py` — **Test verified**; live gateway intent **Not verified** | Low |
| Voice channel status / stage handling | Hade, FlaviBot, Green-bot | Implemented (rate-limited VoiceStatusController; Stage skipped safely) | `tests/test_upgrades.py`, disconnect tests — **Test verified**; live channel edit **Not verified** | Low |
| Custom Now-Playing controls & components | FlaviBot, Hade, Lavamusic | Implemented (classic + Components V2 card, custom buttons) | `tests/test_views_and_card.py`, `tests/test_provider*`/card tests — **Test verified** | Low |
| Discord Activity + Web Companion Console | Green-bot (Activity), FlaviBot/Jockie (web dashboards), Nekotina (web room) | Implemented (Next.js console + Activity, WebSocket, REST API) | Frontend tests/build + API route tests — **Test verified**; live Discord iframe **Not verified** | Medium — UX/a11y/loading audit in Phase 4 |
| Per-server bot profile (nickname/avatar/banner/bio) | Hade/other bots offer per-server customization in varying forms | Implemented via `/setup botprofile` | `tests/test_settings_cog.py` — **Test verified**; live Discord per-server profile endpoint **Not verified** | Low |
| Localization | Lavamusic (15+ locales), major bots multi-locale | Partial (8 locales / 263 keys; core playback/queue/filters/favorites/setup/start/Last.fm/ListenBrainz/podcast wired; many detail strings still English) | Locale parity + localized command tests — **Test verified**; full coverage pending | Medium — continue migrating detail strings |
| TTS / speak | Hade (speak), others vary | Implemented optional `/tts` with disk cache | `tests/test_playback_cog_extra.py` — **Test verified**; requires local espeak-ng/pico2wave; live voice **Not verified** | Low |
| Server-side audio cache | Some self-hosted bots; rare as managed service | Implemented (`DiskAudioCache` with play-count LRU, pinning, SHA-256 integrity check, no live streams, wired to `GuildPlayer` & `/tts`) | `tests/test_disk_cache_and_lastfm.py`, `tests/test_mission_fixes.py` — **Test verified** (`LOCALLY-VERIFIED` cache class) | Verify on long live playback |
| Voice-activity ducking | Muse (auto-ducking while speaking) | Partial (controller wired into `GuildPlayer.notify_speakers()`; stock `discord.py` 2.7.1 lacks DAVE-safe voice receive) | `tests/test_mission_fixes.py`, `tests/test_upgrades.py` — **Test verified** | Waiting on DAVE-capable voice receive |
| Local filesystem playback | JMusicBot (local files) | Intentionally not exposed (security/SSRF); file uploads via `/play` attachments are supported | Attachment/SSRF tests — **Test verified** | Not planned |
| Paywalls / vote locks | Green-bot/FlaviBot/Hade/Jockie have premium tiers | **None — all features free/MIT** | — | Keep free |

> Verification reminder: this workspace has no `.env`, Discord token, Spotify/Last.fm credentials, or live Lavalink v4 node, so every OAuth/voice/gateway/Lavalink integration is **Not verified** live. See `docs/MANUAL_TEST_PLAN.md` and `WORKLOG.md`.

## 4. Round 2 Open-Source Competitor Research & License Decisions (2026-12-26)

Zero code was copied from any non-MIT or copyleft repository; ideas were reimplemented cleanly from scratch in Szeckbot's MIT codebase.

| Source repo | Verified license | Idea evaluated | Szeckbot decision & status |
| --- | --- | --- | --- |
| `zoltrons/lbbot` | AGPL-3.0-or-later (ideas only — no code copied) | ListenBrainz scrobbling & personal stats | **Implemented (2026-12-30):** `/listenbrainz link|unlink|status|scrobbling`, encrypted per-user tokens, listener-aware Now Playing/listens (`tests/test_listenbrainz.py`; live API **Not verified**) |
| `LucasSantana-Dev/Lucky` | ISC | Opt-in weekly server recap building on `/wrapped` | **Implemented (2026-12-30):** `/setup weeklyrecap` + dashboard setting, Monday 09:00 UTC with 48h catch-up, idempotent week tracking (`tests/test_weekly_recap.py`; live scheduler **Not verified**) |
| `xxczaki/discord-bot` | FSL-1.1-MIT (ideas only — no code copied) | Queue sort, move all of one member's tracks, playlist head/tail slicing, temporary lockdown mode | **Implemented (Round 2):** `/queue sort`, `/queue moveuser`, `/queue lockdown`, `/playlist play first|last` (**Test verified** offline; live Discord **Not verified**) |
| `xxczaki/discord-bot` | FSL-1.1-MIT (ideas only — no code copied) | Optional natural-language queue control with AI key & confirmation | Deferred (keeps zero-API-key default footprint; existing deterministic `/dj` covers mood/era prompts) |
| `appujet/lavamusic` | Apache-2.0 / GPL-3.0 notes (ideas only — no code copied) | Multi-locale coverage & modular command hygiene | **Hardened (Round 2):** expanded all 5 locales (`en`, `es`, `pt-BR`, `fr`, `de`) + AST guard in `scripts/check_sync.py` (**Test verified**) |
| Dependency/extractor ops | GitHub Actions / Dependabot | Automated weekly dependency PRs & `yt-dlp` release check | **Implemented (Round 2):** `.github/dependabot.yml` and `.github/workflows/ytdlp-check.yml` |

