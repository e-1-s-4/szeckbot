# Competitor Comparison (Verified Snapshot)

**Checked:** 2026-12-29  
**Policy:** Every non-`unknown` cell cites a source inspected on the check date. Unverified cells are marked `unknown` rather than guessed.

| Feature | Szeckbot (2.7.0) | arif-banai/MusicBot | museofficial/muse | umutxyp/MusicBot | Cog-Creators/Red-DiscordBot | chenmmh/dcdj |
| --- | --- | --- | --- | --- | --- | --- |
| Primary language | Python 3.12–3.14 + Next.js/TS | Java | TypeScript | Node.js / Discord.js v14 | Python | Rust + React/TS |
| Voice engine | FFmpeg (DAVE via `davey>=0.1.7,<0.2`) + optional Lavalink v4.3 | Lavaplayer + optional `yt-dlp` | Direct / `yt-dlp` | Lavalink client (`lavalink-client` / Shoukaku) | Managed or external Lavalink (`Red-Lavalink`) | Rust audio server |
| Track disk cache | Yes (size-capped, play-count-weighted LRU, SHA-256 check, no live streams) — `TEST-ONLY` | unknown | Yes (file cache with chapter/SponsorBlock boundary separation) | unknown | Local tracks folder | unknown |
| SponsorBlock | Yes (YouTube segments) | unknown | Yes (chapter-aware trimming) | unknown | unknown | unknown |
| Voice ducking | Sink-ready (`VoiceDuckingController` wired to `GuildPlayer`); auto-receive **unavailable** in stock `discord.py` 2.7.1 | unknown | Yes (configurable auto-ducking while speaking) | unknown | unknown | unknown |
| Web console | Next.js console + Discord Activity (now bundled & supervised in Docker) | unknown | unknown | unknown | unknown | Yes (immersive React web player) |
| Synced lyrics / quiz | Yes (LRCLIB + Music Trivia) | unknown | unknown | unknown | unknown | Yes (music quiz) |
| Deployment images | GHCR multi-arch (`amd64`/`arm64`), Compose, Unraid, Pterodactyl, K8s | GHCR + Unraid | GHCR (`ghcr.io/museofficial/muse`) | Self-hosted Node.js | Modular Red install + `Lavalink-Jars` | Self-hosted |
| Source links | [repo](https://github.com/e-1-s-4/szeckbot) | [repo](https://github.com/arif-banai/MusicBot) · [docs](https://arif-banai.github.io/MusicBot/) | [repo](https://github.com/museofficial/muse) | [repo](https://github.com/umutxyp/MusicBot) | [repo](https://github.com/Cog-Creators/Red-DiscordBot) · [docs](https://docs.discord.red/) | [repo](https://github.com/chenmmh/dcdj) |

## Additional Active Projects Surveyed (2026-12-29)

- **`smakus/smakbot-discord-music-bot`** (Python, derived from Just-Some-Bots/MusicBot): [repo](https://github.com/smakus/smakbot-discord-music-bot)
- **`ToddyTheNoobDud/Kenium-Music`** (TypeScript, Seyfert + AquaLink/NodeLink): [repo](https://github.com/ToddyTheNoobDud/Kenium-Music)
- **`kurodaze/musicart`** (Rust, Songbird + `yt-dlp`): [repo](https://github.com/kurodaze/musicart)
- **`hmes98318/Music-Disc`** (TypeScript, dashboard + multi-source + Lavalink): [repo](https://github.com/hmes98318/Music-Disc)
- **`byCrookie/discord-music`** (C#/.NET, NetCord + `yt-dlp` + FFmpeg + lyrics): [repo](https://github.com/byCrookie/discord-music)

## Honest Gap Assessment (Where Szeckbot Still Loses)

1. **Automatic voice-activity ducking:** Muse ships working auto-ducking out of the box. Stock `discord.py` 2.7.1 lacks DAVE-compatible voice receive, so Szeckbot's `VoiceDuckingController` is wired to `GuildPlayer.notify_speakers()` but cannot automatically detect speakers until a DAVE-safe voice receive backend exists.
2. **Real-world live Discord verification:** This snapshot has no live `DISCORD_TOKEN` or Docker daemon in the build sandbox, so real voice joins, DAVE key transitions, and multi-arch container runtime startup remain `UNVERIFIED` until run on a host with Docker and a test bot.
3. **One-binary footprint:** Rust bots (`dcdj`, `musicart`) use less memory and start faster than Python + FFmpeg + Node.js.
4. **Mature managed Lavalink distribution:** Red-DiscordBot maintains dedicated `Lavalink-Jars` automation; Szeckbot relies on Docker Compose `--profile lavalink` or an admin-provided node.
5. **Release tagging hygiene:** Only `v2.6.0` was tagged while code reports `2.7.0`; a `v2.7.0` tag must be pushed with maintainer approval to publish `ghcr.io/e-1-s-4/szeckbot:v2.7.0`.

## Dependency Pin Watchlist

- **`davey>=0.1.7,<0.2`**: Intentionally pinned while `discord.py` is `<2.8`. `davey` 0.2.x changed DAVE key transitions and can cause silent audio ([Rapptz/discord.py#10548](https://github.com/Rapptz/discord.py/issues/10548)). Lift only after an upstream `discord.py` fix is released **and** live voice audio is confirmed.
- **`pynacl>=1.6.2`**: Intentionally exceeds `discord.py[voice]`'s `<1.6` pin for current wheel/security compatibility; keep under watch during upgrades.
