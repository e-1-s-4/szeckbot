import { execFile } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { promisify } from "node:util";
import { NextRequest, NextResponse } from "next/server";
import {
  type BinaryProbe,
  type HeartbeatSnapshot,
  OWNER_SQLITE_COUNTS_SCRIPT,
  type SqliteCountsSummary,
  type StatusSessionAccess,
  type TopTrackEntry,
  buildStatusResponse,
  parseAuthMeAccess,
  parseScopedTopTracks,
  resolveStatusAccessLevel,
} from "@/lib/status-access";

const execFileAsync = promisify(execFile);

export const dynamic = "force-dynamic";

async function probeBinary(cmd: string, args: string[], name: string): Promise<BinaryProbe> {
  try {
    const { stdout } = await execFileAsync(cmd, args, {
      encoding: "utf-8",
      timeout: 1500,
    });
    const firstLine = stdout.split(/\r?\n/).find((l) => l.trim().length > 0) ?? null;
    return { name, available: true, version: firstLine ? firstLine.trim().slice(0, 90) : null };
  } catch {
    return { name, available: false, version: null };
  }
}

async function inspectSqliteCounts(dbPath: string): Promise<SqliteCountsSummary> {
  const empty: SqliteCountsSummary = {
    exists: false,
    path: dbPath,
    schemaReady: false,
    tableCount: 0,
    guildCount: 0,
    playlistCount: 0,
    favoritesCount: 0,
    historyCount: 0,
    snapshotCount: 0,
  };

  if (!fs.existsSync(dbPath)) {
    return empty;
  }

  try {
    const { stdout } = await execFileAsync("python3", ["-c", OWNER_SQLITE_COUNTS_SCRIPT, dbPath], {
      encoding: "utf-8",
      timeout: 2000,
    });
    const parsed = JSON.parse(stdout) as Omit<SqliteCountsSummary, "exists" | "path">;
    return {
      exists: true,
      path: dbPath,
      ...parsed,
    };
  } catch {
    return empty;
  }
}

function botApiBaseUrl(): string {
  return (process.env.SZECKBOT_API_INTERNAL_URL || "http://127.0.0.1:8765").replace(/\/$/, "");
}

function extractCallerAuthHeaders(req: NextRequest): HeadersInit | null {
  const cookie = req.headers.get("cookie") || "";
  const auth = req.headers.get("authorization") || "";
  if (!cookie.includes("szeckbot_session=") && !auth.toLowerCase().startsWith("bearer ")) {
    return null;
  }
  return {
    ...(cookie ? { cookie } : {}),
    ...(auth ? { authorization: auth } : {}),
  };
}

async function fetchSessionAccess(authHeaders: HeadersInit | null): Promise<StatusSessionAccess> {
  if (!authHeaders) {
    return { authenticated: false, isBotOwner: false, userId: null };
  }
  try {
    const res = await fetch(`${botApiBaseUrl()}/api/auth/me`, {
      headers: authHeaders,
      cache: "no-store",
      signal: AbortSignal.timeout(1500),
    });
    if (!res.ok) {
      return { authenticated: false, isBotOwner: false, userId: null };
    }
    const payload: unknown = await res.json();
    return parseAuthMeAccess(payload);
  } catch {
    return { authenticated: false, isBotOwner: false, userId: null };
  }
}

async function fetchScopedTopTracks(authHeaders: HeadersInit | null): Promise<TopTrackEntry[]> {
  if (!authHeaders) {
    return [];
  }
  try {
    const res = await fetch(`${botApiBaseUrl()}/api/top-songs?limit=5`, {
      headers: authHeaders,
      cache: "no-store",
      signal: AbortSignal.timeout(1500),
    });
    if (!res.ok) {
      return [];
    }
    const payload: unknown = await res.json();
    return parseScopedTopTracks(payload);
  } catch {
    return [];
  }
}

