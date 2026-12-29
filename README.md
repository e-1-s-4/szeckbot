<p align="center">
  <img src="docs/assets/szeckbot-vinyl-emblem.jpg" alt="Szeckbot logo" width="112" height="112" />
</p>

<h1 align="center">Szeckbot</h1>

<p align="center">
  Self-hosted, MIT-licensed Discord music bot with DAVE E2EE voice, real-time FFmpeg filters, synced lyrics, and a bundled web console.
</p>

<p align="center">
  <a href="https://github.com/e-1-s-4/szeckbot/actions/workflows/ci.yml"><img alt="CI" src="https://github.com/e-1-s-4/szeckbot/actions/workflows/ci.yml/badge.svg" /></a>
  <a href="https://github.com/e-1-s-4/szeckbot/releases"><img alt="Release" src="https://img.shields.io/github/v/release/e-1-s-4/szeckbot" /></a>
  <a href="https://github.com/e-1-s-4/szeckbot/pkgs/container/szeckbot"><img alt="Container" src="https://img.shields.io/badge/ghcr.io-amd64%20%7C%20arm64-blue" /></a>
  <img alt="Python" src="https://img.shields.io/badge/python-3.12%E2%80%933.14-3776AB" />
  <a href="LICENSE"><img alt="License" src="https://img.shields.io/badge/license-MIT-green" /></a>
</p>

<p align="center">
  <img src="docs/assets/szeckbot-studio-hero.jpg" alt="Szeckbot studio artwork" width="760" />
</p>

## What works today

