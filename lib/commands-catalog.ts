// Generated from src/szeckbot/commands_registry.py by scripts/generate_command_registry.py.
// Do not edit by hand; run `python3 scripts/generate_command_registry.py --write`.

export type CommandPermission =
  | "Everyone"
  | "Requester / DJ"
  | "DJ / Manage Server"
  | "Manage Server";

export interface CommandEntry {
  command: string;
  category: "Playback" | "Queue" | "Playlists & Library" | "Discovery & Radio" | "Filters & Lyrics" | "Settings & Diagnostics";
  permission: CommandPermission;
  description: string;
}

export const COMMAND_CATALOG: CommandEntry[] = [
  {
    command: "/play <query|attachment>",
    category: "Playback",
    permission: "Everyone",
    description: "Play or queue from YouTube, SoundCloud, Bandcamp, Vimeo, Mixcloud, Twitch, Radio, direct URL, uploaded audio, or Spotify/Apple/Deezer/Tidal metadata.",
  },
  {
    command: "/playnext <query>",
    category: "Playback",
    permission: "Everyone",
    description: "Insert a track directly at the front of the queue.",
  },
  {
    command: "Message → Apps → Add to Queue",
    category: "Playback",
    permission: "Everyone",
    description: "Right-click any Discord message with a song name, URL, or audio attachment to queue it immediately.",
  },
  {
    command: "/pause / /resume",
    category: "Playback",
    permission: "Requester / DJ",
    description: "Pause or resume active voice playback without losing stream position.",
  },
  {
    command: "/skip / /forceskip",
    category: "Playback",
    permission: "Everyone",
    description: "Vote-skip based on server threshold, or instant skip for requesters/DJs.",
  },
  {
    command: "/previous",
    category: "Playback",
    permission: "Requester / DJ",
    description: "Return to the previous track from guild playback history.",
  },
  {
    command: "/seek <position>",
    category: "Playback",
    permission: "Requester / DJ",
    description: "Jump to mm:ss, seconds, relative offsets (+15/-15), or chapter markers.",
  },
  {
    command: "/restart / /replay / /volume <0-200> / /loop <mode> / /autoplay",
    category: "Playback",
    permission: "Requester / DJ",
    description: "Restart or replay current track, scale volume, cycle off/track/queue loop, or toggle skip-aware Autoplay.",
  },
  {
    command: "/join / /grab / /skipto <position>",
    category: "Playback",
    permission: "Everyone",
    description: "Summon the bot to your voice channel, save the active track privately, or jump straight to a queue slot.",
  },
  {
    command: "/nowplaying / /session / /activity",
    category: "Playback",
    permission: "Everyone",
    description: "Open interactive Now-Playing panel, inspect listening session summary, or launch the Discord Activity.",
  },
  {
    command: "/lavalink status | nodes | drain | migrate | reconnect | clearcooldown",
    category: "Settings & Diagnostics",
    permission: "Manage Server",
    description: "Inspect audio backend and Lavalink v4.2+ node health, latency, CPU/RAM, and plugins; bot owner can drain, migrate, reconnect nodes, or clear source cooldowns.",
  },
  {
    command: "/chapters / /sleeptimer",
    category: "Playback",
    permission: "Requester / DJ",
    description: "List track chapters or schedule automatic stop after N minutes or track end.",
  },
  {
    command: "/stop / /leave",
    category: "Playback",
    permission: "Requester / DJ",
    description: "Clear queue and stop audio, or disconnect cleanly from the voice channel.",
  },
  {
    command: "/queue view [page]",
    category: "Queue",
    permission: "Everyone",
    description: "Inspect upcoming tracks with live remaining queue duration and pagination buttons.",
  },
  {
    command: "/queue search <query>",
    category: "Queue",
    permission: "Everyone",
    description: "Filter upcoming tracks by title, artist, or requester.",
  },
  {
    command: "/queue remove <index|start-end> / removeuser",
    category: "Queue",
    permission: "Requester / DJ",
    description: "Remove a track, inclusive range (2-5), or all tracks queued by a specific member.",
  },
  {
    command: "/queue move / swap / jump",
    category: "Queue",
    permission: "Requester / DJ",
    description: "Reorder queued tracks or jump immediately to any upcoming item. Precedence: /playnext stays first (newest first), manual/fair-queue order is the base, and upvotes only bubble the voted track past lower-voted neighbours without crossing /playnext or breaking fair-queue balance.",
  },
  {
    command: "/queue shuffle / smartshuffle / reverse",
    category: "Queue",
    permission: "DJ / Manage Server",
    description: "Standard Fisher-Yates shuffle, artist-spaced smart shuffle, or reverse the upcoming queue order.",
  },
  {
    command: "/queue dedupe / leavecleanup / clear / undo",
    category: "Queue",
    permission: "DJ / Manage Server",
    description: "Remove normalized duplicates, absent members' requests, clear the queue, or undo the last destructive/reorder action.",
  },
  {
    command: "/queue snapshot-save / snapshot-load / export / import",
    category: "Queue",
    permission: "Everyone",
    description: "Save reusable server queue snapshots to SQLite or export/import validated JSON queues.",
  },
  {
    command: "/queue sort / moveuser / lockdown",
    category: "Queue",
    permission: "DJ / Manage Server",
    description: "Sort upcoming tracks, move all of a member's tracks to top or bottom, or temporarily lock queueing.",
  },
  {
    command: "/playlist create|delete|rename|visibility",
    category: "Playlists & Library",
    permission: "Everyone",
    description: "Create private or guild-shared persistent playlists stored in SQLite.",
  },
  {
    command: "/playlist add|remove|move|play|shuffle",
    category: "Playlists & Library",
    permission: "Everyone",
    description: "Manage playlist items and queue them respecting guild queue & duration limits.",
  },
  {
    command: "/playlist vote / export / save-queue / addqueue / import / share / join",
    category: "Playlists & Library",
    permission: "Everyone",
    description: "Vote on shared playlists, export JSON, save active queue, import URLs, or share/clone via SZK code.",
  },
  {
    command: "/podcast episodes / play / latest / progress / reset",
    category: "Playlists & Library",
    permission: "Everyone",
    description: "Browse and play episodes from public Podcast RSS/Atom feeds with per-user resume positions stored in SQLite; respects server source, moderation, queue and DJ limits.",
  },
  {
    command: "/favorites add|remove|list|play|shuffle",
    category: "Playlists & Library",
    permission: "Everyone",
    description: "Maintain cross-guild personal favorite tracks and queue them anytime.",
  },
  {
    command: "/history [server|me] [page]",
    category: "Playlists & Library",
    permission: "Everyone",
    description: "Browse paginated listening history with persistent #IDs (replay via /play #45 or /play 45 16 15).",
  },
  {
    command: "/wrapped [period] [scope] / /leaderboard / /quiz",
    category: "Playlists & Library",
    permission: "Everyone",
    description: "Generate PNG Wrapped summary cards, view listener/quiz rankings, or start multiplayer Music Trivia.",
  },
  {
    command: "/soundboard add|play|list|remove",
    category: "Playlists & Library",
    permission: "Everyone",
    description: "Upload and trigger short server soundboard clips (<= 1 MiB, <= 10s, disabled until admin enables).",
  },
  {
    command: "/lastfm link|unlink|status|scrobbling",
    category: "Playlists & Library",
    permission: "Everyone",
    description: "Link your Last.fm account (one-time code confirmation) with encrypted session-key storage for listener-aware Now Playing updates, scrobbling, and per-user opt-out.",
  },
  {
    command: "/listenbrainz link|unlink|status|scrobbling",
    category: "Playlists & Library",
    permission: "Everyone",
    description: "Link your ListenBrainz account with an encrypted user token for listener-aware Now Playing updates, listen submission, and per-user pause without unlinking.",
  },
  {
    command: "/spotify link|unlink|status|playlists|play",
    category: "Playlists & Library",
    permission: "Everyone",
    description: "Optionally link your own Spotify account (subject to Spotify developer-app limits) to browse and queue your playlists as metadata-matched open tracks.",
  },
  {
    command: "/library link|status|unlink|search|play|album|playlists|play_playlist",
    category: "Playlists & Library",
    permission: "Everyone",
    description: "Connect your Navidrome/Subsonic or Jellyfin server with encrypted credentials to search and play your personal music library.",
  },
  {
    command: "/dj <prompt> [apply_filter]",
    category: "Discovery & Radio",
    permission: "Everyone",
    description: "Natural-language Smart DJ that builds a tailored mix and optional DSP preset from your mood/era prompt.",
  },
  {
    command: "/radio [station]",
    category: "Discovery & Radio",
    permission: "Everyone",
    description: "Tune into curated 24/7 live internet radio stations or search Radio Browser streams.",
  },
  {
    command: "/discover recommendations / /discover radio [seed]",
    category: "Discovery & Radio",
    permission: "Everyone",
    description: "Pick history-seeded recommendations or launch an endless related-track Autoplay radio mix.",
  },
  {
    command: "/discover mood <mood> / decade <era>",
    category: "Discovery & Radio",
    permission: "Everyone",
    description: "Browse curated mood stations (Lo-Fi, Workout, Chill, Acoustic) or classic decades.",
  },
  {
    command: "/search <query> [youtube|soundcloud|bandcamp|radio]",
    category: "Discovery & Radio",
    permission: "Everyone",
    description: "Multi-select search results across supported audio and live radio providers.",
  },
  {
    command: "/lyrics [query] [offset]",
    category: "Filters & Lyrics",
    permission: "Everyone",
    description: "LRCLIB plain & live-synced lyrics with -1s/+1s offset buttons and alternate match cycling.",
  },
  {
    command: "/filter preset <name>",
    category: "Filters & Lyrics",
    permission: "Requester / DJ",
    description: "Apply real-time FFmpeg presets (Bass Boost, Vocal Boost, 8D, Wide, Lo-Fi, Electronic, Nightcore, Loudnorm).",
  },
  {
    command: "/filter eq <31Hz..16kHz>",
    category: "Filters & Lyrics",
    permission: "Requester / DJ",
    description: "Adjust a full 10-band graphic equalizer (-12dB to +12dB) mid-track.",
  },
  {
    command: "/filter custom / save / load / list / delete",
    category: "Filters & Lyrics",
    permission: "Requester / DJ",
    description: "Fine-tune speed, pitch, bass, treble, stereo width, compression, reverb, and persist presets.",
  },
  {
    command: "/settings view / dj_role / request-channel / language",
    category: "Settings & Diagnostics",
    permission: "Manage Server",
    description: "Inspect settings, assign DJ role or request channel, and configure server or personal language (en/de/es/fr/pt-BR/tr/ja/ru). Also available as top-level /language.",
  },
  {
    command: "/settings sources / blocklist / command_channels / audit_channel / soundboard",
    category: "Settings & Diagnostics",
    permission: "Manage Server",
    description: "Allow/block audio providers, manage blocked words, whitelist command channels, log DJ actions, or toggle soundboard.",
  },
  {
    command: "/settings autoplay_default / autoplay_mode / crossfade / user_queue_limit / dj_only_queue",
    category: "Settings & Diagnostics",
    permission: "Manage Server",
    description: "Configure default Autoplay, mode (balanced/artist/discovery), fade-in transitions, and queue quotas.",
  },
  {
    command: "/settings default_volume / max_queue_size / max_track_duration / inactivity_timeout / vote_skip_ratio / fair_queue / stay_24_7 / sponsorblock / announce_tracks / loudnorm / player_style",
    category: "Settings & Diagnostics",
    permission: "Manage Server",
    description: "Configure guild volume, queue/duration limits, inactivity timeout, vote-skip ratio, fair-play queue, 24/7 mode, SponsorBlock, announcements, loudnorm, and card style.",
  },
  {
    command: "/setup idlefallback / controls / tts / botprofile / weeklyrecap",
    category: "Settings & Diagnostics",
    permission: "Manage Server",
    description: "Configure idle fallback, custom Now-Playing buttons, optional TTS, per-server bot nickname/avatar/banner/bio, and opt-in weekly server recaps.",
  },
  {
    command: "/schedule create|list|toggle|delete|run",
    category: "Settings & Diagnostics",
    permission: "DJ / Manage Server",
    description: "Create persistent timezone-aware recurring playback schedules with DST safety, missed-run handling, and busy-channel policies.",
  },
  {
    command: "/notforme [skip] [undo]",
    category: "Playback",
    permission: "Everyone",
    description: "Tell Autoplay to avoid the current track and artist (integrates with skip-signal downweighting).",
  },
  {
    command: "/tts <text>",
    category: "Playback",
    permission: "Requester / DJ",
    description: "Speak a short message in voice (off by default; requires Manage Server `/setup tts enabled:True` and local espeak-ng/pico2wave/say).",
  },
  {
    command: "/privacy optout | export | delete",
    category: "Settings & Diagnostics",
    permission: "Everyone",
    description: "Opt out of history tracking/leaderboards, download a JSON archive, or permanently erase personal records.",
  },
  {
    command: "/start / /stats bot|server|me / /instances / /ping / /about / /diagnostics",
    category: "Settings & Diagnostics",
    permission: "Everyone",
    description: "Quick setup check with one-click starter stations, uptime, listening streaks, multi-bot orchestra status, SQLite latency, DAVE E2EE status, and operational metrics.",
  },
];
