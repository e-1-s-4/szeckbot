# Szeckbot Architecture (`docs/ARCHITECTURE.md`)

## System Topology

```text
Discord Gateway & Voice (DAVE E2EE: discord.py + davey + PyNaCl)
  ├── Primary Szeckbot (DiscordBot in src/szeckbot/bot.py)
  └── Worker Bots 1..N (OrchestraCoordinator in src/szeckbot/orchestra.py)
        │
        ├── Cogs (src/szeckbot/cogs/)
        │     ├── playback.py   (/play, /playnext, /pause, /skip, /seek, /stop, Add to Queue menu)
        │     ├── queue.py      (/queue view/remove/move/shuffle/smartshuffle/snapshot/import/export)
        │     ├── playlists.py  (/playlist create/share/join/vote/import, /favorites, /history)
        │     ├── discovery.py  (/search, /discover, /radio, /dj, /lyrics, /filter)
        │     ├── social.py     (/wrapped, /leaderboard, /quiz, /soundboard, /privacy)
        │     ├── settings.py   (/settings view/sources/blocklist/command_channels/audit_channel/language)
        │     └── utility.py    (/help, /about, /ping, /diagnostics, /stats, /instances, /activity)
        │
        ├── Audio Engine (src/szeckbot/audio/)
        │     ├── backend.py    (AudioBackend protocol, FFmpegAudioBackend, Lavalink filter mapping & node pool spec)
        │     ├── manager.py    (PlayerManager & GuildPlayerRegistry + Orchestra routing)
        │     ├── player.py     (GuildPlayer state machine, per-guild asyncio.Lock, pre-resolve, recovery)
        │     ├── queue.py      (GuildQueue, Fair-Play interleaving, loop modes, history stack)
        │     ├── ffmpeg.py     (FFmpegPipelineSpec, Opus passthrough check, stderr ring buffer, synth soundboard)
        │     ├── voice_status.py (Rate-limited deduplicated voice channel status controller)
        │     ├── ducking.py    (Hysteresis-protected voice ducking controller)
        │     └── filters.py    (27 presets, 10-band EQ, validation against filter injection)
        │
        ├── Providers & Smart DJ (src/szeckbot/providers/)
        │     ├── registry.py   (ProviderRegistry & guild allow/blocklist enforcement)
        │     ├── resolver.py   (Unified URL/search routing + scored candidate matching)
        │     ├── ytdlp_provider.py (Semaphore-bounded isolated yt-dlp + Deno extraction + TTL cache)
        │     ├── metadata_resolver.py (Spotify/Apple/Deezer/Tidal public metadata-only resolvers)
        │     ├── radio_provider.py    (SomaFM & live internet radio catalog)
        │     ├── direct_provider.py   (SSRF-validated HTTP audio & Discord attachments)
        │     ├── lyrics.py     (LRCLIB official API with caching & backoff)
        │     ├── sponsorblock.py (Fail-open SponsorBlock segment skip scheduler)
        │     └── smart_dj.py   (Deterministic + optional SSRF-guarded LLM prompt planner)
        │
        ├── Security, Moderation & i18n
        │     ├── security/ssrf.py       (IPv4/IPv6 private-range, DNS rebinding, redirect validator)
        │     ├── security/moderation.py (Allowed text channels, word blocklist, audit log emitter)
        │     ├── security/ratelimit.py  (Per-user action cooldowns)
        │     ├── security/redaction.py  (Token/secret scrubbing log filter)
        │     └── i18n/__init__.py       (5-locale translations: en, es, pt-BR, fr, de)
        │
        ├── Persistence (src/szeckbot/db/)
        │     ├── database.py     (aiosqlite WAL connection, foreign keys, busy_timeout, health_stats)
        │     ├── schema.py       (Single canonical normalized SQLite schema with CHECK constraints)
        │     └── repositories.py (Settings, Playlists, Favorites, History, SkipSignals, QueueSnapshots, Presets)
        │
        └── Embedded Web & Activity Server (src/szeckbot/web/)
              ├── auth.py   (Discord OAuth2 + Activity token exchange, HMAC cookies, CSRF, RBAC)
              ├── routes.py (REST endpoints for player, queue, filters, playlists, radio, settings, stream)
              ├── ws.py     (WebSocket hub broadcasting state_update, emoji reactions, quiz updates)
              └── server.py (aiohttp.web lifecycle tied to bot boot & shutdown)

Next.js 15 Frontend (app/ + components/ + lib/)
  ├── /          (Companion Console: Live Player, Filter Studio, Runtime & DB telemetry, Commands, Deployment)
  ├── /activity  (Discord Embedded App SDK Activity UI + Canvas visualizer + synced lyrics + listen-along)
  └── /api/bot/* (Next.js server-side proxy forwarding to SZECKBOT_API_INTERNAL_URL)
```

## Key Invariants
1. **Event-Loop Responsiveness:** Extraction, image rendering (`Wrapped` PNG cards via Pillow), and compression run inside `src/szeckbot/executors.py` (`ThreadPoolExecutor` / `ProcessPoolExecutor`).
2. **Audio & Voice Safety:** `GuildPlayer` mutations execute strictly under per-guild `asyncio.Lock` with explicit state machine transitions (`IDLE -> LOADING -> PLAYING <-> PAUSED -> STOPPING -> IDLE`).
3. **RBAC Parity:** Discord slash commands, persistent view buttons, request-channel messages, Web Console routes, and Activity WebSocket/REST endpoints enforce the exact same requester / DJ / Manage Server checks.
