import assert from "node:assert/strict";
import test from "node:test";
import { handleMockBotRequest, isMockModeEnabled } from "./mock-bot-api.ts";

test("isMockModeEnabled defaults to false, respects MOCK_MODE=true, and blocks production", () => {
  const prev = process.env.MOCK_MODE;
  const prevSzeck = process.env.SZECKBOT_MOCK_MODE;
  const prevEnv = process.env.NODE_ENV;
  const prevAllow = process.env.SZECKBOT_ALLOW_MOCK_IN_PROD;
  const envRecord = process.env as Record<string, string | undefined>;
  try {
    delete process.env.MOCK_MODE;
    delete process.env.SZECKBOT_MOCK_MODE;
    delete process.env.SZECKBOT_ALLOW_MOCK_IN_PROD;
    envRecord.NODE_ENV = "test";
    assert.equal(isMockModeEnabled(), false);

    process.env.MOCK_MODE = "true";
    assert.equal(isMockModeEnabled(), true);

    envRecord.NODE_ENV = "production";
    assert.equal(isMockModeEnabled(), false);

    process.env.SZECKBOT_ALLOW_MOCK_IN_PROD = "true";
    assert.equal(isMockModeEnabled(), true);
  } finally {
    if (prev === undefined) delete process.env.MOCK_MODE;
    else process.env.MOCK_MODE = prev;
    if (prevSzeck === undefined) delete process.env.SZECKBOT_MOCK_MODE;
    else process.env.SZECKBOT_MOCK_MODE = prevSzeck;
    if (prevEnv === undefined) delete envRecord.NODE_ENV;
    else envRecord.NODE_ENV = prevEnv;
    if (prevAllow === undefined) delete process.env.SZECKBOT_ALLOW_MOCK_IN_PROD;
    else process.env.SZECKBOT_ALLOW_MOCK_IN_PROD = prevAllow;
  }
});

test("mock backend serves auth/me, guilds, and player state cleanly", async () => {
  const me = await handleMockBotRequest("GET", ["auth", "me"], new URLSearchParams());
  assert.equal(me.status, 200);
  const meBody = me.body as { authenticated: boolean; mockMode: boolean };
  assert.equal(meBody.authenticated, true);
  assert.equal(meBody.mockMode, true);

  const guilds = await handleMockBotRequest("GET", ["guilds"], new URLSearchParams());
  assert.equal(guilds.status, 200);
  const gBody = guilds.body as { guilds: Array<{ id: string }> };
  assert.ok(gBody.guilds.length > 0);

  const paused = await handleMockBotRequest(
    "POST",
    ["guilds", gBody.guilds[0].id, "player", "pause"],
    new URLSearchParams(),
  );
  assert.equal(paused.status, 200);
  assert.equal((paused.body as { state: { state: string } }).state.state, "paused");

  const resumed = await handleMockBotRequest(
    "POST",
    ["guilds", gBody.guilds[0].id, "player", "resume"],
    new URLSearchParams(),
  );
  assert.equal((resumed.body as { state: { state: string } }).state.state, "playing");
});

test("mock backend enforces seek, volume, loop, autoplay, and queue parity", async () => {
  const gid = "900000000000000101";
  const badSeek = await handleMockBotRequest(
    "POST",
    ["guilds", gid, "player", "seek"],
    new URLSearchParams(),
    JSON.stringify({ position: "nan" }),
  );
  assert.equal(badSeek.status, 400);

  const goodSeek = await handleMockBotRequest(
    "POST",
    ["guilds", gid, "player", "seek"],
    new URLSearchParams(),
    JSON.stringify({ position: 42 }),
  );
  assert.equal(goodSeek.status, 200);
  assert.equal((goodSeek.body as { state: { positionSeconds: number } }).state.positionSeconds, 42);

  const badVol = await handleMockBotRequest(
    "POST",
    ["guilds", gid, "player", "volume"],
    new URLSearchParams(),
    JSON.stringify({ volume: 12.5 }),
  );
  assert.equal(badVol.status, 400);

  const badLoop = await handleMockBotRequest(
    "POST",
    ["guilds", gid, "player", "loop"],
    new URLSearchParams(),
    JSON.stringify({ mode: "bogus" }),
  );
  assert.equal(badLoop.status, 400);

  const goodLoop = await handleMockBotRequest(
    "POST",
    ["guilds", gid, "player", "loop"],
    new URLSearchParams(),
    JSON.stringify({ mode: "queue" }),
  );
  assert.equal(goodLoop.status, 200);
  assert.equal((goodLoop.body as { state: { loopMode: string } }).state.loopMode, "queue");

  const skip = await handleMockBotRequest(
    "POST",
    ["guilds", gid, "player", "skip"],
    new URLSearchParams(),
  );
  assert.equal(skip.status, 200);
  const skipBody = skip.body as { votes: number; threshold: number };
  assert.equal(skipBody.votes, 1);
  assert.equal(skipBody.threshold, 1);

  const badAutoplay = await handleMockBotRequest(
    "POST",
    ["guilds", gid, "player", "autoplay"],
    new URLSearchParams(),
    JSON.stringify({ mode: "invalid" }),
  );
  assert.equal(badAutoplay.status, 400);

  const badRemove = await handleMockBotRequest(
    "DELETE",
    ["guilds", gid, "queue", "999"],
    new URLSearchParams(),
  );
  assert.equal(badRemove.status, 400);
});
