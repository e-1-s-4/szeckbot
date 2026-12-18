# Changelog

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
- **Added** Tier 1 features: advanced `/queue` operations (`view`, `remove`, `move`, `swap`, `jump`, `shuffle`, `clear`, `dedupe`, `leavecleanup`, Fair-Play Queue), `off`/`track`/`queue` loop modes, persistent `NowPlayingView` panels, dedicated Request Channel mode, persistent `/playlist`, `/favorites`, `/history`, `/settings`, and `/help`/`/about`/`/ping`/`/diagnostics`/`/stats`.
- **Added** Tier 2 features: multi-select `/search`, LRCLIB plain & Live Synced `/lyrics`, seek/pause-safe real-time FFmpeg `/filter` presets + custom presets, democratic vote-skip, smart Autoplay Radio, and listening analytics.
- **Added** Tier 3 features: `/chapters` & `/seek` chapter autocomplete, optional fail-open SponsorBlock segment skipping, and `/sleeptimer`.
- **Added** security hardening (SSRF IP/DNS/redirect validation, token redaction log filter, per-user cooldowns, `shell=False` argument lists), CI workflow (`.github/workflows/ci.yml`), `Dockerfile`, `docker-compose.yml`, and comprehensive offline `pytest` suite.
