# Szeckbot

A modern, multi-server Discord music bot built in Python 3.12+ with `discord.py` + `davey` + `PyNaCl` (**DAVE E2EE**), `yt-dlp[default]` + **Deno**, **FFmpeg**, and **SQLite** persistence, paired with a Next.js Companion Console.

---

## Features

### Tier 1 — Core Playback, Queues & Persistence
- **Multi-Guild Architecture:** Independent per-guild players, queues, async locks, automatic stream-expiry recovery, loop states (`off`, `track`, `queue`), volume (`0–200%`), crossfade fade-ins, and settings stored in SQLite (`WAL` mode).
- **Playback Controls:** `/play`, `/playnext`, `/pause`, `/resume`, `/skip`, `/forceskip`, `/previous`, `/stop`, `/leave`, `/volume`, `/seek`, `/restart`, `/nowplaying`, `/session`.
- **Advanced Queue Management (`/queue`):** `view` (paginated), `remove` (single or range `2-5`), `removeuser`, `move`, `swap`, `jump`, `search`, `shuffle`, `smartshuffle` (artist-spaced), `clear`, `dedupe`, `leavecleanup`, `snapshot-save`, `snapshot-load`, `export`, plus **Fair-Play Queue** interleaving and optional per-user quotas.
- **Persistent Interactive Now-Playing Panel:** Rich embed with progress bar, artwork, requester, loop/filter/session badges, and persistent buttons (`Pause/Resume`, `Previous`, `Skip`, `Stop`, `Loop`, `Shuffle`, `Vol -/+`, `Queue`, `Favorite ♥`, `Lyrics 📄`, 14-preset filter quick-select) registered on boot.
- **Dedicated Request Channel Mode (`/settings request-channel`):** Pinned live Now-Playing panel where typing song names or pasting URLs queues tracks automatically.
- **Personal & Guild Libraries:** `/playlist` (`create`, `delete`, `rename`, `visibility`, `list`, `view`, `add`, `remove`, `move`, `play`, `shuffle`, `save-queue`, `import`, `vote`, `export`), `/favorites`, and `/history`.
- **Per-Guild Settings (`/settings`):** `dj_role`, `request-channel`, `default_volume`, `max_queue_size`, `max_track_duration`, `inactivity_timeout`, `autoplay_default`, `autoplay_mode`, `crossfade`, `user_queue_limit`, `dj_only_queue`, `vote_skip_ratio`, `fair_queue`, `stay_24_7`, `announce_tracks`, `loudnorm`, `sponsorblock`.
- **Utilities:** `/help` (interactive categorized browser), `/about`, `/ping`, `/stats`, `/diagnostics`.

### Tier 2 — Discovery, Synced Lyrics & Real-Time Audio Filters
- **Interactive Search & Discovery:** Multi-select `/search` across YouTube, SoundCloud, and Bandcamp, plus `/discover` (`recommendations`, `radio`, `mood`, `decade`) driven by guild/user history and scored candidate matching.
- **Official Lyrics via LRCLIB (`/lyrics`):** Plain paginated lyrics and **Live Synced Lyrics** tracking playback position with per-user saved sync offsets (`-1s`, `+1s`, `Reset`), alternate match switcher, LRU caching, and backoff (no scraping).
- **Seek/Pause-Safe FFmpeg Audio Filters (`/filter`):** `off`, `bassboost`, `nightcore`, `vaporwave`, `8d`, `karaoke`, `treble`, `soft`, `slowed_reverb`, `loudnorm` (EBU R128), `vocal_boost`, `compressor`, `wide`, `mono`, `echo`, `lofi`, `electronic`, custom 10-band Graphic EQ (`/filter eq`), speed/pitch/DSP controls (`/filter custom`), and saved personal presets.
- **Democratic Vote-Skip & Autoplay Radio:** Configurable listener vote-skip ratio (excluding bots/deafened users) and mode-aware (`balanced`, `discovery`, `artist`) autoplay radio.
- **Listening Analytics & Telemetry:** `/stats bot` (operational counters, DB latency, cache hit rate), `/stats server`, and `/stats me` (listening streak days, top tracks, top artists, total playtime).

