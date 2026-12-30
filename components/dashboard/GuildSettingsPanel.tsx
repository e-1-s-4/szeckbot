"use client";

import React from "react";
import { Lock } from "lucide-react";
import { GuildSettingsPayload } from "@/lib/bot-api";

interface GuildSettingsPanelProps {
  guildSettings: GuildSettingsPayload | null;
  setGuildSettings: React.Dispatch<React.SetStateAction<GuildSettingsPayload | null>>;
  canEditSettings: boolean;
  settingsError: string | null;
  settingsLoading: boolean;
  actionBusy: boolean;
  onRetry: () => void;
  onSave: (e: React.FormEvent) => void | Promise<void>;
}

export function GuildSettingsPanel({
  guildSettings,
  setGuildSettings,
  canEditSettings,
  settingsError,
  settingsLoading,
  actionBusy,
  onRetry,
  onSave,
}: GuildSettingsPanelProps) {
  return (
  <div className="space-y-3">
        {!guildSettings ? (
          settingsError ? (
            <div
              role="alert"
              className="rounded-md border border-rose-500/30 bg-rose-500/10 p-3 text-center text-xs text-rose-200 space-y-2"
            >
              <p>{settingsError}</p>
              <button
                type="button"
                onClick={onRetry}
                className="inline-flex h-9 items-center rounded-md border border-rose-300/40 px-3 font-medium text-rose-50 hover:bg-rose-500/20 cursor-pointer"
              >
                Retry settings
              </button>
            </div>
          ) : (
            <p role="status" className="py-6 text-center text-xs text-slate-400">
              {settingsLoading ? "Loading server settings..." : "Server settings unavailable."}
            </p>
          )
        ) : (
          <form onSubmit={(e) => void onSave(e)} className="space-y-3 text-xs">
            {!canEditSettings && (
              <div className="flex items-center gap-2 rounded-md border border-white/10 bg-[#0D111A] px-3 py-2 text-slate-400">
                <Lock className="h-3.5 w-3.5 text-amber-400 shrink-0" />
                <span>
                  Read-only: Manage Server or Administrator permission required to edit.
                </span>
              </div>
            )}
    
            <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2">
              <label className="space-y-1">
                <span className="text-slate-400">Default Vol (%)</span>
                <input
                  type="number"
                  min={0}
                  max={200}
                  disabled={!canEditSettings}
                  value={guildSettings.defaultVolume}
                  onChange={(e) =>
                    setGuildSettings({
                      ...guildSettings,
                      defaultVolume: Number(e.target.value),
                    })
                  }
                  className="h-9 w-full rounded border border-white/10 bg-[#0D111A] px-2.5 font-mono text-slate-100"
                />
              </label>
              <label className="space-y-1">
                <span className="text-slate-400">Crossfade (0-5s)</span>
                <input
                  type="number"
                  min={0}
                  max={5}
                  step={0.5}
                  disabled={!canEditSettings}
                  value={guildSettings.crossfadeSeconds}
                  onChange={(e) =>
                    setGuildSettings({
                      ...guildSettings,
                      crossfadeSeconds: Number(e.target.value),
                    })
                  }
                  className="h-9 w-full rounded border border-white/10 bg-[#0D111A] px-2.5 font-mono text-slate-100"
                />
              </label>
              <label className="space-y-1">
                <span className="text-slate-400">Max Queue (10-2000)</span>
                <input
                  type="number"
                  min={10}
                  max={2000}
                  disabled={!canEditSettings}
                  value={guildSettings.maxQueueSize}
                  onChange={(e) =>
                    setGuildSettings({
                      ...guildSettings,
                      maxQueueSize: Number(e.target.value),
                    })
                  }
                  className="h-9 w-full rounded border border-white/10 bg-[#0D111A] px-2.5 font-mono text-slate-100"
                />
              </label>
              <label className="space-y-1">
                <span className="text-slate-400">Autoplay Mode</span>
                <select
                  disabled={!canEditSettings}
                  value={guildSettings.autoplayMode}
                  onChange={(e) =>
                    setGuildSettings({
                      ...guildSettings,
                      autoplayMode: e.target.value as
                        | "balanced"
                        | "discovery"
                        | "artist"
                        | "chill",
                    })
                  }
                  className="h-9 w-full rounded border border-white/10 bg-[#0D111A] px-2 text-slate-100"
                >
                  <option value="balanced">Balanced</option>
                  <option value="discovery">Discovery</option>
                  <option value="artist">Artist Focus</option>
                  <option value="chill">Chill</option>
                </select>
              </label>
              <label className="space-y-1">
                <span className="text-slate-400">Bot Language</span>
                <select
                  disabled={!canEditSettings}
                  value={guildSettings.locale ?? "en"}
                  onChange={(e) =>
                    setGuildSettings({
                      ...guildSettings,
                      locale: e.target.value,
                    })
                  }
                  className="h-9 w-full rounded border border-white/10 bg-[#0D111A] px-2 text-slate-100"
                >
                  <option value="en">English (en)</option>
                  <option value="es">Español (es)</option>
                  <option value="pt-BR">Português (pt-BR)</option>
                  <option value="fr">Français (fr)</option>
                  <option value="de">Deutsch (de)</option>
                  <option value="tr">Türkçe (tr)</option>
                  <option value="ja">日本語 (ja)</option>
                  <option value="ru">Русский (ru)</option>
                </select>
              </label>
              <label className="space-y-1">
                <span className="text-slate-400">Audit Channel ID</span>
                <input
                  type="text"
                  disabled={!canEditSettings}
                  placeholder="Optional channel ID"
                  value={guildSettings.auditChannelId ?? ""}
                  onChange={(e) =>
                    setGuildSettings({
                      ...guildSettings,
                      auditChannelId: e.target.value,
                    })
                  }
                  className="h-9 w-full rounded border border-white/10 bg-[#0D111A] px-2.5 font-mono text-slate-100 placeholder:text-slate-600"
                />
              </label>
              <label className="space-y-1">
                <span className="text-slate-400">Weekly Recap Channel ID</span>
                <input
                  type="text"
                  disabled={!canEditSettings}
                  placeholder="Optional channel ID (Mondays 09:00 UTC)"
                  value={guildSettings.weeklyRecapChannelId ?? ""}
                  onChange={(e) =>
                    setGuildSettings({
                      ...guildSettings,
                      weeklyRecapChannelId: e.target.value,
                    })
                  }
                  className="h-9 w-full rounded border border-white/10 bg-[#0D111A] px-2.5 font-mono text-slate-100 placeholder:text-slate-600"
                />
              </label>
              <label className="space-y-1 sm:col-span-2">
                <span className="text-slate-400">Allowed Text Channel IDs</span>
                <input
                  type="text"
                  disabled={!canEditSettings}
                  placeholder="Comma-separated IDs (empty = all)"
                  value={guildSettings.allowedTextChannelIds ?? ""}
                  onChange={(e) =>
                    setGuildSettings({
                      ...guildSettings,
                      allowedTextChannelIds: e.target.value,
                    })
                  }
                  className="h-9 w-full rounded border border-white/10 bg-[#0D111A] px-2.5 font-mono text-slate-100 placeholder:text-slate-600"
                />
              </label>
              <label className="space-y-1">
                <span className="text-slate-400">Allowed Sources</span>
                <input
                  type="text"
                  disabled={!canEditSettings}
                  placeholder="All if blank (e.g. youtube,radio)"
                  value={guildSettings.enabledSources ?? ""}
                  onChange={(e) =>
                    setGuildSettings({
                      ...guildSettings,
                      enabledSources: e.target.value,
                    })
                  }
                  className="h-9 w-full rounded border border-white/10 bg-[#0D111A] px-2.5 font-mono text-slate-100 placeholder:text-slate-600"
                />
              </label>
              <label className="space-y-1">
                <span className="text-slate-400">Blocked Sources</span>
                <input
                  type="text"
                  disabled={!canEditSettings}
                  placeholder="e.g. twitch,direct"
                  value={guildSettings.disabledSources ?? ""}
                  onChange={(e) =>
                    setGuildSettings({
                      ...guildSettings,
                      disabledSources: e.target.value,
                    })
                  }
                  className="h-9 w-full rounded border border-white/10 bg-[#0D111A] px-2.5 font-mono text-slate-100 placeholder:text-slate-600"
                />
              </label>
              <label className="space-y-1 sm:col-span-2">
                <span className="text-slate-400">Blocked Words / Phrases</span>
                <input
                  type="text"
                  disabled={!canEditSettings}
                  placeholder="Comma-separated blocked terms"
                  value={(guildSettings.blockedWords ?? []).join(", ")}
                  onChange={(e) =>
                    setGuildSettings({
                      ...guildSettings,
                      blockedWords: e.target.value
                        .split(",")
                        .map((w) => w.trim())
                        .filter(Boolean),
                    })
                  }
                  className="h-9 w-full rounded border border-white/10 bg-[#0D111A] px-2.5 text-slate-100 placeholder:text-slate-600"
                />
              </label>
            </div>
    
            <div className="grid grid-cols-1 gap-2 pt-1 sm:grid-cols-2">
              {(
                [
                  ["stay24_7", "24/7 Mode"],
                  ["fairQueue", "Fair Queue"],
                  ["loudnorm", "EBU R128 Loudnorm"],
                  ["sponsorblock", "SponsorBlock"],
                  ["autoplayDefault", "Autoplay Default"],
                  ["djOnlyQueue", "DJ-Only Queue"],
                  ["soundboardEnabled", "Soundboard"],
                ] as const
              ).map(([field, label]) => (
                <label
                  key={field}
                  className="flex items-center justify-between rounded border border-white/10 bg-[#0D111A] px-2.5 py-2 text-slate-300 cursor-pointer"
                >
                  <span>{label}</span>
                  <input
                    type="checkbox"
                    disabled={!canEditSettings}
                    checked={Boolean(guildSettings[field] ?? false)}
                    onChange={(e) =>
                      setGuildSettings({
                        ...guildSettings,
                        [field]: e.target.checked,
                      })
                    }
                  />
                </label>
              ))}
            </div>
    
            {canEditSettings && (
              <button
                type="submit"
                disabled={actionBusy}
                className="h-10 w-full rounded-md bg-indigo-500 text-xs font-semibold text-white hover:bg-indigo-400 disabled:opacity-45 cursor-pointer"
              >
                {actionBusy ? "Saving..." : "Save Server Settings"}
              </button>
            )}
          </form>
        )}
      </div>
  );
}
