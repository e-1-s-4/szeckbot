# Szeckbot Competitive & Reference Analysis

**Research Date:** December 2026  
**Scope:** Open-source reference repositories, public Discord music bots, and current Discord/audio platform requirements.

---

## 1. Open-Source Reference Repositories

| Project | Stack | Key Strength | Lessons Applied to Szeckbot | What Not to Copy |
| --- | --- | --- | --- | --- |
| **[keshon/melodix](https://github.com/keshon/melodix)** | Go, single binary | Extreme streaming resilience, reconnect discipline, direct Opus forwarding when DSP is disabled | Deterministic reconnect/backoff loops, explicit worker recovery, avoiding unnecessary re-encoding | Stripping volume/filters/dashboard/DB — Szeckbot intentionally supports DSP, playlists, Activity, and Companion Console |
| **[museofficial/muse](https://github.com/museofficial/muse)** | TypeScript, Node.js, Docker | Clean "no-nonsense" UX, seamless Spotify/album metadata conversion, seeking, volume normalization, audio ducking, saved queries, live streams | Fast metadata-to-playable matching, loudness normalization (`loudnorm`), clean seek/queue flows, frictionless controls | Removing democratic vote-skip — Szeckbot makes vote-skip configurable per server instead of hardcoded |
| **[ChocoMeow/Vocard](https://github.com/ChocoMeow/Vocard)** | Python, Lavalink, optional web dashboard | Rich customizable player UI, inline autocomplete with durations, granular playlist permissions, EQ/effects, lyrics | Persistent player UX, rich filter presets, optional Lavalink backend, clean web companion control | Mandatory Lavalink dependency — Szeckbot retains FFmpeg-first zero-infra startup with opt-in Lavalink |
| **Marton252/MusicBot, Bassbot, discordpy-music, Stoner, discord-music-dashboard** | Python / TypeScript community projects | Classic slash command layouts, guild-scoped queues, dashboard REST/WS separation | Strict backend-authoritative player state, centralized cog/service separation, synchronized TS/Python contracts | Scattered per-command player mutations, unbounded in-memory caches, hardcoded secrets or missing CSRF |

---

## 2. Commercial & Public Discord Music Bot Landscape (2026 Verified Status)

| Bot | Status (2026) | Notable Capabilities | Szeckbot Differentiation |
| --- | --- | --- | --- |
| **Rythm** | Active (re-launched as Discord Activity / app experience after 2021 shutdown) | Synchronized group listening inside Voice via Discord Activities | Szeckbot delivers both full Discord Voice E2EE playback AND a first-class Discord Activity (`/activity`) free and self-hosted |
| **Hydra** | Non-functional for music (removed music in 2023; utility/moderation only) | Legacy request-channel UX popularized persistent embeds | Szeckbot keeps the persistent request-channel and Now Playing card UX alive with modern Components V2 |
| **Jockie Music** | Active | Multi-instance playback across simultaneous voice channels, wide link support | Szeckbot provides built-in Multi-Bot Orchestra (`SZECKBOT_WORKER_TOKENS` + `/instances`) with single-command coordination |
| **FredBoat** | Mostly retired as public bot; open-source self-hosting remains | Minimalist interface, SoundCloud/Bandcamp/direct URL support | Szeckbot ships complete self-hosted Docker + preflight tooling with richer discovery and DSP |
| **Chip** | Active | Stable uptime, web dashboard, 24/7 mode, audio filters (higher tiers gated) | Every Szeckbot feature (27 DSP presets, 10-band EQ, crossfade, Activity, Smart DJ, multi-bot) ships free under MIT |

---

## 3. Current Platform & API Requirements (2026)

1. **DAVE End-to-End Encryption (Mandatory):**  
   Discord requires DAVE (Discord Audio & Video End-to-End Encryption) across voice channels. Python bots must run `discord.py >= 2.7.1` with `davey` and `PyNaCl` installed so voice handshakes and frame encryption succeed.
2. **yt-dlp External JS Runtime (Deno >= 2.3.0):**  
   YouTube signature/JS challenge extraction requires an external JS runtime (`yt-dlp[default]` + Deno sandbox). Without it, high-quality audio extraction degrades or fails.
3. **Discord Components V2 (`discord.ui.LayoutView`):**  
   `discord.py 2.7+` supports `LayoutView`, `Container`, `Section`, `TextDisplay`, `Separator`, `Thumbnail`, `MediaGallery`, and `ActionRow`. Note API constraints:
   - Mutually exclusive with legacy `content`, `embeds`, `polls`, and `stickers` on the same message.
   - Maximum **40 total components** per message (including nested children).
   - Maximum **4,000 total characters** across `TextDisplay` components.
   - Modal Select menus support up to **25 options** (`EffectsModal`).
4. **Discord Activities (Embedded App SDK):**  
   Requires `frame-ancestors https://discord.com https://*.discordsays.com 'self'` CSP, server-side OAuth code exchange, and Bearer-token session auth inside sandboxed iframes. Browser `<audio>` listen-along in `/activity` must remain strictly restricted to open, browser-playable sources (`radio`, `direct`, `attachment`).

---

## 4. Features Worth Prioritizing vs. Skipping

### Prioritized
- **Deterministic worker recovery** (inspired by Melodix): exponential backoff reconnect when an Orchestra worker drops on a transient error.
- **Even artist-spreading Smart Shuffle** (max-frequency non-repeating selection rather than naive linear scan).
- **Hardened rate limiting & proxy security**: bounded LRU cooldown limiter, trusted-proxy-only `X-Forwarded-For` parsing, `Origin` verification on cookie-authenticated mutations, and concurrent stream-proxy limits.
- **Resilient LRCLIB lyrics**: `Retry-After` handling on HTTP 429 and consistent placeholder-artist stripping across search candidates.
- **Studio-grade Companion Console**: clean 3-zone top bar, zero-pill metadata, original visual branding, error boundaries, keyboard search shortcut, one-click command snippet copying, and full live player synchronization.

### Intentionally Deferred / Avoided
- **DRM circumvention or protected-stream ripping** (never acceptable; Spotify/Apple Music/Deezer/Tidal stay strictly metadata-only).
- **Unnecessary distributed infra (Redis, Kafka, microservices)** — SQLite WAL + in-process `aiohttp.web` handles single-node and moderate multi-guild deployments cleanly without operational bloat.
- **Fabricated telemetry or mock playback states** — Companion Console and Activity display only real backend state.

---

## 5. Sources

- `https://github.com/keshon/melodix` (checked Dec 2026)
- `https://github.com/museofficial/muse` (checked Dec 2026)
- `https://github.com/ChocoMeow/Vocard` (checked Dec 2026)
- `https://discord.com/developers/docs` (Components V2 & DAVE E2EE documentation, Dec 2026)
- `https://github.com/yt-dlp/yt-dlp` (EJS / Deno runtime requirements, Dec 2026)
- Public status references for Rythm (`rythm.fm`), Jockie Music (`jockiemusic.com`), Hydra, FredBoat, and Chip (checked Dec 2026)
