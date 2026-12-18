"use client";

import React from "react";
import { Activity, Database, RefreshCw, Server, ShieldCheck } from "lucide-react";

export interface StatusPayload {
  appVersion: string;
  checkedAt: string;
  env: {
    discordTokenConfigured: boolean;
    devGuildConfigured: boolean;
    sponsorblockEnabled: boolean;
    logLevel: string;
  };
  heartbeat: {
    present: boolean;
    lastTimestamp: number | null;
    ageSeconds: number | null;
    healthy: boolean;
  };
  binaries: Array<{
    name: string;
    available: boolean;
    version: string | null;
  }>;
  database: {
    exists: boolean;
    path: string;
    schemaVersion: number | null;
    guildCount: number;
    playlistCount: number;
    favoritesCount: number;
    historyCount: number;
    snapshotCount: number;
    recentTracks: Array<{
      title: string;
      artist: string;
      provider: string;
      played_at: string;
    }>;
    topTracks: Array<{
      title: string;
      artist: string;
      plays: number;
    }>;
  };
}

interface TelemetryPanelProps {
  status: StatusPayload | null;
  loading: boolean;
  onRefresh: () => void;
}

export function TelemetryPanel({ status, loading, onRefresh }: TelemetryPanelProps) {
  return (
    <div className="space-y-6">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h2 className="text-lg font-semibold text-zinc-100 flex items-center gap-2">
            <Activity className="h-4 w-4 text-emerald-400" />
            Runtime &amp; SQLite Telemetry
          </h2>
          <p className="text-sm text-zinc-400">
            Live read-only inspection of host binaries, heartbeat file, and SQLite v3 state.
          </p>
        </div>
        <button
          type="button"
          onClick={onRefresh}
          disabled={loading}
          className="inline-flex items-center gap-1.5 self-start rounded-md border border-white/10 bg-white/5 px-3 py-1.5 text-xs font-medium text-zinc-200 hover:bg-white/10 disabled:opacity-50 cursor-pointer"
        >
          <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
          Refresh Probe
        </button>
      </div>

      {/* Host Environment & Binaries */}
      <div className="grid gap-4 md:grid-cols-2">
        <div className="rounded-lg border border-white/10 bg-[#10131a] p-4 space-y-3">
          <div className="flex items-center gap-2 text-xs font-medium uppercase tracking-wider text-zinc-400">
            <Server className="h-3.5 w-3.5 text-indigo-400" />
            Audio &amp; Extraction Toolchain
          </div>
          <div className="space-y-2">
            {(status?.binaries ?? []).map((bin) => (
              <div
                key={bin.name}
                className="flex items-center justify-between rounded border border-white/5 bg-[#0b0d12] px-3 py-2 text-xs"
              >
                <div>
                  <span className="font-medium text-zinc-200">{bin.name}</span>
                  {bin.version && (
                    <p className="font-mono text-[11px] text-zinc-500 truncate max-w-[260px]">
                      {bin.version}
                    </p>
                  )}
                </div>
                <span
                  className={`rounded px-2 py-0.5 font-mono text-[11px] ${
                    bin.available
                      ? "bg-emerald-500/15 text-emerald-300"
                      : "bg-zinc-800 text-zinc-400"
                  }`}
                >
                  {bin.available ? "FOUND" : "NOT IN PATH"}
                </span>
              </div>
            ))}
          </div>
        </div>

        <div className="rounded-lg border border-white/10 bg-[#10131a] p-4 space-y-3">
          <div className="flex items-center gap-2 text-xs font-medium uppercase tracking-wider text-zinc-400">
            <ShieldCheck className="h-3.5 w-3.5 text-emerald-400" />
            Bot Process &amp; Environment
          </div>
          <div className="space-y-2 text-xs">
            <div className="flex items-center justify-between rounded border border-white/5 bg-[#0b0d12] px-3 py-2">
              <span className="text-zinc-300">Bot Heartbeat</span>
              <span
                className={`font-mono text-[11px] ${
                  status?.heartbeat.healthy
                    ? "text-emerald-400"
                    : status?.heartbeat.present
                    ? "text-amber-400"
                    : "text-zinc-400"
                }`}
              >
                {status?.heartbeat.healthy
                  ? `ONLINE (${status.heartbeat.ageSeconds}s ago)`
                  : status?.heartbeat.present
                  ? `STALE (${status.heartbeat.ageSeconds}s ago)`
                  : "NOT RUNNING"}
              </span>
            </div>
            <div className="flex items-center justify-between rounded border border-white/5 bg-[#0b0d12] px-3 py-2">
              <span className="text-zinc-300">DISCORD_TOKEN</span>
              <span
                className={`font-mono text-[11px] ${
                  status?.env.discordTokenConfigured ? "text-emerald-400" : "text-amber-400"
                }`}
              >
                {status?.env.discordTokenConfigured ? "CONFIGURED" : "UNSET"}
              </span>
            </div>
            <div className="flex items-center justify-between rounded border border-white/5 bg-[#0b0d12] px-3 py-2">
              <span className="text-zinc-300">SponsorBlock API</span>
              <span className="font-mono text-[11px] text-zinc-300">
                {status?.env.sponsorblockEnabled ? "ENABLED" : "DISABLED"}
              </span>
            </div>
            <div className="flex items-center justify-between rounded border border-white/5 bg-[#0b0d12] px-3 py-2">
              <span className="text-zinc-300">Log Level</span>
              <span className="font-mono text-[11px] text-zinc-300">
                {status?.env.logLevel ?? "INFO"}
              </span>
            </div>
          </div>
        </div>
      </div>

      {/* SQLite Persistence Readout */}
      <div className="rounded-lg border border-white/10 bg-[#10131a] p-5 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2 text-xs font-medium uppercase tracking-wider text-zinc-400">
            <Database className="h-3.5 w-3.5 text-indigo-400" />
            SQLite Persistence Store
          </div>
          {status?.database.exists && (
            <span className="font-mono text-xs text-emerald-400">
              Schema v{status.database.schemaVersion ?? "?"}
            </span>
          )}
        </div>

        {!status?.database.exists ? (
          <div className="rounded-md border border-dashed border-white/10 bg-[#0b0d12] p-5 text-sm text-zinc-400 space-y-2">
            <p className="font-medium text-zinc-200">No SQLite database detected yet</p>
            <p className="text-xs leading-relaxed">
              Expected database file at{" "}
              <code className="font-mono text-zinc-300">
                {status?.database.path ?? "data/szeckbot.db"}
              </code>
              . Once the Python Discord bot starts (
              <code className="font-mono text-indigo-300">python -m szeckbot</code> or{" "}
              <code className="font-mono text-indigo-300">docker compose up</code>), live guild
              counts, playlists, queue snapshots, and play history will appear here automatically.
            </p>
          </div>
        ) : (
          <div className="space-y-5">
            <div className="grid grid-cols-2 gap-3 sm:grid-cols-5">
              {[
                ["Guilds", status.database.guildCount],
                ["Playlists", status.database.playlistCount],
                ["Favorites", status.database.favoritesCount],
                ["Snapshots", status.database.snapshotCount],
                ["Total Plays", status.database.historyCount],
              ].map(([label, val]) => (
                <div
                  key={String(label)}
                  className="rounded-md border border-white/5 bg-[#0b0d12] p-3"
                >
                  <div className="text-[11px] uppercase tracking-wider text-zinc-500">{label}</div>
                  <div className="mt-1 font-mono text-xl font-semibold text-zinc-100">{val}</div>
                </div>
              ))}
            </div>

            <div className="grid gap-4 md:grid-cols-2">
              <div className="rounded-md border border-white/5 bg-[#0b0d12] p-3">
                <div className="mb-2 text-xs font-medium text-zinc-400">Recent Plays</div>
                {status.database.recentTracks.length === 0 ? (
                  <p className="text-xs text-zinc-500">No plays recorded yet.</p>
                ) : (
                  <ul className="space-y-1.5 text-xs">
                    {status.database.recentTracks.map((t, i) => (
                      <li key={`${t.title}-${i}`} className="flex justify-between gap-2">
                        <span className="truncate text-zinc-200">{t.title}</span>
                        <span className="shrink-0 font-mono text-[11px] text-zinc-500">
                          {t.provider}
                        </span>
                      </li>
                    ))}
                  </ul>
                )}
              </div>

              <div className="rounded-md border border-white/5 bg-[#0b0d12] p-3">
                <div className="mb-2 text-xs font-medium text-zinc-400">Top Played Tracks</div>
                {status.database.topTracks.length === 0 ? (
                  <p className="text-xs text-zinc-500">No top tracks yet.</p>
                ) : (
                  <ul className="space-y-1.5 text-xs">
                    {status.database.topTracks.map((t, i) => (
                      <li key={`${t.title}-${i}`} className="flex justify-between gap-2">
                        <span className="truncate text-zinc-200">{t.title}</span>
                        <span className="shrink-0 font-mono text-[11px] text-indigo-300">
                          {t.plays}x
                        </span>
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
