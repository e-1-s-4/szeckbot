/**
 * Opt-in in-memory mock backend for contributors, screenshots, and Playwright tests.
 *
 * Strictly gated behind `MOCK_MODE=true` or `SZECKBOT_MOCK_MODE=true`.
 * Never enabled by default and never touches real Discord/external APIs.
 */

import type {
  AuthMePayload,
  GuildSummary,
  LyricsPayload,
  PlayerStatePayload,
  PlaylistItem,
  QueueItem,
  RadioStationItem,
} from "./bot-api";

export function isMockModeEnabled(): boolean {
  const raw = (process.env.MOCK_MODE || process.env.SZECKBOT_MOCK_MODE || "").trim().toLowerCase();
  const requested = raw === "1" || raw === "true" || raw === "yes" || raw === "on";
  if (!requested) {
    return false;
  }
  if (process.env.NODE_ENV === "production") {
    const override = (process.env.SZECKBOT_ALLOW_MOCK_IN_PROD || "").trim().toLowerCase();
    return override === "1" || override === "true" || override === "yes";
  }
  return true;
}

const DEMO_GUILD: GuildSummary = {
  id: "100000000000000001",
  name: "Szeckbot Demo Lounge",
  iconUrl: null,
  role: "admin",
  activePlayers: 1,
  voiceChannels: [
    { id: "200000000000000001", name: "Main Stage" },
    { id: "200000000000000002", name: "Lo-Fi Study Room" },
  ],
};

const DEMO_RADIO: RadioStationItem[] = [
  {
    key: "somafm-groovesalad",
    name: "SomaFM Groove Salad",
    genre: "Ambient / Downtempo",
    streamUrl: "https://ice1.somafm.com/groovesalad-128-mp3",
    homepageUrl: "https://somafm.com/groovesalad/",
    bitrate: 128,
  },
  {
    key: "somafm-defcon",
    name: "SomaFM DEF CON Radio",
    genre: "Electronic / Coding",
    streamUrl: "https://ice1.somafm.com/defcon-128-mp3",
    homepageUrl: "https://somafm.com/defcon/",
    bitrate: 128,
  },
  {
    key: "somafm-lush",
    name: "SomaFM Lush",
    genre: "Mellow Vocals",
    streamUrl: "https://ice1.somafm.com/lush-128-mp3",
    homepageUrl: "https://somafm.com/lush/",
    bitrate: 128,
  },
];

const INITIAL_QUEUE: QueueItem[] = [
  {
    position: 1,
    trackId: "mock-track-2",
    title: "Midnight Signal",
    artist: "Analog Drift",
    webpageUrl: "https://archive.org/details/szeckbot-demo-2",
    provider: "internet_archive",
    duration: 218,
    thumbnailUrl: null,
    requesterId: "900000000000000001",
    requesterName: "DemoDJ",
    browserPlayable: true,
    upvotes: 3,
    userUpvoted: true,
  },
  {
    position: 2,
    trackId: "mock-track-3",
    title: "Subtle Frequencies",
    artist: "Kestrel Lab",
    webpageUrl: "https://audius.co/demo/subtle-frequencies",
    provider: "audius",
    duration: 194,
    thumbnailUrl: null,
    requesterId: "900000000000000002",
    requesterName: "Alex",
    browserPlayable: true,
    upvotes: 1,
    userUpvoted: false,
  },
];

interface MockRuntimeState {
  player: PlayerStatePayload;
  playlists: PlaylistItem[];
  dislikes: Array<{ key: string; title: string; artist: string }>;
  settings: Record<string, unknown>;
}

