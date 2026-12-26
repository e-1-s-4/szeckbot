<div align="center">
<img width="1024" height="1024" alt="Vinyl_record_music_bot_logo_af12c90e" src="https://github.com/user-attachments/assets/e8937768-d02d-4542-b6e8-9fcb675a01f5" />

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

[**Features**](#features) · [**Quick Start**](#quick-start) · [**Configuration**](#configuration-env) · [**Commands**](#command-reference) · [**Docs**](#documentation) · [**Contributing**](#contributing)

</div>

---

## Why Szeckbot?

- **End-to-end encrypted voice:** Built on `discord.py` + `davey` + `PyNaCl` for full **DAVE E2EE** support and Stage channel handling.
- **Zero-setup playback, optional scale-out:** Runs out of the box with FFmpeg (equal-power crossfades, 27 real-time DSP presets, 10-band EQ), or pairs with **Lavalink v4.2+ / v4.3+** and **Multi-Bot Orchestra** worker tokens for simultaneous voice channels.
- **Companion Web Console & Discord Activity:** Control queues, reorder tracks by drag-and-drop, vote tracks up, tune filters, view Wrapped stats, and sing along to synced karaoke lyrics directly inside Discord.
- **Security-first & privacy-friendly:** SSRF-safe URL/redirect validation, confirmation-code account linking for Spotify and Last.fm, encrypted-at-rest credentials decoupled from your bot token, strict moderation policies, and full `/privacy export|delete`.
- **No paywalls, no vote-locks, MIT licensed:** Self-host it completely under your control.

---

## Architecture

```text
Discord Voice (DAVE E2EE)  ◄──►  Python Bot (discord.py + SQLite WAL)
                                  ├── Audio Engine: FFmpeg (default) | Lavalink v4.2+/v4.3+ | Hybrid auto
                                  ├── Providers: yt-dlp + Deno | Radio | Direct | Metadata-only resolvers
                                  ├── Embedded API/WS (aiohttp.web on :8765)
                                  └── Multi-Bot Orchestra (optional worker tokens)
                                         ▲
                                         │  Proxied /api/bot/* + WebSocket
                                         ▼
                           Next.js Console (/) & Discord Activity (/activity)
```

---

## Features

### Playback, Queues & Audio Engine
- **Multi-Guild & Multi-Bot Orchestra:** Independent per-guild players with async locking, **proactive stream-URL refresh** (90s before expiry), loop modes (`off`, `track`, `queue`), PCM volume (`0–200%`), **equal-power dual-deck FFmpeg crossfades**, opt-in **Lavalink v4.2+ / v4.3+** backend (`ffmpeg`, `lavalink`, or hybrid `auto`) with node draining/migration, and `SZECKBOT_WORKER_TOKENS` for simultaneous voice channels (`/instances`).
- **Complete Playback Controls:** `/play`, `/playnext`, `/pause`, `/resume`, `/skip`, `/forceskip`, `/previous`, `/stop`, `/leave`, `/volume`, `/seek`, `/restart`, `/nowplaying`, `/session`, `/activity`, `/chapters`, `/sleeptimer`, `/tts`, and `Message → Apps → Add to Queue`.
- **Advanced Queue Management (`/queue`):** `view`, `remove` (single or range `2-5`), `removeuser`, `move`, `moveuser`, `swap`, `jump`, `search`, `sort`, `shuffle`, `smartshuffle` (artist-spaced), `reverse`, `clear`, `dedupe`, `leavecleanup`, `undo` (10-step stack), `lockdown`, `snapshot-save`, `snapshot-load`, `export`, and `import` (JSON), plus **Fair-Play Queue** interleaving and per-user quotas.
- **Persistent Interactive Player & Request Channel:** Rich embed or Components V2 card with dynamic album-art tint, **83 custom Application Emojis** (81 PNGs + 2 animated GIFs — see [`docs/EMOJI_SYSTEM.md`](docs/EMOJI_SYSTEM.md)), progress bar (with live rose variant), quick `-10s`/`+10s` seek, Sleep Timer, inline synced lyrics, `SessionRecapView`, and grouped Effects picker covering **all 27** presets.

### Sources, Discovery & DSP Filters
- **Playable Sources & Radio:** YouTube (`yt-dlp[default]` + Deno), SoundCloud, Bandcamp, Vimeo, Mixcloud, Twitch, curated SomaFM & custom live internet radio (`/radio`), SSRF-safe direct HTTP/HTTPS audio URLs, and Discord audio attachments.
- **Metadata-Only Resolvers:** Spotify, Apple Music, Deezer, Tidal, Amazon Music, Qobuz, and JioSaavn links are resolved strictly from public metadata and matched to playable open sources via scored ranking.
- **Optional Spotify & Last.fm Account Linking:**
  - `/spotify link|status|unlink|playlists|play` reads playlist metadata only and matches tracks to open sources — Spotify audio is never downloaded or streamed.
  - `/lastfm link|status|unlink|scrobbling` delivers **listener-aware** Now Playing updates and scrobbles (only undeafened human members currently in voice, with per-user opt-out) using cleaned structured metadata while skipping radio, TTS, soundboard, quiz, and live streams.
  - Both flows require redeeming a **single-use, user-bound confirmation code** (`XXXX-XXXX`, 10-min TTL) in Discord so shared callback URLs can never hijack an account link. Credentials are encrypted with PyNaCl SecretBox under `SZECKBOT_SESSION_SECRET` (decoupled from `DISCORD_TOKEN`).
- **Smart DJ & Skip-Aware Autoplay:** `/dj <prompt>` builds tailored mixes deterministically (or optionally via `SZECKBOT_DJ_LLM_ENDPOINT`), while Autoplay downweights early-skipped tracks and artists.
- **Synced Lyrics & 27 DSP Presets:** LRCLIB `/lyrics` with saved per-user sync offsets, 27 real-time FFmpeg `/filter` presets (`off`, `bassboost`, `bassboost_high`, `nightcore`, `vaporwave`, `daycore`, `chipmunk`, `8d`, `tremolo`, `vibrato`, `party`, `karaoke`, `treble`, `soft`, `slowed_reverb`, `loudnorm`, `vocal_boost`, `compressor`, `wide`, `mono`, `echo`, `lofi`, `electronic`, `pop`, `rock`, `jazz`, `classical`), 10-band EQ (`/filter eq`), and `/filter custom` with `alimiter` safety limiting and ISO 1/3-octave Lavalink 15-band EQ mapping.

### Social, Moderation & Localization
- **Social & Games:** Personal and server Wrapped PNG cards (`/wrapped`), leaderboards (`/leaderboard`), Guess the Song trivia (`/quiz`), server soundboard clips (`/soundboard`), collaborative share codes (`/playlist share|join`), head/tail playlist slicing (`/playlist play first|last`), and `/privacy export|delete`.
- **Moderation & Governance:** Per-guild source allow/blocklists (`/settings sources`), phrase blocklist (`/settings blocklist`), allowed text channels (`/settings command_channels`), DJ-only queue mode, temporary `/queue lockdown`, audit-log channel (`/settings audit_channel`), and per-server bot profile (`/setup botprofile`).
- **5 Locales (`en`, `es`, `pt-BR`, `fr`, `de`):** **208 synced keys** with automated placeholder parity and an AST guard preventing hardcoded strings in migrated cogs.

### Companion Web Console & Discord Activity (Next.js)
- **Live Web Player (`/`):** Discord OAuth2 sign-in with CSRF protection and RBAC parity, real-time WebSocket updates, live queue voting, drag-and-drop reordering, inline clear confirmation, queue reverse, Smart DJ mood chips, commit-on-release volume control, persistent mini-player bar, decimal crossfade stepping, guild settings editor, and Orchestra bot switcher.
- **Wrapped & Stats:** SQLite-backed personal and server summaries (`7d`, `30d`, `90d`, `1y`, `all`), top tracks/artists, Top Listeners, and Music Trivia leaderboards.
- **Discord Activity (`/activity`):** Embedded App SDK launch inside Discord Voice with Canvas **Web Audio FFT spectrum visualization** (plus live backend RMS/peak fallback), collaborative queue & voting, keyboard shortcuts (`Space`, `←`/`→`, `M`), synced karaoke lyrics, emoji bursts, live trivia, WebSocket polling fallback, all 27 presets, and browser `<audio>` listen-along strictly gated to `browserPlayable` open sources (`radio`, `direct`, `attachment`).
- **Filter Studio, Command Explorer & Telemetry:** Live FFmpeg `-af` filtergraph generator, searchable command catalog, `/api/status` diagnostics, and authenticated **Live Audio & Lavalink Health** metrics.

---

## Requirements

| Dependency | Version | Purpose |
| --- | --- | --- |
| **Python** | `3.12`, `3.13`, or `3.14` | Discord bot, audio engine, REST/WS API, SQLite |
| **FFmpeg** & **libopus** | System packages | Audio decoding, DSP filters, Opus encoding |
| **Deno** | `>= 2.3.0` on `PATH` | Required by `yt-dlp[default]` for YouTube JS solvers |
| **Node.js** | `20+` (`22` in CI) | Next.js Companion Console & Discord Activity |

---

## Quick Start

### 1. Docker Compose (Recommended)

```bash
git clone https://github.com/e-1-s-4/szeckbot.git
cd szeckbot
cp .env.example .env
# Edit .env and set DISCORD_TOKEN=... (and SZECKBOT_SESSION_SECRET for account linking)
docker compose up -d --build
```

- The default Compose profile runs the built-in FFmpeg engine with zero Lavalink configuration required.
- Run `/start` in Discord to check permissions, configure defaults, and launch curated radio stations.

<details>
<summary><b>Optional: Lavalink v4.3 + <code>yt-cipher</code> profile</b></summary>

Set `LAVALINK_SERVER_PASSWORD`, `YT_CIPHER_PASSWORD`, `SZECKBOT_AUDIO_BACKEND=lavalink` (or `auto` for hybrid Lavalink + FFmpeg DSP), and `SZECKBOT_LAVALINK_NODES=http://lavalink:2333:<your-LAVALINK_SERVER_PASSWORD>` in `.env`, then run:

```bash
docker compose --profile lavalink up -d --build
```

- Compose mounts `lavalink/application.docker.yml` (`remoteCipher` at `http://yt-cipher:8001`, `nonAllocatingFrameBuffer: false`, `bufferDurationMs: 800`). Use `lavalink/application.yml` only for standalone host Lavalink without `yt-cipher`.
- `yt-cipher` uses the `ghcr.io/kikkia/yt-cipher:deno` runtime tag. For strict immutability in production, pin its digest:
  ```bash
  docker pull ghcr.io/kikkia/yt-cipher:deno && docker inspect --format='{{index .RepoDigests 0}}' ghcr.io/kikkia/yt-cipher:deno
  ```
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

### 3. Companion Console & Discord Activity (Next.js)

```bash
npm ci
npm run dev
# Companion Console: http://localhost:3000
# Discord Activity:  http://localhost:3000/activity
```

---

## Discord Developer Portal Setup

1. Create an application at the [Discord Developer Portal](https://discord.com/developers/applications) and add a **Bot** named **Szeckbot**.
2. Under **Bot → Privileged Gateway Intents**:
   - Enable **Message Content Intent** *only* if you want `/settings request-channel` message-to-queue, and set `SZECKBOT_MESSAGE_CONTENT_INTENT=true` in `.env`.
   - *(Server Members Intent is not required or used.)*
3. Under **OAuth2 → URL Generator**, select `bot` and `applications.commands` with `View Channels`, `Send Messages`, `Embed Links`, `Read Message History`, `Manage Messages`, `Connect`, `Speak`, and `Use Voice Activity`.
4. For the Companion Console & Discord Activity, configure **OAuth2 Redirects** (`<PUBLIC_URL>/api/bot/auth/callback`) and **Activities URL Mappings** — see [`docs/ACTIVITY_SETUP.md`](docs/ACTIVITY_SETUP.md).
5. *(Optional)* For Last.fm linking/scrobbling, create a Last.fm API account and set `SZECKBOT_LASTFM_API_KEY`, `SZECKBOT_LASTFM_API_SECRET`, and a strong `SZECKBOT_SESSION_SECRET`.
6. *(Optional)* For own-Spotify playlist browsing, register a Spotify developer app (requires Spotify Premium; dev mode is limited to **5 test users**; use `127.0.0.1` instead of `localhost`) and add `<PUBLIC_URL>/api/bot/auth/spotify/callback` as an exact Redirect URI.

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
| `SZECKBOT_SESSION_SECRET` | Recommended | Ephemeral | Signs OAuth sessions & encrypts linked Last.fm/Spotify tokens (decoupled from `DISCORD_TOKEN`) |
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

| Command | Description |
| --- | --- |
| `/play [query] [attachment]` | Play or queue audio, playlist, radio, attachment, or metadata link |
| `/playnext <query>` | Insert track at position #1 in the queue |
| `Message → Apps → Add to Queue` | Right-click message context menu to queue links, titles, or audio files |
| `/pause` / `/resume` / `/skip` / `/forceskip` / `/previous` | Playback transport and democratic/forced skips |
| `/seek <position>` / `/restart` / `/volume <0-200>` / `/loop <mode>` / `/autoplay` | Seek, volume, loop modes, and skip-aware Autoplay |
| `/nowplaying` / `/session` / `/activity` / `/chapters` / `/sleeptimer` / `/tts` / `/stop` / `/leave` | Player card, session stats, Activity launcher, chapters, sleep timer, TTS, disconnect |
| `/queue view\|remove\|removeuser\|move\|moveuser\|swap\|jump\|search\|sort\|shuffle\|smartshuffle\|reverse\|clear\|dedupe\|leavecleanup\|undo\|lockdown\|snapshot-save\|snapshot-load\|export\|import` | Queue inspection, sorting, moving, lockdown, undo stack, snapshots, and JSON import/export |
| `/playlist create\|delete\|rename\|visibility\|list\|view\|add\|remove\|move\|play\|shuffle\|share\|join\|save-queue\|import\|vote\|export` | Persistent & collaborative shared playlists (including `first`/`last` slicing on `play`) |
| `/favorites add\|remove\|list\|play\|shuffle` / `/history [scope]` | Personal favorites and guild/user playback history |
| `/search <query> [source]` / `/discover recommendations\|radio\|mood\|decade` / `/radio [station]` / `/dj <prompt>` | Interactive search, discovery, live radio stations, and Smart DJ |
| `/lyrics [query] [artist] [offset]` / `/filter preset\|eq\|custom\|save\|load\|list\|delete` | Live LRCLIB lyrics & real-time FFmpeg DSP/10-band EQ |
| `/wrapped [period]` / `/leaderboard` / `/quiz [rounds]` / `/soundboard <sound>` / `/privacy [opt_out]` | Wrapped cards, leaderboards, trivia, soundboard cues, privacy export/delete |
| `/lastfm link\|status\|unlink\|scrobbling` | Listener-aware Last.fm linking (confirmation code), status, and scrobble opt-out |
| `/spotify link\|status\|unlink\|playlists\|play` | Optional metadata-only Spotify playlist browsing & queueing |
| `/setup idlefallback\|controls\|tts\|botprofile` | Idle fallback, custom buttons, optional TTS, and per-server bot profile |
| `/instances` | Inspect Multi-Bot Orchestra status and voice assignments |
| `/lavalink status\|nodes\|drain\|migrate\|reconnect\|clearcooldown` | Inspect & operate Lavalink nodes (owner controls for maintenance) |
| `/settings view\|dj_role\|request-channel\|default_volume\|max_queue_size\|max_track_duration\|autoplay_mode\|crossfade\|user_queue_limit\|dj_only_queue\|sources\|blocklist\|command_channels\|audit_channel\|soundboard\|language\|...` | Server configuration, moderation policies, audit log, and locale (Manage Server) |
| `/stats bot\|server\|me` / `/help` / `/about` / `/ping` / `/diagnostics` | Runtime telemetry, uptime, and preflight diagnostics |

---

## Legal & Provider Compliance

Szeckbot does **not** circumvent DRM, bypass paywalls, or download protected subscription streams.

- **Direct Playable Sources:** YouTube (`yt-dlp[default]` + Deno), SoundCloud, Bandcamp, Vimeo, Mixcloud, Twitch, SomaFM/custom internet radio, SSRF-validated HTTP/HTTPS streams, and Discord audio attachments.
- **Metadata-Only Resolvers:** Spotify, Apple Music, Deezer, Tidal, Amazon Music, Qobuz, and JioSaavn links are resolved strictly from public metadata (title, artist, duration) and matched to open playable sources.
- **Activity Browser Listen-Along:** `/activity` permits browser `<audio>` playback strictly for `browserPlayable` open sources (`radio`, `direct`, `attachment`) and returns `403 source_restricted` otherwise.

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

## Contributing

Contributions are welcome! Please read our [**Contributing Guide**](CONTRIBUTING.md) and [**Code of Conduct**](CODE_OF_CONDUCT.md) before opening a pull request or issue.

---

## License

Licensed under the **MIT License** — see [LICENSE](LICENSE) for details.
