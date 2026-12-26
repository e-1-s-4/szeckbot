<div align="center">
<img width="1024" height="1024" alt="Szeckbot vinyl logo" src="https://github.com/user-attachments/assets/e8937768-d02d-4542-b6e8-9fcb675a01f5" />

<img width="1493" height="640" alt="Szeckbot banner" src="https://github.com/user-attachments/assets/267388cd-c249-4cf9-b4c3-aeb77807b306" />

# Szeckbot

**A free, MIT-licensed, self-hosted Discord music bot with DAVE E2EE voice, real-time DSP filters, synced lyrics, a Next.js Companion Console, and a Discord Activity.**

[![CI](https://github.com/e-1-s-4/szeckbot/actions/workflows/ci.yml/badge.svg)](https://github.com/e-1-s-4/szeckbot/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.12–3.14](https://img.shields.io/badge/Python-3.12%E2%80%933.14-3776AB?logo=python&logoColor=white)](pyproject.toml)
[![Next.js](https://img.shields.io/badge/Next.js-16-000000?logo=nextdotjs&logoColor=white)](package.json)
[![DAVE E2EE](https://img.shields.io/badge/Discord%20Voice-DAVE%20E2EE-5865F2?logo=discord&logoColor=white)](docs/ARCHITECTURE.md)
[![Version](https://img.shields.io/badge/version-2.5.1-success)](CHANGELOG.md)

*Every feature competitors lock behind paywalls or vote-walls ships 100% free, forever.*

[**Quick Start**](#quick-start) · [**Features**](#features) · [**Configuration**](#configuration-env) · [**Commands**](#command-reference) · [**Troubleshooting**](#troubleshooting--faq) · [**Security**](#security) · [**Contributing**](#contributing)

</div>

---

## Why Szeckbot?

- **End-to-end encrypted voice:** Built on `discord.py >=2.7.1`, `davey >=0.1.7,<0.2`, and `PyNaCl` for reliable **DAVE E2EE** audio and automatic Stage channel handling.
- **Zero-setup playback, optional scale-out:** Defaults to the built-in **FFmpeg** engine (equal-power dual-deck crossfades, 27 real-time DSP presets, 10-band EQ). Opt into **Lavalink v4.2+ / v4.3+** and **Multi-Bot Orchestra** workers when you outgrow a single channel.
- **Companion Web Console & Discord Activity:** Live WebSocket-synced queue control, drag-and-drop reordering, track voting, Filter Studio, Wrapped stats, and karaoke lyrics directly inside Discord. Web sessions persist in SQLite across restarts when `SZECKBOT_SESSION_SECRET` is set.
- **Hardened & ops-ready:** SSRF-safe HTTP/redirect validation (including non-canonical IPv4 and DNS-rebinding guards), atomic WAL-safe SQLite `--backup` / `--restore` CLI flags, bounded rate limiters, encrypted-at-rest account links, and `/privacy export|delete`.
- **100% open & legal:** MIT licensed, metadata-only resolvers for subscription services, zero paywalls, zero vote-locks.

---

## Architecture

```mermaid
flowchart LR
    Discord["Discord Gateway & Voice\n(DAVE E2EE / Stage)"]
    Bot["Python Bot\n(discord.py + SQLite WAL)"]
    Audio["Audio Engine\nFFmpeg (default) | Lavalink v4.2+/v4.3+ | Auto"]
    Providers["Providers\nyt-dlp + Deno | Radio | Direct | Metadata-only"]
    API["Embedded REST & WS API\naiohttp.web (:8765)"]
    Orchestra["Multi-Bot Orchestra\n(optional worker tokens)"]
    Web["Next.js Console (/)\n& Discord Activity (/activity)"]

    Discord <--> Bot
    Bot --> Audio
    Bot --> Providers
    Bot --> Orchestra
    Bot <--> API
    API <-->|"/api/bot/* + WebSocket"| Web
```

---

## Quick Start

### 1. Docker Compose (Recommended)

```bash
git clone https://github.com/e-1-s-4/szeckbot.git
cd szeckbot
cp .env.example .env
# Edit .env and set DISCORD_TOKEN=... (and SZECKBOT_SESSION_SECRET for persistent sessions & account linking)
docker compose up -d --build
```

- The default Compose profile runs the built-in **FFmpeg** engine (`SZECKBOT_AUDIO_BACKEND=ffmpeg`) with zero Lavalink setup required.
- Run `/start` in Discord to verify permissions, set guild defaults, and launch curated radio stations.

<details>
<summary><b>Optional: Lavalink v4.3 + <code>yt-cipher</code> profile</b></summary>

Set `LAVALINK_SERVER_PASSWORD`, `YT_CIPHER_PASSWORD`, `SZECKBOT_AUDIO_BACKEND=lavalink` (or `auto` for hybrid Lavalink + FFmpeg DSP), and `SZECKBOT_LAVALINK_NODES=http://lavalink:2333:<your-LAVALINK_SERVER_PASSWORD>` in `.env`, then run:

```bash
docker compose --profile lavalink up -d --build
```

- Compose mounts `lavalink/application.docker.yml` (`remoteCipher` at `http://yt-cipher:8001`, `nonAllocatingFrameBuffer: false`, `bufferDurationMs: 800`). Use `lavalink/application.yml` only for standalone host Lavalink without `yt-cipher`.
- See [`docs/RUNBOOK.md`](docs/RUNBOOK.md) for node draining, migration, and secret rotation.

</details>

### 2. Local Python Bot (`uv`)

```bash
uv venv --python 3.12 .venv
source .venv/bin/activate
uv pip install -e ".[dev]"   # or `uv pip install -e .` for runtime only
cp .env.example .env
# Edit .env and set DISCORD_TOKEN=...
szeckbot --check
szeckbot
```

> **SQLite backups:** Create or restore an atomic, integrity-checked online backup at any time without needing `DISCORD_TOKEN`:
> ```bash
> szeckbot --backup ./backups/szeckbot.db.bak
> szeckbot --restore ./backups/szeckbot.db.bak   # keeps a .pre-restore.bak safety copy
> ```

### 3. Companion Console & Discord Activity (Next.js)

```bash
npm ci
npm run dev
# Companion Console: http://localhost:3000
# Discord Activity:  http://localhost:3000/activity
```

> **Note:** Production builds require `NODE_ENV=production npm run build`. This repository pins `typescript@5.9.3` for compatibility with `typescript-eslint`.

---

## Requirements

| Dependency | Version | Purpose |
| --- | --- | --- |
| **Python** | `3.12`, `3.13`, or `3.14` | Discord bot, audio engine, REST/WS API, SQLite |
| **FFmpeg** & **libopus** | System packages | Audio decoding, DSP filters, Opus encoding |
| **Deno** | `>= 2.3.0` on `PATH` | Required by `yt-dlp[default]` for YouTube JS solvers |
| **Node.js** | `20+` (`22` in CI) | Next.js Companion Console & Discord Activity |

---

## Features

### Playback, Queues & Audio Engine
- **Multi-Guild & Multi-Bot Orchestra:** Per-guild players with strict async locking, proactive stream-URL refresh (90s before expiry), loop modes (`off`, `track`, `queue`), volume (`0–200%`), **equal-power dual-deck FFmpeg crossfades**, opt-in **Lavalink v4.2+ / v4.3+** backend (`ffmpeg`, `lavalink`, or hybrid `auto`) with node draining/migration, and `SZECKBOT_WORKER_TOKENS` for simultaneous voice channels (`/instances`).
- **Complete Playback Controls:** `/play`, `/playnext`, `/pause`, `/resume`, `/skip`, `/forceskip`, `/previous`, `/stop`, `/leave`, `/volume`, `/seek`, `/restart`, `/nowplaying`, `/session`, `/activity`, `/chapters`, `/sleeptimer`, `/tts`, and `Message → Apps → Add to Queue`.
- **Advanced Queue Management (`/queue`):** `view`, `remove` (single or range `2-5`), `removeuser`, `move`, `moveuser`, `swap`, `jump`, `search`, `sort`, `shuffle`, `smartshuffle` (artist-spaced), `reverse`, `clear`, `dedupe`, `leavecleanup`, `undo` (10-step stack), `lockdown`, `snapshot-save`, `snapshot-load`, `export`, and `import` (JSON), plus **Fair-Play Queue** interleaving and per-user quotas.
- **Persistent Interactive Player & Request Channel:** Classic embed or Components V2 card with dynamic album-art tint, **83 custom Application Emojis** (see [`docs/EMOJI_SYSTEM.md`](docs/EMOJI_SYSTEM.md)), progress bar (with live rose variant), `-10s`/`+10s` seek, Sleep Timer, inline synced lyrics, `SessionRecapView`, and grouped Effects picker.

### Sources, Discovery & 27 DSP Presets
- **Playable Sources & Radio:** YouTube (`yt-dlp[default]` + Deno), SoundCloud, Bandcamp, Vimeo, Mixcloud, Twitch, curated SomaFM & custom live internet radio (`/radio`), SSRF-safe direct HTTP/HTTPS audio URLs, and Discord audio attachments.
- **Metadata-Only Resolvers:** Spotify, Apple Music, Deezer, Tidal, Amazon Music, Qobuz, and JioSaavn links are resolved strictly from public metadata and matched to open playable sources.
- **Optional Spotify & Last.fm Account Linking:**
  - `/spotify link|status|unlink|playlists|play` reads playlist metadata only and matches tracks to open sources — Spotify audio is never downloaded or streamed.
  - `/lastfm link|status|unlink|scrobbling` delivers **listener-aware** Now Playing updates and scrobbles (only undeafened human members in voice, with per-user opt-out).
  - Both flows require redeeming a single-use, user-bound confirmation code (`XXXX-XXXX`, 10-min TTL) in Discord and encrypt credentials at rest with PyNaCl SecretBox under `SZECKBOT_SESSION_SECRET`.
- **Smart DJ & Synced Lyrics:** `/dj <prompt>` builds tailored mixes deterministically (or optionally via `SZECKBOT_DJ_LLM_ENDPOINT`), Autoplay downweights early-skipped tracks, and `/lyrics` syncs LRCLIB lyrics with saved per-user timing offsets.
- **27 Real-Time DSP Presets:** `off`, `bassboost`, `bassboost_high`, `nightcore`, `vaporwave`, `daycore`, `chipmunk`, `8d`, `tremolo`, `vibrato`, `party`, `karaoke`, `treble`, `soft`, `slowed_reverb`, `loudnorm`, `vocal_boost`, `compressor`, `wide`, `mono`, `echo`, `lofi`, `electronic`, `pop`, `rock`, `jazz`, `classical` — plus 10-band EQ (`/filter eq`) and `/filter custom` with `alimiter` safety limiting.

### Social, Moderation & Localization
- **Social & Games:** Wrapped PNG cards (`/wrapped`), leaderboards (`/leaderboard`), Guess the Song trivia (`/quiz`), server soundboard clips (`/soundboard`), collaborative share codes (`/playlist share|join`), head/tail playlist slicing (`/playlist play first|last`), and `/privacy export|delete`.
- **Moderation & Governance:** Per-guild source allow/blocklists (`/settings sources`), phrase blocklist (`/settings blocklist`), allowed text channels (`/settings command_channels`), DJ-only queue mode, `/queue lockdown`, audit-log channel (`/settings audit_channel`), and per-server bot profile (`/setup botprofile`).
- **5 Locales (`en`, `es`, `pt-BR`, `fr`, `de`):** **208 synced keys** with automated placeholder parity and an AST guard preventing hardcoded strings in migrated cogs.

### Companion Web Console & Discord Activity
- **Live Web Player (`/`):** Discord OAuth2 sign-in with CSRF protection, RBAC parity, **persistent SQLite sessions across restarts** (when `SZECKBOT_SESSION_SECRET` is configured), real-time WebSocket updates, live queue voting, drag-and-drop reordering, Smart DJ mood chips, guild settings editor, and Orchestra bot switcher.
- **Discord Activity (`/activity`):** Embedded App SDK launch inside Discord Voice with Canvas FFT spectrum visualization (plus backend RMS/peak fallback), collaborative queue & voting, keyboard shortcuts (`Space`, `←`/`→`, `M`), synced karaoke lyrics, emoji bursts, trivia, WebSocket polling fallback, all 27 presets, and browser `<audio>` listen-along gated strictly to `browserPlayable` open sources (`radio`, `direct`, `attachment`).
- **Operational Visibility:** `/api/health` exposes non-sensitive readiness, `activePlayers`, `uptimeSeconds`, and Lavalink status; `/api/status` and the Telemetry panel display live runtime health.

---

## Discord Developer Portal Setup

1. Create an application at the [Discord Developer Portal](https://discord.com/developers/applications) and add a **Bot** named **Szeckbot**.
2. Under **Bot → Privileged Gateway Intents**, enable **Message Content Intent** *only* if you want `/settings request-channel` message-to-queue, and set `SZECKBOT_MESSAGE_CONTENT_INTENT=true` in `.env`. *(Server Members Intent is not required.)*
3. Under **OAuth2 → URL Generator**, select `bot` and `applications.commands` with `View Channels`, `Send Messages`, `Embed Links`, `Read Message History`, `Manage Messages`, `Connect`, `Speak`, and `Use Voice Activity`.
4. For the Companion Console & Discord Activity, configure **OAuth2 Redirects** (`<PUBLIC_URL>/api/bot/auth/callback`) and **Activities URL Mappings** — see [`docs/ACTIVITY_SETUP.md`](docs/ACTIVITY_SETUP.md).
5. *(Optional)* For Last.fm scrobbling, set `SZECKBOT_LASTFM_API_KEY`, `SZECKBOT_LASTFM_API_SECRET`, and `SZECKBOT_SESSION_SECRET`.
6. *(Optional)* For own-Spotify playlist browsing, register a Spotify developer app (requires Premium; dev mode allows 5 test users; use `127.0.0.1` instead of `localhost`) and add `<PUBLIC_URL>/api/bot/auth/spotify/callback`.

---

## Configuration (`.env`)

<details>
<summary><b>Click to expand full environment variable reference</b></summary>

| Variable | Required | Default | Description |
| --- | --- | --- | --- |
| `DISCORD_TOKEN` | Yes (bot) | — | Primary Discord bot token |
| `SZECKBOT_WORKER_TOKENS` | No | — | Comma-separated worker bot tokens for Multi-Bot Orchestra |
| `SZECKBOT_MAX_ORCHESTRA_BOTS` | No | `4` | Max bots per guild orchestra (`1–10`) |
| `SZECKBOT_DEV_GUILD_ID` | No | — | Optional guild ID for instant slash-command sync |
| `SZECKBOT_DB_PATH` | No | `./data/szeckbot.db` | SQLite database file path |
| `SZECKBOT_LOG_LEVEL` | No | `INFO` | Logging verbosity (`DEBUG`, `INFO`, `WARNING`, `ERROR`) |
| `SZECKBOT_LOG_DIR` | No | `./logs` | Rotating log file directory (empty disables file logging) |
| `SZECKBOT_HEALTH_FILE` | No | `<temp>/szeckbot.health` | Heartbeat file path for Docker `HEALTHCHECK` |
| `SZECKBOT_USER_AGENT` | No | `Szeckbot/2.5.1 (...)` | `User-Agent` sent to LRCLIB and metadata endpoints |
| `SZECKBOT_SPONSORBLOCK_ENABLED` | No | `true` | Global toggle for SponsorBlock lookups |
| `SZECKBOT_SHARDED` / `SZECKBOT_SHARD_COUNT` | No | `false` / — | Enable `AutoShardedBot` for 2,000+ guilds |
| `SZECKBOT_API_ENABLED` | No | `true` | Enable embedded `aiohttp.web` REST + WebSocket API |
| `SZECKBOT_API_HOST` / `SZECKBOT_API_PORT` | No | `127.0.0.1` / `8765` | Bind host & port for bot API/WS |
| `DISCORD_CLIENT_ID` / `DISCORD_CLIENT_SECRET` | Web/Activity | — | Discord OAuth2 client credentials |
| `SZECKBOT_SESSION_SECRET` | Recommended | Ephemeral | Signs & persists OAuth sessions in SQLite; encrypts linked Last.fm/Spotify tokens |
| `SZECKBOT_PUBLIC_URL` / `SZECKBOT_PUBLIC_WS_URL` | Web/Activity | `http://localhost:3000` | Public console origin and optional `wss://` endpoint |
| `SZECKBOT_API_INTERNAL_URL` | Next.js | `http://127.0.0.1:8765` | Server-side Next.js proxy target to Python API |
| `SZECKBOT_CORS_ORIGINS` | No | — | Extra allowed CORS origins for `/api/bot/*` |
| `SZECKBOT_PUBLIC_STATUS` | No | `false` | Opt-in exposure of extended status details on `/api/status` |
| `SZECKBOT_MESSAGE_CONTENT_INTENT` | No | `false` | Must be `true` (and enabled in Portal) for request-channel messages |
| `SZECKBOT_LASTFM_API_KEY` / `SZECKBOT_LASTFM_API_SECRET` | Optional | — | Last.fm API credentials for `/lastfm` |
| `SPOTIFY_CLIENT_ID` / `SPOTIFY_CLIENT_SECRET` | Optional | — | Spotify developer app credentials for metadata-only playlist browsing |
| `SPOTIFY_REDIRECT_URI` | Optional | `<PUBLIC_URL>/api/bot/auth/spotify/callback` | Exact Spotify OAuth redirect URI |
| `SZECKBOT_DISK_CACHE_DIR` / `SZECKBOT_DISK_CACHE_MAX_MB` | Optional | — / `256` | Optional disk cache directory/limit (currently caches `/tts` WAV output) |
| `SZECKBOT_MAX_CONCURRENT_EXTRACTIONS` | No | `4` | Max concurrent `yt-dlp` extractions (`1–16`) |
| `SZECKBOT_MAX_CONCURRENT_FFMPEG` | No | `32` | Max concurrent FFmpeg processes (`1–256`) |
| `SZECKBOT_DEFAULT_SEARCH_SOURCE` | No | `youtube` | Default search provider (`youtube` or `soundcloud`) |
| `SZECKBOT_DISABLE_YOUTUBE` | No | `false` | Disable YouTube globally and fall back to SoundCloud |
| `SZECKBOT_YTDLP_COOKIES_FILE` / `COOKIES_FROM_BROWSER` | No | — | Optional cookie file or browser profile for `yt-dlp` |
| `SZECKBOT_YTDLP_HEALTH_PROBE` | No | `false` | Optional startup `yt-dlp` extraction health probe |
| `SZECKBOT_DJ_LLM_ENDPOINT` / `API_KEY` / `MODEL` | No | — | Optional OpenAI-compatible JSON endpoint for `/dj` |
| `SZECKBOT_AUDIO_BACKEND` | No | `ffmpeg` | `ffmpeg`, `lavalink`, or hybrid `auto` |
| `SZECKBOT_LAVALINK_NODES` | No | — | Comma-separated Lavalink v4.2+ URIs or JSON array |
| `SZECKBOT_LAVALINK_CLIENT_NAME` | No | — | Custom `Client-Name` header for Lavalink |
| `SZECKBOT_LAVALINK_RESUME_TIMEOUT` | No | `60` | Lavalink session resume timeout in seconds (`0–3600`) |
| `SZECKBOT_LAVALINK_RETRY_AMOUNT` | No | `3` | Retry count for transient Lavalink requests (`1–10`) |
| `SZECKBOT_LAVALINK_SEARCH_PREFIX` | No | `ytsearch:` | Default Lavalink search identifier prefix |
| `LAVALINK_SERVER_PASSWORD` | Lavalink profile | — | Required non-default password validated by `lavalink/entrypoint.sh` |
| `YT_CIPHER_PASSWORD` | Lavalink profile | — | Shared token between `lavalink` and `yt-cipher` |
| `SZECKBOT_ALERT_WEBHOOK_URL` | No | — | Discord webhook URL for circuit-breaker and failover alerts |
| `SZECKBOT_AUTO_SYNC_EMOJIS` | No | `true` | Auto-upload missing Application Emojis on startup |
| `SZECKBOT_ASSETS_DIR` | No | Auto-detected | Override path containing `emojis/manifest.json` |

</details>

---

## Command Reference

<details>
<summary><b>Click to expand command list</b></summary>

| Command | Description |
| --- | --- |
| `/play [query] [attachment]` | Play or queue audio, playlist, radio, attachment, or metadata link |
| `/playnext <query>` | Insert track at position #1 in the queue |
| `Message → Apps → Add to Queue` | Right-click message context menu to queue links, titles, or audio files |
| `/pause` / `/resume` / `/skip` / `/forceskip` / `/previous` | Playback transport and democratic/forced skips |
| `/seek <position>` / `/restart` / `/volume <0-200>` / `/loop <mode>` / `/autoplay` | Seek, volume, loop modes, and skip-aware Autoplay |
| `/nowplaying` / `/session` / `/activity` / `/chapters` / `/sleeptimer` / `/tts` / `/stop` / `/leave` | Player card, session stats, Activity launcher, chapters, sleep timer, TTS, disconnect |
| `/queue view\|remove\|removeuser\|move\|moveuser\|swap\|jump\|search\|sort\|shuffle\|smartshuffle\|reverse\|clear\|dedupe\|leavecleanup\|undo\|lockdown\|snapshot-save\|snapshot-load\|export\|import` | Queue inspection, sorting, moving, lockdown, undo stack, snapshots, and JSON import/export |
| `/playlist create\|delete\|rename\|visibility\|list\|view\|add\|remove\|move\|play\|shuffle\|share\|join\|save-queue\|import\|vote\|export` | Persistent & collaborative shared playlists (`first`/`last` slicing on `play`) |
| `/favorites add\|remove\|list\|play\|shuffle` / `/history [scope]` | Personal favorites and guild/user playback history |
| `/search <query> [source]` / `/discover recommendations\|radio\|mood\|decade` / `/radio [station]` / `/dj <prompt>` | Interactive search, discovery, live radio stations, and Smart DJ |
| `/lyrics [query] [artist] [offset]` / `/filter preset\|eq\|custom\|save\|load\|list\|delete` | Live LRCLIB lyrics & real-time FFmpeg DSP/10-band EQ |
| `/wrapped [period]` / `/leaderboard` / `/quiz [rounds]` / `/soundboard <sound>` / `/privacy [opt_out]` | Wrapped cards, leaderboards, trivia, soundboard cues, privacy export/delete |
| `/lastfm link\|status\|unlink\|scrobbling` | Listener-aware Last.fm linking (confirmation code), status, and scrobble opt-out |
| `/spotify link\|status\|unlink\|playlists\|play` | Optional metadata-only Spotify playlist browsing & queueing |
| `/setup idlefallback\|controls\|tts\|botprofile` | Idle fallback, custom buttons, optional TTS, and per-server bot profile |
| `/instances` | Inspect Multi-Bot Orchestra status and voice assignments |
| `/lavalink status\|nodes\|drain\|migrate\|reconnect\|clearcooldown` | Inspect & operate Lavalink nodes (owner controls) |
| `/settings view\|dj_role\|request-channel\|default_volume\|max_queue_size\|max_track_duration\|autoplay_mode\|crossfade\|user_queue_limit\|dj_only_queue\|sources\|blocklist\|command_channels\|audit_channel\|soundboard\|language\|...` | Server configuration, moderation policies, audit log, and locale (Manage Server) |
| `/stats bot\|server\|me` / `/help` / `/about` / `/ping` / `/diagnostics` | Runtime telemetry, uptime, and preflight diagnostics |

</details>

---

## Troubleshooting & FAQ

<details>
<summary><b>Silent audio in Discord voice?</b></summary>

1. Run `szeckbot --check` and confirm `dave_e2ee` reports `davey` **0.1.x** (`davey>=0.1.7,<0.2`). `davey 0.2.x` changed its MLS transition API and breaks audio with `discord.py 2.7.1`.
2. Verify `ffmpeg` and `libopus` are installed and not muted/suppressed in Discord (Stage channels require `Mute Members` or a manual speaker promotion).

</details>

<details>
<summary><b>Web sessions reset after restarting the bot?</b></summary>

Set a strong, stable `SZECKBOT_SESSION_SECRET` in `.env`. Without it, Szeckbot generates an ephemeral secret per boot and keeps sessions in memory only.

</details>

<details>
<summary><b>YouTube extraction fails with JS signature errors?</b></summary>

Install **Deno >= 2.3.0** on `PATH` and keep `yt-dlp[default]` updated. If using the Lavalink profile, ensure the `yt-cipher` sidecar is running and `YT_CIPHER_PASSWORD` matches in `.env`.

</details>

<details>
<summary><b>Next.js build fails with <code>&lt;Html&gt;</code> prerender error?</b></summary>

Run the production build with `NODE_ENV=production npm run build` (some dev shells export `NODE_ENV=development`).

</details>

---

## Legal & Provider Compliance

Szeckbot does **not** circumvent DRM, bypass paywalls, or download protected subscription streams.

- **Direct Playable Sources:** YouTube (`yt-dlp[default]` + Deno), SoundCloud, Bandcamp, Vimeo, Mixcloud, Twitch, SomaFM/custom internet radio, SSRF-validated HTTP/HTTPS streams, and Discord audio attachments.
- **Metadata-Only Resolvers:** Spotify, Apple Music, Deezer, Tidal, Amazon Music, Qobuz, and JioSaavn links are resolved strictly from public metadata (title, artist, duration) and matched to open playable sources.
- **Activity Browser Listen-Along:** `/activity` permits browser `<audio>` playback strictly for `browserPlayable` open sources (`radio`, `direct`, `attachment`) and returns `403 source_restricted` otherwise.

---

## Security

Please review [**SECURITY.md**](SECURITY.md) for responsible vulnerability reporting and a summary of Szeckbot's SSRF, session/CSRF, encryption, and redaction safeguards.

---

## Documentation

| Document | Contents |
| --- | --- |
| [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) | System design, concurrency model, and audio pipeline |
| [`docs/CONVENTIONS.md`](docs/CONVENTIONS.md) | Enforced engineering, security, and locking invariants |
| [`docs/RUNBOOK.md`](docs/RUNBOOK.md) | Operations, Lavalink maintenance, secret rotation & SQLite backups |
| [`docs/ACTIVITY_SETUP.md`](docs/ACTIVITY_SETUP.md) | Discord OAuth2 & Activity URL mapping setup |
| [`docs/EMOJI_SYSTEM.md`](docs/EMOJI_SYSTEM.md) | Bundled 83-emoji Application Emoji system |
| [`docs/FILTER_MATRIX.md`](docs/FILTER_MATRIX.md) | All 27 DSP filter presets & Lavalink EQ mappings |
| [`docs/MANUAL_TEST_PLAN.md`](docs/MANUAL_TEST_PLAN.md) | Live Discord verification checklist & `scripts/smoke_test_live.py` |
| [`FEATURE_MATRIX.md`](FEATURE_MATRIX.md) | Full feature status and open-source parity comparison |
| [`CHANGELOG.md`](CHANGELOG.md) | Release history |

---

## Community & Contributing

Contributions are welcome! Please review our project health guides before opening an issue or pull request:

- [**Contributing Guide**](CONTRIBUTING.md) · [**Code of Conduct**](CODE_OF_CONDUCT.md) · [**Governance**](GOVERNANCE.md)
- [**Support & Troubleshooting**](SUPPORT.md) · [**Accessibility Statement**](ACCESSIBILITY.md) · [**Security Policy**](SECURITY.md)

---

## License

Licensed under the **MIT License** — see [LICENSE](LICENSE) for details.
