<a name="top"></a>

<div align="center">

<img width="50%" alt="Szeckbot banner" src="https://github.com/user-attachments/assets/267388cd-c249-4cf9-b4c3-aeb77807b306" />

<br />
<br />

<img width="180" alt="Szeckbot vinyl logo" src="https://github.com/user-attachments/assets/e8937768-d02d-4542-b6e8-9fcb675a01f5" />

# Szeckbot

### The self-hosted Discord music bot with nothing locked away

End-to-end encrypted voice · 27 DSP presets · Synced lyrics · Web console · Discord Activity

[![CI](https://img.shields.io/github/actions/workflow/status/e-1-s-4/szeckbot/ci.yml?branch=main&style=flat-square&label=CI&logo=githubactions&logoColor=white)](https://github.com/e-1-s-4/szeckbot/actions/workflows/ci.yml)
[![Version](https://img.shields.io/badge/version-2.7.0-success?style=flat-square)](CHANGELOG.md)
[![Python](https://img.shields.io/badge/Python-3.12%E2%80%933.14-3776AB?style=flat-square&logo=python&logoColor=white)](pyproject.toml)
[![Next.js](https://img.shields.io/badge/Next.js-16-000000?style=flat-square&logo=nextdotjs&logoColor=white)](package.json)
[![DAVE E2EE](https://img.shields.io/badge/Voice-DAVE%20E2EE-5865F2?style=flat-square&logo=discord&logoColor=white)](docs/ARCHITECTURE.md)
[![Docker](https://img.shields.io/badge/Docker-Compose-2496ED?style=flat-square&logo=docker&logoColor=white)](docker-compose.yml)
[![PRs Welcome](https://img.shields.io/badge/PRs-welcome-brightgreen?style=flat-square)](CONTRIBUTING.md)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue?style=flat-square)](LICENSE)

[**Quick Start**](#quick-start) ·
[**Features**](#features) ·
[**Commands**](#command-reference) ·
[**Configuration**](#configuration) ·
[**Troubleshooting**](#troubleshooting--faq) ·
[**Docs**](#documentation) ·
[**Contributing**](#contributing)

</div>

---

## Why Szeckbot?

Every feature other bots put behind paywalls or vote-walls ships **100% free** here. You host it, you own the data, and the code is MIT licensed.

<table>
<tr>
<td width="50%" valign="top">

### 🔐 Encrypted voice
**DAVE E2EE** audio built on `discord.py`, `davey` and `PyNaCl`, with automatic Stage channel handling.

</td>
<td width="50%" valign="top">

### 🎚️ Studio-grade audio
Equal-power dual-deck crossfades, **27 real-time DSP presets** and a **10-band EQ** on plain FFmpeg.

</td>
</tr>
<tr>
<td width="50%" valign="top">

### 🖥️ Web console & Activity
Live queue control, drag-and-drop, voting, Filter Studio and karaoke lyrics, in the browser or inside Discord.

</td>
<td width="50%" valign="top">

### 📈 Scales when you do
Start with zero setup. Add **Lavalink v4.2+** or **Multi-Bot Orchestra** workers when you outgrow it.

</td>
</tr>
<tr>
<td width="50%" valign="top">

### 🛡️ Hardened & ops-ready
SSRF-safe URL validation, bounded rate limiters, encrypted account links and atomic SQLite backup/restore.

</td>
<td width="50%" valign="top">

### ⚖️ Open & compliant
No DRM circumvention. Subscription services are used for **metadata only**. No vote-locks, ever.

</td>
</tr>
</table>

---

## Quick Start

### Requirements

| Dependency | Version | Needed for |
| :--- | :--- | :--- |
| **Python** | 3.12 – 3.14 | Bot, audio engine, REST/WebSocket API |
| **FFmpeg** + **libopus** | System packages | Decoding, filters, Opus encoding |
| **Deno** | 2.3.0+ on `PATH` | YouTube JavaScript solvers (`yt-dlp`) |
| **Node.js** | 20+ (22 in CI) | Web console and Discord Activity only |

> [!TIP]
> Using Docker? Pull and run the prebuilt multi-arch image (`linux/amd64` & `linux/arm64`) with `docker compose pull && docker compose up -d`. See [`docs/deployment.md`](docs/deployment.md) for tags, cookies mount, and source builds.

### 1. Create your Discord app

1. Open the [Discord Developer Portal](https://discord.com/developers/applications), create an application and add a **Bot**.
2. Copy the bot token. You will need it in the next step.
3. Under **OAuth2 → URL Generator**, select the `bot` and `applications.commands` scopes, then invite the bot with these permissions:
   `View Channels` · `Send Messages` · `Embed Links` · `Read Message History` · `Manage Messages` · `Connect` · `Speak` · `Use Voice Activity`

<details>
<summary><b>Optional portal settings</b> (request channel, web console, Last.fm, Spotify)</summary>

<br />

| Feature | What to do |
| :--- | :--- |
| **Request channel** (`/settings request-channel`) | Enable **Message Content Intent** and set `SZECKBOT_MESSAGE_CONTENT_INTENT=true`. Server Members Intent is not required. |
| **Web console & Activity** | Add the OAuth2 redirect `<PUBLIC_URL>/api/bot/auth/callback` and configure Activity URL Mappings. See [`docs/ACTIVITY_SETUP.md`](docs/ACTIVITY_SETUP.md). |
| **Last.fm scrobbling** | Set `SZECKBOT_LASTFM_API_KEY`, `SZECKBOT_LASTFM_API_SECRET` and `SZECKBOT_SESSION_SECRET`. |
| **Spotify playlists** | Register a Spotify developer app (requires Premium, dev mode allows 5 test users), use `127.0.0.1` rather than `localhost`, and add the redirect `<PUBLIC_URL>/api/bot/auth/spotify/callback`. |

</details>

### 2. Run the bot

#### 🐳 Docker Compose (recommended)

```bash
git clone https://github.com/e-1-s-4/szeckbot.git
cd szeckbot
cp .env.example .env        # set DISCORD_TOKEN (and SZECKBOT_SESSION_SECRET)
docker compose up -d --build
```

Then run **`/start`** in your server to check permissions and launch a starter station. 🎶

#### 🐍 Local with `uv`

```bash
git clone https://github.com/e-1-s-4/szeckbot.git
cd szeckbot
uv venv --python 3.12 .venv
source .venv/bin/activate
uv pip install -e .          # use ".[dev]" for development
cp .env.example .env         # set DISCORD_TOKEN
szeckbot --check             # preflight diagnostics
szeckbot
```

<details>
<summary><b>Optional: Lavalink v4.3 + <code>yt-cipher</code> profile</b></summary>

<br />

Set these in `.env`:

```env
SZECKBOT_AUDIO_BACKEND=lavalink   # or "auto" for hybrid Lavalink + FFmpeg DSP
SZECKBOT_LAVALINK_NODES=http://lavalink:2333:<your-LAVALINK_SERVER_PASSWORD>
LAVALINK_SERVER_PASSWORD=<strong-password>
YT_CIPHER_PASSWORD=<strong-password>
```

Then start the profile:

```bash
docker compose --profile lavalink up -d --build
```

Compose mounts `lavalink/application.docker.yml`, which is wired to `yt-cipher`. Use `lavalink/application.yml` only for a standalone host Lavalink without it. See the [Runbook](docs/RUNBOOK.md) for node draining, migration and secret rotation.

</details>

### 3. Web console & Discord Activity (optional)

```bash
npm ci
npm run dev
```

| App | Local URL |
| :--- | :--- |
| Companion Console | `http://localhost:3000` |
| Discord Activity | `http://localhost:3000/activity` |

For production builds, run `NODE_ENV=production npm run build`.

<p align="right"><a href="#top">↑ Back to top</a></p>

---

## Features

### 🎵 Playback & queues

- **Full transport control:** play, seek, skip and vote-skip, loop (`off` / `track` / `queue`), volume up to 200%, sleep timer, chapters and TTS.
- **Powerful queue tools:** move, swap, sort, smart shuffle, dedupe, 10-step undo, snapshots, lockdown, JSON import/export, Fair-Play interleaving and per-user quotas.
- **Interactive player:** classic embed or Components V2 card with album-art tint, inline synced lyrics, effects picker and session recap.
- **Multi-server, multi-channel:** per-guild players with strict async locking, proactive stream refresh, and worker tokens for simultaneous voice channels.

### 🔎 Sources & discovery

| Type | Services |
| :--- | :--- |
| **Playable** | YouTube, SoundCloud, Bandcamp, Vimeo, Mixcloud, Twitch, SomaFM & custom radio, direct HTTP/HTTPS audio, Discord attachments |
| **Metadata only** (matched to playable sources) | Spotify, Apple Music, Deezer, Tidal, Amazon Music, Qobuz, JioSaavn |

- **Smart DJ:** `/dj <prompt>` builds mixes deterministically, or through your own OpenAI-compatible endpoint.
- **Autoplay that learns:** early-skipped tracks are ranked lower.
- **Synced lyrics:** powered by LRCLIB, with saved per-user timing offsets.
- **Account linking:** Spotify playlist browsing and listener-aware Last.fm scrobbling, confirmed with a single-use code and encrypted at rest. Spotify audio is never downloaded or streamed.

### 🎛️ 27 DSP presets

| Category | Presets |
| :--- | :--- |
| **Bass & tone** | `bassboost` `bassboost_high` `treble` `soft` `vocal_boost` |
| **Speed & pitch** | `nightcore` `daycore` `vaporwave` `slowed_reverb` `chipmunk` |
| **Space & modulation** | `8d` `wide` `mono` `echo` `tremolo` `vibrato` |
| **Genre & mood** | `pop` `rock` `jazz` `classical` `electronic` `lofi` `party` |
| **Utility** | `off` `loudnorm` `compressor` `karaoke` |

Need more control? Use `/filter eq` for the 10-band equalizer or `/filter custom` with built-in limiting. Details are in the [Filter Matrix](docs/FILTER_MATRIX.md).

### 🖥️ Web console & Discord Activity

| **Companion Console** (`/`) | **Discord Activity** (`/activity`) |
| :--- | :--- |
| Discord OAuth2 with CSRF protection and RBAC parity | Runs inside voice channels via the Embedded App SDK |
| Real-time WebSocket queue, voting, drag-and-drop | FFT spectrum visualizer and karaoke lyrics |
| Smart DJ mood chips and guild settings editor | Keyboard shortcuts, emoji bursts and trivia |
| Persistent sessions and Orchestra bot switcher | Browser listen-along for open sources only |

### 🎉 Community & moderation

- **Social:** Wrapped cards, leaderboards, Guess the Song, soundboard clips and shareable playlists.
- **Moderation:** DJ role and DJ-only mode, source and phrase blocklists, allowed command channels and audit logging.
- **Privacy:** `/privacy export`, `/privacy delete` and `/privacy optout`.
- **Localization:** `en`, `es`, `pt-BR`, `fr`, `de`.

<details>
<summary><b>✨ Preview the 83 custom Application Emojis</b></summary>

<br />

<div align="center">
<img width="600" alt="Szeckbot Application Emoji set" src="assets/emojis/preview.png" />
</div>

They upload automatically on startup. See the [Emoji System](docs/EMOJI_SYSTEM.md).

</details>

<p align="right"><a href="#top">↑ Back to top</a></p>

---

## Architecture

```mermaid
flowchart LR
    Discord["Discord Gateway & Voice<br/>DAVE E2EE / Stage"]
    Web["Next.js Console<br/>& Discord Activity"]

    subgraph Core["Szeckbot"]
        Bot["Python Bot<br/>discord.py + SQLite WAL"]
        API["REST & WebSocket API<br/>aiohttp :8765"]
    end

    Audio["Audio Engine<br/>FFmpeg · Lavalink · Auto"]
    Providers["Providers<br/>yt-dlp · Radio · Direct · Metadata"]
    Orchestra["Multi-Bot Orchestra<br/>optional"]

    Discord <--> Bot
    Web <-->|"/api/bot/* + WS"| API
    API <--> Bot
    Bot --> Audio
    Bot --> Providers
    Bot --> Orchestra
```

Read the full design in [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md).

---

## Command Reference

Run `/help` in Discord for the interactive version. Expand a category below.

<details>
<summary><b>▶️ Playback</b></summary>

<br />

| Command | Description |
| :--- | :--- |
| `/start` | Setup check and one-click starter stations |
| `/play [query] [attachment]` | Play or queue a track, playlist, radio, file or link |
| `/playnext <query>` | Add to the top of the queue |
| `Message → Apps → Add to Queue` | Queue from any message |
| `/join` · `/leave` · `/stop` | Voice connection and stop |
| `/pause` · `/resume` · `/previous` | Transport controls |
| `/skip` · `/forceskip` · `/skipto` | Vote, force or jump skip |
| `/seek` · `/restart` · `/replay` | Move within the current track |
| `/volume <0-200>` · `/loop <mode>` · `/autoplay` | Playback behavior |
| `/nowplaying` · `/session` · `/grab` | Player card, session stats, save track privately |
| `/chapters` · `/sleeptimer` · `/tts` · `/activity` | Chapters, timer, speech, launch Activity |

</details>

<details>
<summary><b>📜 Queue, playlists & favorites</b></summary>

<br />

| Command | Subcommands |
| :--- | :--- |
| `/queue` | `view` `remove` `removeuser` `move` `moveuser` `swap` `jump` `search` `sort` `shuffle` `smartshuffle` `reverse` `clear` `dedupe` `leavecleanup` `undo` `lockdown` `snapshot-save` `snapshot-load` `export` `import` |
| `/playlist` | `create` `delete` `rename` `visibility` `list` `view` `add` `remove` `move` `play` `shuffle` `share` `join` `save-queue` `import` `vote` `export` |
| `/favorites` | `add` `remove` `list` `play` `shuffle` |
| `/history [scope]` | Personal or server playback history |

</details>

<details>
<summary><b>🔎 Discovery, lyrics & filters</b></summary>

<br />

| Command | Description |
| :--- | :--- |
| `/search <query> [source]` | Interactive search |
| `/discover` | `recommendations` `radio` `mood` `decade` |
| `/radio [station]` | Live radio stations |
| `/dj <prompt>` | Smart DJ mixes |
| `/notforme` | Tell Autoplay to avoid this track and artist |
| `/lyrics [query] [artist] [offset]` | Synced lyrics |
| `/filter` | `preset` `eq` `custom` `save` `load` `list` `delete` |

</details>

<details>
<summary><b>🎉 Social, accounts & privacy</b></summary>

<br />

| Command | Description |
| :--- | :--- |
| `/wrapped [period]` · `/leaderboard` · `/quiz [rounds]` | Recaps, rankings and trivia |
| `/soundboard` | `add` `play` `list` `remove` |
| `/lastfm` | `link` `status` `unlink` `scrobbling` |
| `/spotify` | `link` `status` `unlink` `playlists` `play` |
| `/privacy` | `export` `delete` `optout` |

</details>

<details>
<summary><b>⚙️ Administration & diagnostics</b></summary>

<br />

| Command | Description |
| :--- | :--- |
| `/settings` (general) | `view` `language` `player_style` `announce_tracks` `default_volume` `crossfade` `loudnorm` `sponsorblock` `stay_24_7` `inactivity_timeout` |
| `/settings` (queue) | `max_queue_size` `max_track_duration` `user_queue_limit` `fair_queue` `vote_skip_ratio` `autoplay_default` `autoplay_mode` |
| `/settings` (moderation) | `dj_role` `dj_only_queue` `sources` `blocklist` `command_channels` `request-channel` `audit_channel` `soundboard` |
| `/setup` | `idlefallback` `controls` `tts` `botprofile` |
| `/instances` | Multi-Bot Orchestra status |
| `/lavalink` (owner) | `status` `nodes` `drain` `migrate` `reconnect` `clearcooldown` |
| `/stats` | `bot` `server` `me` |
| `/about` · `/ping` · `/diagnostics` | Info, latency and health checks |

</details>

<p align="right"><a href="#top">↑ Back to top</a></p>

---

## Configuration

All settings live in `.env`. Only **`DISCORD_TOKEN`** is required to run the bot. Start from [`.env.example`](.env.example).

<details>
<summary><b>🔑 Core</b></summary>

<br />

| Variable | Default | Description |
| :--- | :--- | :--- |
| `DISCORD_TOKEN` | **required** | Primary bot token |
| `SZECKBOT_SESSION_SECRET` | ephemeral | Persists web sessions and encrypts linked tokens (recommended) |
| `SZECKBOT_DB_PATH` | `./data/szeckbot.db` | SQLite database path |
| `SZECKBOT_DEV_GUILD_ID` | — | Guild for instant slash-command sync |
| `SZECKBOT_LOG_LEVEL` | `INFO` | `DEBUG` `INFO` `WARNING` `ERROR` |
| `SZECKBOT_LOG_DIR` | `./logs` | Rotating logs (empty disables) |
| `SZECKBOT_HEALTH_FILE` | `<temp>/szeckbot.health` | Docker healthcheck heartbeat |
| `SZECKBOT_ALERT_WEBHOOK_URL` | — | Webhook for failover alerts |

</details>

<details>
<summary><b>🖥️ Web console, Activity & API</b></summary>

<br />

| Variable | Default | Description |
| :--- | :--- | :--- |
| `DISCORD_CLIENT_ID` / `DISCORD_CLIENT_SECRET` | — | OAuth2 credentials |
| `SZECKBOT_PUBLIC_URL` / `SZECKBOT_PUBLIC_WS_URL` | `http://localhost:3000` | Public origin and optional `wss://` endpoint |
| `SZECKBOT_API_ENABLED` | `true` | Embedded REST + WebSocket API |
| `SZECKBOT_API_HOST` / `SZECKBOT_API_PORT` | `127.0.0.1` / `8765` | API bind address |
| `SZECKBOT_API_INTERNAL_URL` | `http://127.0.0.1:8765` | Next.js proxy target |
| `SZECKBOT_CORS_ORIGINS` | — | Extra allowed origins |
| `SZECKBOT_PUBLIC_STATUS` | `false` | Extended details on `/api/status` |

</details>

<details>
<summary><b>🎧 Audio & sources</b></summary>

<br />

| Variable | Default | Description |
| :--- | :--- | :--- |
| `SZECKBOT_AUDIO_BACKEND` | `ffmpeg` | `ffmpeg` `lavalink` `auto` |
| `SZECKBOT_DEFAULT_SEARCH_SOURCE` | `youtube` | `youtube` or `soundcloud` |
| `SZECKBOT_DISABLE_YOUTUBE` | `false` | Fall back to SoundCloud |
| `SZECKBOT_SPONSORBLOCK_ENABLED` | `true` | SponsorBlock lookups |
| `SZECKBOT_MAX_CONCURRENT_EXTRACTIONS` | `4` | `yt-dlp` concurrency (1–16) |
| `SZECKBOT_MAX_CONCURRENT_FFMPEG` | `32` | FFmpeg processes (1–256) |
| `SZECKBOT_YTDLP_COOKIES_FILE` | — | Cookie file for `yt-dlp` |
| `SZECKBOT_YTDLP_COOKIES_FROM_BROWSER` | — | Browser profile for cookies |
| `SZECKBOT_YTDLP_HEALTH_PROBE` | `false` | Startup extraction probe |
| `SZECKBOT_USER_AGENT` | `Szeckbot/2.6.0 (...)` | Sent to LRCLIB and metadata APIs |
| `SZECKBOT_DISK_CACHE_DIR` / `SZECKBOT_DISK_CACHE_MAX_MB` | — / `256` | Disk cache (currently TTS output) |

</details>

<details>
<summary><b>🌋 Lavalink</b></summary>

<br />

| Variable | Default | Description |
| :--- | :--- | :--- |
| `SZECKBOT_LAVALINK_NODES` | — | Comma-separated URIs or JSON array (v4.2+) |
| `LAVALINK_SERVER_PASSWORD` | — | Required for the Compose profile, must not be the default |
| `YT_CIPHER_PASSWORD` | — | Shared token for `yt-cipher` |
| `SZECKBOT_LAVALINK_CLIENT_NAME` | — | Custom `Client-Name` header |
| `SZECKBOT_LAVALINK_RESUME_TIMEOUT` | `60` | Seconds (0–3600) |
| `SZECKBOT_LAVALINK_RETRY_AMOUNT` | `3` | Retries (1–10) |
| `SZECKBOT_LAVALINK_SEARCH_PREFIX` | `ytsearch:` | Search prefix |

</details>

<details>
<summary><b>🧩 Integrations, scaling & assets</b></summary>

<br />

| Variable | Default | Description |
| :--- | :--- | :--- |
| `SZECKBOT_WORKER_TOKENS` | — | Comma-separated Orchestra worker tokens |
| `SZECKBOT_MAX_ORCHESTRA_BOTS` | `4` | Bots per guild (1–10) |
| `SZECKBOT_SHARDED` / `SZECKBOT_SHARD_COUNT` | `false` / — | Sharding for 2,000+ guilds |
| `SZECKBOT_MESSAGE_CONTENT_INTENT` | `false` | Required for the request channel |
| `SZECKBOT_LASTFM_API_KEY` / `SZECKBOT_LASTFM_API_SECRET` | — | Last.fm credentials |
| `SPOTIFY_CLIENT_ID` / `SPOTIFY_CLIENT_SECRET` | — | Spotify app credentials |
| `SPOTIFY_REDIRECT_URI` | `<PUBLIC_URL>/api/bot/auth/spotify/callback` | Exact redirect URI |
| `SZECKBOT_DJ_LLM_ENDPOINT` | — | OpenAI-compatible endpoint for `/dj` |
| `SZECKBOT_DJ_LLM_API_KEY` / `SZECKBOT_DJ_LLM_MODEL` | — | Key and model for that endpoint |
| `SZECKBOT_AUTO_SYNC_EMOJIS` | `true` | Upload missing emojis on startup |
| `SZECKBOT_ASSETS_DIR` | auto | Path containing `emojis/manifest.json` |

</details>

### Backup & restore

Atomic, integrity-checked and safe to run while the bot is online. No `DISCORD_TOKEN` needed.

```bash
szeckbot --backup  ./backups/szeckbot.db.bak
szeckbot --restore ./backups/szeckbot.db.bak   # keeps a .pre-restore.bak safety copy
```

---

## Troubleshooting & FAQ

<details>
<summary><b>The bot joins, but there is no audio</b></summary>

<br />

1. Run `szeckbot --check` and confirm `dave_e2ee` reports `davey` **0.1.x**. Version 0.2.x changed its MLS transition API and breaks audio with `discord.py` 2.7.1.
2. Confirm `ffmpeg` and `libopus` are installed.
3. Make sure the bot is not muted or suppressed. In Stage channels it needs `Mute Members` or a manual speaker promotion.

</details>

<details>
<summary><b>Web sessions reset after a restart</b></summary>

<br />

Set a strong, stable `SZECKBOT_SESSION_SECRET`. Without it, a temporary secret is generated on each boot and sessions stay in memory.

</details>

<details>
<summary><b>YouTube fails with JavaScript signature errors or bot-check / 403</b></summary>

<br />

Install **Deno 2.3.0+** on `PATH` and leave `SZECKBOT_YTDLP_AUTOUPDATE=true` enabled so the managed binary stays fresh. For datacenter/VPS bot checks, see [`docs/youtube.md`](docs/youtube.md) for hot-reloaded cookies (`SZECKBOT_COOKIES_FILE`, `chmod 600`, throwaway account recommended), PO tokens (`SZECKBOT_POT_PROVIDER_URL` / `SZECKBOT_YOUTUBE_PO_TOKEN`), SSRF-validated proxy rotation (`SZECKBOT_PROXY_URL`), and SoundCloud fallback (`SZECKBOT_YT_FALLBACK=true`).

</details>

<details>
<summary><b>Next.js build fails with an <code>&lt;Html&gt;</code> prerender error</b></summary>

<br />

Run `NODE_ENV=production npm run build`. Some shells export `NODE_ENV=development`.

</details>

Still stuck? See [SUPPORT.md](SUPPORT.md) or [open an issue](https://github.com/e-1-s-4/szeckbot/issues).

---

## Documentation

| Guide | What's inside |
| :--- | :--- |
| [Architecture](docs/ARCHITECTURE.md) | System design, concurrency and audio pipeline |
| [Deployment (Docker/GHCR)](docs/deployment.md) | Prebuilt multi-arch images, tags, healthchecks, compose profiles |
| [YouTube Resilience](docs/youtube.md) | Cookies, PO tokens, proxies, fallbacks, yt-dlp auto-update & ban-risk warnings |
| [Player Persistence](docs/persistence.md) | State snapshots, auto-rejoin guards, backoff & resume |
| [Internationalization](docs/i18n.md) | 8 JSON locales, `/language`, validator & review workflow |
| [Native Playlists](docs/playlists.md) | Caps, commands, JSON/TXT import/export & WS sync |
| [Conventions](docs/CONVENTIONS.md) | Engineering, security and locking rules |
| [Runbook](docs/RUNBOOK.md) | Operations, Lavalink, secret rotation, backups |
| [Activity Setup](docs/ACTIVITY_SETUP.md) | OAuth2 and Activity URL mappings |
| [Emoji System](docs/EMOJI_SYSTEM.md) | The bundled Application Emojis |
| [Filter Matrix](docs/FILTER_MATRIX.md) | All DSP presets and Lavalink mappings |
| [Manual Test Plan](docs/MANUAL_TEST_PLAN.md) | Live verification checklist |
| [Feature Matrix](FEATURE_MATRIX.md) | Feature status and parity comparison |
| [Changelog](CHANGELOG.md) | Release history |

---

## Legal & Provider Compliance

Szeckbot does **not** circumvent DRM, bypass paywalls or download protected subscription streams. Subscription service links are resolved from public metadata only, and browser listen-along is limited to open sources (`radio`, `direct`, `attachment`). Operators are responsible for following the terms of the services they use.

See also [Privacy](docs/PRIVACY.md) and [Terms](docs/TERMS.md).

## Security

Please report vulnerabilities privately by following [SECURITY.md](SECURITY.md). Do not open a public issue.

## Contributing

Contributions of all sizes are welcome.

1. Read the [Contributing Guide](CONTRIBUTING.md) and [Code of Conduct](CODE_OF_CONDUCT.md).
2. Fork the repo and create a branch.
3. Open a pull request.

Project health: [Governance](GOVERNANCE.md) · [Support](SUPPORT.md) · [Accessibility](ACCESSIBILITY.md)

## License

Released under the [MIT License](LICENSE).

---

<div align="center">

**If Szeckbot keeps your server's music going, consider giving it a ⭐**

[Report a bug](https://github.com/e-1-s-4/szeckbot/issues) · [Request a feature](https://github.com/e-1-s-4/szeckbot/issues) · [Discussions](https://github.com/e-1-s-4/szeckbot/discussions)

<a href="#top">↑ Back to top</a>

</div>
