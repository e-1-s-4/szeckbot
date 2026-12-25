export const EQ_BANDS = [
  { key: "b31", freq: 31, label: "31Hz" },
  { key: "b62", freq: 62, label: "62Hz" },
  { key: "b125", freq: 125, label: "125Hz" },
  { key: "b250", freq: 250, label: "250Hz" },
  { key: "b500", freq: 500, label: "500Hz" },
  { key: "b1k", freq: 1000, label: "1kHz" },
  { key: "b2k", freq: 2000, label: "2kHz" },
  { key: "b4k", freq: 4000, label: "4kHz" },
  { key: "b8k", freq: 8000, label: "8kHz" },
  { key: "b16k", freq: 16000, label: "16kHz" },
] as const;

export interface FilterConfig {
  key: string;
  label: string;
  speed: number;
  pitch: number;
  bass: number;
  treble: number;
  loudnorm: boolean;
  vocalBoost: boolean;
  compressor: boolean;
  stereoWidth: number;
  mono: boolean;
  reverb: number;
  echo: boolean;
  eqBands: number[];
}

export const ZERO_EQ = [0, 0, 0, 0, 0, 0, 0, 0, 0, 0];

export const BUILTIN_PRESETS: FilterConfig[] = [
  {
    key: "off",
    label: "Off (Clean)",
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
    eqBands: [...ZERO_EQ],
  },
  {
    key: "bassboost",
    label: "Bass Boost",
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
    eqBands: [...ZERO_EQ],
  },
  {
    key: "bassboost_high",
    label: "Heavy Bass",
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
    eqBands: [...ZERO_EQ],
  },
  {
    key: "vocal_boost",
    label: "Vocal Boost",
    speed: 1.0,
    pitch: 1.0,
    bass: 0,
    treble: 0,
    loudnorm: false,
    vocalBoost: true,
    compressor: false,
    stereoWidth: 1.0,
    mono: false,
    reverb: 0,
    echo: false,
    eqBands: [...ZERO_EQ],
  },
  {
    key: "nightcore",
    label: "Nightcore",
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
    eqBands: [...ZERO_EQ],
  },
  {
    key: "vaporwave",
    label: "Vaporwave",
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
    eqBands: [...ZERO_EQ],
  },
  {
    key: "daycore",
    label: "Daycore",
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
    eqBands: [...ZERO_EQ],
  },
  {
    key: "chipmunk",
    label: "Chipmunk",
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
    eqBands: [...ZERO_EQ],
  },
  {
    key: "8d",
    label: "8D Spatial",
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
    eqBands: [...ZERO_EQ],
  },
  {
    key: "tremolo",
    label: "Tremolo",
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
    eqBands: [...ZERO_EQ],
  },
  {
    key: "vibrato",
    label: "Vibrato",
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
    eqBands: [...ZERO_EQ],
  },
  {
    key: "party",
    label: "Party Mode",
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
    eqBands: [...ZERO_EQ],
  },
  {
    key: "mono",
    label: "Mono Mode",
    speed: 1.0,
    pitch: 1.0,
    bass: 0,
    treble: 0,
    loudnorm: false,
    vocalBoost: false,
    compressor: false,
    stereoWidth: 1.0,
    mono: true,
    reverb: 0,
    echo: false,
    eqBands: [...ZERO_EQ],
  },
  {
    key: "echo",
    label: "Concert Echo",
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
    echo: true,
    eqBands: [...ZERO_EQ],
  },
  {
    key: "wide",
    label: "Stereo Widener",
    speed: 1.0,
    pitch: 1.0,
    bass: 0,
    treble: 0,
    loudnorm: false,
    vocalBoost: false,
    compressor: false,
    stereoWidth: 1.75,
    mono: false,
    reverb: 0,
    echo: false,
    eqBands: [...ZERO_EQ],
  },
  {
    key: "electronic",
    label: "Electronic / Club",
    speed: 1.0,
    pitch: 1.0,
    bass: 0,
    treble: 0,
    loudnorm: false,
    vocalBoost: false,
    compressor: true,
    stereoWidth: 1.0,
    mono: false,
    reverb: 0,
    echo: false,
    eqBands: [5, 4, 2, 0, -1.5, 0, 1.5, 3, 4, 3],
  },
  {
    key: "lofi",
    label: "Lo-Fi Tape",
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
    eqBands: [...ZERO_EQ],
  },
  {
    key: "slowed_reverb",
    label: "Slowed + Reverb",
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
    eqBands: [...ZERO_EQ],
  },
  {
    key: "compressor",
    label: "Dynamic Compressor",
    speed: 1.0,
    pitch: 1.0,
    bass: 0,
    treble: 0,
    loudnorm: false,
    vocalBoost: false,
    compressor: true,
    stereoWidth: 1.0,
    mono: false,
    reverb: 0,
    echo: false,
    eqBands: [...ZERO_EQ],
  },
  {
    key: "karaoke",
    label: "Karaoke",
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
    eqBands: [...ZERO_EQ],
  },
  {
    key: "loudnorm",
    label: "Loudness Norm (EBU R128)",
    speed: 1.0,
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
  },
  {
    key: "treble",
    label: "Treble Boost",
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
    eqBands: [...ZERO_EQ],
  },
  {
    key: "soft",
    label: "Soft / Warm",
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
    eqBands: [...ZERO_EQ],
  },
  {
    key: "pop",
    label: "Pop",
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
    eqBands: [-1, 1.5, 3, 2.5, 0.5, -1, 1, 2.5, 2.5, 1],
  },
  {
    key: "rock",
    label: "Rock",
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
    eqBands: [4, 3, 1.5, -1, -1.5, 0.5, 2, 3.5, 3.5, 2.5],
  },
  {
    key: "jazz",
    label: "Jazz",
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
    eqBands: [2.5, 1.5, 0.5, 1.5, 0, -0.5, 1, 1.5, 2.5, 2],
  },
  {
    key: "classical",
    label: "Classical",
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
    eqBands: [3, 2, 1, 0, -1, -1, 0, 1.5, 2.5, 3],
  },
];

