# Szeckbot

A modern, multi-server Discord music bot built in Python 3.12+ with `discord.py` + `davey` + `PyNaCl` (**DAVE E2EE**), `yt-dlp[default]` + **Deno**, **FFmpeg**, and **SQLite** persistence.

---

## Features

### Tier 1 — Core Playback, Queues & Persistence
- **Multi-Guild Architecture:** Independent per-guild players, queues, async locks, loop states (`off`, `track`, `queue`), volume (`0–200%`), and settings stored in SQLite (`WAL` mode).
- **Playback Controls:** `/play`, `/playnext`, `/pause`, `/resume`, `/skip`, `/forceskip`, `/previous`, `/stop`, `/leave`, `/volume`, `/seek`, `/restart`, `/nowplaying`.
- **Advanced Queue Management (`/queue`):** `view` (paginated), `remove` (single or range `2-5`), `move`, `swap`, `jump`, `shuffle`, `clear`, `dedupe`, `leavecleanup`, plus **Fair-Play Queue** interleaving.
- **Persistent Interactive Now-Playing Panel:** Rich embed with progress bar, artwork, requester, loop/filter badges, and persistent buttons (`Pause/Resume`, `Previous`, `Skip`, `Stop`, `Loop`, `Shuffle`, `Vol -/+`, `Queue`, `Favorite ♥`, `Lyrics 📄`, filter quick-select) registered on boot.
- **Dedicated Request Channel Mode (`/settings request-channel`):** Pinned live Now-Playing panel where typing song names or pasting URLs queues tracks automatically.
- **Personal & Guild Libraries:** `/playlist` (`create`, `delete`, `rename`, `visibility`, `list`, `view`, `add`, `remove`, `move`, `play`, `shuffle`, `save-queue`, `import`), `/favorites`, and `/history`.
- **Per-Guild Settings (`/settings`):** `dj_role`, `request-channel`, `default_volume`, `max_queue_size`, `max_track_duration`, `inactivity_timeout`, `autoplay_default`, `vote_skip_ratio`, `fair_queue`, `stay_24_7`, `announce_tracks`, `loudnorm`, `sponsorblock`.
- **Utilities:** `/help` (interactive categorized browser), `/about`, `/ping`, `/stats`, `/diagnostics`.

### Tier 2 — Discovery, Synced Lyrics & Real-Time Audio Filters
- **Interactive `/search`:** Multi-select `StringSelect` menu backed by live YouTube or SoundCloud search results.
- **Official Lyrics via LRCLIB (`/lyrics`):** Plain paginated lyrics and **Live Synced Lyrics** tracking playback position (official API with `User-Agent`, LRU cache, and backoff; no scraping).
- **Seek/Pause-Safe FFmpeg Audio Filters (`/filter`):** `off`, `bassboost`, `nightcore`, `vaporwave`, `8d`, `karaoke`, `treble`, `soft`, `slowed_reverb`, `loudnorm` (EBU R128), custom speed/pitch/bass/treble, and saved personal presets.
- **Democratic Vote-Skip & Autoplay Radio:** Configurable listener vote-skip ratio (excluding bots/deafened users) and deduplicated related-track autoplay.
- **Listening Analytics:** `/stats server` and `/stats me` (top tracks, top artists, total playtime).

### Tier 3 — Chapters, SponsorBlock & Sleep Timer
- **Chapter Navigation (`/chapters`, `/seek`):** Extract and jump directly to track/video chapters.
- **Optional SponsorBlock Segment Skipping:** Per-guild toggle skipping non-music YouTube segments (`music_offtopic`, `intro`, `outro`) with fail-open timeout handling.
- **Sleep Timer (`/sleeptimer`):** Stop playback and disconnect gracefully after `N` minutes or end of the current track.

---

## Legal & Provider Compliance

Szeckbot does **not** circumvent DRM, bypass paywalls, or download protected subscription streams.
- **Direct Playable Sources:** YouTube (`yt-dlp[default]` + Deno), SoundCloud, Bandcamp, SSRF-validated direct HTTP/HTTPS audio streams, and Discord audio attachments (`mp3`, `flac`, `wav`, `ogg`, `m4a`, `opus`).
- **Metadata-Only Resolvers:** Spotify and Apple Music links are resolved **strictly** from public metadata (title, artist) and matched against playable open/supported sources (e.g., YouTube, SoundCloud, Bandcamp).

---

## Requirements

- **Python:** `3.12` or `3.13` (`requires-python = ">=3.12,<3.14"`)
- **FFmpeg** and **libopus** (`libopus0`)
- **Deno:** `>= 2.3.0` on `PATH` (required by `yt-dlp[default]` for full YouTube JS challenge solving)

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
| `DISCORD_TOKEN` | Yes | — | Discord bot token |
| `SZECKBOT_DEV_GUILD_ID` | No | — | Optional guild ID for instant slash-command sync |
| `SZECKBOT_DB_PATH` | No | `./data/szeckbot.db` | SQLite database file path |
| `SZECKBOT_LOG_LEVEL` | No | `INFO` | Logging verbosity (`DEBUG`, `INFO`, `WARNING`, `ERROR`) |
| `SZECKBOT_LOG_DIR` | No | `./logs` | Rotating log file directory (empty disables file logging) |
| `SZECKBOT_HEALTH_FILE` | No | `<temp>/szeckbot.health` | Heartbeat file path for Docker `HEALTHCHECK` |
| `SZECKBOT_USER_AGENT` | No | `Szeckbot/2.0.0 (...)` | `User-Agent` sent to LRCLIB and metadata endpoints |
| `SZECKBOT_SPONSORBLOCK_ENABLED` | No | `true` | Global toggle for SponsorBlock lookups |

---

## Installation & Running

### Local with `uv` (Recommended)
```bash
uv venv --python 3.12 .venv
source .venv/bin/activate
uv pip install -e .
cp .env.example .env
# Edit .env and set DISCORD_TOKEN=...
szeckbot --check
szeckbot
```

### Local with `pip`
```bash
python3.12 -m venv .venv
source .venv/bin/activate
pip install -e .
cp .env.example .env
szeckbot --check
szeckbot
```

### Docker Compose
```bash
cp .env.example .env
# Edit .env and set DISCORD_TOKEN=...
docker compose up -d --build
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
| `/nowplaying` | Post or refresh the interactive Now-Playing panel |
| `/chapters` | List chapters for the current track |
| `/sleeptimer [minutes] [end_of_track]` | Schedule automatic stop & disconnect |
| `/stop` / `/leave` | Clear queue/stop or disconnect from voice |
| `/queue view\|remove\|move\|swap\|jump\|shuffle\|clear\|dedupe\|leavecleanup` | Manage the queue |
| `/playlist create\|delete\|rename\|visibility\|list\|view\|add\|remove\|move\|play\|shuffle\|save-queue\|import` | Persistent playlists |
| `/favorites add\|remove\|list\|play\|shuffle` | Personal favorite tracks |
| `/history [scope]` | Guild or personal recent plays |
| `/search <query> [source]` | Multi-select search results |
| `/lyrics [query] [artist]` | Plain paginated & Live Synced Lyrics via LRCLIB |
| `/filter preset\|custom\|save\|load\|list\|delete` | Real-time FFmpeg audio filters & presets |
| `/settings view\|dj_role\|request-channel\|...` | Server configuration (Manage Server) |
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
