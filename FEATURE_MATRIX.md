# Szeckbot Feature Matrix (`FEATURE_MATRIX.md`)

**Updated:** 2026-12-25  
**Source of Truth:** `src/szeckbot/commands_registry.py` (verified against `lib/commands-catalog.ts` and `src/szeckbot/cogs/*.py` via `scripts/check_sync.py` — 0 drift).  
**Status Legend:** `Verified (Offline)` = checked via `pytest` (352 passed), audio harness, sync checks, or Next.js build/tests; `Untested (Live)` = requires a live Discord token, OAuth2/Activity iframe, or Lavalink v4 node; `Partial` = implemented with documented gap.

## 1. Slash Commands & Context Menus

| Command / Group | Surface | Status | Evidence |
| --- | --- | --- | --- |
| `/play`, `/playnext`, `/pause`, `/resume`, `/skip`, `/forceskip`, `/previous`, `/seek`, `/restart`, `/volume`, `/loop`, `/autoplay`, `/notforme`, `/stop`, `/leave`, `/nowplaying`, `/session`, `/activity`, `/chapters`, `/sleeptimer`, `/tts` | `src/szeckbot/cogs/playback.py` | Verified (Offline) / Untested (Live) | `pytest` (352 passed), `verify_audio_harness.py` (27 DSP presets, latency, SSRF, 0 orphans), `check_sync.py` 0 drift |
| `Message → Apps → Add to Queue` | Context menu | Verified (Offline) / Untested (Live) | 1 context menu registered and synced |
| `/queue` (`view`, `remove`, `removeuser`, `move`, `swap`, `jump`, `search`, `shuffle`, `smartshuffle`, `reverse`, `clear`, `dedupe`, `leavecleanup`, `undo`, `snapshot-save`, `snapshot-load`, `export`, `import`) | `src/szeckbot/cogs/queue.py`, `audio/queue.py` | Verified (Offline) / Untested (Live) | `test_queue_bulk_unittest.py`, `test_queue_voting_unittest.py`, `test_forensic_audit_unittest.py`, `pytest` pass |
| `/playlist` (`create`, `delete`, `rename`, `visibility`, `list`, `view`, `add`, `remove`, `move`, `play`, `shuffle`, `share`, `join`, `save-queue`, `import`, `vote`, `export`) | `src/szeckbot/cogs/playlists.py` | Verified (Offline) / Untested (Live) | Synced across registry & `HelpView`; `aiosqlite` DB & repository tests pass in `pytest` |
| `/favorites` (`add`, `remove`, `list`, `play`, `shuffle`), `/history` | `src/szeckbot/cogs/playlists.py` | Verified (Offline) / Untested (Live) | Atomic toggle under `db.lock` & pagination verified in `pytest` |
| `/search`, `/discover` (`recommendations`, `radio`, `mood`, `decade`), `/radio`, `/dj` | `src/szeckbot/cogs/discovery.py` | Verified (Offline) / Untested (Live) | `test_autoplay_ranking_unittest.py`, `test_mission_audit_unittest.py`, `pytest` pass |
| `/lyrics` | `src/szeckbot/cogs/discovery.py`, `providers/lyrics.py` | Verified (Offline) / Untested (Live) | LRCLIB SSRF-safe fetch, LRU cache & retry tests pass in `pytest` |
| `/filter` (`preset`, `eq`, `custom`, `save`, `load`, `list`, `delete`) | `src/szeckbot/cogs/settings.py`, `audio/filters.py`, `lib/filter-engine.ts` | Verified (Offline) | 27 presets synced across Python, TS, FilterStudio, and `FILTER_MATRIX.md`; `verify_audio_harness.py` & `lib/filter-engine.test.ts` pass |
| `/settings` (`view`, `dj_role`, `request-channel`, `default_volume`, `max_queue_size`, `max_track_duration`, `autoplay_mode`, `crossfade`, `user_queue_limit`, `dj_only_queue`, `sources`, `blocklist`, `command_channels`, `audit_channel`, `soundboard`, `language`, etc.) | `src/szeckbot/cogs/settings.py` | Verified (Offline) / Untested (Live) | 5 locales / 60 keys synced across Python & TS; `pytest` passes |
| `/setup` (`idlefallback`, `controls`, `tts`, etc.), `/start` | `src/szeckbot/cogs/utility.py` / `settings.py` | Verified (Offline) / Untested (Live) | Onboarding & server setup checks pass in `pytest` |
| `/wrapped`, `/leaderboard`, `/quiz`, `/soundboard`, `/privacy` | `src/szeckbot/cogs/social.py` | Verified (Offline) / Untested (Live) | Registered & synced; Pillow card rendering & quiz/privacy tests pass in `pytest` |
| `/instances`, `/lavalink` (`status`, `nodes`, `drain`, `migrate`, `reconnect`, `clearcooldown`), `/stats`, `/help`, `/about`, `/ping`, `/diagnostics` | `src/szeckbot/cogs/utility.py` | Verified (Offline) / Untested (Live) | `szeckbot --check` (9/9 OK), `test_audio_backend.py`, and `test_platform_guards_unittest.py` pass |