const runtime: MockRuntimeState = {
  player: {
    guildId: DEMO_GUILD.id,
    botIndex: 0,
    seq: 1,
    state: "playing",
    audioBackend: "ffmpeg",
    activeBackend: "ffmpeg",
    opusPassthrough: true,
    sessionTracksPlayed: 7,
    volume: 100,
    loopMode: "off",
    autoplay: true,
    autoplayMode: "chill",
    crossfadeSeconds: 2,
    positionSeconds: 42,
    effectiveSpeed: 1.0,
    serverTimeMs: Date.now(),
    audioLevel: { rms: 0.42, peak: 0.78 },
    bufferHealth: { bufferFrames: 64, underruns: 0, pcmFrames: 2100 },
    current: {
      trackId: "mock-track-1",
      title: "Orbital Daydream (Demo)",
      artist: "Szeckbot Ensemble",
      webpageUrl: "https://archive.org/details/szeckbot-demo-1",
      provider: "internet_archive",
      duration: 245,
      thumbnailUrl: null,
      isLive: false,
      browserPlayable: false,
      listenAlongNote: "MOCK_MODE preview — no live audio stream.",
      requesterId: "900000000000000001",
      requesterName: "DemoDJ",
    },
    queue: INITIAL_QUEUE.map((item) => ({ ...item })),
    queueLength: INITIAL_QUEUE.length,
    canUndo: false,
    lastUndoLabel: null,
    filterProfile: {
      key: "off",
      label: "Off (Opus Direct)",
      speed: 1.0,
      pitch: 1.0,
      bass: 0,
      treble: 0,
      loudnorm: true,
      compressor: false,
      stereoWidth: 1.0,
      mono: false,
      vocalBoost: false,
      reverb: 0,
      echo: false,
      eqBands: [0, 0, 0, 0, 0, 0, 0, 0, 0, 0],
      effectiveSpeed: 1.0,
    },
    voteSkips: { count: 0, threshold: 2, userVoted: false },
    voiceChannel: {
      id: "200000000000000001",
      name: "Main Stage",
      members: [
        { id: "900000000000000001", name: "DemoDJ", avatarUrl: null, deaf: false },
        { id: "900000000000000002", name: "Alex", avatarUrl: null, deaf: false },
      ],
    },
    orchestra: [
      {
        botIndex: 0,
        role: "primary",
        name: "Szeckbot (Mock)",
        status: "online",
        ready: true,
        voiceChannelId: "200000000000000001",
        activePlayers: 1,
      },
    ],
    permissions: { role: "admin", canControl: true, isDj: true, isAdmin: true },
  },
  playlists: [
    {
      id: 1,
      name: "Late Night Coding",
      ownerId: "900000000000000001",
      isOwner: true,
      visibility: "shared",
      itemCount: 12,
      voteScore: 5,
      shareCode: "DEMO-CODE",
    },
  ],
  dislikes: [],
  settings: {
    locale: "en",
    defaultVolume: 100,
    crossfadeSeconds: 2,
    loudnorm: true,
    sponsorblockEnabled: true,
    stay247: true,
    fairQueue: true,
    autoplayDefault: true,
    autoplayMode: "chill",
    maxQueueSize: 500,
    maxTrackDuration: 3600,
    userQueueLimit: 25,
    voteSkipRatio: 0.5,
    voiceChannelStatus: true,
    voiceDucking: false,
    duckVolumePct: 35,
    playerStyle: "card",
    announceTracks: true,
    djOnlyQueue: false,
  },
};

const DEMO_LYRICS: LyricsPayload = {
  title: "Orbital Daydream (Demo)",
  artist: "Szeckbot Ensemble",
  album: "Mock Mode Sessions",
  plainLyrics: "Running in MOCK_MODE preview\nNo Discord token required\nExplore filters, queue, and layouts freely",
  syncedLines: [
    { time: 0, text: "Running in MOCK_MODE preview" },
    { time: 20, text: "No Discord token required" },
    { time: 40, text: "Explore filters, queue, and layouts freely" },
    { time: 65, text: "Drag to reorder or test 27 DSP presets" },
    { time: 90, text: "Connect a real bot with SZECKBOT_API_ENABLED=true" },
  ],
  source: "mock",
};

function bumpSeq(): PlayerStatePayload {
  runtime.player.seq = (runtime.player.seq ?? 0) + 1;
  runtime.player.serverTimeMs = Date.now();
  runtime.player.queueLength = runtime.player.queue.length;
  return runtime.player;
}

