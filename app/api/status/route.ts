import { execFile } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { promisify } from "node:util";
import { NextRequest, NextResponse } from "next/server";

const execFileAsync = promisify(execFile);

export const dynamic = "force-dynamic";

interface BinaryProbe {
  name: string;
  available: boolean;
  version: string | null;
}

interface SqliteSummary {
  exists: boolean;
  path: string;
  schemaReady: boolean;
  tableCount: number;
  guildCount: number;
  playlistCount: number;
  favoritesCount: number;
  historyCount: number;
  snapshotCount: number;
  recentTracks: Array<{
    title: string;
    artist: string;
    provider: string;
    played_at: string;
  }>;
  topTracks: Array<{
    title: string;
    artist: string;
    plays: number;
  }>;
}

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

async function inspectSqlite(dbPath: string): Promise<SqliteSummary> {
  const empty: SqliteSummary = {
    exists: false,
    path: dbPath,
    schemaReady: false,
    tableCount: 0,
    guildCount: 0,
    playlistCount: 0,
    favoritesCount: 0,
    historyCount: 0,
    snapshotCount: 0,
    recentTracks: [],
    topTracks: [],
  };

  if (!fs.existsSync(dbPath)) {
    return empty;
  }

  const pyScript = `
import json, os, sqlite3, sys, urllib.parse
db_path = urllib.parse.quote(os.path.abspath(sys.argv[1]), safe="/:")
conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
conn.row_factory = sqlite3.Row
cur = conn.cursor()
def scalar(sql):
    try:
        row = cur.execute(sql).fetchone()
        return int(row[0]) if row and row[0] is not None else 0
    except Exception:
        return 0
def rows(sql):
    try:
        return [dict(r) for r in cur.execute(sql).fetchall()]
    except Exception:
        return []
table_count = scalar("SELECT COUNT(*) FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'")
print(json.dumps({
    "schemaReady": table_count > 0,
    "tableCount": table_count,
    "guildCount": scalar("SELECT COUNT(*) FROM guild_settings"),
    "playlistCount": scalar("SELECT COUNT(*) FROM playlists"),
    "favoritesCount": scalar("SELECT COUNT(*) FROM favorites"),
    "historyCount": scalar("SELECT COUNT(*) FROM play_history"),
    "snapshotCount": scalar("SELECT COUNT(*) FROM queue_snapshots"),
    "recentTracks": rows("SELECT title, artist, provider, played_at FROM play_history ORDER BY id DESC LIMIT 6"),
    "topTracks": rows("SELECT title, artist, COUNT(*) AS plays FROM play_history GROUP BY track_key ORDER BY plays DESC LIMIT 5"),
}))
conn.close()
`;

  try {
    const { stdout } = await execFileAsync("python3", ["-c", pyScript, dbPath], {
      encoding: "utf-8",
      timeout: 2000,
    });
    const parsed = JSON.parse(stdout) as Omit<SqliteSummary, "exists" | "path">;
    return {
      exists: true,
      path: dbPath,
      ...parsed,
    };
  } catch {
    return empty;
  }
}

function isLoopbackHost(req: NextRequest): boolean {
  const host = (req.headers.get("host") || "").split(":")[0].trim().toLowerCase();
  const localHosts = new Set(["localhost", "127.0.0.1", "::1"]);
  if (!localHosts.has(host)) {
    return false;
  }
  const forwardedRaw = req.headers.get("x-forwarded-for") || "";
  if (!forwardedRaw.trim()) {
    return true;
  }
  const hops = forwardedRaw
    .split(",")
    .map((h) => h.trim().toLowerCase())
    .filter(Boolean);
  return hops.every((hop) => localHosts.has(hop));
}

