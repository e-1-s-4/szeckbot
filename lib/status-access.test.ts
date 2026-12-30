import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import test from "node:test";
import {
  OWNER_SQLITE_COUNTS_SCRIPT,
  buildStatusResponse,
  parseAuthMeAccess,
  parseScopedTopTracks,
  resolveStatusAccessLevel,
} from "./status-access.ts";

const SAMPLE_HEARTBEAT = {
  present: true,
  lastTimestamp: 1_700_000_000,
  ageSeconds: 4,
  healthy: true,
};

test("parseAuthMeAccess distinguishes anonymous, non-owner member, and bot owner", () => {
  assert.deepEqual(parseAuthMeAccess(null), {
    authenticated: false,
    isBotOwner: false,
    userId: null,
  });

  assert.deepEqual(parseAuthMeAccess({ authenticated: false, user: { id: "1", isBotOwner: true } }), {
    authenticated: false,
    isBotOwner: false,
    userId: null,
  });

  assert.deepEqual(parseAuthMeAccess({ authenticated: true, user: { id: "222", isBotOwner: false } }), {
    authenticated: true,
    isBotOwner: false,
    userId: "222",
  });

  // Missing isBotOwner must fail closed to false.
  assert.deepEqual(parseAuthMeAccess({ authenticated: true, user: { id: "333" } }), {
    authenticated: true,
    isBotOwner: false,
    userId: "333",
  });

  assert.deepEqual(parseAuthMeAccess({ authenticated: true, user: { id: "999", isBotOwner: true } }), {
    authenticated: true,
    isBotOwner: true,
    userId: "999",
  });
});

test("resolveStatusAccessLevel enforces owner > member > public > anonymous precedence", () => {
  const anon = { authenticated: false, isBotOwner: false, userId: null };
  const member = { authenticated: true, isBotOwner: false, userId: "123" };
  const owner = { authenticated: true, isBotOwner: true, userId: "999" };

  assert.equal(resolveStatusAccessLevel(anon, false), "anonymous");
  assert.equal(resolveStatusAccessLevel(anon, true), "public");
  assert.equal(resolveStatusAccessLevel(member, false), "member");
  assert.equal(resolveStatusAccessLevel(member, true), "member");
  assert.equal(resolveStatusAccessLevel(owner, false), "owner");
  assert.equal(resolveStatusAccessLevel(owner, true), "owner");
});

test("public status never includes listening history, host diagnostics, db path, or env flags", () => {
  const body = buildStatusResponse({
    appVersion: "2.7.0",
    checkedAt: "2026-12-30T00:00:00.000Z",
    accessLevel: "public",
    heartbeat: SAMPLE_HEARTBEAT,
    env: {
      discordTokenConfigured: true,
      devGuildConfigured: true,
      sponsorblockEnabled: true,
      logLevel: "DEBUG",
      audioBackend: "lavalink",
      lavalinkNodesConfigured: true,
    },
    binaries: [{ name: "FFmpeg", available: true, version: "ffmpeg 7.1" }],
    databaseCounts: {
      exists: true,
      path: "/secret/data/szeckbot.db",
      schemaReady: true,
      tableCount: 12,
      guildCount: 2,
      playlistCount: 4,
      favoritesCount: 5,
      historyCount: 10,
      snapshotCount: 2,
    },
    scopedTopTracks: [{ title: "Private Guild Track", artist: "Artist", plays: 9 }],
  });

  assert.equal(body.restricted, true);
  assert.equal(body.publicStatus, true);
  assert.equal(body.ownerRequired, true);
  assert.equal(body.env, null);
  assert.deepEqual(body.binaries, []);
  assert.equal(body.database, null);
  assert.deepEqual(body.scopedTopTracks, []);
  assert.deepEqual(body.heartbeat, {
    present: true,
    lastTimestamp: null,
    ageSeconds: null,
    healthy: true,
  });
});

