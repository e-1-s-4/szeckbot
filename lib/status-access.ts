export interface StatusSessionAccess {
  authenticated: boolean;
  isBotOwner: boolean;
  userId: string | null;
}

export interface HeartbeatSnapshot {
  present: boolean;
  lastTimestamp: number | null;
  ageSeconds: number | null;
  healthy: boolean;
}

export interface BinaryProbe {
  name: string;
  available: boolean;
  version: string | null;
}

export interface TopTrackEntry {
  title: string;
  artist: string;
  plays: number;
}

export interface RecentTrackEntry {
  title: string;
  artist: string;
  provider: string;
  played_at: string;
}

export interface SqliteCountsSummary {
  exists: boolean;
  path: string;
  schemaReady: boolean;
  tableCount: number;
  guildCount: number;
  playlistCount: number;
  favoritesCount: number;
  historyCount: number;
  snapshotCount: number;
}

export interface StatusEnvSnapshot {
  discordTokenConfigured: boolean;
  devGuildConfigured: boolean;
  sponsorblockEnabled: boolean;
  logLevel: string;
  audioBackend: "ffmpeg" | "lavalink" | "auto";
  lavalinkNodesConfigured: boolean;
}

export interface StatusResponseBody {
  appVersion: string;
  checkedAt: string;
  restricted: boolean;
  publicStatus: boolean;
  ownerRequired: boolean;
  env: StatusEnvSnapshot | null;
  heartbeat: HeartbeatSnapshot;
  binaries: BinaryProbe[];
  database: (SqliteCountsSummary & {
    recentTracks: RecentTrackEntry[];
    topTracks: TopTrackEntry[];
  }) | null;
  scopedTopTracks: TopTrackEntry[];
}

export type StatusAccessLevel = "owner" | "member" | "public" | "anonymous";

export function parseAuthMeAccess(payload: unknown): StatusSessionAccess {
  if (!payload || typeof payload !== "object") {
    return { authenticated: false, isBotOwner: false, userId: null };
  }
  const obj = payload as {
    authenticated?: unknown;
    user?: { id?: unknown; isBotOwner?: unknown } | null;
  };
  const authenticated = obj.authenticated === true;
  if (!authenticated) {
    return { authenticated: false, isBotOwner: false, userId: null };
  }
  const isBotOwner = obj.user?.isBotOwner === true;
  const userId =
    typeof obj.user?.id === "string" && obj.user.id.trim().length > 0
      ? obj.user.id.trim()
      : null;
  return { authenticated: true, isBotOwner, userId };
}

export function resolveStatusAccessLevel(
  session: StatusSessionAccess,
  publicOptIn: boolean,
): StatusAccessLevel {
  if (session.authenticated && session.isBotOwner) {
    return "owner";
  }
  if (session.authenticated) {
    return "member";
  }
  if (publicOptIn) {
    return "public";
  }
  return "anonymous";
}

export function parseScopedTopTracks(payload: unknown): TopTrackEntry[] {
  if (!payload || typeof payload !== "object") {
    return [];
  }
  const songs = (payload as { songs?: unknown }).songs;
  if (!Array.isArray(songs)) {
    return [];
  }
  const out: TopTrackEntry[] = [];
  for (const item of songs.slice(0, 5)) {
    if (!item || typeof item !== "object") {
      continue;
    }
    const row = item as { title?: unknown; artist?: unknown; plays?: unknown };
    const title = typeof row.title === "string" ? row.title.trim() : "";
    const artist = typeof row.artist === "string" ? row.artist.trim() : "";
    const plays =
      typeof row.plays === "number" && Number.isFinite(row.plays) && row.plays >= 0
        ? Math.floor(row.plays)
        : 0;
    if (!title) {
      continue;
    }
    out.push({ title, artist, plays });
  }
  return out;
}

export function buildStatusResponse(params: {
  appVersion: string;
  checkedAt?: string;
  accessLevel: StatusAccessLevel;
  heartbeat: HeartbeatSnapshot;
  env?: StatusEnvSnapshot | null;
  binaries?: BinaryProbe[];
  databaseCounts?: SqliteCountsSummary | null;
  scopedTopTracks?: TopTrackEntry[];
}): StatusResponseBody {
  const checkedAt = params.checkedAt ?? new Date().toISOString();
  const redactedHeartbeat: HeartbeatSnapshot = {
    present: params.heartbeat.present,
    lastTimestamp: null,
    ageSeconds: null,
    healthy: params.heartbeat.healthy,
  };

  if (params.accessLevel === "owner") {
    const topTracks = params.scopedTopTracks ?? [];
    return {
      appVersion: params.appVersion,
      checkedAt,
      restricted: false,
      publicStatus: false,
      ownerRequired: false,
      env: params.env ?? null,
      heartbeat: params.heartbeat,
      binaries: params.binaries ?? [],
      database: params.databaseCounts
        ? {
            ...params.databaseCounts,
            // Never expose unfiltered cross-guild play history in /api/status.
            recentTracks: [],
            topTracks,
          }
        : null,
      scopedTopTracks: topTracks,
    };
  }

  if (params.accessLevel === "member") {
    return {
      appVersion: params.appVersion,
      checkedAt,
      restricted: true,
      publicStatus: false,
      ownerRequired: true,
      env: null,
      heartbeat: redactedHeartbeat,
      binaries: [],
      database: null,
      scopedTopTracks: params.scopedTopTracks ?? [],
    };
  }

  return {
    appVersion: params.appVersion,
    checkedAt,
    restricted: true,
    publicStatus: params.accessLevel === "public",
    ownerRequired: true,
    env: null,
    heartbeat: redactedHeartbeat,
    binaries: [],
    database: null,
    scopedTopTracks: [],
  };
}

/**
 * Python snippet used by /api/status to inspect owner-only SQLite schema & row counts.
 * Intentionally excludes play_history track titles/artists so cross-guild listening
 * history can never leak through this route.
 */
export const OWNER_SQLITE_COUNTS_SCRIPT = `
import json, os, sqlite3, sys, urllib.parse
db_path = urllib.parse.quote(os.path.abspath(sys.argv[1]), safe="/:")
conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
cur = conn.cursor()
def scalar(sql):
    try:
        row = cur.execute(sql).fetchone()
        return int(row[0]) if row and row[0] is not None else 0
    except Exception:
        return 0
table_count = scalar("SELECT COUNT(*) FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'")
print(json.dumps({
    "schemaReady": table_count > 0,
    "tableCount": table_count,
    "guildCount": scalar("SELECT COUNT(*) FROM guild_settings"),
    "playlistCount": scalar("SELECT COUNT(*) FROM playlists"),
    "favoritesCount": scalar("SELECT COUNT(*) FROM favorites"),
    "historyCount": scalar("SELECT COUNT(*) FROM play_history"),
    "snapshotCount": scalar("SELECT COUNT(*) FROM queue_snapshots"),
}))
conn.close()
`;
