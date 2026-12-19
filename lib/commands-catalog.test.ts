import test from "node:test";
import assert from "node:assert/strict";
import { COMMAND_CATALOG } from "./commands-catalog.ts";

test("command catalog includes core, discovery, social, moderation, and orchestra commands", () => {
  assert.ok(COMMAND_CATALOG.length >= 25);
  const joined = COMMAND_CATALOG.map((c) => c.command).join("\n");
  for (const expected of [
    "/play",
    "Add to Queue",
    "/queue",
    "/playlist",
    "/radio",
    "/dj",
    "/wrapped",
    "/leaderboard",
    "/quiz",
    "/soundboard",
    "/privacy",
    "/instances",
    "/settings",
  ]) {
    assert.ok(joined.includes(expected), `Expected catalog to include ${expected}`);
  }
});