### Tier 3 — Chapters, SponsorBlock & Sleep Timer
- **Chapter Navigation (`/chapters`, `/seek`):** Extract and jump directly to track/video chapters.
- **Optional SponsorBlock Segment Skipping:** Per-guild toggle skipping non-music YouTube segments (`music_offtopic`, `intro`, `outro`) with pause-aware scheduling and fail-open timeout handling.
- **Sleep Timer (`/sleeptimer`):** Stop playback and disconnect gracefully after `N` minutes or end of the current track.

### Companion Web Console (Next.js)
- **Filter Studio:** Interactive 10-band EQ + DSP playground generating exact FFmpeg `-af` filtergraphs and copyable `/filter` Discord slash commands.
- **Command Explorer:** Filterable directory of all Szeckbot commands, permissions, and subcommands.
- **Bot Telemetry & Preflight:** Live read-only inspection of local runtime tools (`python3`, `ffmpeg`, `deno`, `yt-dlp`), SQLite stats (`SZECKBOT_DB_PATH`), and heartbeat file (`SZECKBOT_HEALTH_FILE`) without exposing secrets.
- **Setup & Deployment Guide:** Ready-to-copy environment configuration and Discord Developer Portal steps.

---

## Legal & Provider Compliance

Szeckbot does **not** circumvent DRM, bypass paywalls, or download protected subscription streams.
- **Direct Playable Sources:** YouTube (`yt-dlp[default]` + Deno), SoundCloud, Bandcamp, SSRF-validated direct HTTP/HTTPS audio streams, and Discord audio attachments (`mp3`, `flac`, `wav`, `ogg`, `m4a`, `opus`).
- **Metadata-Only Resolvers:** Spotify (tracks & public embed playlists/albums) and Apple Music links are resolved **strictly** from public metadata (title, artist, duration) and matched against playable open/supported sources using scored candidate ranking.

---

## Requirements

- **Python:** `3.12` or `3.13` (`requires-python = ">=3.12,<3.14"`)
- **FFmpeg** and **libopus** (`libopus0`)
- **Deno:** `>= 2.3.0` on `PATH` (required by `yt-dlp[default]` for full YouTube JS challenge solving)
- **Node.js `20+`** (optional, for running the Next.js Companion Console)

---

## Discord Developer Portal Setup