function finiteOr(value: number, fallback: number): number {
  return Number.isFinite(value) ? value : fallback;
}

function clamp(value: number, min: number, max: number, fallback: number): number {
  return Math.max(min, Math.min(max, finiteOr(value, fallback)));
}

function atempoChain(factor: number): string[] {
  const stages: string[] = [];
  let remaining = finiteOr(factor, 1.0);
  if (remaining <= 0) {
    return stages;
  }
  while (remaining > 2.0) {
    stages.push("atempo=2.0");
    remaining /= 2.0;
  }
  while (remaining < 0.5) {
    stages.push("atempo=0.5");
    remaining /= 0.5;
  }
  if (Math.abs(remaining - 1.0) > 0.005) {
    stages.push(`atempo=${remaining.toFixed(4)}`);
  }
  return stages;
}

function eqBandsEqual(a: number[], b: number[]): boolean {
  for (let i = 0; i < EQ_BANDS.length; i++) {
    if (Math.abs(finiteOr(a[i] ?? 0, 0) - finiteOr(b[i] ?? 0, 0)) > 0.1) {
      return false;
    }
  }
  return true;
}

function matchesBuiltinPreset(cfg: FilterConfig): FilterConfig | null {
  const preset = BUILTIN_PRESETS.find((p) => p.key === cfg.key);
  if (!preset) {
    return null;
  }
  const speed = finiteOr(cfg.speed, 1.0);
  const pitch = finiteOr(cfg.pitch, 1.0);
  const bass = finiteOr(cfg.bass, 0.0);
  const treble = finiteOr(cfg.treble, 0.0);
  const stereoWidth = finiteOr(cfg.stereoWidth, 1.0);
  const reverb = finiteOr(cfg.reverb, 0.0);
  if (
    Math.abs(speed - preset.speed) > 0.01 ||
    Math.abs(pitch - preset.pitch) > 0.01 ||
    Math.abs(bass - preset.bass) > 0.1 ||
    Math.abs(treble - preset.treble) > 0.1 ||
    Boolean(cfg.loudnorm) !== preset.loudnorm ||
    Boolean(cfg.vocalBoost) !== preset.vocalBoost ||
    Boolean(cfg.compressor) !== preset.compressor ||
    Math.abs(stereoWidth - preset.stereoWidth) > 0.05 ||
    Boolean(cfg.mono) !== preset.mono ||
    Math.abs(reverb - preset.reverb) > 0.02 ||
    Boolean(cfg.echo) !== preset.echo ||
    !eqBandsEqual(cfg.eqBands, preset.eqBands)
  ) {
    return null;
  }
  return preset;
}

