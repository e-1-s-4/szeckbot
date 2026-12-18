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
    description: "Play or queue from YouTube, SoundCloud, Bandcamp, direct URL, uploaded audio, or Spotify/Apple Music metadata.",
  },
  {
    command: "/playnext <query>",
    category: "Playback",
    permission: "Everyone",
    description: "Insert a track directly at the front of the queue.",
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
    command: "/restart / /volume <0-200> / /loop <mode>",
    category: "Playback",
    permission: "Requester / DJ",
    description: "Restart current track, scale PCM volume, or toggle off/track/queue looping.",
  },
  {
    command: "/nowplaying / /session",
    category: "Playback",
    permission: "Everyone",
    description: "Open interactive Now-Playing panel or inspect current listening session summary.",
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
    description: "Reorder queued tracks or jump immediately to any upcoming item.",
  },
  {
    command: "/queue shuffle / smartshuffle",
    category: "Queue",
    permission: "DJ / Manage Server",
    description: "Standard Fisher-Yates shuffle or artist-spaced, history-aware smart shuffle.",
  },
  {
    command: "/queue dedupe / leavecleanup / clear",
    category: "Queue",
    permission: "DJ / Manage Server",
    description: "Remove normalized duplicates, absent members' requests, or clear the queue.",
  },
  {
    command: "/queue snapshot-save / snapshot-load / export",
    category: "Queue",
    permission: "Everyone",
    description: "Save reusable server queue snapshots to SQLite or export queue as JSON.",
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
    command: "/playlist vote / export / save-queue / import",
    category: "Playlists & Library",
    permission: "Everyone",
    description: "Upvote/downvote shared playlists, export JSON, save active queue, or import URLs.",
  },
  {
    command: "/favorites add|remove|list|play|shuffle",
    category: "Playlists & Library",
    permission: "Everyone",
    description: "Maintain cross-guild personal favorite tracks and queue them anytime.",
  },
  {
    command: "/history [server|me]",
    category: "Playlists & Library",
    permission: "Everyone",
    description: "Browse recently played tracks in this server or your personal play log.",
  },
  {
    command: "/discover recommendations",
    category: "Discovery & Radio",
    permission: "Everyone",
    description: "Pick tracks generated from your personal and guild history seeds.",
  },
  {
    command: "/discover radio [seed]",
    category: "Discovery & Radio",
    permission: "Everyone",
    description: "Start a continuous radio mix from a seed track and enable Autoplay.",
  },
  {
    command: "/discover mood <mood> / decade <era>",
    category: "Discovery & Radio",
    permission: "Everyone",
    description: "Browse curated mood stations (Lo-Fi, Workout, Chill, Acoustic) or classic decades.",
  },
  {
    command: "/search <query> [youtube|soundcloud|bandcamp]",
    category: "Filters & Lyrics",
    permission: "Everyone",
    description: "Multi-select search results across supported audio providers.",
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
    command: "/settings view / dj_role / request-channel",
    category: "Settings & Diagnostics",
    permission: "Manage Server",
    description: "Inspect and configure DJ roles and dedicated auto-panel request channels.",
  },
  {
    command: "/settings autoplay_mode / crossfade / user_queue_limit / dj_only_queue",
    category: "Settings & Diagnostics",
    permission: "Manage Server",
    description: "Configure Autoplay mode (balanced/artist/discovery), fade-in transitions, and queue quotas.",
  },
  {
    command: "/settings default_volume / max_queue_size / stay_24_7 / sponsorblock",
    category: "Settings & Diagnostics",
    permission: "Manage Server",
    description: "Configure guild volume, limits, inactivity timeout, fair-play queue, and SponsorBlock.",
  },
  {
    command: "/stats bot|server|me / ping / diagnostics",
    category: "Settings & Diagnostics",
    permission: "Manage Server",
    description: "Inspect uptime, listening streaks, SQLite latency, DAVE E2EE status, and operational metrics.",
  },
];
