export interface AuthUser {
  id: string;
  username: string;
  avatarUrl: string | null;
  authType: "oauth" | "activity";
  isBotOwner?: boolean;
}

export interface AuthMePayload {
  authenticated: boolean;
  oauthConfigured: boolean;
  discordClientId: string | null;
  wsUrl: string;
  csrfToken?: string;
  mockMode?: boolean;
  user?: AuthUser;
}

export interface GuildSummary {
  id: string;
  name: string;
  iconUrl: string | null;
  role: "listener" | "dj" | "admin";
  activePlayers: number;
  voiceChannels: Array<{ id: string; name: string }>;
}

export interface TrackItem {
  trackId: string;
  title: string;
  artist: string;
  webpageUrl: string;
  playQuery?: string;
  provider: string;
  duration: number | null;
  thumbnailUrl: string | null;
  isLive?: boolean;
  browserPlayable: boolean;
  listenAlongNote?: string;
  requesterId?: string;
  requesterName?: string;
  chapters?: Array<{ title: string; startTime: number; endTime: number | null }>;
}

export interface RadioStationItem {
  key: string;
  name: string;
  genre: string;
  streamUrl: string;
  homepageUrl: string;
  bitrate: number;
}

export interface SmartDjResponse {
  ok: boolean;
  moodLabel: string;
  suggestedFilter: string;
  filterApplied?: boolean;
  startedNow: boolean;
  queuedCount: number;
  positions: number[];
  state?: PlayerStatePayload;
}

export interface QueueItem {
  position: number;
  trackId: string;
  title: string;
  artist: string;
  webpageUrl: string;
  provider: string;
  duration: number | null;
  thumbnailUrl: string | null;
  requesterId: string;
  requesterName: string;
  browserPlayable: boolean;
  upvotes?: number;
  userUpvoted?: boolean;
}

export interface QueueVoteResponse {
  ok: boolean;
  upvoted: boolean;
  votes: number;
  newPosition: number;
  title: string;
  state?: PlayerStatePayload;
}

export interface FilterProfilePayload {
  key: string;
  label: string;
  speed: number;
  pitch: number;
  bass: number;
  treble: number;
  loudnorm: boolean;
  compressor: boolean;
  stereoWidth: number;
  mono: boolean;
  vocalBoost: boolean;
  reverb: number;
  echo: boolean;
  eqBands: number[];
  effectiveSpeed?: number;
}

export interface OrchestraBotStatus {
  botIndex: number;
  role: string;
  name: string;
  status: string;
  ready: boolean;
  voiceChannelId: string | null;
  activePlayers: number;
}

export interface PlayerStatePayload {
  guildId: string;
  botIndex: number;
  seq?: number;
  state: "idle" | "loading" | "playing" | "paused" | "stopping";
  audioBackend?: "ffmpeg" | "lavalink" | "auto";
  activeBackend?: "ffmpeg" | "lavalink";
  opusPassthrough?: boolean;
  sessionTracksPlayed?: number;
  volume: number;
  loopMode: "off" | "track" | "queue";
  autoplay: boolean;
  autoplayMode: string;
  crossfadeSeconds: number;
  positionSeconds: number;
  effectiveSpeed?: number;
  serverTimeMs: number;
  audioLevel?: {
    rms: number;
    peak: number;
  };
  bufferHealth?: {
    bufferFrames: number;
    underruns: number;
    pcmFrames: number;
  };
  lavalinkHealth?: {
    nodeName: string;
    pingMs: number | null;
    framesSent: number;
    framesDeficit: number;
    framesNulled: number;
    players: number;
    playingPlayers: number;
    cpuLoad: number;
    memoryUsedMb: number | null;
    sourceMode: "native" | "http-bridge";
  };
  current: TrackItem | null;
  queue: QueueItem[];
  queueLength: number;
  canUndo?: boolean;
  lastUndoLabel?: string | null;
  filterProfile: FilterProfilePayload;
  voteSkips: {
    count: number;
    threshold: number;
    userVoted: boolean;
  };
  voiceChannel: {
    id: string;
    name: string;
    obfuscated?: boolean;
    members: Array<{
      id: string;
      name: string;
      avatarUrl: string | null;
      deaf: boolean;
    }>;
  } | null;
  orchestra: OrchestraBotStatus[];
  permissions: {
    role: "listener" | "dj" | "admin";
    canControl: boolean;
    isDj: boolean;
    isAdmin: boolean;
  };
}

