# Changelog

## [2.0.0] - 2026-12-18

### Complete Overhaul (Szeckbot)
- **Removed** legacy monolithic root scripts (`vc.py`, `new_vc.py`, `2026_new.py`), dead `WELCOME_CHANNEL_ID` / `intents.members` block, global `TCPConnector` SSL disable monkey-patch, `'nocheckcertificate': True`, `'android_embedo'` typo, hardcoded guild/channel IDs, and infinite `os.execv` crash loops.
- **Added** clean PEP 621 Python `3.12–3.13` package under `src/szeckbot/` with `discord.py[voice]>=2.7.1` (**DAVE E2EE** via `davey`), `yt-dlp[default]` + **Deno >= 2.3.0**, **FFmpeg**, and **SQLite** (`aiosqlite` WAL mode + versioned migrations).
- **Added** multi-guild `PlayerManager` & `GuildPlayer` state machine (`IDLE -> LOADING -> PLAYING <-> PAUSED -> STOPPING -> IDLE`) guarded by per-guild `asyncio.Lock`, background next-track pre-resolution, stale stream URL refresh, and explicit FFmpeg subprocess termination.
- **Added** Tier 1 features: advanced `/queue` operations (`view`, `remove`, `move`, `swap`, `jump`, `shuffle`, `clear`, `dedupe`, `leavecleanup`, Fair-Play Queue), `off`/`track`/`queue` loop modes, persistent `NowPlayingView` panels, dedicated Request Channel mode, persistent `/playlist`, `/favorites`, `/history`, `/settings`, and `/help`/`/about`/`/ping`/`/diagnostics`/`/stats`.
- **Added** Tier 2 features: multi-select `/search`, LRCLIB plain & Live Synced `/lyrics`, seek/pause-safe real-time FFmpeg `/filter` presets + custom presets, democratic vote-skip, smart Autoplay Radio, and listening analytics.
- **Added** Tier 3 features: `/chapters` & `/seek` chapter autocomplete, optional fail-open SponsorBlock segment skipping, and `/sleeptimer`.
- **Added** security hardening (SSRF IP/DNS/redirect validation, token redaction log filter, per-user cooldowns, `shell=False` argument lists), CI workflow (`.github/workflows/ci.yml`), `Dockerfile`, `docker-compose.yml`, and comprehensive offline `pytest` suite.
