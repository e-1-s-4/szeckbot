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
    eqBands: [8, 6, 3, 0, 0, 0, 0, 0, 0, 0],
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

function atempoChain(factor: number): string[] {
  const stages: string[] = [];
  let remaining = factor;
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

export function buildPreviewFiltergraph(cfg: FilterConfig): string {
  const filters: string[] = [];

  const presetMap: Record<string, string[]> = {
    off: [],
    bassboost: [
      "equalizer=f=60:width_type=h:width=50:g=9",
      "equalizer=f=120:width_type=h:width=80:g=5",
    ],
    nightcore: ["asetrate=48000*1.25", "aresample=48000"],
    vaporwave: ["asetrate=48000*0.80", "aresample=48000"],
    "8d": ["apulsator=hz=0.125"],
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

  if (Math.abs(cfg.pitch - 1.0) > 0.01) {
    filters.push(`asetrate=48000*${cfg.pitch.toFixed(4)}`, "aresample=48000");
    filters.push(...atempoChain(cfg.speed / cfg.pitch));
  } else if (Math.abs(cfg.speed - 1.0) > 0.01) {
    filters.push(...atempoChain(cfg.speed));
  }

  if (Math.abs(cfg.bass) > 0.1) {
    filters.push(`equalizer=f=75:width_type=h:width=60:g=${cfg.bass.toFixed(1)}`);
  }
  if (Math.abs(cfg.treble) > 0.1) {
    filters.push(`equalizer=f=8000:width_type=h:width=2500:g=${cfg.treble.toFixed(1)}`);
  }

  EQ_BANDS.forEach((band, idx) => {
    const gain = cfg.eqBands[idx] ?? 0;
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
  } else if (Math.abs(cfg.stereoWidth - 1.0) > 0.05) {
    filters.push(`extrastereo=m=${cfg.stereoWidth.toFixed(2)}`);
  }

  if (cfg.echo) {
    filters.push("aecho=0.8:0.75:260:0.35");
  } else if (cfg.reverb > 0.02) {
    const decay = (0.15 + cfg.reverb * 0.45).toFixed(2);
    filters.push(`aecho=0.8:0.88:45|90:${decay}|${(Number(decay) * 0.7).toFixed(2)}`);
  }

  if (cfg.compressor) {
    filters.push("acompressor=threshold=-18dB:ratio=3:attack=10:release=120:makeup=2");
  }
  if (cfg.loudnorm) {
    filters.push("loudnorm=I=-16:TP=-1.5:LRA=11");
  }

  return filters.length > 0 ? filters.join(",") : "(clean passthrough — no -af filtergraph)";
}

export function buildDiscordFilterCommand(cfg: FilterConfig): string {
  const hasEq = cfg.eqBands.some((v) => Math.abs(v) > 0.1);
  if (
    cfg.key !== "custom" &&
    cfg.key !== "eq" &&
    !hasEq &&
    Math.abs(cfg.speed - 1.0) <= 0.01 &&
    Math.abs(cfg.pitch - 1.0) <= 0.01 &&
    Math.abs(cfg.bass) <= 0.1 &&
    Math.abs(cfg.treble) <= 0.1
  ) {
    return `/filter preset name:${cfg.key}`;
  }

  if (hasEq && Math.abs(cfg.speed - 1.0) <= 0.01 && Math.abs(cfg.pitch - 1.0) <= 0.01) {
    const parts = EQ_BANDS.map((b, i) => {
      const val = cfg.eqBands[i] ?? 0;
      return Math.abs(val) > 0.1 ? `${b.key}:${val}` : null;
    }).filter(Boolean);
    return `/filter eq ${parts.join(" ")}`.trim();
  }

  const args: string[] = [];
  if (Math.abs(cfg.speed - 1.0) > 0.01) args.push(`speed:${cfg.speed.toFixed(2)}`);
  if (Math.abs(cfg.pitch - 1.0) > 0.01) args.push(`pitch:${cfg.pitch.toFixed(2)}`);
  if (Math.abs(cfg.bass) > 0.1) args.push(`bass:${cfg.bass.toFixed(1)}`);
  if (Math.abs(cfg.treble) > 0.1) args.push(`treble:${cfg.treble.toFixed(1)}`);
  if (cfg.loudnorm) args.push("loudnorm:True");
  if (cfg.vocalBoost) args.push("vocal_boost:True");
  if (cfg.compressor) args.push("compressor:True");
  if (Math.abs(cfg.stereoWidth - 1.0) > 0.05)
    args.push(`stereo_width:${cfg.stereoWidth.toFixed(2)}`);
  if (cfg.mono) args.push("mono:True");
  if (cfg.reverb > 0.02) args.push(`reverb:${cfg.reverb.toFixed(2)}`);
  if (cfg.echo) args.push("echo:True");
  return args.length > 0 ? `/filter custom ${args.join(" ")}` : "/filter preset name:off";
}