export function resolveEffectiveSpeed(state: Pick<PlayerStatePayload, "effectiveSpeed" | "filterProfile">): number {
  if (typeof state.effectiveSpeed === "number" && Number.isFinite(state.effectiveSpeed) && state.effectiveSpeed > 0) {
    return Math.max(0.5, Math.min(4.0, state.effectiveSpeed));
  }
  const fp = state.filterProfile;
  if (typeof fp?.effectiveSpeed === "number" && Number.isFinite(fp.effectiveSpeed) && fp.effectiveSpeed > 0) {
    return Math.max(0.5, Math.min(4.0, fp.effectiveSpeed));
  }
  let baseRate = 1.0;
  switch (fp?.key) {
    case "nightcore":
      baseRate = 1.25;
      break;
    case "vaporwave":
      baseRate = 0.8;
      break;
    case "slowed_reverb":
    case "daycore":
      baseRate = 0.85;
      break;
    case "chipmunk":
      baseRate = 1.4;
      break;
    case "lofi":
      baseRate = 0.96;
      break;
    default:
      baseRate = 1.0;
  }
  const speed = typeof fp?.speed === "number" && Number.isFinite(fp.speed) ? fp.speed : 1.0;
  return Math.max(0.5, Math.min(4.0, baseRate * speed));
}

export interface LyricsPayload {
  title: string;
  artist: string;
  album: string | null;
  plainLyrics: string | null;
  syncedLines: Array<{ time: number; text: string }>;
  source: string;
}

export interface PlaylistItem {
  id: number;
  name: string;
  ownerId: string;
  isOwner: boolean;
  visibility: "private" | "shared";
  itemCount: number;
  voteScore: number;
  shareCode?: string | null;
}

export interface DislikeResponse {
  ok: boolean;
  disliked: boolean;
  added?: boolean;
  removed?: boolean;
  state: PlayerStatePayload;
}

export interface PlaylistTrackItem {
  position: number;
  title: string;
  artist: string;
  url: string;
  duration: number | null;
  provider: string;
  thumbnailUrl: string | null;
}

export interface PlaylistDetailResponse {
  playlist: PlaylistItem;
  items: PlaylistTrackItem[];
}

export interface DislikedSignalItem {
  trackKey: string;
  artist: string;
  createdAt: string;
}

export interface DislikesListResponse {
  dislikes: DislikedSignalItem[];
}

export interface QueueBulkResponse {
  ok: boolean;
  action: "remove" | "move_top";
  affected: number;
  state: PlayerStatePayload;
}

export interface FavoriteItem {
  title: string;
  artist: string;
  url: string;
  duration: number | null;
  provider: string;
  thumbnailUrl: string | null;
}

export interface UserFilterPreset {
  name: string;
  key: string;
  speed: number;
  pitch: number;
  bass: number;
  treble: number;
  loudnorm: boolean;
  compressor: boolean;
  stereoWidth: number;
  mono: boolean;
  vocalBoost: boolean;
  reverb: number;
  echo: boolean;
  eqBands: number[];
}

export interface QuizLeaderboardEntry {
  rank: number;
  userId: string;
  name: string;
  points: number;
  wins: number;
  gamesPlayed: number;
}

export interface QuizRevealInfo {
  round: number;
  correctAnswer: string;
  correctIndex: number;
  fastestUser?: string | null;
}