test("signed-in non-owner receives no host diagnostics and only guild-scoped top tracks", () => {
  const scoped = parseScopedTopTracks({
    ok: true,
    songs: [
      { title: "Guild A Song", artist: "Artist A", provider: "youtube", plays: 4 },
      { title: "", artist: "Ignored", plays: 99 },
    ],
  });

  const body = buildStatusResponse({
    appVersion: "2.7.0",
    accessLevel: "member",
    heartbeat: SAMPLE_HEARTBEAT,
    scopedTopTracks: scoped,
  });

  assert.equal(body.restricted, true);
  assert.equal(body.publicStatus, false);
  assert.equal(body.ownerRequired, true);
  assert.equal(body.env, null);
  assert.deepEqual(body.binaries, []);
  assert.equal(body.database, null);
  assert.equal(body.heartbeat.lastTimestamp, null);
  assert.equal(body.heartbeat.ageSeconds, null);
  assert.deepEqual(body.scopedTopTracks, [
    { title: "Guild A Song", artist: "Artist A", plays: 4 },
  ]);
});

test("bot owner gets host diagnostics and counts without unfiltered play_history rows", () => {
  const body = buildStatusResponse({
    appVersion: "2.7.0",
    accessLevel: "owner",
    heartbeat: SAMPLE_HEARTBEAT,
    env: {
      discordTokenConfigured: true,
      devGuildConfigured: false,
      sponsorblockEnabled: true,
      logLevel: "INFO",
      audioBackend: "ffmpeg",
      lavalinkNodesConfigured: false,
    },
    binaries: [{ name: "Python", available: true, version: "Python 3.12" }],
    databaseCounts: {
      exists: true,
      path: "/srv/szeckbot/data/szeckbot.db",
      schemaReady: true,
      tableCount: 14,
      guildCount: 2,
      playlistCount: 3,
      favoritesCount: 7,
      historyCount: 20,
      snapshotCount: 1,
    },
    scopedTopTracks: [{ title: "Owner Guild Track", artist: "Artist", plays: 3 }],
  });

  assert.equal(body.restricted, false);
  assert.equal(body.ownerRequired, false);
  assert.equal(body.heartbeat.lastTimestamp, 1_700_000_000);
  assert.equal(body.database?.guildCount, 2);
  assert.deepEqual(body.database?.recentTracks, []);
  assert.deepEqual(body.database?.topTracks, [
    { title: "Owner Guild Track", artist: "Artist", plays: 3 },
  ]);
});

test("OWNER_SQLITE_COUNTS_SCRIPT never leaks track titles from a seeded two-guild DB", () => {
  const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), "szeckbot-status-leak-"));
  const dbPath = path.join(tmpDir, "two_guild.db");
  try {
    const seedScript = `
import sqlite3, sys
conn = sqlite3.connect(sys.argv[1])
cur = conn.cursor()
cur.execute("CREATE TABLE guild_settings (guild_id INTEGER PRIMARY KEY)")
cur.execute("CREATE TABLE playlists (id INTEGER PRIMARY KEY, guild_id INTEGER)")
cur.execute("CREATE TABLE favorites (id INTEGER PRIMARY KEY, user_id INTEGER)")
cur.execute("CREATE TABLE queue_snapshots (guild_id INTEGER PRIMARY KEY)")
cur.execute("CREATE TABLE play_history (id INTEGER PRIMARY KEY, guild_id INTEGER, track_key TEXT, title TEXT, artist TEXT, provider TEXT, played_at TEXT)")
cur.execute("INSERT INTO guild_settings VALUES (1001), (2002)")
cur.execute("INSERT INTO play_history VALUES (1, 1001, 'k1', 'GuildOneTrack', 'Alpha', 'youtube', '2026-12-30')")
cur.execute("INSERT INTO play_history VALUES (2, 2002, 'k2', 'SECRET_GUILD_TWO_TRACK', 'Beta', 'soundcloud', '2026-12-30')")
conn.commit()
conn.close()
`;
    execFileSync("python3", ["-c", seedScript, dbPath]);
    const stdout = execFileSync("python3", ["-c", OWNER_SQLITE_COUNTS_SCRIPT, dbPath], {
      encoding: "utf-8",
    });

    assert.equal(stdout.includes("SECRET_GUILD_TWO_TRACK"), false);
    assert.equal(stdout.includes("GuildOneTrack"), false);
    const parsed = JSON.parse(stdout) as Record<string, unknown>;
    assert.equal(parsed.guildCount, 2);
    assert.equal(parsed.historyCount, 2);
    assert.equal("recentTracks" in parsed, false);
    assert.equal("topTracks" in parsed, false);
  } finally {
    fs.rmSync(tmpDir, { recursive: true, force: true });
  }
});