export function buildPreviewFiltergraph(cfg: FilterConfig): string {
  const filters: string[] = [];

  const presetMap: Record<string, string[]> = {
    off: [],
    bassboost: [
      "equalizer=f=60:width_type=h:width=50:g=9",
      "equalizer=f=120:width_type=h:width=80:g=5",
    ],
    bassboost_high: [
      "equalizer=f=50:width_type=h:width=45:g=13",
      "equalizer=f=100:width_type=h:width=70:g=9",
      "equalizer=f=200:width_type=h:width=100:g=4",
    ],
    nightcore: ["asetrate=48000*1.25", "aresample=48000"],
    vaporwave: ["asetrate=48000*0.80", "aresample=48000"],
    daycore: ["asetrate=48000*0.85", "aresample=48000"],
    chipmunk: ["asetrate=48000*1.40", "aresample=48000"],
    "8d": ["apulsator=hz=0.125"],
    tremolo: ["tremolo=f=4.0:d=0.6"],
    vibrato: ["vibrato=f=6.0:d=0.5"],
    party: [
      "equalizer=f=60:width_type=h:width=50:g=6",
      "equalizer=f=120:width_type=h:width=80:g=4",
      "equalizer=f=8000:width_type=h:width=2500:g=4",
      "vibrato=f=4.0:d=0.15",
    ],
    karaoke: ["stereotools=mlev=0.03"],
    treble: [
      "equalizer=f=8000:width_type=h:width=2000:g=7",
      "equalizer=f=12000:width_type=h:width=2000:g=5",
    ],
    soft: ["lowpass=f=4500", "equalizer=f=300:width_type=h:width=200:g=2"],
    slowed_reverb: ["asetrate=48000*0.85", "aresample=48000", "aecho=0.8:0.88:60:0.4"],
    lofi: ["asetrate=48000*0.96", "aresample=48000", "highpass=f=140", "lowpass=f=3600"],
  };

  if (cfg.key in presetMap) {
    filters.push(...presetMap[cfg.key]);
  }

  const speed = clamp(cfg.speed, 0.5, 4.0, 1.0);
  const pitch = clamp(cfg.pitch, 0.5, 2.0, 1.0);
  const bass = clamp(cfg.bass, -12.0, 15.0, 0.0);
  const treble = clamp(cfg.treble, -12.0, 15.0, 0.0);
  const stereoWidth = clamp(cfg.stereoWidth, 0.0, 2.5, 1.0);
  const reverb = clamp(cfg.reverb, 0.0, 1.0, 0.0);

  if (Math.abs(pitch - 1.0) > 0.01) {
    filters.push(`asetrate=48000*${pitch.toFixed(4)}`, "aresample=48000");
    filters.push(...atempoChain(speed / pitch));
  } else if (Math.abs(speed - 1.0) > 0.01) {
    filters.push(...atempoChain(speed));
  }

  if (Math.abs(bass) > 0.1) {
    filters.push(`equalizer=f=75:width_type=h:width=60:g=${bass.toFixed(1)}`);
  }
  if (Math.abs(treble) > 0.1) {
    filters.push(`equalizer=f=8000:width_type=h:width=2500:g=${treble.toFixed(1)}`);
  }

  EQ_BANDS.forEach((band, idx) => {
    const gain = clamp(cfg.eqBands[idx] ?? 0, -12.0, 12.0, 0.0);
    if (Math.abs(gain) > 0.1) {
      const width = Math.max(24, Math.floor(band.freq * 0.7));
      filters.push(`equalizer=f=${band.freq}:width_type=h:width=${width}:g=${gain.toFixed(1)}`);
    }
  });

  if (cfg.vocalBoost) {
    filters.push(
      "equalizer=f=300:width_type=h:width=200:g=-2.0",
      "equalizer=f=2800:width_type=h:width=1600:g=4.5"
    );
  }

  if (cfg.mono) {
    filters.push("pan=mono|c0=0.5*c0+0.5*c1");
  } else if (Math.abs(stereoWidth - 1.0) > 0.05) {
    filters.push(`extrastereo=m=${stereoWidth.toFixed(2)}`);
  }

  if (cfg.echo) {
    filters.push("aecho=0.8:0.75:260:0.35");
  } else if (reverb > 0.02) {
    const decay = (0.15 + reverb * 0.45).toFixed(2);
    filters.push(`aecho=0.8:0.88:45|90:${decay}|${(Number(decay) * 0.7).toFixed(2)}`);
  }

  if (cfg.compressor) {
    filters.push("acompressor=threshold=-18dB:ratio=3:attack=10:release=120:makeup=2");
  }
  if (cfg.loudnorm || cfg.key === "loudnorm") {
    filters.push("loudnorm=I=-16:TP=-1.5:LRA=11");
  } else if (!cfg.compressor) {
    const maxEq = cfg.eqBands.reduce((acc, v) => Math.max(acc, clamp(v, -12.0, 12.0, 0.0)), 0);
    const vocalGain = cfg.vocalBoost ? 4.5 : 0;
    const hasHeavyBoost =
      cfg.key === "bassboost" ||
      cfg.key === "bassboost_high" ||
      cfg.key === "party" ||
      cfg.key === "treble" ||
      bass >= 5.0 ||
      treble >= 5.0 ||
      maxEq >= 5.0 ||
      Math.max(bass, 0) + maxEq >= 5.0 ||
      Math.max(treble, 0) + maxEq >= 5.0 ||
      vocalGain + maxEq >= 5.0;
    if (hasHeavyBoost) {
      filters.push("alimiter=limit=0.95:attack=5:release=50:level=disabled");
    }
  }

  return filters.length > 0 ? filters.join(",") : "(clean passthrough — no -af filtergraph)";
}