function readHeartbeat(cwd: string): HeartbeatSnapshot {
  const defaultHealthPath = path.join(os.tmpdir(), "szeckbot.health");
  const envHealth = process.env.SZECKBOT_HEALTH_FILE?.trim();
  const healthPath = envHealth
    ? path.resolve(/*turbopackIgnore: true*/ cwd, envHealth)
    : defaultHealthPath;

  const empty: HeartbeatSnapshot = {
    present: false,
    lastTimestamp: null,
    ageSeconds: null,
    healthy: false,
  };

  if (!fs.existsSync(healthPath)) {
    return empty;
  }

  try {
    const content = fs.readFileSync(healthPath, "utf-8").trim();
    const ts = Number.parseInt(content, 10);
    if (Number.isFinite(ts)) {
      const age = Math.max(0, Math.floor(Date.now() / 1000) - ts);
      return {
        present: true,
        lastTimestamp: ts,
        ageSeconds: age,
        healthy: age < 45,
      };
    }
  } catch {
    // keep default offline state
  }
  return empty;
}

function readAppVersion(cwd: string): string {
  try {
    const toml = fs.readFileSync(path.join(cwd, "pyproject.toml"), "utf-8");
    const m = toml.match(/^\s*version\s*=\s*"([^"]+)"/m);
    return m?.[1]?.trim() || "2.7.0";
  } catch {
    return "2.7.0";
  }
}

const RESPONSE_HEADERS = {
  "Cache-Control": "no-store",
  "X-Content-Type-Options": "nosniff",
};

export async function GET(req: NextRequest) {
  const cwd = process.cwd();
  const appVersion = readAppVersion(cwd);
  const heartbeat = readHeartbeat(cwd);
  const publicOptIn = (process.env.SZECKBOT_PUBLIC_STATUS || "").toLowerCase() === "true";

  const authHeaders = extractCallerAuthHeaders(req);
  const session = await fetchSessionAccess(authHeaders);
  const accessLevel = resolveStatusAccessLevel(session, publicOptIn);

  if (accessLevel === "anonymous" || accessLevel === "public") {
    return NextResponse.json(
      buildStatusResponse({ appVersion, accessLevel, heartbeat }),
      { headers: RESPONSE_HEADERS },
    );
  }

  if (accessLevel === "member") {
    const scopedTopTracks = await fetchScopedTopTracks(authHeaders);
    return NextResponse.json(
      buildStatusResponse({
        appVersion,
        accessLevel,
        heartbeat,
        scopedTopTracks,
      }),
      { headers: RESPONSE_HEADERS },
    );
  }

  const dbPath = path.resolve(
    /*turbopackIgnore: true*/ cwd,
    process.env.SZECKBOT_DB_PATH || "data/szeckbot.db",
  );
  const venvPython = path.join(cwd, ".venv/bin/python");
  const venvYtdlp = path.join(cwd, ".venv/bin/yt-dlp");

  const [binaries, databaseCounts, scopedTopTracks] = await Promise.all([
    Promise.all([
      probeBinary(fs.existsSync(venvPython) ? venvPython : "python3", ["--version"], "Python"),
      probeBinary("ffmpeg", ["-version"], "FFmpeg"),
      probeBinary("deno", ["--version"], "Deno"),
      probeBinary(fs.existsSync(venvYtdlp) ? venvYtdlp : "yt-dlp", ["--version"], "yt-dlp"),
    ]),
    inspectSqliteCounts(dbPath),
    fetchScopedTopTracks(authHeaders),
  ]);

  return NextResponse.json(
    buildStatusResponse({
      appVersion,
      accessLevel: "owner",
      heartbeat,
      env: {
        discordTokenConfigured: Boolean(process.env.DISCORD_TOKEN?.trim()),
        devGuildConfigured: Boolean(process.env.SZECKBOT_DEV_GUILD_ID?.trim()),
        sponsorblockEnabled:
          (process.env.SZECKBOT_SPONSORBLOCK_ENABLED || "true").toLowerCase() !== "false",
        logLevel: process.env.SZECKBOT_LOG_LEVEL || "INFO",
        audioBackend: (() => {
          const raw = (process.env.SZECKBOT_AUDIO_BACKEND || "ffmpeg").trim().toLowerCase();
          return raw === "lavalink" || raw === "auto" ? raw : "ffmpeg";
        })(),
        lavalinkNodesConfigured: Boolean(process.env.SZECKBOT_LAVALINK_NODES?.trim()),
      },
      binaries,
      databaseCounts,
      scopedTopTracks,
    }),
    { headers: RESPONSE_HEADERS },
  );
}
