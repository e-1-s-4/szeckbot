"use client";

import React, { useCallback, useEffect, useMemo, useState, useSyncExternalStore } from "react";
import {
  BookmarkPlus,
  Check,
  Copy,
  Download,
  Radio,
  RefreshCw,
  RotateCcw,
  Search,
  Share2,
  Sliders,
  Trash2,
} from "lucide-react";
import {
  ApiClientOptions,
  FilterProfilePayload,
  UserFilterPreset,
  apiRequest,
} from "@/lib/bot-api";
import {
  BUILTIN_PRESETS,
  EQ_BANDS,
  FilterConfig,
  PRESET_CATEGORIES,
  PresetCategory,
  ZERO_EQ,
  buildDiscordFilterCommand,
  buildPreviewFiltergraph,
  decodeFilterPresetCode,
  encodeFilterPresetCode,
  getPresetCategory,
} from "@/lib/filter-engine";

const LOCAL_PRESETS_KEY = "szeckbot_local_filter_presets_v1";
const LOCAL_PRESETS_EVENT = "szeckbot:local-presets-changed";
const EMPTY_LOCAL_PRESETS: UserFilterPreset[] = [];
let cachedLocalPresetsRaw: string | null | undefined;
let cachedLocalPresetsList: UserFilterPreset[] = EMPTY_LOCAL_PRESETS;

function subscribeLocalPresets(onStoreChange: () => void): () => void {
  if (typeof window === "undefined") {
    return () => {};
  }
  const onStorage = (ev: StorageEvent) => {
    if (ev.key === LOCAL_PRESETS_KEY || ev.key === null) {
      onStoreChange();
    }
  };
  window.addEventListener("storage", onStorage);
  window.addEventListener(LOCAL_PRESETS_EVENT, onStoreChange);
  return () => {
    window.removeEventListener("storage", onStorage);
    window.removeEventListener(LOCAL_PRESETS_EVENT, onStoreChange);
  };
}

function readLocalPresetsSnapshot(): UserFilterPreset[] {
  if (typeof window === "undefined") {
    return EMPTY_LOCAL_PRESETS;
  }
  try {
    const raw = window.localStorage.getItem(LOCAL_PRESETS_KEY);
    if (raw === cachedLocalPresetsRaw) {
      return cachedLocalPresetsList;
    }
    cachedLocalPresetsRaw = raw;
    if (!raw) {
      cachedLocalPresetsList = EMPTY_LOCAL_PRESETS;
      return cachedLocalPresetsList;
    }
    const parsed = JSON.parse(raw) as unknown;
    cachedLocalPresetsList = Array.isArray(parsed)
      ? parsed.filter(
          (item): item is UserFilterPreset =>
            Boolean(item) &&
            typeof item === "object" &&
            typeof (item as UserFilterPreset).name === "string",
        )
      : EMPTY_LOCAL_PRESETS;
    return cachedLocalPresetsList;
  } catch {
    return EMPTY_LOCAL_PRESETS;
  }
}

function readLocalPresetsServerSnapshot(): UserFilterPreset[] {
  return EMPTY_LOCAL_PRESETS;
}

interface FilterStudioProps {
  guildId?: string | null;
  botIndex?: number;
  authenticated?: boolean;
  canControl?: boolean;
  activeProfile?: FilterProfilePayload | null;
  apiOpts?: ApiClientOptions;
  onApplied?: () => void;
}