export function buildDiscordFilterCommand(cfg: FilterConfig): string {
  const matchedPreset = matchesBuiltinPreset(cfg);
  if (matchedPreset) {
    return `/filter preset name:${matchedPreset.key}`;
  }

  const speed = clamp(cfg.speed, 0.5, 4.0, 1.0);
  const pitch = clamp(cfg.pitch, 0.5, 2.0, 1.0);
  const bass = clamp(cfg.bass, -12.0, 15.0, 0.0);
  const treble = clamp(cfg.treble, -12.0, 15.0, 0.0);
  const stereoWidth = clamp(cfg.stereoWidth, 0.0, 2.5, 1.0);
  const reverb = clamp(cfg.reverb, 0.0, 1.0, 0.0);
  const hasEq = cfg.eqBands.some((v) => Math.abs(finiteOr(v, 0)) > 0.1);
  const hasCustomModifiers =
    Math.abs(speed - 1.0) > 0.01 ||
    Math.abs(pitch - 1.0) > 0.01 ||
    Math.abs(bass) > 0.1 ||
    Math.abs(treble) > 0.1 ||
    cfg.loudnorm ||
    cfg.vocalBoost ||
    cfg.compressor ||
    Math.abs(stereoWidth - 1.0) > 0.05 ||
    cfg.mono ||
    reverb > 0.02 ||
    cfg.echo;

  if (hasEq && !hasCustomModifiers) {
    const parts = EQ_BANDS.map((b, i) => {
      const val = clamp(cfg.eqBands[i] ?? 0, -12.0, 12.0, 0.0);
      return Math.abs(val) > 0.1 ? `${b.key}:${val}` : null;
    }).filter(Boolean);
    return `/filter eq ${parts.join(" ")}`.trim();
  }

  const args: string[] = [];
  if (Math.abs(speed - 1.0) > 0.01) args.push(`speed:${speed.toFixed(2)}`);
  if (Math.abs(pitch - 1.0) > 0.01) args.push(`pitch:${pitch.toFixed(2)}`);
  if (Math.abs(bass) > 0.1) args.push(`bass:${bass.toFixed(1)}`);
  if (Math.abs(treble) > 0.1) args.push(`treble:${treble.toFixed(1)}`);
  if (cfg.loudnorm) args.push("loudnorm:True");
  if (cfg.vocalBoost) args.push("vocal_boost:True");
  if (cfg.compressor) args.push("compressor:True");
  if (Math.abs(stereoWidth - 1.0) > 0.05) args.push(`stereo_width:${stereoWidth.toFixed(2)}`);
  if (cfg.mono) args.push("mono:True");
  if (reverb > 0.02) args.push(`reverb:${reverb.toFixed(2)}`);
  if (cfg.echo) args.push("echo:True");
  return args.length > 0 ? `/filter custom ${args.join(" ")}` : "/filter preset name:off";
}

