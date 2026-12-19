# Szeckbot

A free, MIT-licensed, multi-server Discord music bot built in Python 3.12+ with `discord.py` + `davey` + `PyNaCl` (**DAVE E2EE**), `yt-dlp[default]` + **Deno**, **FFmpeg**, `aiohttp.web`, and **SQLite** (`WAL` mode), paired with a Next.js Companion Console and a first-class Discord Activity.

Every feature competitors lock behind paywalls or vote-walls ships 100% free, forever.

**Repository:** [https://github.com/e-1-s-4/szeckbot](https://github.com/e-1-s-4/szeckbot)

---

## Features

### Core Playback, Queues & Audio Engine
- **Multi-Guild & Multi-Bot Orchestra:** Independent per-guild players, async locks, automatic stream-expiry recovery, loop states (`off`, `track`, `queue`), PCM volume (`0–200%`), crossfade fade-ins, and Multi-Bot Orchestra support (`SZECKBOT_WORKER_TOKENS`) so Primary + Worker bots can play in separate voice channels simultaneously (`/instances`).
- **Playback Controls:** `/play`, `/playnext`, `/pause`, `/resume`, `/skip`, `/forceskip`, `/previous`, `/stop`, `/leave`, `/volume`, `/seek`, `/restart`, `/nowplaying`, `/session`, `/activity`, plus `Message → Apps → Add to Queue` context menu.
- **Advanced Queue Management (`/queue`):** `view`, `remove` (single or range `2-5`), `removeuser`, `move`, `swap`, `jump`, `search`, `shuffle`, `smartshuffle` (artist-spaced), `reverse`, `clear`, `dedupe`, `leavecleanup`, `snapshot-save`, `snapshot-load`, `export`, `import` (JSON), **Fair-Play Queue** interleaving, and per-user quotas.
- **Persistent Interactive Now-Playing Panel & Request Channel:** Rich embed with progress bar, artwork, requester, filter/loop badges, and persistent buttons (`Pause/Resume`, `Previous`, `Skip`, `Stop`, `Loop`, `Shuffle`, `Vol -/+`, `Queue`, `Favorite ♥`, `Lyrics 📄`, quick-select with 18 filter presets) registered on boot and coordinated across Orchestra bots, plus optional auto-queue `/settings request-channel`.

### Broad Provider & Discovery Support
- **Playable Sources & Radio:** YouTube, SoundCloud, Bandcamp, Vimeo, Mixcloud, Twitch streams, curated SomaFM & custom live internet radio (`/radio <station>`), SSRF-safe direct HTTP/HTTPS audio URLs, and Discord audio attachments.
- **Metadata-Only Resolvers:** Spotify, Apple Music, Deezer, and Tidal links are resolved strictly from public metadata and matched to playable open sources via scored candidate ranking.
- **Natural-Language Smart DJ & Skip-Aware Autoplay:** `/dj <prompt>` builds tailored multi-track mixes deterministically (or optionally enhanced via `SZECKBOT_DJ_LLM_ENDPOINT`), while Autoplay downweights early-skipped artists and tracks (`SkipSignalRepository`).
- **Synced Lyrics & DSP Filters:** Official LRCLIB `/lyrics` with saved per-user sync offsets, real-time FFmpeg `/filter` presets (`bassboost`, `nightcore`, `vaporwave`, `8d`, `karaoke`, `treble`, `soft`, `slowed_reverb`, `loudnorm`, `vocal_boost`, `compressor`, `wide`, `mono`, `echo`, `lofi`, `electronic`, `pop`, `rock`, `jazz`, `classical`), 10-band EQ (`/filter eq`), and `/filter custom`, with NaN/Inf input sanitization and deduplicated Lavalink equalizer band mapping.

### Social, Moderation & Internationalization
- **Social & Games:** Personal & guild Wrapped image cards (`/wrapped`), server playtime leaderboards (`/leaderboard`), Guess the Song trivia (`/quiz`), built-in FFmpeg synth soundboard cues (`/soundboard`), collaborative share codes (`/playlist share|join`), and analytics opt-out (`/privacy`).
- **Moderation & Governance:** Per-guild source allow/blocklists (`/settings sources`), word/phrase blocklist (`/settings blocklist`), allowed text-channel enforcement (`/settings command_channels`), and optional Discord audit-log channel (`/settings audit_channel`).
- **5-Locale UI & Responses:** `en`, `es`, `pt-BR`, `fr`, `de` selectable per server (`/settings language`) and in the Companion Console / Activity header.

### Companion Web Console & Discord Activity (Next.js)
- **Live Web Player (`/`):** Discord OAuth2 sign-in with CSRF protection and RBAC parity, real-time WebSocket state updates, drag-and-drop queue reordering, one-click queue **Reverse**, smooth commit-on-release volume control, decimal crossfade stepping (`0.5s`), guild settings editor, and Orchestra bot switcher.
- **Discord Activity (`/activity`):** Embedded App SDK launch inside Discord Voice channels featuring live Canvas audio spectrum visualization, collaborative queue, search provider selector (`youtube`, `soundcloud`, `bandcamp`, `radio`), synced karaoke lyrics, live emoji bursts, real-time Music Trivia updates, fallback state polling if the WebSocket drops, all built-in filter presets, and browser `<audio>` listen-along strictly gated to open `browserPlayable` sources (`radio`, `direct`, `attachment`).
- **Filter Studio, Command Explorer & Telemetry:** Real-time FFmpeg `-af` filtergraph generator, searchable command catalog, and live runtime/DB diagnostics (`/api/status`).

### Hardening & Reliability
- **Network & Redirect Safety:** Verified host/IP resolution on stream and radio redirects, rate-limited stream proxying, and explicit transient error handling across providers.
- **Moderation & Quota Consistency:** Text-channel allowlists, source allow/blocklists, phrase blocklists, and per-user queue limits are enforced consistently across playback, playlist loading, queue snapshots, soundboard cues, and the Web API.
- **Strict Numeric & WebSocket Validation:** API and filter parameters validate finite numeric ranges; WebSocket subscriptions authorize before mutating state and clamp Orchestra bot indices cleanly.

---

## Legal & Provider Compliance

Szeckbot does **not** circumvent DRM, bypass paywalls, or download protected subscription streams.
- **Direct Playable Sources:** YouTube (`yt-dlp[default]` + Deno), SoundCloud, Bandcamp, Vimeo, Mixcloud, Twitch, internet radio stations (`SomaFM` / direct streams), SSRF-validated HTTP/HTTPS audio streams, and Discord audio attachments.
- **Metadata-Only Resolvers:** Spotify, Apple Music, Deezer, and Tidal links are resolved **strictly** from public metadata (title, artist, duration) and matched to open playable sources.
- **Activity Browser Listen-Along:** `/activity` permits browser `<audio>` playback strictly for `browserPlayable` open sources (`radio`, `direct`, `attachment`) and returns `403 source_restricted` for third-party/`yt-dlp` streams.

---

## Requirements

- **Python:** `3.12`, `3.13`, or `3.14` (`requires-python = ">=3.12,<3.15"`)
- **FFmpeg** and **libopus** (`libopus0`)
- **Deno:** `>= 2.3.0` on `PATH` (required by `yt-dlp[default]` for YouTube JS solvers)
- **Node.js `20+`** (required for the Next.js Companion Console & Discord Activity frontend)

---

## Discord Developer Portal Setup

1. Create an application at [Discord Developer Portal](https://discord.com/developers/applications) and add a **Bot** named **Szeckbot**.
2. Under **Bot → Privileged Gateway Intents**:
   - Enable **Message Content Intent** *only* if you use `/settings request-channel` message-to-queue.
   - *(Server Members Intent is NOT needed and NOT used.)*
3. Under **OAuth2 → URL Generator**, select `bot` and `applications.commands` with `View Channels`, `Send Messages`, `Embed Links`, `Read Message History`, `Manage Messages`, `Connect`, `Speak`, `Use Voice Activity`.
4. To enable the Companion Console & Discord Activity, configure **OAuth2 Redirects** (`<PUBLIC_URL>/api/bot/auth/callback`) and **Activities URL Mappings** — see [`docs/ACTIVITY_SETUP.md`](docs/ACTIVITY_SETUP.md).

---

## Configuration (`.env`)

| Variable | Required | Default | Description |
| --- | --- | --- | --- |
| `DISCORD_TOKEN` | Yes (for bot) | — | Primary Discord bot token |
| `SZECKBOT_WORKER_TOKENS` | No | — | Comma-separated worker bot tokens for Multi-Bot Orchestra |
| `SZECKBOT_MAX_ORCHESTRA_BOTS` | No | `4` | Max bots per guild orchestra (`1–10`) |
| `SZECKBOT_DEV_GUILD_ID` | No | — | Optional guild ID for instant slash-command sync |
| `SZECKBOT_DB_PATH` | No | `./data/szeckbot.db` | SQLite database file path |
| `SZECKBOT_LOG_LEVEL` | No | `INFO` | Logging verbosity (`DEBUG`, `INFO`, `WARNING`, `ERROR`) |
| `SZECKBOT_LOG_DIR` | No | `./logs` | Rotating log file directory (empty disables file logging) |
| `SZECKBOT_HEALTH_FILE` | No | `<temp>/szeckbot.health` | Heartbeat file path for Docker `HEALTHCHECK` |
| `SZECKBOT_USER_AGENT` | No | `Szeckbot/2.0.0 (...)` | `User-Agent` sent to LRCLIB and metadata endpoints |
| `SZECKBOT_SPONSORBLOCK_ENABLED` | No | `true` | Global toggle for SponsorBlock lookups |
| `SZECKBOT_SHARDED` / `SZECKBOT_SHARD_COUNT` | No | `false` / — | Enable `AutoShardedBot` for 2,000+ guilds |
| `SZECKBOT_API_ENABLED` | No | `true` | Enable embedded `aiohttp.web` REST + WebSocket API |
| `SZECKBOT_API_HOST` / `SZECKBOT_API_PORT` | No | `127.0.0.1` / `8765` | Bind host & port for bot API/WS |
| `DISCORD_CLIENT_ID` / `DISCORD_CLIENT_SECRET` | For Web/Activity | — | Discord OAuth2 client credentials |
| `SZECKBOT_SESSION_SECRET` | Recommended | Ephemeral | Secret key signing OAuth session cookies |
| `SZECKBOT_PUBLIC_URL` / `SZECKBOT_PUBLIC_WS_URL` | For Web/Activity | `http://localhost:3000` | Public console origin and optional `wss://` endpoint |
| `SZECKBOT_API_INTERNAL_URL` | For Next.js | `http://127.0.0.1:8765` | Server-side Next.js proxy target to Python API |
| `SZECKBOT_CORS_ORIGINS` | No | — | Extra allowed CORS origins for `/api/bot/*` |
| `SZECKBOT_DJ_LLM_ENDPOINT` / `API_KEY` / `MODEL` | No | — | Optional OpenAI-compatible JSON endpoint for `/dj` prompt enhancement |
| `SZECKBOT_AUDIO_BACKEND` | No | `ffmpeg` | Default audio backend (`ffmpeg` default, `lavalink` opt-in) |
| `SZECKBOT_LAVALINK_NODES` | No | — | Comma-separated Lavalink v4.2+ node URIs (`http://host:2333:password`) for opt-in backend |
| `SZECKBOT_ALERT_WEBHOOK_URL` | No | — | Optional Discord webhook URL for circuit-breaker and node-failover alerts |

---

## Installation & Running

### Python Bot (Local with `uv` — Recommended)
```bash
uv venv --python 3.12 .venv
source .venv/bin/activate
uv pip install -e ".[dev]"   # or `uv pip install -e .` for runtime only
cp .env.example .env
# Edit .env and set DISCORD_TOKEN=...
szeckbot --check
szeckbot
```

### Companion Console & Activity (Next.js)
```bash
npm install
npm run dev
# Opens Companion Console on http://localhost:3000 and Activity on http://localhost:3000/activity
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
| `/play [query] [attachment]` | Play or queue audio, playlist, radio, attachment, or metadata link |
| `/playnext <query>` | Insert track at position #1 in the queue |
| `Message → Apps → Add to Queue` | Right-click message context menu to queue links, titles, or audio files |
| `/pause` / `/resume` / `/skip` / `/forceskip` / `/previous` | Playback transport and democratic/forced skips |
| `/seek <position>` / `/restart` / `/volume <0-200>` / `/loop <mode>` / `/autoplay` | Seek, volume, loop modes, and skip-aware Autoplay |
| `/nowplaying` / `/session` / `/activity` / `/chapters` / `/sleeptimer` / `/stop` / `/leave` | Panel, session stats, Activity launcher, chapters, sleep timer, disconnect |
| `/queue view\|remove\|removeuser\|move\|swap\|jump\|search\|shuffle\|smartshuffle\|reverse\|clear\|dedupe\|leavecleanup\|snapshot-save\|snapshot-load\|export\|import` | Queue inspection, editing, reversal, snapshots, and JSON import/export |
| `/playlist create\|delete\|rename\|visibility\|list\|view\|add\|remove\|move\|play\|shuffle\|share\|join\|save-queue\|import\|vote\|export` | Persistent & collaborative shared playlists |
| `/favorites add\|remove\|list\|play\|shuffle` / `/history [scope]` | Personal favorites and guild/user playback history |
| `/search <query> [source]` / `/discover recommendations\|radio\|mood\|decade` / `/radio [station]` / `/dj <prompt>` | Interactive search, discovery, live radio stations, and Smart DJ |
| `/lyrics [query] [artist] [offset]` / `/filter preset\|eq\|custom\|save\|load\|list\|delete` | Live LRCLIB lyrics & real-time FFmpeg DSP/10-band EQ |
| `/wrapped [period]` / `/leaderboard` / `/quiz [rounds]` / `/soundboard <sound>` / `/privacy [opt_out]` | Listening cards, server leaderboards, trivia, soundboard cues, analytics privacy |
| `/instances` | Inspect Multi-Bot Orchestra status and voice assignments |
| `/settings view\|dj_role\|request-channel\|default_volume\|max_queue_size\|max_track_duration\|autoplay_mode\|crossfade\|user_queue_limit\|dj_only_queue\|sources\|blocklist\|command_channels\|audit_channel\|soundboard\|language\|...` | Server configuration, moderation policies, audit log, and locale (Manage Server) |
| `/stats bot\|server\|me` / `/help` / `/about` / `/ping` / `/diagnostics` | Runtime telemetry, uptime, and preflight diagnostics |

---

## Contributing & License

Pull requests are welcome. Run `.venv/bin/ruff check src tests`, `.venv/bin/mypy`, `.venv/bin/pytest`, `npx tsc --noEmit`, and `npm run lint && npm run build` before opening a PR.  
Licensed under the MIT License — see [LICENSE](LICENSE).
