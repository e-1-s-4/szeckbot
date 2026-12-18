import { execFileSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { NextResponse } from "next/server";

export const dynamic = "force-dynamic";

interface BinaryProbe {
  name: string;
  available: boolean;
  version: string | null;
}

interface SqliteSummary {
  exists: boolean;
  path: string;
  schemaVersion: number | null;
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

function probeBinary(cmd: string, args: string[], name: string): BinaryProbe {
  try {
    const out = execFileSync(cmd, args, {
      encoding: "utf-8",
      timeout: 1500,
      stdio: ["ignore", "pipe", "ignore"],
    });
    const firstLine = out.split(/\r?\n/).find((l) => l.trim().length > 0) ?? null;
    return { name, available: true, version: firstLine ? firstLine.trim().slice(0, 90) : null };
  } catch {
    return { name, available: false, version: null };
  }
}

function inspectSqlite(dbPath: string): SqliteSummary {
  const empty: SqliteSummary = {
    exists: false,
    path: dbPath,
    schemaVersion: null,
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
import json, sqlite3, sys
db_path = sys.argv[1]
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
print(json.dumps({
    "schemaVersion": scalar("SELECT COALESCE(MAX(version), 0) FROM schema_migrations"),
    "guildCount": scalar("SELECT COUNT(*) FROM guild_settings"),
    "playlistCount": scalar("SELECT COUNT(*) FROM playlists"),
    "favoritesCount": scalar("SELECT COUNT(*) FROM favorites"),
    "historyCount": scalar("SELECT COUNT(*) FROM play_history"),
    "snapshotCount": scalar("SELECT COUNT(*) FROM queue_snapshots"),
    "recentTracks": rows("SELECT title, artist, provider, played_at FROM play_history ORDER BY id DESC LIMIT 6"),
    "topTracks": rows("SELECT title, artist, COUNT(*) AS plays FROM play_history GROUP BY track_key ORDER BY plays DESC LIMIT 5"),
}))
`;

  try {
    const raw = execFileSync("python3", ["-c", pyScript, dbPath], {
      encoding: "utf-8",
      timeout: 2000,
      stdio: ["ignore", "pipe", "ignore"],
    });
    const parsed = JSON.parse(raw) as Omit<SqliteSummary, "exists" | "path">;
    return {
      exists: true,
      path: dbPath,
      ...parsed,
    };
  } catch {
    return empty;
  }
}

export async function GET() {
  const cwd = process.cwd();
  const dbPath = path.resolve(cwd, process.env.SZECKBOT_DB_PATH || "data/szeckbot.db");
  const healthPath = path.resolve(
    cwd,
    process.env.SZECKBOT_HEALTH_FILE || "data/szeckbot.heartbeat"
  );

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

  const binaries = [
    probeBinary("python3", ["--version"], "Python"),
    probeBinary("ffmpeg", ["-version"], "FFmpeg"),
    probeBinary("deno", ["--version"], "Deno"),
    probeBinary("yt-dlp", ["--version"], "yt-dlp"),
  ];

  const database = inspectSqlite(dbPath);

  return NextResponse.json({
    appVersion: "1.1.0",
    checkedAt: new Date().toISOString(),
    env: {
      discordTokenConfigured: Boolean(process.env.DISCORD_TOKEN?.trim()),
      devGuildConfigured: Boolean(process.env.SZECKBOT_DEV_GUILD_ID?.trim()),
      sponsorblockEnabled: (process.env.SZECKBOT_SPONSORBLOCK_ENABLED || "true").toLowerCase() !== "false",
      logLevel: process.env.SZECKBOT_LOG_LEVEL || "INFO",
    },
    heartbeat,
    binaries,
    database,
  });
}