export interface QuizStatePayload {
  active: boolean;
  phase?: "idle" | "question" | "reveal" | "finished";
  question?: string | null;
  prompt?: string | null;
  hint?: string;
  round?: number;
  totalRounds?: number;
  options?: string[];
  roundDeadlineMs?: number | null;
  answeredUserIds?: string[];
  scores?: Record<string, number> | Array<{ name: string; score: number }>;
  lastWinner?: string | null;
  lastReveal?: QuizRevealInfo | null;
}

export interface QuizSnapshotResponse {
  quiz: QuizStatePayload;
  leaderboard: QuizLeaderboardEntry[];
}

export interface RankedStatsEntry {
  label: string;
  count: number;
}

export interface WrappedSummaryPayload {
  totalPlays: number;
  totalDurationSeconds: number;
  topProvider: string;
  streakDays?: number;
  topTracks: RankedStatsEntry[];
  topArtists: RankedStatsEntry[];
}

export interface GuildListenerLeaderboardEntry {
  rank: number;
  userId: string;
  name: string;
  plays: number;
  durationSeconds: number;
}

export interface GuildStatsResponse {
  guildId: string;
  period: "7" | "30" | "90" | "365" | "all";
  guild: WrappedSummaryPayload;
  personal: WrappedSummaryPayload;
  listeners: GuildListenerLeaderboardEntry[];
  quizLeaderboard: QuizLeaderboardEntry[];
}

export interface GuildSettingsPayload {
  defaultVolume: number;
  maxQueueSize: number;
  maxUserQueueItems: number;
  inactivityTimeout: number;
  voteSkipRatio: number;
  autoplayDefault: boolean;
  autoplayMode: "balanced" | "discovery" | "artist" | "chill";
  crossfadeSeconds: number;
  fairQueue: boolean;
  stay24_7: boolean;
  loudnorm: boolean;
  sponsorblock: boolean;
  djOnlyQueue: boolean;
  enabledSources?: string;
  disabledSources?: string;
  allowedTextChannelIds?: string;
  blockedWords?: string[];
  auditChannelId?: string | null;
  soundboardEnabled?: boolean;
  locale?: string;
  idleFallbackType?: string;
  idleFallbackValue?: string;
  npControls?: string;
  ttsEnabled?: boolean;
  weeklyRecapChannelId?: string | null;
}

export interface ApiClientOptions {
  apiBase?: string;
  bearerToken?: string | null;
  csrfToken?: string | null;
}

export class ApiRequestError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

