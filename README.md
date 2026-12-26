<img width="1493" height="640" alt="Audio_mastering_studio_profile_b…_d139e09f" src="https://github.com/user-attachments/assets/267388cd-c249-4cf9-b4c3-aeb77807b306" />
# Szeckbot

A free, MIT-licensed, multi-server Discord music bot built in Python 3.12+ with `discord.py` + `davey` + `PyNaCl` (**DAVE E2EE**), `yt-dlp[default]` + **Deno**, **FFmpeg**, `aiohttp.web`, and **SQLite** (`WAL` mode), paired with a Next.js Companion Console and a first-class Discord Activity.

Every feature competitors lock behind paywalls or vote-walls ships 100% free, forever.

**Repository:** [https://github.com/e-1-s-4/szeckbot](https://github.com/e-1-s-4/szeckbot)

---

## Features

### Core Playback, Queues & Audio Engine
- **Multi-Guild & Multi-Bot Orchestra:** Independent per-guild players, async locks, **proactive stream-URL refresh** (90 seconds before expiry) with expiry recovery, loop states (`off`, `track`, `queue`), PCM volume (`0–200%`), **equal-power dual-deck FFmpeg crossfades**, opt-in **Lavalink v4.2+ / v4.3+** backend (`ffmpeg`, `lavalink`, or hybrid `auto`) with node draining and automatic session recovery, and Multi-Bot Orchestra support (`SZECKBOT_WORKER_TOKENS`) so Primary + Worker bots can play in separate voice channels simultaneously (`/instances`).
- **Playback Controls:** `/play`, `/playnext`, `/pause`, `/resume`, `/skip`, `/forceskip`, `/previous`, `/stop`, `/leave`, `/volume`, `/seek`, `/restart`, `/nowplaying`, `/session`, `/activity`, plus `Message → Apps → Add to Queue` context menu.
- **Advanced Queue Management (`/queue`):** `view`, `remove` (single or range `2-5`), `removeuser`, `move`, `swap`, `jump`, `search`, `shuffle`, `smartshuffle` (artist-spaced), `reverse`, `clear`, `dedupe`, `leavecleanup`, `snapshot-save`, `snapshot-load`, `export`, `import` (JSON), **Fair-Play Queue** interleaving, and per-user quotas.
- **Persistent Interactive Now-Playing Panel & Request Channel:** Rich embed or Components V2 card with dynamic album-art accent tint, custom **83-emoji** Application Emoji pack (81 PNGs + 2 animated GIFs — see [`docs/EMOJI_SYSTEM.md`](docs/EMOJI_SYSTEM.md)), progress bar (including live rose variant), artwork, requester, source badges, quick `-10s`/`+10s` seek, Sleep Timer, inline synced lyrics, `SessionRecapView` on stop/end, and grouped Effects picker exposing **all 27** filter presets across 4 tabs (with zero dropped presets).

### Broad Provider & Discovery Support
- **Playable Sources & Radio:** YouTube, SoundCloud, Bandcamp, Vimeo, Mixcloud, Twitch streams, curated SomaFM & custom live internet radio (`/radio <station>`), SSRF-safe direct HTTP/HTTPS audio URLs, and Discord audio attachments.
- **Metadata-Only Resolvers:** Spotify, Apple Music, Deezer, Tidal, Amazon Music, Qobuz, and JioSaavn links are resolved strictly from public metadata and matched to playable open sources via scored candidate ranking. For your own Spotify playlists, optional self-hosted OAuth linking (`/spotify link|playlists|play`) reads playlist metadata only and matches each track to open sources — Spotify audio is never downloaded or streamed.
- **Last.fm & Per-Server Profile:** `/lastfm link|status|unlink` stores an encrypted Last.fm session key for Now Playing updates and eligible scrobbles; `/setup botprofile` customizes the bot nickname, avatar, banner, and bio per server.
- **Localization:** Per-user and per-guild locale selection across 5 locales (`en`, `es`, `pt-BR`, `fr`, `de`) covering core playback, queue, filter, favorites, setup, and onboarding responses.
- **Natural-Language Smart DJ & Skip-Aware Autoplay:** `/dj <prompt>` builds tailored multi-track mixes deterministically (or optionally enhanced via `SZECKBOT_DJ_LLM_ENDPOINT`), while Autoplay downweights early-skipped artists and tracks (`SkipSignalRepository`).
- **Synced Lyrics & DSP Filters:** Official LRCLIB `/lyrics` with saved per-user sync offsets, 27 real-time FFmpeg `/filter` presets (`off`, `bassboost`, `bassboost_high`, `nightcore`, `vaporwave`, `daycore`, `chipmunk`, `8d`, `tremolo`, `vibrato`, `party`, `karaoke`, `treble`, `soft`, `slowed_reverb`, `loudnorm`, `vocal_boost`, `compressor`, `wide`, `mono`, `echo`, `lofi`, `electronic`, `pop`, `rock`, `jazz`, `classical`), 10-band EQ (`/filter eq`), and `/filter custom`, with NaN/Inf input sanitization, `alimiter` safety limiting on heavy boosts, and ISO 1/3-octave Lavalink 15-band equalizer mapping (`EQ_TO_LAVALINK_BAND`).

### Social, Moderation & Internationalization
- **Social & Games:** Personal & guild Wrapped image cards (`/wrapped`), server playtime leaderboards (`/leaderboard`), Guess the Song trivia (`/quiz`), built-in FFmpeg synth soundboard cues (`/soundboard`), collaborative share codes (`/playlist share|join`), and analytics opt-out (`/privacy`).
- **Moderation & Governance:** Per-guild source allow/blocklists (`/settings sources`), word/phrase blocklist (`/settings blocklist`), allowed text-channel enforcement (`/settings command_channels`), and optional Discord audit-log channel (`/settings audit_channel`).
- **5-Locale UI & Responses:** `en`, `es`, `pt-BR`, `fr`, `de` selectable per server (`/settings language`) and in the Companion Console / Activity header.

### Companion Web Console & Discord Activity (Next.js)
- **Live Web Player (`/`):** Discord OAuth2 sign-in with CSRF protection and RBAC parity (including same-voice-channel checks for listener vote-skips and queue upvoting), real-time WebSocket state updates, live **queue voting** to bubble popular tracks up, drag-and-drop queue reordering (with filtered-queue drag guard), inline **Clear** confirmation, one-click queue **Reverse**, **Smart DJ mood chips**, smooth commit-on-release volume control, persistent mini-player bar with artwork/progress/mute on secondary tabs, decimal crossfade stepping (`0.5s`), guild settings editor, and Orchestra bot switcher.
- **Wrapped & Stats Tab:** Real SQLite-backed personal and server listening summaries (`GET /api/guilds/{guild_id}/stats`) with time-window filtering (`7d`, `30d`, `90d`, `1y`, `all`), top tracks/artists charts, Top Listeners, and Music Trivia leaderboards.
- **Discord Activity (`/activity`):** Embedded App SDK launch inside Discord Voice channels featuring live Canvas **Web Audio FFT spectrum visualization** (`AnalyserNode` for browser-playable streams, with seamless fallback to live backend RMS/peak audio levels), collaborative queue with **live voting**, search filter, drop-target drag-and-drop reordering, inline clear confirmation, global keyboard shortcuts (`Space`, `←`/`→`, `M`), one-click **Smart DJ mood chips**, search provider selector (`youtube`, `soundcloud`, `bandcamp`, `radio`), synced karaoke lyrics, live emoji bursts, real-time Music Trivia updates, fallback state polling if the WebSocket drops, all built-in filter presets, and browser `<audio>` listen-along strictly gated to open `browserPlayable` sources (`radio`, `direct`, `attachment`).
- **Filter Studio, Command Explorer & Live Telemetry:** Real-time FFmpeg `-af` filtergraph generator, searchable command catalog, runtime/DB diagnostics (`/api/status`), and authenticated **Live Audio & Lavalink Health** metrics (buffer cushion, underruns, PCM frames, RMS/peak levels, provider cooldowns, and per-node ping, players, frame deficit/nulled, CPU/RAM, draining state, and SponsorBlock/LavaSrc plugin flags).

### Hardening & Reliability
- **Network & Redirect Safety:** Verified host/IP resolution on stream and radio redirects, rate-limited stream proxying, and explicit transient error handling across providers.
- **Moderation & Quota Consistency:** Text-channel allowlists, source allow/blocklists, phrase blocklists, and per-user queue limits are enforced consistently across playback, playlist loading, queue snapshots, soundboard cues, and the Web API.
- **Strict Numeric & WebSocket Validation:** API and filter parameters validate finite numeric ranges; WebSocket subscriptions authorize before mutating state and clamp Orchestra bot indices cleanly.
- **Resilient Lavalink & Docker Isolation:** Dedicated `lavalink/application.docker.yml` isolates Compose `remoteCipher` (`yt-cipher:8001` with `YT_CIPHER_PASSWORD` and explicit `:deno` runtime tag) from standalone host `lavalink/application.yml`, while runtime clients use stability-tuned frame buffering (`nonAllocatingFrameBuffer: false`, `800 ms` buffer), node draining, plugin feature detection, guarded voice-update dispatch, and automatic reconnect on HTTP `404` missing-session errors.
- **Playback Lifecycle & Packaging Parity:** Consistent `SessionRecapView` snapshots and state resets on stop, sleep-timer, and inactivity disconnects; non-chaining dual-deck crossfades with FFmpeg `returncode`/`stderr_summary` crash diagnostics; paused channel moves without redundant FFmpeg spawns; smooth ducking release after interrupted attack; per-guild lock cleanup on guild removal; **-10s/+10s** seek parity between Components V2 and classic fallback views (plus same-voice guard on shared-card lyrics toggles and in-place `MoreMenuView` favorite refresh); and bundled `assets/` packaging in Docker with multi-root emoji asset lookup.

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
   - Enable **Message Content Intent** *only* if you use `/settings request-channel` message-to-queue, **and** set `SZECKBOT_MESSAGE_CONTENT_INTENT=true` in `.env` (the bot refuses to configure request channels while this is off and tells you how to enable it).
   - *(Server Members Intent is NOT needed and NOT used.)*
3. Under **OAuth2 → URL Generator**, select `bot` and `applications.commands` with `View Channels`, `Send Messages`, `Embed Links`, `Read Message History`, `Manage Messages`, `Connect`, `Speak`, `Use Voice Activity`.
4. To enable the Companion Console & Discord Activity, configure **OAuth2 Redirects** (`<PUBLIC_URL>/api/bot/auth/callback`) and **Activities URL Mappings** — see [`docs/ACTIVITY_SETUP.md`](docs/ACTIVITY_SETUP.md).
5. *(Optional)* For self-hosted Last.fm linking/scrobbling, create a Last.fm API account and set `SZECKBOT_LASTFM_API_KEY` + `SZECKBOT_LASTFM_API_SECRET`.
6. *(Optional)* For own-Spotify playlist browsing, register a Spotify developer app (see [Optional Spotify Linking](#optional-self-hosted-spotify-linking-metadata-only)) and add **exactly** `<PUBLIC_URL>/api/bot/auth/spotify/callback` to its Redirect URIs (use `127.0.0.1` instead of `localhost` for local instances).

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
| `SZECKBOT_USER_AGENT` | No | `Szeckbot/2.5.1 (...)` | `User-Agent` sent to LRCLIB and metadata endpoints |
| `SZECKBOT_SPONSORBLOCK_ENABLED` | No | `true` | Global toggle for SponsorBlock lookups |
| `SZECKBOT_SHARDED` / `SZECKBOT_SHARD_COUNT` | No | `false` / — | Enable `AutoShardedBot` for 2,000+ guilds |
| `SZECKBOT_API_ENABLED` | No | `true` | Enable embedded `aiohttp.web` REST + WebSocket API |
| `SZECKBOT_API_HOST` / `SZECKBOT_API_PORT` | No | `127.0.0.1` / `8765` | Bind host & port for bot API/WS |
| `DISCORD_CLIENT_ID` / `DISCORD_CLIENT_SECRET` | For Web/Activity | — | Discord OAuth2 client credentials |
| `SZECKBOT_SESSION_SECRET` | Recommended | Ephemeral | Secret key signing OAuth session cookies |
| `SZECKBOT_PUBLIC_URL` / `SZECKBOT_PUBLIC_WS_URL` | For Web/Activity | `http://localhost:3000` | Public console origin and optional `wss://` endpoint |
| `SZECKBOT_API_INTERNAL_URL` | For Next.js | `http://127.0.0.1:8765` | Server-side Next.js proxy target to Python API |
| `SZECKBOT_CORS_ORIGINS` | No | — | Extra allowed CORS origins for `/api/bot/*` |
| `SZECKBOT_PUBLIC_STATUS` | No | `false` | Opt-in public exposure of extended status details on `/api/status` |
| `SZECKBOT_MESSAGE_CONTENT_INTENT` | No | `false` | Must be `true` (and enabled in the Discord Developer Portal) to use request-channel message-to-queue |
| `SZECKBOT_LASTFM_API_KEY` / `SZECKBOT_LASTFM_API_SECRET` | Optional | — | Last.fm API credentials for `/lastfm link|status|unlink` Now Playing updates and scrobbling |
| `SPOTIFY_CLIENT_ID` / `SPOTIFY_CLIENT_SECRET` | Optional | — | Spotify developer app credentials for optional own-playlist metadata linking |
| `SPOTIFY_REDIRECT_URI` | Optional | `<PUBLIC_URL>/api/bot/auth/spotify/callback` | Exact Spotify OAuth redirect URI; `localhost` is rewritten to `127.0.0.1` for local defaults |
| `SZECKBOT_DISK_CACHE_DIR` / `SZECKBOT_DISK_CACHE_MAX_MB` | Optional | — / `256` | Optional disk audio cache directory/limit (currently caches `/tts` WAV output; stream cache not enabled) |
| `SZECKBOT_MAX_CONCURRENT_EXTRACTIONS` | No | `4` | Max concurrent `yt-dlp` extractions (`1–16`) |
| `SZECKBOT_MAX_CONCURRENT_FFMPEG` | No | `32` | Max concurrent FFmpeg processes (`1–256`) |
| `SZECKBOT_DEFAULT_SEARCH_SOURCE` | No | `youtube` | Default search provider (`youtube` or `soundcloud`) |
| `SZECKBOT_DISABLE_YOUTUBE` | No | `false` | Disable YouTube globally across search, autoplay, metadata matching & UI (falls back to SoundCloud) |
| `SZECKBOT_YTDLP_COOKIES_FILE` / `COOKIES_FROM_BROWSER` | No | — | Optional cookie file or browser profile for `yt-dlp` |
| `SZECKBOT_YTDLP_HEALTH_PROBE` | No | `false` | Enable optional startup `yt-dlp` extraction health probe |
| `SZECKBOT_DJ_LLM_ENDPOINT` / `API_KEY` / `MODEL` | No | — | Optional OpenAI-compatible JSON endpoint for `/dj` prompt enhancement |
| `SZECKBOT_AUDIO_BACKEND` | No | `ffmpeg` | Audio backend: `ffmpeg`, `lavalink`, or hybrid `auto` (Compose defaults to `auto`) |
| `SZECKBOT_LAVALINK_NODES` | No | — | Comma-separated Lavalink v4.2+ node URIs (`http://host:2333:password`) or JSON array |
| `SZECKBOT_LAVALINK_CLIENT_NAME` | No | — | Optional custom `Client-Name` header sent to Lavalink |
| `SZECKBOT_LAVALINK_RESUME_TIMEOUT` | No | `60` | Lavalink session resume timeout in seconds (`0–3600`) |
| `SZECKBOT_LAVALINK_RETRY_AMOUNT` | No | `3` | Retry count for transient Lavalink requests (`1–10`) |
| `SZECKBOT_LAVALINK_SEARCH_PREFIX` | No | `ytsearch:` | Default Lavalink search identifier prefix |
| `LAVALINK_SERVER_PASSWORD` | For Docker Lavalink profile | — | Required non-empty password that is **not** the old insecure default; validated by `lavalink/entrypoint.sh` before the node starts |
| `YT_CIPHER_PASSWORD` | For Docker Lavalink profile | — | Required non-empty, non-default shared token between Compose `lavalink` (`remoteCipher`) and `yt-cipher` (`API_TOKEN`) |
| `SZECKBOT_ALERT_WEBHOOK_URL` | No | — | Optional Discord webhook URL for circuit-breaker and node-failover alerts |
| `SZECKBOT_AUTO_SYNC_EMOJIS` | No | `true` | Auto-upload missing custom Application Emojis on bot startup (or use `scripts/sync_emojis.py`) |
| `SZECKBOT_ASSETS_DIR` | No | Auto-detected | Optional override path containing `emojis/manifest.json` (defaults to repo root or working directory `assets/`) |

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
- **Zero-setup default:** the default Compose service starts with the built-in FFmpeg backend and needs no Lavalink settings or secrets. You can run `/play` as soon as the bot joins your server; optional Lavalink is opt-in below.
- The bot's first `/start` panel checks text/voice permissions, DJ role, 24/7, idle fallback, and enabled sources, and offers curated one-click radio starters.

#### Optional Lavalink v4.3 + `yt-cipher` Profile
```bash
# Set LAVALINK_SERVER_PASSWORD and YT_CIPHER_PASSWORD in .env, plus:
#   SZECKBOT_AUDIO_BACKEND=lavalink   # or auto for hybrid Lavalink + FFmpeg DSP
#   SZECKBOT_LAVALINK_NODES=http://lavalink:2333:<your-LAVALINK_SERVER_PASSWORD>
docker compose --profile lavalink up -d --build
```
- Compose mounts `lavalink/application.docker.yml` (with `remoteCipher` pointing at `http://yt-cipher:8001`, `nonAllocatingFrameBuffer: false`, and `bufferDurationMs: 800` for jitter-free playback). For a standalone host Lavalink server without `yt-cipher`, use `lavalink/application.yml` instead.
- `yt-cipher` uses the explicit `ghcr.io/kikkia/yt-cipher:deno` runtime tag (no semver tags are published upstream). For strict immutability in production, pin its digest via:
  ```bash
  docker pull ghcr.io/kikkia/yt-cipher:deno && docker inspect --format='{{index .RepoDigests 0}}' ghcr.io/kikkia/yt-cipher:deno
  ```
- See [`docs/RUNBOOK.md`](docs/RUNBOOK.md) for operations, node draining, and troubleshooting.

### Optional Self-Hosted Spotify Linking (Metadata-Only)

Spotify's 2026 developer rules are restrictive: registering a developer app requires an active **Spotify Premium** account, development-mode apps are limited to **5 test users**, and extending access requires an approved extended-quota app. Szeckbot therefore treats this as an **optional self-hosted integration** for your own playlists; normal `/play` metadata links continue to work without any Spotify credentials.

1. Create an app in the [Spotify Developer Dashboard](https://developer.spotify.com/dashboard) using your own account.
2. Add `<PUBLIC_URL>/api/bot/auth/spotify/callback` as an exact Redirect URI (for local use, `http://127.0.0.1:3000/api/bot/auth/spotify/callback`; Spotify rejects `localhost`).
3. Set `SPOTIFY_CLIENT_ID`, `SPOTIFY_CLIENT_SECRET`, and optionally `SPOTIFY_REDIRECT_URI` (defaults from `SZECKBOT_PUBLIC_URL`) plus a strong `SZECKBOT_SESSION_SECRET` in `.env`, then restart.
4. In Discord run `/spotify link`, authorize only your own account, then use `/spotify playlists` or `/spotify play playlist:<name or ID>` to queue metadata-matched open tracks. `/spotify unlink` deletes your encrypted tokens.

Szeckbot only reads playlist metadata through Spotify's Web API (`playlist-read-private`, `playlist-read-collaborative`) and never downloads, records, or streams Spotify audio. Tokens are encrypted at rest with PyNaCl SecretBox and included in `/privacy export|delete`.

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
| `/lastfm link\|status\|unlink` | Link Last.fm with encrypted session-key storage for Now Playing updates and scrobbling |
| `/spotify link\|status\|unlink\|playlists\|play` | Optional own-Spotify playlist metadata browsing and queueing (self-hosted OAuth app required) |
| `/setup idlefallback\|controls\|tts\|botprofile` | Idle fallback, custom Now-Playing buttons, optional TTS, and per-server bot nickname/avatar/banner/bio |
| `/instances` | Inspect Multi-Bot Orchestra status and voice assignments |
| `/lavalink status\|nodes\|drain\|migrate\|reconnect\|clearcooldown` | Inspect Lavalink pool health; bot owner can drain, migrate, reconnect nodes, or clear cooldowns |
| `/settings view\|dj_role\|request-channel\|default_volume\|max_queue_size\|max_track_duration\|autoplay_mode\|crossfade\|user_queue_limit\|dj_only_queue\|sources\|blocklist\|command_channels\|audit_channel\|soundboard\|language\|...` | Server configuration, moderation policies, audit log, and locale (Manage Server) |
| `/stats bot\|server\|me` / `/help` / `/about` / `/ping` / `/diagnostics` | Runtime telemetry, uptime, and preflight diagnostics |

---

## Contributing & License

Pull requests are welcome. Run `python3 scripts/check_sync.py`, `python3 scripts/generate_command_registry.py --check`, `python3 -m unittest tests/test_audio_backend.py tests/test_enhancements_unittest.py tests/test_audit_regressions_unittest.py tests/test_queue_voting_unittest.py`, `.venv/bin/ruff format --check src tests`, `.venv/bin/ruff check src tests`, `.venv/bin/mypy src/szeckbot`, `.venv/bin/pytest`, `npx tsc --noEmit`, `npm test`, and `npm run lint && npm run build` before opening a PR.  
Licensed under the MIT License — see [LICENSE](LICENSE).