export async function handleMockBotRequest(
  method: string,
  pathSegments: string[],
  searchParams: URLSearchParams,
  rawBody?: string,
): Promise<{ status: number; body: unknown }> {
  const path = pathSegments.join("/");
  let parsed: Record<string, unknown> = {};
  if (rawBody && rawBody.trim()) {
    try {
      parsed = JSON.parse(rawBody) as Record<string, unknown>;
    } catch {
      parsed = {};
    }
  }

  if (path === "auth/me" && method === "GET") {
    const payload: AuthMePayload = {
      authenticated: true,
      oauthConfigured: false,
      discordClientId: null,
      wsUrl: "",
      csrfToken: "mock-csrf-token",
      mockMode: true,
      user: {
        id: "900000000000000001",
        username: "DemoDJ (Mock Mode)",
        avatarUrl: null,
        authType: "oauth",
        isBotOwner: true,
      },
    };
    return { status: 200, body: payload };
  }

  if (path === "auth/logout" && method === "POST") {
    return { status: 200, body: { ok: true } };
  }

  if (path === "health" && method === "GET") {
    return {
      status: 200,
      body: {
        ok: true,
        mockMode: true,
        version: "2.8.0",
        botReady: true,
        audioBackend: "ffmpeg",
        activePlayers: 1,
        uptimeSeconds: 128.4,
      },
    };
  }

  if (path === "guilds" && method === "GET") {
    return { status: 200, body: { guilds: [DEMO_GUILD] } };
  }

  if (path === "radio/stations" && method === "GET") {
    return { status: 200, body: { stations: DEMO_RADIO } };
  }

  if (path === "sources" && method === "GET") {
    return {
      status: 200,
      body: {
        sources: [
          { key: "youtube", name: "YouTube", kind: "playable", enabled: true, breaker: "closed" },
          { key: "soundcloud", name: "SoundCloud", kind: "playable", enabled: true, breaker: "closed" },
          { key: "audius", name: "Audius", kind: "playable", enabled: true, breaker: "closed" },
          { key: "internet_archive", name: "Internet Archive", kind: "playable", enabled: true, breaker: "closed" },
          { key: "radio", name: "Internet Radio", kind: "radio", enabled: true, breaker: "closed" },
        ],
      },
    };
  }

  if (path === "favorites" && method === "GET") {
    return { status: 200, body: { favorites: [] } };
  }

  if (path === "filter-presets" && method === "GET") {
    return { status: 200, body: { presets: [] } };
  }

  if (/^guilds\/[^/]+\/state$/.test(path) && method === "GET") {
    return { status: 200, body: bumpSeq() };
  }

  if (/^guilds\/[^/]+\/lyrics$/.test(path) && method === "GET") {
    return { status: 200, body: DEMO_LYRICS };
  }

  if (/^guilds\/[^/]+\/playlists$/.test(path) && method === "GET") {
    return { status: 200, body: { playlists: runtime.playlists } };
  }

  if (/^guilds\/[^/]+\/autoplay\/dislikes$/.test(path) && method === "GET") {
    return { status: 200, body: { dislikes: runtime.dislikes } };
  }

  if (/^guilds\/[^/]+\/settings$/.test(path) && method === "GET") {
    return { status: 200, body: { settings: runtime.settings } };
  }

  if (/^guilds\/[^/]+\/settings$/.test(path) && method === "PATCH") {
    runtime.settings = { ...runtime.settings, ...parsed };
    return { status: 200, body: { ok: true, settings: runtime.settings } };
  }

  if (/^guilds\/[^/]+\/quiz$/.test(path) && method === "GET") {
    return { status: 200, body: { quiz: { active: false }, leaderboard: [] } };
  }

  if (/^guilds\/[^/]+\/stats$/.test(path) && method === "GET") {
    const period = searchParams.get("period") || "30d";
    return {
      status: 200,
      body: {
        period,
        summary: { totalPlays: 42, uniqueTracks: 24, totalListeners: 6, skipped: 3 },
        personal: { totalPlays: 18, favoriteArtist: "Szeckbot Ensemble" },
        topTracks: [
          { title: "Orbital Daydream (Demo)", artist: "Szeckbot Ensemble", plays: 9 },
          { title: "Midnight Signal", artist: "Analog Drift", plays: 7 },
        ],
        topArtists: [
          { artist: "Szeckbot Ensemble", plays: 12 },
          { artist: "Analog Drift", plays: 9 },
        ],
        topListeners: [
          { userId: "900000000000000001", name: "DemoDJ", plays: 18 },
          { userId: "900000000000000002", name: "Alex", plays: 14 },
        ],
        quizLeaderboard: [],
      },
    };
  }

  if (/^guilds\/[^/]+\/player\/pause$/.test(path) && method === "POST") {
    runtime.player.state = "paused";
    return { status: 200, body: { ok: true, state: bumpSeq() } };
  }

  if (/^guilds\/[^/]+\/player\/resume$/.test(path) && method === "POST") {
    runtime.player.state = "playing";
    return { status: 200, body: { ok: true, state: bumpSeq() } };
  }

  if (/^guilds\/[^/]+\/player\/stop$/.test(path) && method === "POST") {
    runtime.player.state = "idle";
    runtime.player.positionSeconds = 0;
    return { status: 200, body: { ok: true, state: bumpSeq() } };
  }

  if (/^guilds\/[^/]+\/player\/seek$/.test(path) && method === "POST") {
    const rawPos = "position" in parsed ? parsed.position : parsed.seconds;
    if (rawPos === undefined) {
      return { status: 400, body: { error: "Missing seek position." } };
    }
    if (typeof rawPos === "boolean") {
      return { status: 400, body: { error: "Invalid seek position." } };
    }
    const pos = Number(rawPos);
    if (!Number.isFinite(pos)) {
      return { status: 400, body: { error: "seek position must be a finite number." } };
    }
    if (!runtime.player.current) {
      return { status: 400, body: { error: "Nothing is playing." } };
    }
    const dur = runtime.player.current.duration;
    const clamped =
      typeof dur === "number" && dur > 0 ? Math.max(0, Math.min(dur - 1, pos)) : Math.max(0, pos);
    runtime.player.positionSeconds = clamped;
    return { status: 200, body: { ok: true, state: bumpSeq() } };
  }

  if (/^guilds\/[^/]+\/player\/volume$/.test(path) && method === "POST") {
    const rawVol = parsed.volume;
    if (typeof rawVol === "boolean" || rawVol === null) {
      return { status: 400, body: { error: "Invalid volume." } };
    }
    const vol = rawVol === undefined ? 80 : Number(rawVol);
    if (!Number.isFinite(vol) || !Number.isInteger(vol)) {
      return { status: 400, body: { error: "Invalid volume." } };
    }
    runtime.player.volume = Math.max(0, Math.min(200, vol));
    runtime.player.opusPassthrough =
      runtime.player.volume === 100 && runtime.player.filterProfile.key === "off";
    return { status: 200, body: { ok: true, state: bumpSeq() } };
  }

  if (/^guilds\/[^/]+\/player\/loop$/.test(path) && method === "POST") {
    const mode = String(parsed.mode ?? "off").trim().toLowerCase();
    if (mode !== "off" && mode !== "track" && mode !== "queue") {
      return { status: 400, body: { error: "Loop mode must be off, track, or queue." } };
    }
    runtime.player.loopMode = mode;
    return { status: 200, body: { ok: true, state: bumpSeq() } };
  }

  if (/^guilds\/[^/]+\/player\/autoplay$/.test(path) && method === "POST") {
    if ("mode" in parsed) {
      const mode = String(parsed.mode ?? "").trim().toLowerCase();
      if (!["balanced", "discovery", "artist", "chill"].includes(mode)) {
        return { status: 400, body: { error: "Invalid autoplay mode." } };
      }
      runtime.settings = { ...runtime.settings, autoplayMode: mode };
    }
    if (typeof parsed.enabled === "boolean") {
      runtime.player.autoplay = parsed.enabled;
    } else if (!("mode" in parsed)) {
      runtime.player.autoplay = !runtime.player.autoplay;
    }
    return { status: 200, body: { ok: true, state: bumpSeq() } };
  }

  if (/^guilds\/[^/]+\/player\/skip$/.test(path) && method === "POST") {
    if (runtime.player.queue.length > 0) {
      const next = runtime.player.queue.shift()!;
      if (runtime.player.current) {
        runtime.player.queue.push({
          position: runtime.player.queue.length + 1,
          trackId: runtime.player.current.trackId,
          title: runtime.player.current.title,
          artist: runtime.player.current.artist,
          webpageUrl: runtime.player.current.webpageUrl,
          provider: runtime.player.current.provider,
          duration: runtime.player.current.duration,
          thumbnailUrl: runtime.player.current.thumbnailUrl,
          requesterId: runtime.player.current.requesterId || "900000000000000001",
          requesterName: runtime.player.current.requesterName || "DemoDJ",
          browserPlayable: runtime.player.current.browserPlayable,
          upvotes: 0,
          userUpvoted: false,
        });
      }
      runtime.player.queue = runtime.player.queue.map((q, idx) => ({ ...q, position: idx + 1 }));
      runtime.player.current = {
        trackId: next.trackId,
        title: next.title,
        artist: next.artist,
        webpageUrl: next.webpageUrl,
        provider: next.provider,
        duration: next.duration,
        thumbnailUrl: next.thumbnailUrl,
        browserPlayable: false,
        requesterId: next.requesterId,
        requesterName: next.requesterName,
      };
      runtime.player.positionSeconds = 0;
      runtime.player.state = "playing";
    }
    return {
      status: 200,
      body: { ok: true, skipped: true, votes: 1, threshold: 1, state: bumpSeq() },
    };
  }

  if (/^guilds\/[^/]+\/queue\/clear$/.test(path) && method === "POST") {
    runtime.player.queue = [];
    return { status: 200, body: { ok: true, state: bumpSeq() } };
  }

  if (/^guilds\/[^/]+\/queue\/reverse$/.test(path) && method === "POST") {
    runtime.player.queue = [...runtime.player.queue]
      .reverse()
      .map((q, idx) => ({ ...q, position: idx + 1 }));
    return { status: 200, body: { ok: true, state: bumpSeq() } };
  }

  if (/^guilds\/[^/]+\/queue\/shuffle$/.test(path) && method === "POST") {
    const items = [...runtime.player.queue];
    for (let i = items.length - 1; i > 0; i -= 1) {
      const j = (i * 7 + 3) % (i + 1);
      [items[i], items[j]] = [items[j], items[i]];
    }
    runtime.player.queue = items.map((q, idx) => ({ ...q, position: idx + 1 }));
    return { status: 200, body: { ok: true, state: bumpSeq() } };
  }

  const queueRemoveMatch = /^guilds\/[^/]+\/queue\/(\d+)$/.exec(path);
  if (queueRemoveMatch && method === "DELETE") {
    const pos = Number(queueRemoveMatch[1]);
    if (pos < 1 || pos > runtime.player.queue.length) {
      return { status: 400, body: { error: "Queue position out of range." } };
    }
    runtime.player.queue.splice(pos - 1, 1);
    runtime.player.queue = runtime.player.queue.map((q, idx) => ({ ...q, position: idx + 1 }));
    return { status: 200, body: { ok: true, state: bumpSeq() } };
  }

  if (/^guilds\/[^/]+\/player\/filter$/.test(path) && method === "POST") {
    const preset = typeof parsed.preset === "string" ? parsed.preset : "off";
    runtime.player.filterProfile = {
      ...runtime.player.filterProfile,
      key: preset,
      label: preset === "off" ? "Off (Opus Direct)" : preset,
    };
    runtime.player.opusPassthrough = runtime.player.volume === 100 && preset === "off";
    return { status: 200, body: { ok: true, state: bumpSeq() } };
  }

  return {
    status: 200,
    body: { ok: true, mockMode: true, state: bumpSeq() },
  };
}