## 2. Interactive Panels, REST API, WebSocket & Web UI

| Surface | Status | Evidence |
| --- | --- | --- |
| `NowPlayingCardView` (Components V2) & classic `NowPlayingView` + `MoreMenuView` + `EffectsPickerView` (27 presets) + `QueuePaginationView` + `SessionRecapView` | Verified (Offline) / Untested (Live) | `test_queue_voting_unittest.py`, `test_forensic_audit_unittest.py` pass |
| REST API (`/api/health`, `/api/artwork`, `/api/auth/*`, `/api/guilds`, `/api/guilds/{id}/state`, `/stream`, `/search`, `/lyrics`, `/play`, `/player/*`, `/queue/*`, `/stats`, `/playlists/*`, `/settings`) | Verified (Static/Unit) / Untested (Live) | CORS on `HTTPException` & 1 MiB limit fixed in `web/server.py`; `_bot_index_param` bool fix in `web/routes.py`; `is_origin_allowed` tightened in `web/auth.py` |
| WebSocket Hub (`/ws` — `subscribe`, `ping`, `reaction`, `state_update`, `error`) | Verified (Offline) / Untested (Live) | Origin CSWSH check, session expiry enforcement, and overlay safety tests fixed in `test_principal_audit_unittest.py` |
| Next.js Companion Console (`/`, `LivePlayerConsole`, `FilterStudio`, `WrappedStatsPanel`, `TelemetryPanel`, `CommandExplorer`, `DeploymentGuide`) | Verified (Build/Lint/Test) | `npm test` (22/22), `tsc --noEmit`, `npm run lint`, and `NODE_ENV=production npm run build` pass |
| Discord Activity (`/activity`, `ActivityApp`, `KaraokeStageModal`, `PlaylistEditorModal`, `DislikesManagerModal`) | Verified (Build/Lint/Test) / Untested (Discord iframe) | Builds cleanly; live Discord Embedded App SDK handshake requires Discord app registration |
| Next.js API Routes (`/api/bot/[...path]`, `/api/status`) | Verified (Build/Static) | `/api/status` now reads `appVersion` dynamically from `pyproject.toml` |

## 3. Feature Parity Comparison (Research Summary)

| Feature | Szeckbot (Free, MIT) | Rythm | FlaviBot | Jockie Music | Lavamusic (OSS) | jagrosh/MusicBot (OSS) |
| --- | --- | --- | --- | --- | --- | --- |
| Multi-server / Multi-bot workers | Yes (Orchestra) | No | Partial | Yes (Multiple bots) | No | Single bot |
| 24/7 mode & idle fallback | Yes | Paid/Activity | Yes | Partial | Yes | Stay-in-VC option |
| Autoplay & smart radio | Yes (skip-aware + dislike) | Yes | Yes | Yes | Yes | No |
| Song request channel | Yes | No | Yes | No | Yes | No |
| Vote skip & DJ mode | Yes | Partial | Yes | Yes | Yes | Yes |
| Real-time DSP filters & 10-band EQ | Yes (27 presets, free) | Limited | Paid tiers | Paid tiers | Lavalink filters | No |
| Crossfade & loudness norm | Yes (dual-deck FFmpeg) | No | Partial | No | No | No |
| Stage channel status & voice status | Yes | Yes | Yes | Partial | Partial | No |
| Synced lyrics (LRCLIB) | Yes | Yes | Yes | Yes | Yes | No |
| Playlist share/import & stats/Wrapped | Yes | Activity | Yes | Partial | Partial | Local playlists |
| Music trivia / guessing quiz | Yes (`/quiz`) | No | No | Yes | No | No |
| Discord Activity + Web Console | Yes (free) | Activity-first | Web dashboard | Web dashboard | Minimal | No |
| Localization | 5 locales (`en`, `es`, `pt-BR`, `fr`, `de`) | Multi | Multi | Multi | Multi | English |
| Paywalls / vote-locks | **None** | Subscription | Premium tiers | Premium tiers | None | None |