async function isAuthenticatedSession(req: NextRequest): Promise<boolean> {
  const cookie = req.headers.get("cookie") || "";
  const auth = req.headers.get("authorization") || "";
  if (!cookie.includes("szeckbot_session=") && !auth.toLowerCase().startsWith("bearer ")) {
    return false;
  }
  const baseUrl = (process.env.SZECKBOT_API_INTERNAL_URL || "http://127.0.0.1:8765").replace(
    /\/$/,
    "",
  );
  try {
    const res = await fetch(`${baseUrl}/api/auth/me`, {
      headers: {
        ...(cookie ? { cookie } : {}),
        ...(auth ? { authorization: auth } : {}),
      },
      cache: "no-store",
      signal: AbortSignal.timeout(1500),
    });
    if (!res.ok) {
      return false;
    }
    const payload = (await res.json()) as { authenticated?: boolean };
    return Boolean(payload.authenticated);
  } catch {
    return false;
  }
}

export async function GET(req: NextRequest) {
  const cwd = process.cwd();
  const defaultHealthPath = path.join(os.tmpdir(), "szeckbot.health");
  const envHealth = process.env.SZECKBOT_HEALTH_FILE?.trim();
  const healthPath = envHealth
    ? path.resolve(/*turbopackIgnore: true*/ cwd, envHealth)
    : defaultHealthPath;

  let heartbeat: {
    present: boolean;
    lastTimestamp: number | null;
    ageSeconds: number | null;
    healthy: boolean;
  } = {
    present: false,
    lastTimestamp: null,
    ageSeconds: null,
    healthy: false,
  };

  if (fs.existsSync(healthPath)) {
    try {
      const content = fs.readFileSync(healthPath, "utf-8").trim();
      const ts = Number.parseInt(content, 10);
      if (Number.isFinite(ts)) {
        const age = Math.max(0, Math.floor(Date.now() / 1000) - ts);
        heartbeat = {
          present: true,
          lastTimestamp: ts,
          ageSeconds: age,
          healthy: age < 45,
        };
      }
    } catch {
      // keep default offline state
    }
  }

  const publicOptIn = (process.env.SZECKBOT_PUBLIC_STATUS || "").toLowerCase() === "true";
  const authorized = (publicOptIn && isLoopbackHost(req)) || (await isAuthenticatedSession(req));

  const readAppVersion = (): string => {
    try {
      const toml = fs.readFileSync(path.join(cwd, "pyproject.toml"), "utf-8");
      const m = toml.match(/^\s*version\s*=\s*"([^"]+)"/m);
      return m?.[1]?.trim() || "2.7.0";
    } catch {
      return "2.7.0";
    }
  };
  const appVersion = readAppVersion();

  if (!authorized) {
    return NextResponse.json(
      {
        appVersion,
        checkedAt: new Date().toISOString(),
        restricted: true,
        env: null,
        heartbeat: {
          present: heartbeat.present,
          lastTimestamp: null,
          ageSeconds: null,
          healthy: heartbeat.healthy,
        },
        binaries: [],
        database: null,
      },
      {
        headers: {
          "Cache-Control": "no-store",
          "X-Content-Type-Options": "nosniff",
        },
      },
    );
  }

  const dbPath = path.resolve(
    /*turbopackIgnore: true*/ cwd,
    process.env.SZECKBOT_DB_PATH || "data/szeckbot.db",
  );
  const venvPython = path.join(cwd, ".venv/bin/python");
  const venvYtdlp = path.join(cwd, ".venv/bin/yt-dlp");
  const [binaries, database] = await Promise.all([
    Promise.all([
      probeBinary(fs.existsSync(venvPython) ? venvPython : "python3", ["--version"], "Python"),
      probeBinary("ffmpeg", ["-version"], "FFmpeg"),
      probeBinary("deno", ["--version"], "Deno"),
      probeBinary(fs.existsSync(venvYtdlp) ? venvYtdlp : "yt-dlp", ["--version"], "yt-dlp"),
    ]),
    inspectSqlite(dbPath),
  ]);

  return NextResponse.json(
    {
      appVersion,
      checkedAt: new Date().toISOString(),
      restricted: false,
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
      heartbeat,
      binaries,
      database,
    },
    {
      headers: {
        "Cache-Control": "no-store",
        "X-Content-Type-Options": "nosniff",
      },
    },
  );
}
