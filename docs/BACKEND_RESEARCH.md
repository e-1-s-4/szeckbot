# Audio Backend Research (`docs/BACKEND_RESEARCH.md`)

**Repository:** https://github.com/e-1-s-4/szeckbot  
**Research Date:** 2026-12-19

> Every external version claim below was checked against official documentation or GitHub release pages via web search. None of the external audio servers (Lavalink, NodeLink, Lavende) were executed or benchmarked in this Node.js-only environment.

## 1. Lavalink v4 (Kotlin / Java)
- **DAVE E2EE Milestone:** Lavalink **`v4.2.0`** is the first stable release that supports Discord's DAVE end-to-end encrypted voice protocol (PR `#1190`).
- **Voice State Requirement:** Clients must include a **`channelId`** field in voice state updates sent to Lavalink v4.2.0+ so Discord voice servers can negotiate DAVE sessions. Implemented in `build_lavalink_voice_state_payload()` (`src/szeckbot/audio/backend.py`).
- **Java Runtime:** Requires **Java 17 LTS or newer** (Java 21 LTS recommended for production).
- **Cost / Tradeoffs:**
  - *Pros:* Offloads audio encoding and voice UDP out of the Python process; mature horizontal scaling via multiple nodes.
  - *Cons:* Adds JVM runtime + ~512–1024 MB RAM baseline per node, separate container lifecycle, and stock Lavalink filters cannot faithfully represent Szeckbot's FFmpeg-only presets (`loudnorm`, `lofi`, `compressor`, `slowed_reverb`, crossfade, quiz clip seek, soundboard interrupts).

## 2. Alternative Audio Nodes & Embedded Engines
- **NodeLink (Node.js):** Lightweight Lavalink-compatible audio server with built-in lyrics providers (including LRCLIB), chapters, and real-time connection telemetry (`/v4/connection`). Requires Node.js runtime; **not yet live-tested with Discord DAVE voice in this repo**.
- **Lavende (Rust core with Python/Node/Go bindings):** Advertises in-process native Rust DSP and DAVE E2EE support without JVM overhead. **Early-stage and unproven in this repo** — treat as experimental until tested against real Discord voice channels and audited for native wheel availability on Linux x64/arm64.
- **Custom Rust/Go Audio Node:** Not justified at this stage because no benchmark evidence shows in-process FFmpeg/discord.py is a bottleneck yet for Szeckbot's target scale.

## 3. Client Libraries (Python)
- **`PythonistaGuild/Wavelink`:** Mainline Wavelink **3.x** targets Lavalink v4+. Older v2 releases are obsolete.
- **`wavelink-wyno`:** Community fork adding DAVE voice compatibility against Lavalink v4.x (`channelId` support). Verify maintenance cadence and security posture before pinning as a hard dependency.
- **`Lavalink.py` (devoxin) / `Mafic` / `Pomice`:** Listed in the official Lavalink client directory as Python alternatives (`Lavalink.py` is framework-agnostic; `Mafic` targets `discord.py` v2).
- **Szeckbot Strategy:** Ship a thin, zero-extra-dependency in-repo contract layer (`src/szeckbot/audio/backend.py`) first so no third-party wrapper locks us into unmaintained forks.

## 4. Source Plugins (Compliance Rules Apply)
- **`lavalink-devs/youtube-source`:** Maintained rewritten YouTube source plugin supporting multi-client InnerTube fallbacks, OAuth2, and `poToken`.
- **`topi314/LavaSrc`:** Adds Spotify, Apple Music, Deezer, Tidal, Qobuz, etc. Under Szeckbot's strict compliance policy, **if enabled, configure strictly for metadata resolution and open-source mirroring only** — never configure ARLs, account credentials, or protected-stream extraction.

## 5. Recommendation
Keep **`FFmpegAudioBackend`** (`discord.py >= 2.7.1` + `davey >= 0.1.2` + `PyNaCl >= 1.6.2`) as the **default** backend. Keep Lavalink **`v4.2.0`** strictly **opt-in** until live DAVE handshake tests and N-guild benchmarks are collected on a real staging host.

## Sources Checked
- Lavalink v4.2.0 release notes & DAVE PR: https://github.com/lavalink-devs/Lavalink/releases
- Lavalink docs & client directory: https://lavalink.dev
- `youtube-source`: https://github.com/lavalink-devs/youtube-source
- `LavaSrc`: https://github.com/topi314/LavaSrc
- `Wavelink`: https://github.com/PythonistaGuild/Wavelink
- `Lavalink.py`: https://github.com/devoxin/Lavalink.py
- `Lavende`: https://github.com/lavalink-devs (search verified via GitHub)