const PRESET_DSP_NOTES: Record<string, string> = {
  off: "Bit-exact clean PCM passthrough (zero DSP coloration).",
  bassboost: "+9 dB @ 60 Hz sub-bass + +5 dB @ 120 Hz punch shelf.",
  bassboost_high: "+13 dB @ 50 Hz, +9 dB @ 100 Hz, +4 dB @ 200 Hz heavy club low-end.",
  nightcore: "1.25x tempo & pitch shift with SOXR resampling.",
  vaporwave: "0.80x slowed tempo & pitch shift.",
  daycore: "0.85x relaxed tempo & pitch shift.",
  chipmunk: "1.40x high-pitch shift with SOXR resampling.",
  "8d": "Continuous 0.125 Hz 360-degree stereo orbital autopanner.",
  tremolo: "4.0 Hz amplitude modulation (0.6 depth).",
  vibrato: "6.0 Hz pitch vibrato modulation.",
  party: "+6 dB low-end, +4 dB highs, subtle 4 Hz shimmer.",
  karaoke: "Mid-channel center vocal attenuation (stereotools mlev=0.03).",
  treble: "+7 dB @ 8 kHz & +5 dB @ 12 kHz crisp air boost.",
  soft: "4.5 kHz warm low-pass roll-off with +2 dB @ 300 Hz body.",
  slowed_reverb: "0.85x tempo/pitch + warm studio hall tail.",
  loudnorm: "EBU R128 loudness normalization (I=-16 LUFS, TP=-1.5 dBTP).",
  vocal_boost: "-2 dB @ 300 Hz mud cut + +4.5 dB @ 2.8 kHz vocal presence.",
  compressor: "Dynamic compressor (-18 dB threshold, 3:1 ratio, +2 dB makeup).",
  wide: "1.75x extrastereo soundstage widening.",
  mono: "Equal-gain stereo-to-mono downmix (0.5*L + 0.5*R).",
  echo: "Concert-hall stereo echo (260 ms delay, 0.35 decay).",
  lofi: "0.96x warm vinyl pitch, 140 Hz–3.6 kHz analog tape bandpass.",
  electronic: "10-band club V-curve EQ + dynamic compressor.",
  pop: "10-band modern pop presence EQ curve.",
  rock: "10-band punchy guitar and drum EQ curve.",
  jazz: "10-band warm acoustic midrange EQ curve.",
  classical: "10-band balanced orchestral clarity EQ curve.",
};

function profileToFilterConfig(profile: FilterProfilePayload): FilterConfig {
  return {
    key: profile.key || "custom",
    label: profile.label || "Custom",
    speed: profile.speed,
    pitch: profile.pitch,
    bass: profile.bass,
    treble: profile.treble,
    loudnorm: profile.loudnorm,
    compressor: profile.compressor,
    stereoWidth: profile.stereoWidth,
    mono: profile.mono,
    vocalBoost: profile.vocalBoost,
    reverb: profile.reverb,
    echo: profile.echo,
    eqBands:
      Array.isArray(profile.eqBands) && profile.eqBands.length === 10
        ? [...profile.eqBands]
        : [...ZERO_EQ],
  };
}