export type PresetCategory =
  | "all"
  | "bass"
  | "speed"
  | "spatial"
  | "tone"
  | "dynamics";

export const PRESET_CATEGORIES: ReadonlyArray<{ id: PresetCategory; label: string }> = [
  { id: "all", label: "All" },
  { id: "bass", label: "Bass & Club" },
  { id: "speed", label: "Speed & Pitch" },
  { id: "spatial", label: "Spatial & Mod" },
  { id: "tone", label: "Tone & EQ" },
  { id: "dynamics", label: "Voice & Dynamics" },
];

const PRESET_CATEGORY_MAP: Record<string, Exclude<PresetCategory, "all">> = {
  off: "tone",
  bassboost: "bass",
  bassboost_high: "bass",
  party: "bass",
  electronic: "bass",
  nightcore: "speed",
  vaporwave: "speed",
  daycore: "speed",
  chipmunk: "speed",
  slowed_reverb: "speed",
  lofi: "speed",
  "8d": "spatial",
  tremolo: "spatial",
  vibrato: "spatial",
  echo: "spatial",
  wide: "spatial",
  mono: "spatial",
  treble: "tone",
  soft: "tone",
  pop: "tone",
  rock: "tone",
  jazz: "tone",
  classical: "tone",
  vocal_boost: "dynamics",
  compressor: "dynamics",
  karaoke: "dynamics",
  loudnorm: "dynamics",
};

export function getPresetCategory(key: string): Exclude<PresetCategory, "all"> {
  return PRESET_CATEGORY_MAP[key] ?? "tone";
}

const SHARE_PREFIX = "szf1:";
const MAX_SHARE_CODE_LENGTH = 2048;

function toBase64Url(str: string): string {
  const bytes = new TextEncoder().encode(str);
  let binary = "";
  for (let i = 0; i < bytes.length; i++) {
    binary += String.fromCharCode(bytes[i]);
  }
  const b64 =
    typeof btoa === "function" ? btoa(binary) : Buffer.from(binary, "binary").toString("base64");
  return b64.replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

function fromBase64Url(b64url: string): string {
  const padded = b64url.replace(/-/g, "+").replace(/_/g, "/");
  const mod = padded.length % 4;
  const full = mod === 0 ? padded : padded + "=".repeat(4 - mod);
  const binary =
    typeof atob === "function" ? atob(full) : Buffer.from(full, "base64").toString("binary");
  const bytes = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i++) {
    bytes[i] = binary.charCodeAt(i);
  }
  return new TextDecoder().decode(bytes);
}