- **Voice & playback (`LOCALLY-VERIFIED` FFmpeg pipeline / `UNVERIFIED` live Discord):** FFmpeg + `libopus` + `davey>=0.1.7,<0.2` (pinned against [Rapptz/discord.py#10548](https://github.com/Rapptz/discord.py/issues/10548)), plus optional Lavalink v4.3+ backend.
- **Bundled Web Console & Discord Activity:** Next.js console (`/`) and Activity (`/activity`) built into the Docker image and supervised alongside the Python API (`:3000` web, `:8765` API, localhost-bound by default in Compose).
- **Real-time DSP & EQ:** 27 synced filter presets, custom speed/pitch/bass/treble, 10-band EQ, loudness normalization, and crossfade (`docs/FILTER_MATRIX.md`).
- **Local track disk cache (`TEST-ONLY` / `LOCALLY-VERIFIED`):** Size-capped, play-count-weighted LRU cache with SHA-256 integrity checks and corruption eviction when `SZECKBOT_DISK_CACHE_DIR` is set (live streams are never cached).
- **Discovery & lyrics:** LRCLIB synced lyrics, SponsorBlock segment skipping, radio streams, Music Trivia (`/quiz`), playlists with import/export/share codes, favorites, history, and `/wrapped` cards.
- **Metadata-only integrations:** Spotify, Apple Music, Deezer, Tidal, Qobuz, and JioSaavn links resolve metadata only (no DRM circumvention). Optional self-hosted Spotify and Last.fm linking encrypts tokens with `SZECKBOT_SESSION_SECRET`.
- **Voice ducking note:** `VoiceDuckingController` is wired into `GuildPlayer.notify_speakers()`, but automatic speaker detection requires a DAVE-capable voice-receive backend not shipped in stock `discord.py` 2.7.1.

> **Verification labels:** No live Discord token or Docker daemon was present during this audit. Live Discord voice, DAVE transitions, OAuth callbacks, and container publishing require your verification checklist in [`docs/LIVE_VERIFICATION.md`](docs/LIVE_VERIFICATION.md).

## Quick start (Docker Compose)

1. Download the quick-start launcher into an empty directory and create `.env`:

```bash
curl -fsSLO https://raw.githubusercontent.com/e-1-s-4/szeckbot/main/deploy/quickstart.sh
chmod +x quickstart.sh
./quickstart.sh
```

2. Edit `.env` and set `DISCORD_TOKEN` (and a random `SZECKBOT_SESSION_SECRET`).
3. Start Szeckbot (add `--lavalink` to also download `lavalink/` configs and start Lavalink v4.3 + `yt-cipher`):

```bash
./quickstart.sh
```

- **Web Console:** `http://127.0.0.1:3000`
- **API Health:** `http://127.0.0.1:8765/api/health`
- **Config & token check:** `docker compose exec szeckbot szeckbot check-config` (pass `--offline` in CI)

> **Security default:** `docker-compose.yml` binds ports `3000` and `8765` to `127.0.0.1`. To expose them on your LAN or reverse proxy, set `SZECKBOT_WEB_BIND` / `SZECKBOT_API_BIND` in `.env`. See [`docs/deployment.md`](docs/deployment.md) for Unraid, Pterodactyl, Kubernetes, and reverse proxy setup.

## Local development

```bash
# Python backend (3.12-3.14, FFmpeg, libopus)
python3.12 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
szeckbot check-config --offline

# Web console (Node.js 22+)
npm ci
npm run dev:mock   # opt-in mock UI (blocked in NODE_ENV=production)
```

## Core commands

| Command | Action |
| --- | --- |
| `/play <query or url>` | Queue tracks, playlists, radio streams, or audio attachments |
| `/pause` · `/resume` · `/skip` · `/previous` · `/stop` | Transport controls (with vote-skip support) |
| `/queue view` · `shuffle` · `sort` · `moveuser` · `undo` | Queue management, sorting, snapshots, and 10-step undo |
| `/filter preset` · `eq` · `custom` | Apply any of 27 audio presets or a 10-band EQ |
| `/lyrics` · `/chapters` · `/radio` · `/dj` | Synced LRCLIB lyrics, chapters, radio, and discovery |
| `/playlist create` · `play` · `import` · `export` · `share` | Persistent SQLite playlists with share codes |
| `/settings view` · `/setup botprofile` · `/help` | Server roles, limits, language (8 locales), and setup |

Full command matrix: [`FEATURE_MATRIX.md`](FEATURE_MATRIX.md) · Competitor comparison: [`docs/COMPARISON.md`](docs/COMPARISON.md).

## Documentation & troubleshooting

- **Deployment & env reference:** [`docs/deployment.md`](docs/deployment.md) · [`.env.example`](.env.example)
- **Architecture & operations:** [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) · [`docs/RUNBOOK.md`](docs/RUNBOOK.md) · [`docs/persistence.md`](docs/persistence.md)
- **Discord Activity & YouTube resilience:** [`docs/ACTIVITY_SETUP.md`](docs/ACTIVITY_SETUP.md) · [`docs/youtube.md`](docs/youtube.md)
- **Live verification & open items:** [`PROGRESS.md`](PROGRESS.md) · [`docs/LIVE_VERIFICATION.md`](docs/LIVE_VERIFICATION.md) · [`docs/MANUAL_TEST_PLAN.md`](docs/MANUAL_TEST_PLAN.md)
- **Filter presets (27):** `off`, `bassboost`, `bassboost high`, `nightcore`, `vaporwave`, `daycore`, `chipmunk`, `8d`, `tremolo`, `vibrato`, `party`, `karaoke`, `treble`, `soft`, `slowed reverb`, `loudnorm`, `vocal boost`, `compressor`, `wide`, `mono`, `echo`, `lofi`, `electronic`, `pop`, `rock`, `jazz`, `classical`.
- **Contributing & security:** [`CONTRIBUTING.md`](CONTRIBUTING.md) · [`SECURITY.md`](SECURITY.md) · [`SUPPORT.md`](SUPPORT.md) · [`GOVERNANCE.md`](GOVERNANCE.md) · [`ACCESSIBILITY.md`](ACCESSIBILITY.md)

## License

Released under the [MIT License](LICENSE).