1. Create an application at [Discord Developer Portal](https://discord.com/developers/applications) and add a **Bot** named **Szeckbot**.
2. Under **Bot → Privileged Gateway Intents**:
   - Enable **Message Content Intent** *only* if you use `/settings request-channel` message-to-queue.
   - *(Server Members Intent is NOT needed and NOT used.)*
3. Under **OAuth2 → URL Generator**, select scopes:
   - `bot`
   - `applications.commands`
4. Select Bot Permissions: `View Channels`, `Send Messages`, `Embed Links`, `Read Message History`, `Manage Messages` (for request-channel cleanup), `Connect`, `Speak`, `Use Voice Activity`.

---

## Configuration (`.env`)

| Variable | Required | Default | Description |
| --- | --- | --- | --- |
| `DISCORD_TOKEN` | Yes (for bot) | — | Discord bot token |
| `SZECKBOT_DEV_GUILD_ID` | No | — | Optional guild ID for instant slash-command sync |
| `SZECKBOT_DB_PATH` | No | `./data/szeckbot.db` | SQLite database file path |
| `SZECKBOT_LOG_LEVEL` | No | `INFO` | Logging verbosity (`DEBUG`, `INFO`, `WARNING`, `ERROR`) |
| `SZECKBOT_LOG_DIR` | No | `./logs` | Rotating log file directory (empty disables file logging) |
| `SZECKBOT_HEALTH_FILE` | No | `<temp>/szeckbot.health` | Heartbeat file path for Docker `HEALTHCHECK` |
| `SZECKBOT_USER_AGENT` | No | `Szeckbot/2.0.0 (...)` | `User-Agent` sent to LRCLIB and metadata endpoints |
| `SZECKBOT_SPONSORBLOCK_ENABLED` | No | `true` | Global toggle for SponsorBlock lookups |

---

## Installation & Running

### Python Bot (Local with `uv` — Recommended)
```bash
uv venv --python 3.12 .venv
source .venv/bin/activate
uv pip install -e .
cp .env.example .env
# Edit .env and set DISCORD_TOKEN=...
szeckbot --check
szeckbot
```

### Python Bot (Docker Compose)
```bash
cp .env.example .env
# Edit .env and set DISCORD_TOKEN=...
docker compose up -d --build
```

### Companion Web Console (Next.js)
```bash
npm install
npm run dev
# Opens on http://localhost:3000
```

---

## Command Reference

| Command | Description |
| --- | --- |
| `/play [query] [attachment]` | Play or queue a song, playlist URL, audio attachment, or metadata link |
| `/playnext <query>` | Insert track at position #1 in the queue |
| `/pause` / `/resume` | Pause or resume playback |
| `/skip` / `/forceskip` | Vote-skip or DJ/admin force-skip |
| `/previous` | Play the previous track from history |
| `/seek <position>` | Jump to `mm:ss`, seconds, `+15/-15`, or a chapter |
| `/restart` | Restart current track from `00:00` |
| `/volume <0-200>` | Adjust guild playback volume |
| `/loop <off\|track\|queue>` | Set loop mode |
| `/autoplay [enabled]` | Toggle related-track radio autoplay |
| `/nowplaying` / `/session` | Post the interactive Now-Playing panel or inspect current session telemetry |
| `/chapters` | List chapters for the current track |
| `/sleeptimer [minutes] [end_of_track]` | Schedule automatic stop & disconnect |
| `/stop` / `/leave` | Clear queue/stop or disconnect from voice |
| `/queue view\|remove\|removeuser\|move\|swap\|jump\|search\|shuffle\|smartshuffle\|clear\|dedupe\|leavecleanup\|snapshot-save\|snapshot-load\|export` | Manage queues and session snapshots |
| `/playlist create\|delete\|rename\|visibility\|list\|view\|add\|remove\|move\|play\|shuffle\|save-queue\|import\|vote\|export` | Persistent playlists |
| `/favorites add\|remove\|list\|play\|shuffle` | Personal favorite tracks |
| `/history [scope]` | Guild or personal recent plays |
| `/search <query> [source]` | Multi-select search across YouTube, SoundCloud, and Bandcamp |
| `/discover recommendations\|radio\|mood\|decade` | Personalized discovery & radio mixes |
| `/lyrics [query] [artist] [offset]` | Plain paginated & Live Synced Lyrics via LRCLIB with sync offset & alt matches |
| `/filter preset\|eq\|custom\|save\|load\|list\|delete` | Real-time FFmpeg audio filters, 10-band EQ & presets |
| `/settings view\|dj_role\|request-channel\|autoplay_mode\|crossfade\|user_queue_limit\|dj_only_queue\|...` | Server configuration (Manage Server) |
| `/stats bot\|server\|me` | Runtime metrics & listening analytics |
| `/help` / `/about` / `/ping` / `/diagnostics` | Help guide, status & preflight diagnostics |

---

## Troubleshooting

- **Voice fails to connect / DAVE handshake error:** Run `szeckbot --check` and confirm `dave_e2ee` reports `davey` + `PyNaCl` ready and `discord.py >= 2.7.1`.
- **YouTube extraction degraded or missing formats:** Confirm `deno --version` is `>= 2.3.0` on `PATH` and `yt-dlp[default]` (`yt-dlp-ejs`) is up to date (`pip install -U "yt-dlp[default]"`).
- **No audio in voice channel:** Confirm `ffmpeg -version` works and `libopus0` is installed.
- **Slash commands not appearing immediately:** Set `SZECKBOT_DEV_GUILD_ID` during testing; global slash commands can take Discord a few minutes to propagate.

---

## Contributing & License

Pull requests are welcome. Run `ruff check .`, `ruff format --check .`, `mypy src/szeckbot`, `pip-audit`, and `pytest` before opening a PR.  
Licensed under the MIT License — see [LICENSE](LICENSE).
