# Feature Gap List (2026-12-30)

Research checked against current public documentation for self-hosted Discord music bots
(JMusicBot, Lavamusic, Jellyfin/Subsonic Discord bots, Navidrome/Navidrome-compatible tools,
and general 2026 Discord music bot comparisons). Ranked by user value, effort and risk.

| Rank | Gap | User value | Effort | Risk | Decision |
| --- | --- | --- | --- | --- | --- |
| 1 | Podcast RSS/Atom feeds with per-user resume position | High: talk/news/long-form playback; README and provider registry already claimed Podcast RSS but no implementation existed | Medium | Low: SSRF-safe XML parse + SQLite resume table | **Implemented** (`/podcast episodes|play|latest|progress|reset`, `providers/podcast_provider.py`, `podcast_progress` table) |
| 2 | ListenBrainz scrobbling | High for self-hosters already using Navidrome/Jellyfin/ListenBrainz | Medium | Low: token-auth API, encrypted token storage, listener-aware hooks | **Implemented** (`/listenbrainz link|status|unlink|scrobbling`) |
| 3 | Opt-in weekly server recap | Medium: retention/community engagement, builds on existing Wrapped analytics | Low | Low: settings column + bounded weekly loop + audit | **Implemented** (`/setup weeklyrecap`, `weekly_recap_channel_id`) |
| 4 | Playback from user's Navidrome/Subsonic/Jellyfin library | High for personal-library self-hosters | High | High: per-user server credentials, SSRF validation of arbitrary local servers, stream URL quirks | Deferred; documented here with explicit reason (requires per-guild/user server configuration and careful SSRF/credential UX) |
| 5 | Scheduled playback | Medium: radio shows/meetings | High | Medium/High: persistent scheduler, timezone handling, voice reconnection, overlaps with queue rules | Deferred; existing `/sleeptimer` + `/autoplay` + 24/7 cover immediate needs; revisit after live scheduler tests |

Also fixed false claims while auditing: Podcast RSS was listed in the provider registry and README
without a provider implementation; it is now real and tested offline. Audius/Internet Archive/
Bilibili remain yt-dlp URL providers (no separate metadata API) and are labeled as such.

## Primary-Source Reference Comparison (2026-12-30)

- **Discodrome (`7eventy7/discodrome`)**: Subsonic/Navidrome API streaming with slash commands, `/disco` artist discography playback, live playback widget, and Docker deployment.
- **Jellyfin Discord Music Bot (`manuel-rw/jellyfin-discord-music-bot`)**: Self-hosted Jellyfin client casting directly into Discord voice channels.
- **Navicord (`logixism/navicord`)**: Lightweight Navidrome/Subsonic Discord bot pattern.
- **JMusicBot**: Zero-extra-key self-hosted baseline with persistent button panels and clean setup flow.
- **Lavamusic**: Dedicated setup request channels and 12+ audio filter presets.
- **Red-DiscordBot (Audio cog)**: Modular cog architecture with managed Lavalink integration and queue persistence.

### Pending Approval Before Building Large Features

Ranks 4 (Navidrome/Subsonic/Jellyfin library playback) and 5 (persistent scheduled playback) remain
deferred until explicitly approved, given their credential/SSRF surface (Rank 4) and persistent
scheduler/reconnection complexity (Rank 5).

