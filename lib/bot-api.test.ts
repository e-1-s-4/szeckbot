import test from "node:test";
import assert from "node:assert/strict";
import {
  clampLyricOffset,
  findActiveLyricIndex,
  formatTrackDuration,
  resolveEffectiveSpeed,
  resolveWebSocketUrl,
  type FilterProfilePayload,
} from "./bot-api.ts";

function makeProfile(overrides: Partial<FilterProfilePayload> = {}): FilterProfilePayload {
  return {
    key: "off",
    label: "Off",
    speed: 1.0,
    pitch: 1.0,
    bass: 0,
    treble: 0,
    loudnorm: false,
    compressor: false,
    stereoWidth: 1.0,
    mono: false,
    vocalBoost: false,
    reverb: 0,
    echo: false,
    eqBands: [0, 0, 0, 0, 0, 0, 0, 0, 0, 0],
    ...overrides,
  };
}

test("resolveEffectiveSpeed prefers authoritative top-level effectiveSpeed", () => {
  const speed = resolveEffectiveSpeed({
    effectiveSpeed: 1.375,
    filterProfile: makeProfile({ key: "nightcore", speed: 1.0, effectiveSpeed: 1.25 }),
  });
  assert.equal(speed, 1.375);
});

test("resolveEffectiveSpeed falls back to filterProfile.effectiveSpeed", () => {
  const speed = resolveEffectiveSpeed({
    filterProfile: makeProfile({ key: "custom", speed: 1.0, effectiveSpeed: 0.85 }),
  });
  assert.equal(speed, 0.85);
});

test("resolveEffectiveSpeed derives preset multipliers matching Python FilterProfile", () => {
  assert.equal(
    resolveEffectiveSpeed({ filterProfile: makeProfile({ key: "nightcore", speed: 1.0 }) }),
    1.25,
  );
  assert.equal(
    resolveEffectiveSpeed({ filterProfile: makeProfile({ key: "vaporwave", speed: 1.0 }) }),
    0.8,
  );
  assert.equal(
    resolveEffectiveSpeed({ filterProfile: makeProfile({ key: "daycore", speed: 1.0 }) }),
    0.85,
  );
  assert.equal(
    resolveEffectiveSpeed({ filterProfile: makeProfile({ key: "slowed_reverb", speed: 1.0 }) }),
    0.85,
  );
  assert.equal(
    resolveEffectiveSpeed({ filterProfile: makeProfile({ key: "chipmunk", speed: 1.0 }) }),
    1.4,
  );
  assert.equal(
    resolveEffectiveSpeed({ filterProfile: makeProfile({ key: "lofi", speed: 1.0 }) }),
    0.96,
  );
  assert.ok(
    Math.abs(
      resolveEffectiveSpeed({ filterProfile: makeProfile({ key: "nightcore", speed: 1.2 }) }) - 1.5,
    ) < 1e-6,
  );
});

test("resolveEffectiveSpeed clamps non-finite and out-of-range values", () => {
  assert.equal(
    resolveEffectiveSpeed({
      effectiveSpeed: Number.NaN,
      filterProfile: makeProfile({ speed: Number.POSITIVE_INFINITY }),
    }),
    1.0,
  );
  assert.equal(
    resolveEffectiveSpeed({ effectiveSpeed: 10.0, filterProfile: makeProfile() }),
    4.0,
  );
  assert.equal(
    resolveEffectiveSpeed({ effectiveSpeed: 0.1, filterProfile: makeProfile() }),
    0.5,
  );
});

test("findActiveLyricIndex handles empty arrays, lead time, and boundaries", () => {
  assert.equal(findActiveLyricIndex([], 10), -1);
  assert.equal(findActiveLyricIndex(null, 10), -1);
  assert.equal(findActiveLyricIndex([{ time: 5, text: "A" }], Number.NaN), -1);

  const lines = [
    { time: 4.0, text: "First" },
    { time: 10.0, text: "Second" },
    { time: 18.0, text: "Third" },
  ];
  assert.equal(findActiveLyricIndex(lines, 1.0), -1);
  // Lead window (+0.35s) activates 4.0 line at 3.7s
  assert.equal(findActiveLyricIndex(lines, 3.7), 0);
  assert.equal(findActiveLyricIndex(lines, 9.5), 0);
  assert.equal(findActiveLyricIndex(lines, 10.0), 1);
  assert.equal(findActiveLyricIndex(lines, 99.0), 2);
});

test("findActiveLyricIndex applies positive and negative timing offsets", () => {
  const lines = [
    { time: 5.0, text: "One" },
    { time: 10.0, text: "Two" },
  ];
  // Positive offset brings the next line in earlier
  assert.equal(findActiveLyricIndex(lines, 8.8, 1.0), 1);
  // Negative offset delays the transition
  assert.equal(findActiveLyricIndex(lines, 10.2, -1.0), 0);
  // Non-finite offset degrades cleanly to 0
  assert.equal(findActiveLyricIndex(lines, 10.0, Number.NaN), 1);
});

test("clampLyricOffset bounds and rounds per-track lyric offsets", () => {
  assert.equal(clampLyricOffset(0), 0);
  assert.equal(clampLyricOffset(1.54), 1.5);
  assert.equal(clampLyricOffset(-2.06), -2.1);
  assert.equal(clampLyricOffset(25), 10);
  assert.equal(clampLyricOffset(-99), -10);
  assert.equal(clampLyricOffset(Number.NaN), 0);
});

test("resolveWebSocketUrl rewrites wildcard hosts and upgrades ws on https origins", () => {
  const originalWindow = (globalThis as { window?: unknown }).window;
  try {
    (globalThis as { window?: unknown }).window = {
      location: {
        hostname: "dashboard.example.com",
        host: "dashboard.example.com",
        protocol: "https:",
      },
    };
    assert.equal(
      resolveWebSocketUrl("ws://0.0.0.0:8765/ws"),
      "wss://dashboard.example.com:8765/ws",
    );
    assert.equal(
      resolveWebSocketUrl("ws://[::]:8765/ws", "tok123"),
      "wss://dashboard.example.com:8765/ws?token=tok123",
    );
    assert.equal(
      resolveWebSocketUrl(""),
      "wss://dashboard.example.com:8765/ws",
    );
    (globalThis as { window?: unknown }).window = {
      location: {
        hostname: "12345.discordsays.com",
        host: "12345.discordsays.com",
        protocol: "https:",
      },
    };
    assert.equal(
      resolveWebSocketUrl("ws://127.0.0.1:8765/ws"),
      "wss://12345.discordsays.com/.proxy/ws",
    );
  } finally {
    (globalThis as { window?: unknown }).window = originalWindow;
  }
});

test("formatTrackDuration distinguishes live streams and unknown durations", () => {
  assert.equal(formatTrackDuration(185, false), "3:05");
  assert.equal(formatTrackDuration(3725, false), "1:02:05");
  assert.equal(formatTrackDuration(null, true), "LIVE");
  assert.equal(formatTrackDuration(180, true), "LIVE");
  assert.equal(formatTrackDuration(null, false), "--:--");
  assert.equal(formatTrackDuration(0, false), "--:--");
  assert.equal(formatTrackDuration(Number.NaN, false), "--:--");
});