/** Encode a FilterConfig into a compact, shareable URL-safe `szf1:` token. */
export function encodeFilterPresetCode(cfg: FilterConfig): string {
  const compact = {
    v: 1,
    k: String(cfg.key || "custom").slice(0, 32),
    n: String(cfg.label || "Custom").slice(0, 50),
    s: Number(clamp(cfg.speed, 0.5, 4.0, 1.0).toFixed(3)),
    p: Number(clamp(cfg.pitch, 0.5, 2.0, 1.0).toFixed(3)),
    b: Number(clamp(cfg.bass, -12.0, 15.0, 0.0).toFixed(1)),
    t: Number(clamp(cfg.treble, -12.0, 15.0, 0.0).toFixed(1)),
    ln: Boolean(cfg.loudnorm),
    vb: Boolean(cfg.vocalBoost),
    cp: Boolean(cfg.compressor),
    sw: Number(clamp(cfg.stereoWidth, 0.0, 2.5, 1.0).toFixed(2)),
    mn: Boolean(cfg.mono),
    rv: Number(clamp(cfg.reverb, 0.0, 1.0, 0.0).toFixed(2)),
    ec: Boolean(cfg.echo),
    eq: EQ_BANDS.map((_, i) => Number(clamp(cfg.eqBands[i] ?? 0, -12.0, 12.0, 0.0).toFixed(1))),
  };
  return `${SHARE_PREFIX}${toBase64Url(JSON.stringify(compact))}`;
}

/** Decode and strictly validate a `szf1:` shareable filter preset token. */
export function decodeFilterPresetCode(raw: string): FilterConfig | null {
  const trimmed = raw.trim();
  if (!trimmed.startsWith(SHARE_PREFIX) || trimmed.length > MAX_SHARE_CODE_LENGTH) {
    return null;
  }
  const encoded = trimmed.slice(SHARE_PREFIX.length);
  if (!encoded || !/^[A-Za-z0-9\-_]+$/.test(encoded)) {
    return null;
  }
  try {
    const parsed = JSON.parse(fromBase64Url(encoded)) as Record<string, unknown>;
    if (!parsed || typeof parsed !== "object" || parsed.v !== 1) {
      return null;
    }
    const rawEq = Array.isArray(parsed.eq) ? parsed.eq : [];
    const eqBands = EQ_BANDS.map((_, i) => {
      const val = typeof rawEq[i] === "number" ? rawEq[i] : 0;
      return clamp(val, -12.0, 12.0, 0.0);
    });
    const rawKey = typeof parsed.k === "string" && parsed.k.trim() ? parsed.k.trim() : "custom";
    const safeKey = rawKey.replace(/[^a-z0-9_-]/gi, "").slice(0, 32) || "custom";
    const safeLabel =
      typeof parsed.n === "string" && parsed.n.trim()
        ? parsed.n.trim().slice(0, 50)
        : "Imported Preset";

    return {
      key: safeKey,
      label: safeLabel,
      speed: clamp(typeof parsed.s === "number" ? parsed.s : 1.0, 0.5, 4.0, 1.0),
      pitch: clamp(typeof parsed.p === "number" ? parsed.p : 1.0, 0.5, 2.0, 1.0),
      bass: clamp(typeof parsed.b === "number" ? parsed.b : 0.0, -12.0, 15.0, 0.0),
      treble: clamp(typeof parsed.t === "number" ? parsed.t : 0.0, -12.0, 15.0, 0.0),
      loudnorm: Boolean(parsed.ln),
      vocalBoost: Boolean(parsed.vb),
      compressor: Boolean(parsed.cp),
      stereoWidth: clamp(typeof parsed.sw === "number" ? parsed.sw : 1.0, 0.0, 2.5, 1.0),
      mono: Boolean(parsed.mn),
      reverb: clamp(typeof parsed.rv === "number" ? parsed.rv : 0.0, 0.0, 1.0, 0.0),
      echo: Boolean(parsed.ec),
      eqBands,
    };
  } catch {
    return null;
  }
}

