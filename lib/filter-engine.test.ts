import test from "node:test";
import assert from "node:assert/strict";
import {
  BUILTIN_PRESETS,
  PRESET_CATEGORIES,
  ZERO_EQ,
  buildDiscordFilterCommand,
  buildPreviewFiltergraph,
  decodeFilterPresetCode,
  encodeFilterPresetCode,
  getPresetCategory,
  type FilterConfig,
} from "./filter-engine.ts";

test("off preset builds clean passthrough and off slash command", () => {
  const off = BUILTIN_PRESETS.find((p) => p.key === "off");
  assert.ok(off);
  assert.match(buildPreviewFiltergraph(off), /clean passthrough/);
  assert.equal(buildDiscordFilterCommand(off), "/filter preset name:off");
});

test("10-band EQ generates equalizer stages and /filter eq command", () => {
  const eqConfig: FilterConfig = {
    key: "eq",
    label: "Custom EQ",
    speed: 1.0,
    pitch: 1.0,
    bass: 0,
    treble: 0,
    loudnorm: false,
    vocalBoost: false,
    compressor: false,
    stereoWidth: 1.0,
    mono: false,
    reverb: 0,
    echo: false,
    eqBands: [6, 0, 0, 0, 0, 0, 0, 0, 0, -4],
  };

  const graph = buildPreviewFiltergraph(eqConfig);
  assert.match(graph, /equalizer=f=31:width_type=h:width=24:g=6\.0/);
  assert.match(graph, /equalizer=f=16000:width_type=h:width=11200:g=-4\.0/);
  assert.match(graph, /alimiter=limit=0\.95:attack=5:release=50:level=disabled/);
  assert.equal(buildDiscordFilterCommand(eqConfig), "/filter eq b31:6 b16k:-4");
});

test("extreme speed chains atempo stages within FFmpeg 0.5-2.0 range", () => {
  const fast: FilterConfig = {
    key: "custom",
    label: "Fast",
    speed: 2.5,
    pitch: 1.0,
    bass: 0,
    treble: 0,
    loudnorm: true,
    vocalBoost: false,
    compressor: false,
    stereoWidth: 1.0,
    mono: false,
    reverb: 0,
    echo: false,
    eqBands: [...ZERO_EQ],
  };
  const graph = buildPreviewFiltergraph(fast);
  assert.match(graph, /atempo=2\.0,atempo=1\.2500/);
  assert.match(graph, /loudnorm=I=-16:TP=-1\.5:LRA=11/);
  const cmd = buildDiscordFilterCommand(fast);
  assert.match(cmd, /^\/filter custom /);
  assert.match(cmd, /speed:2\.50/);
  assert.match(cmd, /loudnorm:True/);
});

test("bassboost preset does not double-boost via eqBands and emits preset command", () => {
  const bb = BUILTIN_PRESETS.find((p) => p.key === "bassboost");
  assert.ok(bb);
  assert.deepEqual(bb.eqBands, ZERO_EQ);
  const graph = buildPreviewFiltergraph(bb);
  assert.equal(
    graph,
    "equalizer=f=60:width_type=h:width=50:g=9,equalizer=f=120:width_type=h:width=80:g=5,alimiter=limit=0.95:attack=5:release=50:level=disabled",
  );
  assert.equal(buildDiscordFilterCommand(bb), "/filter preset name:bassboost");
  const bbWithLoudnorm = { ...bb, loudnorm: true };
  assert.doesNotMatch(buildPreviewFiltergraph(bbWithLoudnorm), /alimiter=/);
  const bbWithCompressor = { ...bb, compressor: true };
  assert.doesNotMatch(buildPreviewFiltergraph(bbWithCompressor), /alimiter=/);
});

test("electronic preset preserves compressor and emits /filter preset name:electronic", () => {
  const elec = BUILTIN_PRESETS.find((p) => p.key === "electronic");
  assert.ok(elec);
  assert.equal(elec.compressor, true);
  assert.equal(buildDiscordFilterCommand(elec), "/filter preset name:electronic");
  assert.match(buildPreviewFiltergraph(elec), /acompressor=/);
  // Toggling an extra flag must no longer emit the unmodified preset command.
  const modified = { ...elec, echo: true };
  assert.equal(buildDiscordFilterCommand(modified).startsWith("/filter custom "), true);
  assert.match(buildDiscordFilterCommand(modified), /compressor:True/);
  assert.match(buildDiscordFilterCommand(modified), /echo:True/);
});

test("all Python audio filter presets exist in BUILTIN_PRESETS", () => {
  const keys = new Set(BUILTIN_PRESETS.map((p) => p.key));
  for (const required of [
    "off",
    "bassboost",
    "bassboost_high",
    "nightcore",
    "vaporwave",
    "daycore",
    "chipmunk",
    "8d",
    "tremolo",
    "vibrato",
    "party",
    "karaoke",
    "treble",
    "soft",
    "slowed_reverb",
    "loudnorm",
    "vocal_boost",
    "compressor",
    "wide",
    "mono",
    "echo",
    "lofi",
    "electronic",
    "pop",
    "rock",
    "jazz",
    "classical",
  ]) {
    assert.ok(keys.has(required), `Missing preset: ${required}`);
  }
});

