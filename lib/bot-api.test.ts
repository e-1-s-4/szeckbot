import test from "node:test";
import assert from "node:assert/strict";
import { resolveEffectiveSpeed, type FilterProfilePayload } from "./bot-api.ts";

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
