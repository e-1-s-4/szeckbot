"use client";

import React, { useMemo, useState } from "react";
import { Check, Copy, RotateCcw, Sliders } from "lucide-react";
import {
  BUILTIN_PRESETS,
  EQ_BANDS,
  FilterConfig,
  ZERO_EQ,
  buildDiscordFilterCommand,
  buildPreviewFiltergraph,
} from "@/lib/filter-engine";

export function FilterStudio() {
  const [config, setConfig] = useState<FilterConfig>(BUILTIN_PRESETS[0]);
  const [copiedCmd, setCopiedCmd] = useState(false);
  const [copiedGraph, setCopiedGraph] = useState(false);

  const filtergraph = useMemo(() => buildPreviewFiltergraph(config), [config]);
  const discordCommand = useMemo(() => buildDiscordFilterCommand(config), [config]);

  const applyPreset = (presetKey: string) => {
    const found = BUILTIN_PRESETS.find((p) => p.key === presetKey);
    if (found) {
      setConfig({ ...found, eqBands: [...found.eqBands] });
    }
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

  // Build smooth SVG polyline coordinates for the 10-band EQ curve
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
          <h2 className="text-lg font-semibold text-zinc-100 flex items-center gap-2">
            <Sliders className="h-4 w-4 text-indigo-400" />
            10-Band EQ &amp; FFmpeg Filtergraph Studio
          </h2>
          <p className="text-sm text-zinc-400">
            Configure real-time audio shaping matching{" "}
            <code className="font-mono text-xs text-zinc-300">szeckbot.audio.filters</code> and
            copy the exact Discord command.
          </p>
        </div>
        <button
          type="button"
          onClick={() => applyPreset("off")}
          className="inline-flex items-center gap-1.5 self-start rounded-md border border-white/10 bg-white/5 px-3 py-1.5 text-xs font-medium text-zinc-200 hover:bg-white/10 transition-colors cursor-pointer"
        >
          <RotateCcw className="h-3.5 w-3.5" />
          Reset Flat
        </button>
      </div>

      {/* Presets row */}
      <div className="rounded-lg border border-white/10 bg-[#10131a] p-4">
        <div className="mb-2.5 text-xs font-medium uppercase tracking-wider text-zinc-400">
          Built-In Presets
        </div>
        <div className="flex flex-wrap gap-2">
          {BUILTIN_PRESETS.map((preset) => {
            const active = config.key === preset.key;
            return (
              <button
                key={preset.key}
                type="button"
                onClick={() => applyPreset(preset.key)}
                className={`rounded-md px-2.5 py-1.5 text-xs font-medium transition-colors cursor-pointer border ${
                  active
                    ? "border-indigo-400/60 bg-indigo-500/20 text-indigo-200"
                    : "border-white/10 bg-white/[0.03] text-zinc-300 hover:bg-white/[0.08]"
                }`}
              >
                {preset.label}
              </button>
            );
          })}
        </div>
      </div>

      {/* 10-Band EQ Console + Response Curve */}
      <div className="rounded-lg border border-white/10 bg-[#10131a] p-5 space-y-5">
        <div className="flex items-center justify-between">
          <span className="text-xs font-medium uppercase tracking-wider text-zinc-400">
            10-Band Graphic Equalizer (-12 dB to +12 dB)
          </span>
          <button
            type="button"
            onClick={() => setConfig((prev) => ({ ...prev, eqBands: [...ZERO_EQ] }))}
            className="text-xs text-zinc-400 hover:text-zinc-200 cursor-pointer"
          >
            Zero EQ Bands
          </button>
        </div>

        {/* SVG curve */}
        <div className="w-full overflow-hidden rounded-md border border-white/5 bg-[#090b0f] p-2">
          <svg
            viewBox="0 0 560 110"
            className="h-28 w-full"
            aria-label="10-Band Equalizer Response Curve"
          >
            <line x1="20" y1="55" x2="540" y2="55" stroke="rgba(255,255,255,0.12)" strokeDasharray="4 4" />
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
                  stroke="#090b0f"
                  strokeWidth="1.5"
                />
              );
            })}
          </svg>
        </div>

        {/* 10 Sliders */}
        <div className="grid grid-cols-2 gap-3 sm:grid-cols-5 lg:grid-cols-10">
          {EQ_BANDS.map((band, idx) => {
            const val = config.eqBands[idx] ?? 0;
            return (
              <div
                key={band.key}
                className="flex flex-col items-center rounded-md border border-white/5 bg-[#0b0d12] px-2 py-3"
              >
                <span className="font-mono text-[11px] text-zinc-400">{band.label}</span>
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
                  className={`font-mono text-xs ${
                    val > 0 ? "text-emerald-400" : val < 0 ? "text-amber-400" : "text-zinc-500"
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
        <div className="rounded-lg border border-white/10 bg-[#10131a] p-4 space-y-4">
          <div className="text-xs font-medium uppercase tracking-wider text-zinc-400">
            Time, Pitch &amp; Spatial
          </div>

          <label className="block space-y-1">
            <div className="flex justify-between text-xs">
              <span className="text-zinc-300">Playback Speed</span>
              <span className="font-mono text-indigo-300">{config.speed.toFixed(2)}x</span>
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
              <span className="text-zinc-300">Pitch Shift</span>
              <span className="font-mono text-indigo-300">{config.pitch.toFixed(2)}x</span>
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
              <span className="text-zinc-300">Stereo Width</span>
              <span className="font-mono text-indigo-300">{config.stereoWidth.toFixed(2)}</span>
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
              <span className="text-zinc-300">Room Reverb</span>
              <span className="font-mono text-indigo-300">{config.reverb.toFixed(2)}</span>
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
        </div>

        <div className="rounded-lg border border-white/10 bg-[#10131a] p-4 space-y-4">
          <div className="text-xs font-medium uppercase tracking-wider text-zinc-400">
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
                  className={`flex items-center justify-between rounded-md border px-3 py-2 text-xs font-medium transition-colors cursor-pointer ${
                    checked
                      ? "border-emerald-500/40 bg-emerald-500/15 text-emerald-200"
                      : "border-white/10 bg-[#0b0d12] text-zinc-400 hover:text-zinc-200"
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
        <div className="rounded-lg border border-white/10 bg-[#0b0d12] p-4">
          <div className="mb-2 flex items-center justify-between">
            <span className="text-xs font-medium uppercase tracking-wider text-zinc-400">
              Discord Slash Command
            </span>
            <button
              type="button"
              onClick={() => copyText(discordCommand, "cmd")}
              className="inline-flex items-center gap-1 rounded border border-white/10 bg-white/5 px-2 py-1 text-xs text-zinc-200 hover:bg-white/10 cursor-pointer"
            >
              {copiedCmd ? <Check className="h-3 w-3 text-emerald-400" /> : <Copy className="h-3 w-3" />}
              {copiedCmd ? "Copied" : "Copy"}
            </button>
          </div>
          <pre className="overflow-x-auto font-mono text-xs text-indigo-300 whitespace-pre-wrap break-all">
            {discordCommand}
          </pre>
        </div>

        <div className="rounded-lg border border-white/10 bg-[#0b0d12] p-4">
          <div className="mb-2 flex items-center justify-between">
            <span className="text-xs font-medium uppercase tracking-wider text-zinc-400">
              Generated FFmpeg <code className="font-mono">-af</code> Graph
            </span>
            <button
              type="button"
              onClick={() => copyText(filtergraph, "graph")}
              className="inline-flex items-center gap-1 rounded border border-white/10 bg-white/5 px-2 py-1 text-xs text-zinc-200 hover:bg-white/10 cursor-pointer"
            >
              {copiedGraph ? <Check className="h-3 w-3 text-emerald-400" /> : <Copy className="h-3 w-3" />}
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