export async function apiRequest<T>(
  subpath: string,
  init: RequestInit = {},
  opts: ApiClientOptions = {},
): Promise<T> {
  const base = (opts.apiBase || "/api/bot").replace(/\/$/, "");
  const cleanPath = subpath.startsWith("/") ? subpath : `/${subpath}`;
  const method = (init.method || "GET").toUpperCase();
  const headers = new Headers(init.headers);

  if (init.body && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  if (opts.bearerToken) {
    headers.set("Authorization", `Bearer ${opts.bearerToken}`);
  } else if (
    opts.csrfToken &&
    method !== "GET" &&
    method !== "HEAD" &&
    method !== "OPTIONS"
  ) {
    headers.set("X-CSRF-Token", opts.csrfToken);
  }

  const res = await fetch(`${base}${cleanPath}`, {
    ...init,
    method,
    headers,
    credentials: "include",
    cache: "no-store",
  });

  const text = await res.text();
  let parsed: Record<string, unknown> = {};
  if (text) {
    try {
      parsed = JSON.parse(text) as Record<string, unknown>;
    } catch {
      parsed = { error: text };
    }
  }

  if (!res.ok) {
    const msg =
      typeof parsed.message === "string"
        ? parsed.message
        : typeof parsed.error === "string"
          ? parsed.error
          : `Request failed (${res.status})`;
    throw new ApiRequestError(res.status, msg);
  }
  return parsed as T;
}

export function formatDuration(seconds: number | null | undefined): string {
  if (seconds == null || !Number.isFinite(seconds) || seconds < 0) {
    return "0:00";
  }
  const total = Math.floor(seconds);
  const hrs = Math.floor(total / 3600);
  const mins = Math.floor((total % 3600) / 60);
  const secs = total % 60;
  if (hrs > 0) {
    return `${hrs}:${String(mins).padStart(2, "0")}:${String(secs).padStart(2, "0")}`;
  }
  return `${mins}:${String(secs).padStart(2, "0")}`;
}

export function formatTrackDuration(
  seconds: number | null | undefined,
  isLive?: boolean,
): string {
  if (isLive) {
    return "LIVE";
  }
  if (seconds == null || !Number.isFinite(seconds) || seconds <= 0) {
    return "--:--";
  }
  return formatDuration(seconds);
}

export function resolveWebSocketUrl(rawWsUrl?: string | null, bearerToken?: string | null): string {
  if (typeof window === "undefined") {
    return "";
  }
  let target = "";
  const host = window.location.hostname;
  if (host.endsWith(".discordsays.com") || host.endsWith(".discord.com")) {
    const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
    target = `${proto}//${window.location.host}/.proxy/ws`;
  } else if (rawWsUrl) {
    let candidate = rawWsUrl;
    try {
      const parsed = new URL(rawWsUrl);
      if (parsed.hostname === "0.0.0.0" || parsed.hostname === "[::]" || parsed.hostname === "::") {
        parsed.hostname = window.location.hostname;
      }
      if (window.location.protocol === "https:" && parsed.protocol === "ws:") {
        parsed.protocol = "wss:";
      }
      candidate = parsed.toString();
    } catch {
      if (window.location.protocol === "https:" && rawWsUrl.startsWith("ws://")) {
        candidate = rawWsUrl.replace(/^ws:\/\//, "wss://");
      }
    }
    target = candidate;
  } else {
    const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
    target = `${proto}//${window.location.hostname}:8765/ws`;
  }

  if (bearerToken) {
    const sep = target.includes("?") ? "&" : "?";
    return `${target}${sep}token=${encodeURIComponent(bearerToken)}`;
  }
  return target;
}

/**
 * Find the currently active synced lyric line index for a given playback position.
 * Supports an optional user timing offset (seconds): positive advances lyrics earlier,
 * negative delays lyrics later.
 */
export function findActiveLyricIndex(
  lines: ReadonlyArray<{ time: number; text: string }> | null | undefined,
  currentTime: number,
  offsetSeconds = 0,
): number {
  if (!lines || lines.length === 0 || !Number.isFinite(currentTime)) {
    return -1;
  }
  const safeOffset = Number.isFinite(offsetSeconds) ? offsetSeconds : 0;
  const target = currentTime + 0.35 + safeOffset;
  let active = -1;
  for (let i = 0; i < lines.length; i += 1) {
    if (lines[i].time <= target) {
      active = i;
    } else {
      break;
    }
  }
  return active;
}

const LYRIC_OFFSET_STORAGE_PREFIX = "szeckbot:lyric-offset:";

export function clampLyricOffset(value: number): number {
  if (!Number.isFinite(value)) {
    return 0;
  }
  const rounded = Math.round(value * 10) / 10;
  return Math.max(-10, Math.min(10, rounded));
}

export function readStoredLyricOffset(trackKey: string | null | undefined): number {
  if (typeof window === "undefined" || !trackKey) {
    return 0;
  }
  try {
    const raw = window.localStorage.getItem(`${LYRIC_OFFSET_STORAGE_PREFIX}${trackKey}`);
    if (!raw) {
      return 0;
    }
    return clampLyricOffset(Number.parseFloat(raw));
  } catch {
    return 0;
  }
}

export function writeStoredLyricOffset(
  trackKey: string | null | undefined,
  offsetSeconds: number,
): void {
  if (typeof window === "undefined" || !trackKey) {
    return;
  }
  try {
    const safe = clampLyricOffset(offsetSeconds);
    const key = `${LYRIC_OFFSET_STORAGE_PREFIX}${trackKey}`;
    if (safe === 0) {
      window.localStorage.removeItem(key);
    } else {
      window.localStorage.setItem(key, String(safe));
    }
  } catch {
    // Ignore storage quota or sandbox restrictions
  }
}
