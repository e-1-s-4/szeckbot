<a name="top"></a>

<div align="center">

<img width="72%" alt="Szeckbot studio hero banner" src="docs/assets/szeckbot-studio-hero.jpg" />

<br />
<br />

<img width="150" alt="Szeckbot vinyl emblem" src="docs/assets/szeckbot-vinyl-emblem.jpg" />

# Szeckbot

### The self-hosted Discord music bot with nothing locked away

DAVE E2EE voice · 27 DSP presets · 10-band EQ · Synced lyrics · Web console · Discord Activity

[![CI](https://img.shields.io/github/actions/workflow/status/e-1-s-4/szeckbot/ci.yml?branch=main&style=flat-square&label=CI&logo=githubactions&logoColor=white)](https://github.com/e-1-s-4/szeckbot/actions/workflows/ci.yml)
[![Release](https://img.shields.io/badge/version-2.8.0-success?style=flat-square)](CHANGELOG.md)
[![GHCR](https://img.shields.io/badge/GHCR-multi--arch-2496ED?style=flat-square&logo=docker&logoColor=white)](https://github.com/e-1-s-4/szeckbot/pkgs/container/szeckbot)
[![Python](https://img.shields.io/badge/Python-3.12%E2%80%933.14-3776AB?style=flat-square&logo=python&logoColor=white)](pyproject.toml)
[![Next.js](https://img.shields.io/badge/Next.js-16-000000?style=flat-square&logo=nextdotjs&logoColor=white)](package.json)
[![DAVE E2EE](https://img.shields.io/badge/Voice-DAVE%20E2EE-5865F2?style=flat-square&logo=discord&logoColor=white)](docs/ARCHITECTURE.md)
[![Discord API](https://img.shields.io/badge/Discord%20API-Nov--16%20Ready-5865F2?style=flat-square&logo=discord&logoColor=white)](docs/LIVE_VERIFICATION.md)
[![PRs Welcome](https://img.shields.io/badge/PRs-welcome-brightgreen?style=flat-square)](CONTRIBUTING.md)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue?style=flat-square)](LICENSE)

[**Quick Start**](#quick-start) ·
[**Features**](#features) ·
[**Compare**](#open-source-comparison) ·
[**Commands**](#command-reference) ·
[**Web Console**](#web-console--discord-activity) ·
[**Architecture**](#architecture) ·
[**Configuration**](#configuration) ·
[**Deploy**](#deploy-anywhere) ·
[**Troubleshooting**](#troubleshooting--faq) ·
[**Docs**](#documentation)

</div>

---

<div align="center">

<img width="88%" alt="Szeckbot Discord Activity and music playback demo" src="public/assets/aistudio/finnalgh_411e5b10.gif" />

</div>

---

## Why Szeckbot?

Every feature commercial bots lock behind paywalls or vote-walls ships **100% free and MIT licensed**. Self-host with zero setup on plain FFmpeg, or scale horizontally with Lavalink v4.3 and Multi-Bot Orchestra workers.

<table>
<tr>
<td width="50%" valign="top">

### 🔐 Encrypted & Compliant Voice
**DAVE E2EE** via `discord.py`, `davey>=0.1.7,<0.2`, and `PyNaCl`. Built-in Stage auto-unsuppress, `OpeningWs`/`UdpHandshaking` diagnostics, and Nov-16 Channel Obfuscation guards.

</td>
<td width="50%" valign="top">

### 🎚️ Studio-Grade Audio Pipeline
Zero-transcode **Opus passthrough** when flat at 100%, equal-power dual-deck crossfades, **27 real-time DSP presets**, **10-band EQ**, and soft-limited loudness normalization.

</td>
</tr>
<tr>
<td width="50%" valign="top">

### 🖥️ Web Console & Discord Activity
Real-time WebSocket queue control, drag-and-drop reordering, voting, Filter Studio, karaoke lyrics, Wrapped stats, and **`MOCK_MODE=true`** zero-token contributor previews.

</td>
<td width="50%" valign="top">

### 🛡️ Bulletproof YouTube & 10+ Open Sources
Hot-reloaded `0600` cookies, `bgutil-ytdlp-pot-provider` PO tokens, **sticky per-guild proxy pools**, managed `yt-dlp` auto-updater with SHA-256 verification, and open fallbacks.

</td>
</tr>
<tr>
<td width="50%" valign="top">

### ♻️ Survivable & Ops-Ready
24/7 persistence & auto-rejoin, atomic SQLite backup/restore, `szeckbot check-config` doctor, Prometheus `/metrics`, `/live`, `/ready`, and opt-in privacy-safe OpenTelemetry.

</td>
<td width="50%" valign="top">

### ⚖️ Open, Private & Zero Paywalls
No DRM circumvention. Subscription streaming links are resolved from **public metadata only**. Zero vote-locks, zero ads, and full `/privacy export|delete|optout`.

</td>
</tr>
</table>

---

## Quick Start

### 1. Docker Compose (Recommended — Multi-Arch GHCR)

```bash
curl -fsSL https://raw.githubusercontent.com/e-1-s-4/szeckbot/main/docker-compose.yml -o docker-compose.yml
curl -fsSL https://raw.githubusercontent.com/e-1-s-4/szeckbot/main/.env.example -o .env
# Edit .env: set DISCORD_TOKEN (and SZECKBOT_SESSION_SECRET)
docker compose pull && docker compose up -d
docker compose exec szeckbot szeckbot check-config
```

Or run the one-step helper scripts: `./deploy/quickstart.sh` (Linux/macOS) or `.\deploy\quickstart.ps1` (Windows PowerShell).

### 2. Native Python + Node (Linux / macOS / Windows)

```bash
git clone https://github.com/e-1-s-4/szeckbot.git
cd szeckbot
uv venv --python 3.12 .venv
source .venv/bin/activate
uv pip install -e .
cp .env.example .env         # set DISCORD_TOKEN
szeckbot check-config        # startup doctor with fix hints
szeckbot
```

> **Requirements:** Python `3.12–3.14`, **FFmpeg**, **libopus**, and **Deno `>=2.3.0`** (for `yt-dlp` JS solvers). Node.js `22` is only needed for the Web Console / Discord Activity.

### 3. Try the Web Console With Zero Discord Token (`MOCK_MODE`)

```bash
npm ci
npm run dev:mock             # opens http://localhost:3000 with full interactive demo state
```

<details>
<summary><b>Optional: Lavalink v4.3 + <code>yt-cipher</code> profile</b></summary>

```env
SZECKBOT_AUDIO_BACKEND=lavalink   # or "auto" for hybrid Lavalink + FFmpeg DSP
SZECKBOT_LAVALINK_NODES=http://lavalink:2333:<your-LAVALINK_SERVER_PASSWORD>
LAVALINK_SERVER_PASSWORD=<strong-password>
YT_CIPHER_PASSWORD=<strong-password>
```

```bash
docker compose --profile lavalink up -d
```

</details>

<p align="right"><a href="#top">↑ Back to top</a></p>

---

## Features

- **Playback & Queues:** Play, playnext, pause, resume, skip/vote-skip, previous, seek, restart, replay, loop (`off`/`track`/`queue`), volume `0–200%`, fair-play round-robin queue, smart shuffle, dedupe, 10-step undo, snapshots, lockdown, JSON/TXT export/import.
- **Audio Engine:** Zero-transcode Opus passthrough, equal-power dual-deck crossfade, 27 DSP presets, 10-band graphic EQ, voice-activity audio ducking, SponsorBlock circuit breaker, play-count-weighted LRU disk cache with eviction pinning.
- **Sources (no keys required by default):** YouTube, SoundCloud, Bandcamp, Mixcloud, Vimeo, Twitch, Audius, Internet Archive, Bilibili, Podcast RSS, SomaFM / Radio-Browser, direct HTTP(S) audio, Discord attachments, and diagnostic `tone:<hz>:<ms>`. Metadata-only bridging for Spotify, Apple Music, Deezer, Tidal, Amazon Music, Qobuz, and JioSaavn.
- **Interactive UI:** Classic embed or Discord Components V2 player card with 83 custom Application Emojis, synced LRCLIB lyrics with saved offset, Wrapped PNG cards, Music Quiz trivia, soundboard, customizable `/setup controls`, and zero privileged intents required by default.
- **Read-Only Ops & Assistant API:** `/live`, `/health`, `/ready`, `/metrics` (Prometheus), plus loopback-guarded `/api/now-playing`, `/api/top-songs`, and `/api/top-requesters`.

<details>
<summary><b>🎛️ All 27 Real-Time DSP Presets</b></summary>

| Category | Presets |
| :--- | :--- |
| **Bass & tone** | `bassboost` `bassboost_high` `treble` `soft` `vocal_boost` |
| **Speed & pitch** | `nightcore` `daycore` `vaporwave` `slowed_reverb` `chipmunk` |
| **Space & modulation** | `8d` `wide` `mono` `echo` `tremolo` `vibrato` |
| **Genre & mood** | `pop` `rock` `jazz` `classical` `electronic` `lofi` `party` |
| **Utility** | `off` `loudnorm` `compressor` `karaoke` |

</details>

<p align="right"><a href="#top">↑ Back to top</a></p>

---

## Open-Source Comparison

Factual overview against notable self-hosted Discord music bots (see [`FEATURE_MATRIX.md`](FEATURE_MATRIX.md) for detailed evidence):

| Capability | **Szeckbot** | JMusicBot | Muse | Beatra | Music-Disc | musicart | Vocard | dcdj | Kenium | smakbot | Rusty-Music-Bot | ding |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| License | MIT | Apache-2.0 | MIT | MIT | MIT | MIT | MIT | MIT | MIT | MIT | MIT | MIT |
| Primary Stack | Python + Next.js | Java | TS | JS | JS | TS | Python | TS | JS | Python | Rust | Rust |
| DAVE E2EE Ready | ✅ (`0.1.x` pin) | ✅ | ✅ | ✅ | ✅ (LL 4.3) | ✅ | ✅ (LL 4.2+) | ✅ | ✅ | ✅ | ✅ | ✅ |
| Zero-Setup (No Lavalink Req.) | ✅ | ✅ | ✅ | ✅ | ❌ | ✅ | ❌ | ✅ | ❌ | ✅ | ✅ | ✅ |
| Optional Lavalink v4.3+ | ✅ | ❌ | ❌ | ❌ | ✅ | ❌ | ✅ | ✅ | ✅ | ❌ | ❌ | ❌ |
| 27+ DSP / 10-Band EQ | ✅ | ❌ | Basic | ✅ | ✅ | Basic | ✅ | Basic | ✅ | Basic | Basic | ✅ |
| Web Console + Activity | ✅ | ❌ | ❌ | ❌ | Web | ❌ | Web | Web | ❌ | JSON API | ❌ | ❌ |
| `MOCK_MODE` UI Preview | ✅ | ❌ | ❌ | ❌ | ❌ | ❌ | ❌ | ✅ | ❌ | ❌ | ❌ | ❌ |
| Multi-Bot Orchestra | ✅ | ❌ | ❌ | ❌ | ❌ | Workers | ❌ | ❌ | ❌ | ❌ | ❌ | ❌ |
| Cookies + PO-Token + Sticky Proxy | ✅ | OAuth | Cookies | ✅ | ❌ | ❌ | ❌ | ❌ | ❌ | ✅ | ❌ | ❌ |
| 24/7 Persist + Auto-Rejoin | ✅ | Partial | ❌ | ✅ | Partial | Partial | Partial | ✅ | Partial | Partial | ✅ | Partial |
| Prometheus + OTEL (opt-in) | ✅ | ❌ | ❌ | ❌ | ❌ | ❌ | ❌ | ❌ | ❌ | ❌ | ❌ | ❌ |

> Note: Feature availability in peer projects changes frequently; this table reflects publicly documented capabilities and is updated honestly in [`FEATURE_MATRIX.md`](FEATURE_MATRIX.md).

<p align="right"><a href="#top">↑ Back to top</a></p>

---

## Architecture

```mermaid
flowchart LR
    Discord["Discord Gateway & Voice<br/>DAVE E2EE · Stage · Nov-16 Safe"]
    Web["Next.js 16 Console<br/>& Discord Activity<br/>(MOCK_MODE optional)"]

    subgraph Core["Szeckbot Python Core"]
        Bot["discord.py Bot<br/>SQLite WAL · Weighted LRU Cache"]
        API["aiohttp REST & WS :8765<br/>/live /ready /metrics<br/>/api/now-playing /api/top-songs"]
        Doctor["Startup Doctor & OTEL<br/>(opt-in, redacted)"]
    end

    Audio["Audio Engine<br/>Opus Passthrough · FFmpeg DSP<br/>Optional Lavalink v4.3+"]
    Providers["10+ Providers<br/>yt-dlp + Deno + Cookies + PO-Token<br/>Sticky Per-Guild Proxies · Fallbacks"]
    Orchestra["Multi-Bot Orchestra<br/>optional workers"]

    Discord <--> Bot
    Web <-->|"/api/bot/* + WS"| API
    API <--> Bot
    Bot --> Audio
    Bot --> Providers
    Bot --> Orchestra
    Bot -.-> Doctor
```

See [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) for concurrency invariants and audio internals.

---

## Web Console & Discord Activity

| Surface | Path | Highlights |
| :--- | :--- | :--- |
| **Companion Console** | `/` | Discord OAuth2, live WebSocket queue, drag-and-drop, Filter Studio (27 presets + 10-band EQ), Wrapped stats, telemetry, command explorer |
| **Discord Activity** | `/activity` | Embedded App SDK voice-channel player, spectrum visualizer, synced karaoke lyrics, emoji bursts, Music Trivia |
| **Demo Preview** | `npm run dev:mock` | Full interactive preview via `MOCK_MODE=true` with zero Discord token |

---

## Command Reference

Run `/help` inside Discord for the interactive catalog.

<details>
<summary><b>▶️ Playback</b></summary>

`/start` · `/play` · `/playnext` · `Message → Apps → Add to Queue` · `/join` · `/leave` · `/stop` · `/pause` · `/resume` · `/previous` · `/skip` · `/forceskip` · `/skipto` · `/seek` · `/restart` · `/replay` · `/volume` · `/loop` · `/autoplay` · `/nowplaying` · `/session` · `/grab` · `/chapters` · `/sleeptimer` · `/tts` · `/activity`

</details>

<details>
<summary><b>📜 Queue, Playlists & Favorites</b></summary>

- `/queue`: `view` `remove` `removeuser` `move` `moveuser` `swap` `jump` `search` `sort` `shuffle` `smartshuffle` `reverse` `clear` `dedupe` `leavecleanup` `undo` `lockdown` `snapshot-save` `snapshot-load` `export` `import`
- `/playlist`: `create` `delete` `rename` `visibility` `list` `view` `add` `addqueue` `remove` `move` `play` `shuffle` `share` `join` `save-queue` `import` `vote` `export`
- `/favorites`: `add` `remove` `list` `play` `shuffle` · `/history`
- `/podcast`: `episodes` `play` `latest` `progress` `reset` — RSS/Atom podcast playback with per-user resume positions
- `/listenbrainz`: `link` `unlink` `status` `scrobbling` — Encrypted ListenBrainz token linking, listener-aware Now Playing & listens

</details>

<details>
<summary><b>🔎 Discovery, Lyrics, Filters & Social</b></summary>

- `/search` · `/discover` (`recommendations` `radio` `mood` `decade`) · `/radio` · `/dj` · `/notforme` · `/lyrics`
- `/filter` (`preset` `eq` `custom` `save` `load` `list` `delete`)
- `/wrapped` · `/leaderboard` · `/quiz` · `/soundboard` · `/lastfm` · `/listenbrainz` · `/spotify` · `/privacy`

</details>

<details>
<summary><b>⚙️ Administration & Diagnostics</b></summary>

- `/language` · `/settings` · `/setup` (`idlefallback` `controls` `tts` `botprofile` `weeklyrecap`) — `weeklyrecap` opts a server into Monday 09:00 UTC recaps in a chosen channel
- `/instances` · `/lavalink` (`status` `nodes` `drain` `migrate` `reconnect` `clearcooldown`)
- `/stats` (`bot` `server` `me`) · `/about` · `/ping` · `/diagnostics`

</details>

---

## Configuration

Only **`DISCORD_TOKEN`** is required. Copy [`.env.example`](.env.example) to `.env`.

<details>
<summary><b>Complete `.env` Reference</b></summary>

| Group | Variables |
| :--- | :--- |
| **Core** | `DISCORD_TOKEN` (required), `SZECKBOT_SESSION_SECRET`, `SZECKBOT_DB_PATH`, `SZECKBOT_DEV_GUILD_ID`, `SZECKBOT_LOG_LEVEL`, `SZECKBOT_LOG_DIR`, `SZECKBOT_HEALTH_FILE`, `SZECKBOT_RESTORE_PLAYERS` |
| **Web & API** | `DISCORD_CLIENT_ID`, `DISCORD_CLIENT_SECRET`, `SZECKBOT_PUBLIC_URL`, `SZECKBOT_PUBLIC_WS_URL`, `SZECKBOT_API_ENABLED`, `SZECKBOT_API_HOST`, `SZECKBOT_API_PORT`, `SZECKBOT_API_INTERNAL_URL`, `SZECKBOT_CORS_ORIGINS`, `SZECKBOT_PUBLIC_STATUS`, `MOCK_MODE` |
| **Audio & YouTube** | `SZECKBOT_AUDIO_BACKEND`, `SZECKBOT_DEFAULT_SEARCH_SOURCE`, `SZECKBOT_DISABLE_YOUTUBE`, `SZECKBOT_SPONSORBLOCK_ENABLED`, `SZECKBOT_COOKIES_FILE`, `SZECKBOT_YTDLP_COOKIES_FROM_BROWSER`, `SZECKBOT_POT_PROVIDER_URL`, `SZECKBOT_YOUTUBE_PO_TOKEN`, `SZECKBOT_PROXY_URL`, `SZECKBOT_YT_FALLBACK`, `SZECKBOT_YTDLP_AUTOUPDATE`, `SZECKBOT_YTDLP_UPDATE_INTERVAL_HOURS`, `SZECKBOT_DISK_CACHE_DIR`, `SZECKBOT_DISK_CACHE_MAX_MB` |
| **Lavalink** | `SZECKBOT_LAVALINK_NODES`, `LAVALINK_SERVER_PASSWORD`, `YT_CIPHER_PASSWORD`, `SZECKBOT_LAVALINK_CLIENT_NAME`, `SZECKBOT_LAVALINK_RESUME_TIMEOUT`, `SZECKBOT_LAVALINK_RETRY_AMOUNT`, `SZECKBOT_LAVALINK_SEARCH_PREFIX` |
| **Ops & Scaling** | `OTEL_EXPORTER_OTLP_ENDPOINT`, `SZECKBOT_ALERT_WEBHOOK_URL`, `SZECKBOT_WORKER_TOKENS`, `SZECKBOT_MAX_ORCHESTRA_BOTS`, `SZECKBOT_SHARDED`, `SZECKBOT_SHARD_COUNT`, `SZECKBOT_MESSAGE_CONTENT_INTENT`, `SZECKBOT_IMAGE_TAG` |
| **Integrations** | `SZECKBOT_LASTFM_API_KEY`, `SZECKBOT_LASTFM_API_SECRET`, `SPOTIFY_CLIENT_ID`, `SPOTIFY_CLIENT_SECRET`, `SPOTIFY_REDIRECT_URI`, `SZECKBOT_DJ_LLM_ENDPOINT`, `SZECKBOT_DJ_LLM_API_KEY`, `SZECKBOT_DJ_LLM_MODEL`, `SZECKBOT_MAX_PLAYLISTS_PER_USER`, `SZECKBOT_MAX_TRACKS_PER_PLAYLIST` |

</details>

<details>
<summary><b>Languages (Honest Review Status)</b></summary>

| Locale | Language | Review Status (`_meta.reviewed`) |
| :--- | :--- | :--- |
| `en` | English | ✅ Verified baseline (`true`) |
| `de`, `es`, `fr`, `pt-BR`, `tr`, `ja`, `ru` | German, Spanish, French, Portuguese (BR), Turkish, Japanese, Russian | 🟡 Machine-translated — native review welcome (`false`) |

Validated automatically by `scripts/validate_i18n.py` (placeholders, Markdown balance, key parity). See [`docs/i18n.md`](docs/i18n.md).

</details>

<details>
<summary><b>YouTube Datacenter / Anti-Bot Playbook</b></summary>

1. Keep `SZECKBOT_YTDLP_AUTOUPDATE=true` and Deno `>=2.3.0` on `PATH`.
2. Mount Netscape cookies read-only (`chmod 600`) via `SZECKBOT_COOKIES_FILE` (copied per extraction to a private `0600` temp file — never mutated). Use a throwaway account.
3. Optional `bgutil-ytdlp-pot-provider` sidecar via `SZECKBOT_POT_PROVIDER_URL`.
4. Optional sticky per-guild proxies via `SZECKBOT_PROXY_URL` (comma-separated, SSRF-validated).
5. Keep `SZECKBOT_YT_FALLBACK=true` for transparent fallback to SoundCloud / open sources.

See [`docs/youtube.md`](docs/youtube.md) for full details and warnings.

</details>

---

## Deploy Anywhere

Ready-to-import deployment assets live under [`deploy/`](deploy/):

| Platform | File |
| :--- | :--- |
| **Docker Compose (GHCR)** | [`docker-compose.yml`](docker-compose.yml) · [`deploy/quickstart.sh`](deploy/quickstart.sh) · [`deploy/quickstart.ps1`](deploy/quickstart.ps1) |
| **Pelican / Pterodactyl Egg** | [`deploy/pterodactyl-egg.json`](deploy/pterodactyl-egg.json) |
| **Unraid XML Template** | [`deploy/unraid-template.xml`](deploy/unraid-template.xml) |
| **Kubernetes Manifest** | [`deploy/kubernetes.yaml`](deploy/kubernetes.yaml) |
| **systemd Unit** | [`deploy/szeckbot.service`](deploy/szeckbot.service) |

---

## Troubleshooting & FAQ

- **Bot joins with no audio / silent voice:** Run `szeckbot check-config` and verify `davey` is `0.1.x` (`davey>=0.1.7,<0.2` pinned due to `discord.py` 2.7.x transition changes). Check `ffmpeg` + `libopus` and Stage suppression.
- **`OpeningWs` vs `UdpHandshaking` timeout:** `OpeningWs` indicates outbound TCP/WSS or DNS issues; `UdpHandshaking` indicates blocked outbound UDP (`50000–65535`) or container NAT issues.
- **Channel Obfuscation (Nov 16, 2026):** Ensure the bot has `View Channel`, `Connect`, and `Speak` on target voice channels. Inaccessible channels are skipped gracefully instead of crashing.
- **YouTube bot-check / 403:** See the YouTube Playbook above and [`docs/youtube.md`](docs/youtube.md).
- **Backup & Restore:** `szeckbot --backup ./backups/szeckbot.db.bak` and `szeckbot --restore ./backups/szeckbot.db.bak`.

---

## Documentation

| Guide | Contents |
| :--- | :--- |
| [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) | System design, concurrency, audio pipeline |
| [`docs/LIVE_VERIFICATION.md`](docs/LIVE_VERIFICATION.md) | 2-minute live-token proof checklist & GHCR tag verification |
| [`docs/deployment.md`](docs/deployment.md) | Multi-arch Docker/GHCR tags, compose profiles |
| [`docs/youtube.md`](docs/youtube.md) | Cookies, PO tokens, sticky proxies, auto-update |
| [`docs/persistence.md`](docs/persistence.md) | 24/7 rejoin, backoff, Channel Obfuscation guards |
| [`docs/i18n.md`](docs/i18n.md) | 8 JSON locales, validator, review status |
| [`docs/playlists.md`](docs/playlists.md) | Limits, import/export, WS sync |
| [`docs/RUNBOOK.md`](docs/RUNBOOK.md) | Operations, Lavalink, secret rotation, backups |
| [`docs/ACTIVITY_SETUP.md`](docs/ACTIVITY_SETUP.md) | OAuth2 & Activity URL mappings |
| [`docs/FILTER_MATRIX.md`](docs/FILTER_MATRIX.md) | 27 DSP presets & Lavalink mappings |
| [`docs/podcasts.md`](docs/podcasts.md) | Podcast RSS/Atom feeds, resume positions, limits |
| [`docs/listenbrainz.md`](docs/listenbrainz.md) | ListenBrainz token linking, listener-aware scrobbling |
| [`docs/weekly-recap.md`](docs/weekly-recap.md) | Opt-in weekly server recap schedule & privacy |
| [`FEATURE_MATRIX.md`](FEATURE_MATRIX.md) | Full parity & verification matrix |
| [`CHANGELOG.md`](CHANGELOG.md) | Release history |

---

## Security, Contributing & Credits

- **Security:** Report vulnerabilities privately via [`SECURITY.md`](SECURITY.md).
- **Support:** Need help? See [`SUPPORT.md`](SUPPORT.md).
- **Contributing:** Read [`CONTRIBUTING.md`](CONTRIBUTING.md), [`CODE_OF_CONDUCT.md`](CODE_OF_CONDUCT.md), [`GOVERNANCE.md`](GOVERNANCE.md), and [`ACCESSIBILITY.md`](ACCESSIBILITY.md).
- **Credits:** Built with gratitude to `discord.py`, `davey`, `yt-dlp`, `yt-dlp-ejs`, `bgutil-ytdlp-pot-provider`, FFmpeg, Deno, Next.js, Lavalink, and ideas inspired by open-source pioneers (`arif-banai/MusicBot`, `museofficial/muse`, `umutxyp/MusicBot`, `najuaircrack/ding`, `chenmmh/dcdj`, `kurodaze/musicart`, `ChocoMeow/Vocard`, `smakus/smakbot-discord-music-bot`, `Zenalghi/Rusty-Music-Bot`).
- **License:** [MIT License](LICENSE).

<p align="right"><a href="#top">↑ Back to top</a></p>
