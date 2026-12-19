import test from "node:test";
import assert from "node:assert/strict";
import {
  BUILTIN_PRESETS,
  ZERO_EQ,
  buildDiscordFilterCommand,
  buildPreviewFiltergraph,
  type FilterConfig,
} from "./filter-engine";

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