export function FilterStudio({
  guildId = null,
  botIndex = 0,
  authenticated = false,
  canControl = false,
  activeProfile = null,
  apiOpts,
  onApplied,
}: FilterStudioProps) {
  const [config, setConfig] = useState<FilterConfig>(() =>
    activeProfile ? profileToFilterConfig(activeProfile) : BUILTIN_PRESETS[0],
  );
  const [copiedCmd, setCopiedCmd] = useState(false);
  const [copiedGraph, setCopiedGraph] = useState(false);
  const [copiedShare, setCopiedShare] = useState(false);
  const [savedPresets, setSavedPresets] = useState<UserFilterPreset[]>([]);
  const localPresets = useSyncExternalStore(
    subscribeLocalPresets,
    readLocalPresetsSnapshot,
    readLocalPresetsServerSnapshot,
  );
  const [presetName, setPresetName] = useState("");
  const [presetSearch, setPresetSearch] = useState("");
  const [presetCategory, setPresetCategory] = useState<PresetCategory>("all");
  const [importCode, setImportCode] = useState("");
  const [busy, setBusy] = useState(false);
  const [feedback, setFeedback] = useState<{ kind: "ok" | "err"; text: string } | null>(null);

  const filtergraph = useMemo(() => buildPreviewFiltergraph(config), [config]);
  const discordCommand = useMemo(() => buildDiscordFilterCommand(config), [config]);
  const filteredBuiltins = useMemo(() => {
    const q = presetSearch.trim().toLowerCase();
    return BUILTIN_PRESETS.filter((preset) => {
      if (presetCategory !== "all" && getPresetCategory(preset.key) !== presetCategory) {
        return false;
      }
      if (!q) {
        return true;
      }
      return (
        preset.label.toLowerCase().includes(q) ||
        preset.key.toLowerCase().includes(q) ||
        (PRESET_DSP_NOTES[preset.key] ?? "").toLowerCase().includes(q)
      );
    });
  }, [presetCategory, presetSearch]);

  const loadPresets = useCallback(async () => {
    if (!authenticated) {
      setSavedPresets([]);
      return;
    }
    try {
      const data = await apiRequest<{ presets: UserFilterPreset[] }>(
        "/filter-presets",
        { method: "GET" },
        apiOpts,
      );
      setSavedPresets(data.presets ?? []);
    } catch {
      // Ignore transient errors while fetching saved presets
    }
  }, [authenticated, apiOpts]);

  useEffect(() => {
    if (!authenticated) {
      return;
    }
    let active = true;
    apiRequest<{ presets: UserFilterPreset[] }>(
      "/filter-presets",
      { method: "GET" },
      apiOpts,
    )
      .then((data) => {
        if (active) {
          setSavedPresets(data.presets ?? []);
        }
      })
      .catch(() => {
        // Ignore transient errors while fetching saved presets
      });
    return () => {
      active = false;
    };
  }, [authenticated, apiOpts]);

  const handleManualSync = () => {
    if (!activeProfile) {
      return;
    }
    setConfig(profileToFilterConfig(activeProfile));
    setFeedback({ kind: "ok", text: `Synced from active filter (${activeProfile.label}).` });
  };

  const applyPreset = (presetKey: string) => {
    const found = BUILTIN_PRESETS.find((p) => p.key === presetKey);
    if (found) {
      setConfig({ ...found, eqBands: [...found.eqBands] });
    }
  };

  const loadSavedPreset = (preset: UserFilterPreset) => {
    setConfig({
      key: preset.key || "custom",
      label: preset.name,
      speed: preset.speed,
      pitch: preset.pitch,
      bass: preset.bass,
      treble: preset.treble,
      loudnorm: preset.loudnorm,
      compressor: preset.compressor,
      stereoWidth: preset.stereoWidth,
      mono: preset.mono,
      vocalBoost: preset.vocalBoost,
      reverb: preset.reverb,
      echo: preset.echo,
      eqBands:
        Array.isArray(preset.eqBands) && preset.eqBands.length === 10
          ? [...preset.eqBands]
          : [...ZERO_EQ],
    });
  };

  const applyToLivePlayer = async () => {
    if (!guildId || !authenticated) {
      return;
    }
    setBusy(true);
    setFeedback(null);
    try {
      await apiRequest(
        `/guilds/${guildId}/player/filter?bot_index=${botIndex}`,
        {
          method: "POST",
          body: JSON.stringify({
            botIndex,
            key: config.key,
            label: config.label,
            speed: config.speed,
            pitch: config.pitch,
            bass: config.bass,
            treble: config.treble,
            loudnorm: config.loudnorm,
            compressor: config.compressor,
            stereoWidth: config.stereoWidth,
            mono: config.mono,
            vocalBoost: config.vocalBoost,
            reverb: config.reverb,
            echo: config.echo,
            eqBands: config.eqBands,
          }),
        },
        apiOpts,
      );
      setFeedback({ kind: "ok", text: "Applied filter profile live to Discord voice." });
      onApplied?.();
    } catch (err) {
      setFeedback({
        kind: "err",
        text: err instanceof Error ? err.message : "Failed to apply filter.",
      });
    } finally {
      setBusy(false);
    }
  };

  const persistLocalPresets = (next: UserFilterPreset[]) => {
    try {
      const serialized = JSON.stringify(next);
      window.localStorage.setItem(LOCAL_PRESETS_KEY, serialized);
      cachedLocalPresetsRaw = serialized;
      cachedLocalPresetsList = next;
      window.dispatchEvent(new Event(LOCAL_PRESETS_EVENT));
    } catch {
      // Ignore quota/storage errors
    }
  };

  const saveCustomPreset = async (e: React.FormEvent) => {
    e.preventDefault();
    const trimmed = presetName.trim();
    if (!trimmed) {
      return;
    }
    const presetPayload: UserFilterPreset = {
      name: trimmed,
      key: config.key,
      speed: config.speed,
      pitch: config.pitch,
      bass: config.bass,
      treble: config.treble,
      loudnorm: config.loudnorm,
      compressor: config.compressor,
      stereoWidth: config.stereoWidth,
      mono: config.mono,
      vocalBoost: config.vocalBoost,
      reverb: config.reverb,
      echo: config.echo,
      eqBands: [...config.eqBands],
    };
    if (!authenticated) {
      const next = [
        presetPayload,
        ...localPresets.filter((p) => p.name.toLowerCase() !== trimmed.toLowerCase()),
      ].slice(0, 25);
      persistLocalPresets(next);
      setPresetName("");
      setFeedback({ kind: "ok", text: `Saved local preset '${trimmed}' in this browser.` });
      return;
    }
    setBusy(true);
    setFeedback(null);
    try {
      await apiRequest(
        "/filter-presets",
        {
          method: "POST",
          body: JSON.stringify(presetPayload),
        },
        apiOpts,
      );
      setPresetName("");
      await loadPresets();
      setFeedback({ kind: "ok", text: `Saved preset '${trimmed}'.` });
    } catch (err) {
      setFeedback({
        kind: "err",
        text: err instanceof Error ? err.message : "Could not save preset.",
      });
    } finally {
      setBusy(false);
    }
  };

  const deleteSavedPreset = async (name: string) => {
    if (!authenticated) {
      persistLocalPresets(localPresets.filter((p) => p.name !== name));
      return;
    }
    setBusy(true);
    try {
      await apiRequest(
        `/filter-presets/${encodeURIComponent(name)}`,
        { method: "DELETE" },
        apiOpts,
      );
      await loadPresets();
    } catch (err) {
      setFeedback({
        kind: "err",
        text: err instanceof Error ? err.message : "Delete failed.",
      });
    } finally {
      setBusy(false);
    }
  };

  const copyShareCode = async () => {
    const code = encodeFilterPresetCode(config);
    try {
      await navigator.clipboard.writeText(code);
      setCopiedShare(true);
      setTimeout(() => setCopiedShare(false), 1800);
      setFeedback({ kind: "ok", text: "Copied shareable filter preset code (szf1:...)." });
    } catch {
      setImportCode(code);
      setFeedback({ kind: "ok", text: "Clipboard unavailable — preset code placed in the import field." });
    }
  };

  const handleImportCode = (e: React.FormEvent) => {
    e.preventDefault();
    const decoded = decodeFilterPresetCode(importCode);
    if (!decoded) {
      setFeedback({
        kind: "err",
        text: "Invalid preset code. Paste a valid code starting with szf1:.",
      });
      return;
    }
    setConfig(decoded);
    setImportCode("");
    setFeedback({ kind: "ok", text: `Imported preset '${decoded.label}'.` });
  };

  const updateEqBand = (index: number, value: number) => {
    const next = [...config.eqBands];
    next[index] = value;
    setConfig((prev) => ({
      ...prev,
      key: prev.key === "off" ? "eq" : prev.key,
      eqBands: next,
    }));
  };

  const copyText = async (text: string, type: "cmd" | "graph") => {
    try {
      await navigator.clipboard.writeText(text);
      if (type === "cmd") {
        setCopiedCmd(true);
        setTimeout(() => setCopiedCmd(false), 1800);
      } else {
        setCopiedGraph(true);
        setTimeout(() => setCopiedGraph(false), 1800);
      }
    } catch {
      // Clipboard blocked in restricted context
    }
  };

  const svgPoints = useMemo(() => {
    const width = 560;
    const height = 110;
    const midY = height / 2;
    return config.eqBands
      .map((gain, idx) => {
        const x = 24 + (idx / (EQ_BANDS.length - 1)) * (width - 48);
        const y = midY - (gain / 12) * (height / 2 - 14);
        return `${x.toFixed(1)},${y.toFixed(1)}`;
      })
      .join(" ");
  }, [config.eqBands]);

  return (
    <div className="space-y-6">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h2 className="text-lg font-semibold text-slate-100 flex items-center gap-2">
            <Sliders className="h-4 w-4 text-indigo-400" />
            10-Band EQ &amp; FFmpeg Filtergraph Studio
          </h2>
          <p className="text-sm text-slate-400">
            Shape real-time DSP profiles for{" "}
            <code className="font-mono text-xs text-slate-300">szeckbot.audio.filters</code>,
            apply directly to Discord voice, or copy the slash command.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {authenticated && activeProfile && (
            <button
              type="button"
              onClick={handleManualSync}
              className="inline-flex min-h-[40px] items-center gap-1.5 rounded-md border border-white/10 bg-[#121722] px-3 py-2 text-xs font-medium text-slate-200 hover:bg-white/10 transition-colors cursor-pointer"
            >
              <RefreshCw className="h-3.5 w-3.5" />
              Sync Active
            </button>
          )}
          <button
            type="button"
            onClick={() => applyPreset("off")}
            className="inline-flex min-h-[40px] items-center gap-1.5 rounded-md border border-white/10 bg-[#121722] px-3 py-2 text-xs font-medium text-slate-200 hover:bg-white/10 transition-colors cursor-pointer"
          >
            <RotateCcw className="h-3.5 w-3.5" />
            Reset Flat
          </button>
          {authenticated && guildId && (
            <button
              type="button"
              disabled={busy || !canControl}
              onClick={() => void applyToLivePlayer()}
              title={
                canControl
                  ? "Push filter live to the active Discord voice session"
                  : "Requires DJ role or track requester permissions"
              }
              className="inline-flex min-h-[40px] items-center gap-1.5 rounded-md bg-indigo-500 px-3.5 py-2 text-xs font-semibold text-white hover:bg-indigo-400 disabled:opacity-45 transition-colors cursor-pointer"
            >
              <Radio className="h-3.5 w-3.5" />
              {busy ? "Applying..." : "Apply to Live Voice"}
            </button>
          )}
        </div>
      </div>

      {feedback && (
        <div
          role="status"
          aria-live="polite"
          className={`rounded-md border px-3.5 py-2.5 text-xs ${
            feedback.kind === "ok"
              ? "border-emerald-500/30 bg-emerald-500/10 text-emerald-300"
              : "border-rose-500/30 bg-rose-500/10 text-rose-300"
          }`}
        >
          {feedback.text}
        </div>
      )}

      {/* Presets row */}
      <div className="rounded-lg border border-white/10 bg-[#121722] p-4 space-y-4">
        <div className="space-y-3">
          <div className="flex flex-col gap-2.5 sm:flex-row sm:items-center sm:justify-between">
            <div className="text-xs font-medium uppercase tracking-wider text-slate-400">
              Built-In Presets ({filteredBuiltins.length}/{BUILTIN_PRESETS.length})
            </div>
            <div className="relative w-full sm:w-56">
              <Search className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-slate-500" />
              <input
                type="search"
                value={presetSearch}
                onChange={(e) => setPresetSearch(e.target.value)}
                placeholder="Search presets..."
                aria-label="Search built-in presets"
                className="h-9 w-full rounded-md border border-white/10 bg-[#0D111A] pl-8 pr-3 text-xs text-slate-100 placeholder:text-slate-500 focus:border-indigo-400 focus:outline-none"
              />
            </div>
          </div>

          <div className="flex flex-wrap gap-1.5" role="group" aria-label="Filter presets by category">
            {PRESET_CATEGORIES.map((cat) => {
              const active = presetCategory === cat.id;
              return (
                <button
                  key={cat.id}
                  type="button"
                  onClick={() => setPresetCategory(cat.id)}
                  className={`min-h-[32px] rounded-md border px-2.5 text-xs font-medium whitespace-nowrap shrink-0 cursor-pointer transition-colors ${
                    active
                      ? "border-indigo-400/60 bg-indigo-500/20 text-indigo-100"
                      : "border-white/10 bg-[#0D111A] text-slate-400 hover:text-slate-100"
                  }`}
                >
                  {cat.label}
                </button>
              );
            })}
          </div>

          {filteredBuiltins.length === 0 ? (
            <p className="rounded-md border border-dashed border-white/10 bg-[#0D111A] px-3 py-4 text-center text-xs text-slate-500">
              No presets match &ldquo;{presetSearch}&rdquo;.
            </p>
          ) : (
            <div className="flex flex-wrap gap-2">
              {filteredBuiltins.map((preset) => {
                const active = config.key === preset.key;
                return (
                  <button
                    key={preset.key}
                    type="button"
                    onClick={() => applyPreset(preset.key)}
                    className={`min-h-[36px] rounded-md px-3 py-1.5 text-xs font-medium transition-colors cursor-pointer border whitespace-nowrap shrink-0 ${
                      active
                        ? "border-indigo-400/60 bg-indigo-500/20 text-indigo-200"
                        : "border-white/10 bg-[#0D111A] text-slate-300 hover:bg-white/10"
                    }`}
                  >
                    {preset.label}
                  </button>
                );
              })}
            </div>
          )}
          {PRESET_DSP_NOTES[config.key] && (
            <p className="font-mono text-[11px] text-slate-400">
              DSP Stage ({config.label}): {PRESET_DSP_NOTES[config.key]}
            </p>
          )}
        </div>

        <div className="border-t border-white/10 pt-3.5 space-y-3">
          <div className="flex flex-col gap-2.5 lg:flex-row lg:items-center lg:justify-between">
            <span className="text-xs font-medium uppercase tracking-wider text-slate-400">
              {authenticated
                ? `Your Saved Presets (${savedPresets.length})`
                : `Browser Saved Presets (${localPresets.length})`}
            </span>
            <form onSubmit={(e) => void saveCustomPreset(e)} className="flex flex-wrap items-center gap-2">
              <input
                type="text"
                value={presetName}
                onChange={(e) => setPresetName(e.target.value)}
                maxLength={50}
                placeholder="Preset name..."
                className="h-9 flex-1 sm:flex-none rounded-md border border-white/10 bg-[#0D111A] px-2.5 text-xs text-slate-100 placeholder:text-slate-500 focus:border-indigo-400 focus:outline-none"
              />
              <button
                type="submit"
                disabled={busy || !presetName.trim()}
                className="inline-flex h-9 items-center gap-1.5 rounded-md border border-white/10 bg-white/5 px-3 text-xs font-medium text-slate-200 hover:bg-white/10 disabled:opacity-45 cursor-pointer whitespace-nowrap shrink-0"
              >
                <BookmarkPlus className="h-3.5 w-3.5 text-indigo-400" />
                Save Preset
              </button>
              <button
                type="button"
                onClick={() => void copyShareCode()}
                className="inline-flex h-9 items-center gap-1.5 rounded-md border border-white/10 bg-[#0D111A] px-3 text-xs font-medium text-slate-200 hover:bg-white/10 cursor-pointer whitespace-nowrap shrink-0"
              >
                {copiedShare ? (
                  <Check className="h-3.5 w-3.5 text-emerald-400" />
                ) : (
                  <Share2 className="h-3.5 w-3.5 text-indigo-400" />
                )}
                {copiedShare ? "Copied" : "Copy Share Code"}
              </button>
            </form>
          </div>

          <form onSubmit={handleImportCode} className="flex flex-col sm:flex-row gap-2">
            <input
              type="text"
              value={importCode}
              onChange={(e) => setImportCode(e.target.value)}
              placeholder="Paste share code (szf1:...) to import EQ & DSP settings"
              aria-label="Import shareable preset code"
              className="h-9 flex-1 rounded-md border border-white/10 bg-[#0D111A] px-3 font-mono text-xs text-slate-200 placeholder:text-slate-500 focus:border-indigo-400 focus:outline-none"
            />
            <button
              type="submit"
              disabled={!importCode.trim()}
              className="inline-flex h-9 items-center justify-center gap-1.5 rounded-md border border-white/10 bg-white/5 px-3 text-xs font-medium text-slate-200 hover:bg-white/10 disabled:opacity-45 cursor-pointer whitespace-nowrap shrink-0"
            >
              <Download className="h-3.5 w-3.5 text-emerald-400" />
              Import Code
            </button>
          </form>

          {(authenticated ? savedPresets : localPresets).length > 0 && (
            <div className="flex flex-wrap gap-2">
              {(authenticated ? savedPresets : localPresets).map((p) => (
                <div
                  key={p.name}
                  className="inline-flex items-center rounded-md border border-white/10 bg-[#0D111A]"
                >
                  <button
                    type="button"
                    onClick={() => loadSavedPreset(p)}
                    className="px-3 py-1.5 text-xs font-medium text-slate-200 hover:text-indigo-300 cursor-pointer"
                  >
                    {p.name}
                  </button>
                  <button
                    type="button"
                    onClick={() => void deleteSavedPreset(p.name)}
                    aria-label={`Delete preset ${p.name}`}
                    className="border-l border-white/10 px-2 py-1.5 text-slate-500 hover:text-rose-400 cursor-pointer"
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                  </button>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>

      {/* 10-Band EQ Console + Response Curve */}
      <div className="rounded-lg border border-white/10 bg-[#121722] p-5 space-y-5">
        <div className="flex items-center justify-between">
          <span className="text-xs font-medium uppercase tracking-wider text-slate-400">
            10-Band Graphic Equalizer (-12 dB to +12 dB)
          </span>
          <button
            type="button"
            onClick={() => setConfig((prev) => ({ ...prev, eqBands: [...ZERO_EQ] }))}
            className="text-xs text-slate-400 hover:text-slate-200 cursor-pointer"
          >
            Zero EQ Bands
          </button>
        </div>

        <div className="w-full overflow-hidden rounded-md border border-white/5 bg-[#0B0E14] p-2">
          <svg
            viewBox="0 0 560 110"
            className="h-28 w-full"
            aria-label="10-Band Equalizer Response Curve"
          >
            <line
              x1="20"
              y1="55"
              x2="540"
              y2="55"
              stroke="rgba(255,255,255,0.12)"
              strokeDasharray="4 4"
            />
            <line x1="20" y1="22" x2="540" y2="22" stroke="rgba(255,255,255,0.05)" />
            <line x1="20" y1="88" x2="540" y2="88" stroke="rgba(255,255,255,0.05)" />
            <polyline
              fill="none"
              stroke="#6366f1"
              strokeWidth="2.5"
              strokeLinecap="round"
              strokeLinejoin="round"
              points={svgPoints}
            />
            {config.eqBands.map((gain, idx) => {
              const x = 24 + (idx / (EQ_BANDS.length - 1)) * (560 - 48);
              const y = 55 - (gain / 12) * (110 / 2 - 14);
              return (
                <circle
                  key={EQ_BANDS[idx].key}
                  cx={x}
                  cy={y}
                  r="4"
                  fill={Math.abs(gain) > 0.1 ? "#818cf8" : "#52525b"}
                  stroke="#0B0E14"
                  strokeWidth="1.5"
                />
              );
            })}
          </svg>
        </div>

        <div className="grid grid-cols-2 gap-3 sm:grid-cols-5 lg:grid-cols-10">
          {EQ_BANDS.map((band, idx) => {
            const val = config.eqBands[idx] ?? 0;
            return (
              <div
                key={band.key}
                className="flex flex-col items-center rounded-md border border-white/5 bg-[#0D111A] px-2 py-3"
              >
                <span className="font-mono text-[11px] text-slate-400">{band.label}</span>
                <input
                  type="range"
                  min={-12}
                  max={12}
                  step={0.5}
                  value={val}
                  aria-label={`${band.label} gain`}
                  onChange={(e) => updateEqBand(idx, Number(e.target.value))}
                  className="my-3 h-24 w-2 cursor-pointer [writing-mode:vertical-lr] [direction:rtl]"
                />
                <span
                  className={`font-mono text-xs tabular-nums ${
                    val > 0 ? "text-emerald-400" : val < 0 ? "text-amber-400" : "text-slate-500"
                  }`}
                >
                  {val > 0 ? `+${val.toFixed(1)}` : val.toFixed(1)}
                </span>
              </div>
            );
          })}
        </div>
      </div>

      {/* Dynamics, Time, Pitch & Spatial Controls */}
      <div className="grid gap-4 md:grid-cols-2">
        <div className="rounded-lg border border-white/10 bg-[#121722] p-4 space-y-4">
          <div className="text-xs font-medium uppercase tracking-wider text-slate-400">
            Time, Pitch &amp; Spatial
          </div>

          <label className="block space-y-1">
            <div className="flex justify-between text-xs">
              <span className="text-slate-300">Playback Speed</span>
              <span className="font-mono text-indigo-300 tabular-nums">
                {config.speed.toFixed(2)}x
              </span>
            </div>
            <input
              type="range"
              min={0.5}
              max={2.0}
              step={0.05}
              value={config.speed}
              onChange={(e) =>
                setConfig((p) => ({ ...p, key: "custom", speed: Number(e.target.value) }))
              }
              className="w-full"
            />
          </label>

          <label className="block space-y-1">
            <div className="flex justify-between text-xs">
              <span className="text-slate-300">Pitch Shift</span>
              <span className="font-mono text-indigo-300 tabular-nums">
                {config.pitch.toFixed(2)}x
              </span>
            </div>
            <input
              type="range"
              min={0.5}
              max={2.0}
              step={0.05}
              value={config.pitch}
              onChange={(e) =>
                setConfig((p) => ({ ...p, key: "custom", pitch: Number(e.target.value) }))
              }
              className="w-full"
            />
          </label>

          <label className="block space-y-1">
            <div className="flex justify-between text-xs">
              <span className="text-slate-300">Stereo Width</span>
              <span className="font-mono text-indigo-300 tabular-nums">
                {config.stereoWidth.toFixed(2)}
              </span>
            </div>
            <input
              type="range"
              min={0.0}
              max={2.5}
              step={0.05}
              value={config.stereoWidth}
              onChange={(e) =>
                setConfig((p) => ({ ...p, key: "custom", stereoWidth: Number(e.target.value) }))
              }
              className="w-full"
            />
          </label>

          <label className="block space-y-1">
            <div className="flex justify-between text-xs">
              <span className="text-slate-300">Room Reverb</span>
              <span className="font-mono text-indigo-300 tabular-nums">
                {config.reverb.toFixed(2)}
              </span>
            </div>
            <input
              type="range"
              min={0.0}
              max={1.0}
              step={0.05}
              value={config.reverb}
              onChange={(e) =>
                setConfig((p) => ({ ...p, key: "custom", reverb: Number(e.target.value) }))
              }
              className="w-full"
            />
          </label>

          <label className="block space-y-1">
            <div className="flex justify-between text-xs">
              <span className="text-slate-300">Bass Shelf</span>
              <span className="font-mono text-indigo-300 tabular-nums">
                {config.bass > 0 ? `+${config.bass.toFixed(1)}` : config.bass.toFixed(1)} dB
              </span>
            </div>
            <input
              type="range"
              min={-12}
              max={15}
              step={0.5}
              value={config.bass}
              onChange={(e) =>
                setConfig((p) => ({ ...p, key: "custom", bass: Number(e.target.value) }))
              }
              className="w-full"
            />
          </label>

          <label className="block space-y-1">
            <div className="flex justify-between text-xs">
              <span className="text-slate-300">Treble Shelf</span>
              <span className="font-mono text-indigo-300 tabular-nums">
                {config.treble > 0 ? `+${config.treble.toFixed(1)}` : config.treble.toFixed(1)} dB
              </span>
            </div>
            <input
              type="range"
              min={-12}
              max={15}
              step={0.5}
              value={config.treble}
              onChange={(e) =>
                setConfig((p) => ({ ...p, key: "custom", treble: Number(e.target.value) }))
              }
              className="w-full"
            />
          </label>
        </div>

        <div className="rounded-lg border border-white/10 bg-[#121722] p-4 space-y-4">
          <div className="text-xs font-medium uppercase tracking-wider text-slate-400">
            Processing Modules
          </div>
          <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2">
            {(
              [
                ["loudnorm", "EBU R128 Loudnorm"],
                ["vocalBoost", "Vocal Presence (+4.5dB)"],
                ["compressor", "Dynamic Compressor"],
                ["mono", "Mono Downmix"],
                ["echo", "Concert Echo"],
              ] as const
            ).map(([field, label]) => {
              const checked = config[field];
              return (
                <button
                  key={field}
                  type="button"
                  onClick={() =>
                    setConfig((p) => ({
                      ...p,
                      key: p.key === "off" ? "custom" : p.key,
                      [field]: !p[field],
                    }))
                  }
                  className={`flex min-h-[40px] items-center justify-between rounded-md border px-3 py-2 text-xs font-medium transition-colors cursor-pointer ${
                    checked
                      ? "border-emerald-500/40 bg-emerald-500/15 text-emerald-200"
                      : "border-white/10 bg-[#0D111A] text-slate-400 hover:text-slate-200"
                  }`}
                >
                  <span>{label}</span>
                  <span className="font-mono text-[11px]">{checked ? "ON" : "OFF"}</span>
                </button>
              );
            })}
          </div>
        </div>
      </div>

      {/* Generated outputs */}
      <div className="grid gap-4 lg:grid-cols-2">
        <div className="rounded-lg border border-white/10 bg-[#0D111A] p-4">
          <div className="mb-2 flex items-center justify-between">
            <span className="text-xs font-medium uppercase tracking-wider text-slate-400">
              Discord Slash Command
            </span>
            <button
              type="button"
              onClick={() => void copyText(discordCommand, "cmd")}
              className="inline-flex items-center gap-1 rounded border border-white/10 bg-white/5 px-2.5 py-1 text-xs text-slate-200 hover:bg-white/10 cursor-pointer"
            >
              {copiedCmd ? (
                <Check className="h-3 w-3 text-emerald-400" />
              ) : (
                <Copy className="h-3 w-3" />
              )}
              {copiedCmd ? "Copied" : "Copy"}
            </button>
          </div>
          <pre className="overflow-x-auto font-mono text-xs text-indigo-300 whitespace-pre-wrap break-all">
            {discordCommand}
          </pre>
        </div>

        <div className="rounded-lg border border-white/10 bg-[#0D111A] p-4">
          <div className="mb-2 flex items-center justify-between">
            <span className="text-xs font-medium uppercase tracking-wider text-slate-400">
              Generated FFmpeg <code className="font-mono">-af</code> Graph
            </span>
            <button
              type="button"
              onClick={() => void copyText(filtergraph, "graph")}
              className="inline-flex items-center gap-1 rounded border border-white/10 bg-white/5 px-2.5 py-1 text-xs text-slate-200 hover:bg-white/10 cursor-pointer"
            >
              {copiedGraph ? (
                <Check className="h-3 w-3 text-emerald-400" />
              ) : (
                <Copy className="h-3 w-3" />
              )}
              {copiedGraph ? "Copied" : "Copy"}
            </button>
          </div>
          <pre className="overflow-x-auto font-mono text-xs text-emerald-300/90 whitespace-pre-wrap break-all">
            {filtergraph}
          </pre>
        </div>
      </div>
    </div>
  );
}
