import assert from "node:assert/strict";
import test from "node:test";
import type { PlayerStatePayload } from "./bot-api.ts";
import {
  activityPresenceKey,
  buildActivityPresencePayload,
} from "./discord-activity-presence.ts";

function makeBaseState(overrides: Partial<PlayerStatePayload> = {}): PlayerStatePayload {
  return {
    guildId: "12345",
    botIndex: 0,
    state: "playing",
    audioBackend: "ffmpeg",
    activeBackend: "ffmpeg",
    volume: 80,
    loopMode: "off",
    autoplay: false,
    autoplayMode: "balanced",
    crossfadeSeconds: 0,
    positionSeconds: 30,
    serverTimeMs: 1_700_000_000_000,
    effectiveSpeed: 1,
    filterProfile: {
      key: "lofi",
      label: "Lo-Fi",
      speed: 1,
      pitch: 1,
      bass: 0,
      treble: 0,
      loudnorm: false,
      compressor: false,
      stereoWidth: 1,
      mono: false,
      vocalBoost: false,
      reverb: 0,
      echo: false,
      eqBands: [0, 0, 0, 0, 0, 0, 0, 0, 0, 0],
    },
    current: {
      trackId: "t1",
      title: "Midnight City",
      artist: "M83",
      webpageUrl: "https://example.com/track",
      provider: "youtube",
      duration: 243,
      thumbnailUrl: "https://i.ytimg.com/vi/abc/hqdefault.jpg",
      requesterId: "1",
      requesterName: "Alice",
      browserPlayable: false,
      isLive: false,
    },
    queue: [],
    queueLength: 0,
    canUndo: false,
    voteSkips: { count: 0, threshold: 1, userVoted: false },
    voiceChannel: {
      id: "999",
      name: "Lounge",
      members: [
        { id: "1", name: "Alice", avatarUrl: null, deaf: false },
        { id: "2", name: "Bob", avatarUrl: null, deaf: false },
      ],
    },
    orchestra: [],
    permissions: { role: "dj", canControl: true, isDj: true, isAdmin: false },
    ...overrides,
  };
}

test("buildActivityPresencePayload formats playing track with timestamps, art, and party", () => {
  const nowMs = 1_700_000_100_000;
  const payload = buildActivityPresencePayload(makeBaseState(), { guildId: "12345", nowMs });
  assert.equal(payload.type, 2);
  assert.equal(payload.details, "Midnight City");
  assert.equal(payload.state, "by M83");
  assert.equal(payload.assets?.large_image, "https://i.ytimg.com/vi/abc/hqdefault.jpg");
  assert.equal(payload.assets?.large_text, "Szeckbot · lofi");
  assert.deepEqual(payload.timestamps, {
    start: nowMs - 30_000,
    end: nowMs - 30_000 + 243_000,
  });
  assert.deepEqual(payload.party, { id: "sz:12345", size: [2, 25] });
});

test("buildActivityPresencePayload handles paused, live, obfuscated VC, and non-HTTPS thumbnails", () => {
  const paused = buildActivityPresencePayload(
    makeBaseState({
      state: "paused",
      current: {
        ...makeBaseState().current!,
        thumbnailUrl: "http://insecure.example.com/art.png",
      },
      voiceChannel: {
        id: "999",
        name: "Private voice channel",
        obfuscated: true,
        members: [{ id: "1", name: "Alice", avatarUrl: null, deaf: false }],
      },
    }),
    { guildId: "12345", nowMs: 1_700_000_100_000 },
  );
  assert.equal(paused.state, "Paused · M83");
  assert.equal(paused.timestamps, undefined);
  assert.equal(paused.assets?.large_image, undefined);
  assert.equal(paused.party, undefined);

  const live = buildActivityPresencePayload(
    makeBaseState({
      current: { ...makeBaseState().current!, isLive: true, duration: null },
    }),
    { guildId: "12345", nowMs: 1_700_000_100_000 },
  );
  assert.equal(live.state, "LIVE · M83");
  assert.deepEqual(live.timestamps, { start: 1_700_000_070_000 });
});

test("buildActivityPresencePayload returns idle status and activityPresenceKey quantizes jitter", () => {
  const idle = buildActivityPresencePayload(null);
  assert.equal(idle.type, 2);
  assert.equal(idle.details, "Szeckbot · Idle");
  assert.equal(idle.state, "Queue a track with /play");

  const a = buildActivityPresencePayload(makeBaseState(), { nowMs: 1_700_000_100_000 });
  const b = buildActivityPresencePayload(makeBaseState(), { nowMs: 1_700_000_100_800 });
  assert.equal(activityPresenceKey(a), activityPresenceKey(b));
});