test("non-finite numeric values are sanitized cleanly", () => {
  const bad: FilterConfig = {
    key: "custom",
    label: "Bad",
    speed: Number.NaN,
    pitch: Number.POSITIVE_INFINITY,
    bass: Number.NaN,
    treble: Number.NEGATIVE_INFINITY,
    loudnorm: false,
    vocalBoost: false,
    compressor: false,
    stereoWidth: Number.NaN,
    mono: false,
    reverb: Number.NaN,
    echo: false,
    eqBands: [Number.NaN, 0, 0, 0, 0, 0, 0, 0, 0, 0],
  };
  assert.match(buildPreviewFiltergraph(bad), /clean passthrough/);
  assert.equal(buildDiscordFilterCommand(bad), "/filter preset name:off");
});

test("wide, echo, and party filtergraphs match Python DSP definitions", () => {
  assert.equal(BUILTIN_PRESETS.length, 27);
  const wide = BUILTIN_PRESETS.find((p) => p.key === "wide");
  const echo = BUILTIN_PRESETS.find((p) => p.key === "echo");
  const party = BUILTIN_PRESETS.find((p) => p.key === "party");
  assert.ok(wide && echo && party);
  assert.equal(buildPreviewFiltergraph(wide), "extrastereo=m=1.75");
  assert.equal(buildPreviewFiltergraph(echo), "aecho=0.8:0.75:260:0.35");
  assert.match(buildPreviewFiltergraph(party), /alimiter=limit=0\.95:attack=5:release=50:level=disabled/);
  assert.equal(buildDiscordFilterCommand(wide), "/filter preset name:wide");
  assert.equal(buildDiscordFilterCommand(echo), "/filter preset name:echo");
  assert.equal(buildDiscordFilterCommand(party), "/filter preset name:party");
});

test("encodeFilterPresetCode and decodeFilterPresetCode round-trip cleanly", () => {
  const custom: FilterConfig = {
    key: "custom",
    label: "Late Night Warm",
    speed: 0.92,
    pitch: 0.98,
    bass: 4.5,
    treble: -1.5,
    loudnorm: true,
    vocalBoost: true,
    compressor: false,
    stereoWidth: 1.35,
    mono: false,
    reverb: 0.28,
    echo: false,
    eqBands: [4, 2.5, 1, 0, -1, 0.5, 1.5, 2, 1, 0],
  };
  const code = encodeFilterPresetCode(custom);
  assert.ok(code.startsWith("szf1:"));
  const decoded = decodeFilterPresetCode(`  ${code}  `);
  assert.deepEqual(decoded, custom);
});

test("decodeFilterPresetCode rejects invalid, wrong-version, and oversized codes", () => {
  assert.equal(decodeFilterPresetCode(""), null);
  assert.equal(decodeFilterPresetCode("badprefix:abc"), null);
  assert.equal(decodeFilterPresetCode("szf1:!!!invalid!!!"), null);
  assert.equal(decodeFilterPresetCode(`szf1:${"a".repeat(2100)}`), null);
  const wrongVersion = Buffer.from(JSON.stringify({ v: 99, k: "off" })).toString("base64url");
  assert.equal(decodeFilterPresetCode(`szf1:${wrongVersion}`), null);
});

test("every built-in preset maps to a defined non-all category", () => {
  const validCategories = new Set(
    PRESET_CATEGORIES.map((c) => c.id).filter((id) => id !== "all"),
  );
  for (const preset of BUILTIN_PRESETS) {
    const category = getPresetCategory(preset.key);
    assert.ok(validCategories.has(category), `Unexpected category ${category} for ${preset.key}`);
  }
});

test("combined stacked boosts trigger alimiter protection", () => {
  const bassStack: FilterConfig = {
    key: "custom",
    label: "Bass Stack",
    speed: 1.0,
    pitch: 1.0,
    bass: 3.0,
    treble: 0,
    loudnorm: false,
    vocalBoost: false,
    compressor: false,
    stereoWidth: 1.0,
    mono: false,
    reverb: 0,
    echo: false,
    eqBands: [2.5, 0, 0, 0, 0, 0, 0, 0, 0, 0],
  };
  assert.match(buildPreviewFiltergraph(bassStack), /alimiter=limit=0\.95:attack=5:release=50:level=disabled/);

  const vocalStack: FilterConfig = {
    ...bassStack,
    bass: 0,
    vocalBoost: true,
    eqBands: [0, 0, 0, 0, 0, 1.0, 0, 0, 0, 0],
  };
  assert.match(buildPreviewFiltergraph(vocalStack), /alimiter=limit=0\.95:attack=5:release=50:level=disabled/);
});
