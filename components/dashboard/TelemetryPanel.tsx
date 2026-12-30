"use client";

import React, { useCallback, useEffect, useState } from "react";
import {
  Activity,
  ArrowRightLeft,
  Database,
  Lock,
  PauseCircle,
  PlayCircle,
  Radio,
  RefreshCw,
  RotateCw,
  Server,
  ShieldCheck,
  XCircle,
} from "lucide-react";
import { apiRequest, type ApiClientOptions, type PlayerStatePayload } from "@/lib/bot-api";

interface LavalinkNodeSnapshot {
  name: string;
  uri: string;
  connected: boolean;
  draining?: boolean;
  resumed: boolean;
  version: string | null;
  pingMs: number | null;
  players: number;
  playingPlayers: number;
  assignedGuilds?: number;
  cpuCores?: number;
  systemLoad?: number;
  lavalinkLoad?: number;
  memoryUsedMb?: number;
  framesSent?: number;
  framesNulled?: number;
  framesDeficit?: number;
  plugins?: string[];
  pluginFeatures?: {
    sponsorblock?: boolean;
    lavasrc?: boolean;
  };
  lastError?: string | null;
}

interface LavalinkStatusPayload {
  audioBackend?: string;
  canManage?: boolean;
  configured: boolean;
  available: boolean;
  healthy: boolean;
  detail: string;
  nodeCount: number;
  healthyNodes: number;
  failoverEvents: number;
  providerCooldowns?: Record<string, number>;
  nodes: LavalinkNodeSnapshot[];
  migration?: {
    migrated: number;
    skipped: number;
    failed: number;
    targets: string[];
  };
  cleared?: string[];
}

export interface StatusPayload {
  appVersion: string;
  checkedAt: string;
  restricted?: boolean;
  publicStatus?: boolean;
  ownerRequired?: boolean;
  env: {
    discordTokenConfigured: boolean;
    devGuildConfigured: boolean;
    sponsorblockEnabled: boolean;
    logLevel: string;
    audioBackend?: "ffmpeg" | "lavalink" | "auto";
    lavalinkNodesConfigured?: boolean;
  } | null;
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
    schemaReady: boolean;
    tableCount: number;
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
  } | null;
  scopedTopTracks?: Array<{
    title: string;
    artist: string;
    plays: number;
  }>;
}

interface TelemetryPanelProps {
  status: StatusPayload | null;
  loading: boolean;
  onRefresh: () => void;
  onLogin?: () => void;
  oauthConfigured?: boolean;
  authenticated?: boolean;
  apiOpts?: ApiClientOptions;
  playerState?: PlayerStatePayload | null;
}

export function TelemetryPanel({
  status,
  loading,
  onRefresh,
  onLogin,
  oauthConfigured,
  authenticated = false,
  apiOpts,
  playerState = null,
}: TelemetryPanelProps) {
  const restricted = Boolean(status?.restricted);
  const [lavalinkStatus, setLavalinkStatus] = useState<LavalinkStatusPayload | null>(null);
  const [autoRefresh, setAutoRefresh] = useState(true);
  const [busyAction, setBusyAction] = useState<string | null>(null);
  const [opsNotice, setOpsNotice] = useState<{ kind: "ok" | "error"; text: string } | null>(null);

  const loadLavalink = useCallback(async () => {
    if (!authenticated || !apiOpts) {
      return;
    }
    try {
      const data = await apiRequest<LavalinkStatusPayload>(
        "/lavalink",
        { method: "GET" },
        apiOpts,
      );
      setLavalinkStatus(data);
    } catch {
      // keep previous snapshot on transient failure
    }
  }, [authenticated, apiOpts]);

  useEffect(() => {
    if (!authenticated || !apiOpts) {
      return;
    }
    let active = true;
    const fetchOnce = () => {
      apiRequest<LavalinkStatusPayload>("/lavalink", { method: "GET" }, apiOpts)
        .then((data) => {
          if (active) {
            setLavalinkStatus(data);
          }
        })
        .catch(() => {
          // keep previous snapshot on transient failure
        });
    };
    fetchOnce();
    if (!autoRefresh) {
      return () => {
        active = false;
      };
    }
    const id = window.setInterval(fetchOnce, 10_000);
    return () => {
      active = false;
      window.clearInterval(id);
    };
  }, [authenticated, apiOpts, autoRefresh]);

  const runLavalinkAction = useCallback(
    async (
      actionKey: string,
      path: string,
      body: Record<string, unknown>,
      describeSuccess: (res: LavalinkStatusPayload) => string,
    ) => {
      if (!authenticated || !apiOpts) {
        return;
      }
      setBusyAction(actionKey);
      setOpsNotice(null);
      try {
        const res = await apiRequest<LavalinkStatusPayload>(
          path,
          { method: "POST", body: JSON.stringify(body) },
          apiOpts,
        );
        setLavalinkStatus(res);
        setOpsNotice({ kind: "ok", text: describeSuccess(res) });
      } catch (err) {
        const msg = err instanceof Error ? err.message : "Lavalink action failed.";
        setOpsNotice({ kind: "error", text: msg });
      } finally {
        setBusyAction(null);
      }
    },
    [authenticated, apiOpts],
  );

  const handleRefresh = () => {
    onRefresh();
    if (authenticated && apiOpts) {
      void loadLavalink();
    }
  };

  const bufferHealth = playerState?.bufferHealth ?? null;
  const audioLevel = playerState?.audioLevel ?? null;
  const cooldownEntries = Object.entries(lavalinkStatus?.providerCooldowns ?? {});
  const canManageLavalink = Boolean(lavalinkStatus?.canManage);

  return (
    <div className="space-y-6">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h2 className="text-lg font-semibold text-slate-100 flex items-center gap-2">
            <Activity className="h-4 w-4 text-emerald-400" />
            Runtime &amp; SQLite Telemetry
          </h2>
          <p className="text-sm text-slate-400">
            Inspect host audio binaries, bot heartbeat, SQLite state, and live Lavalink node health.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2 self-start">
          {authenticated && (
            <button
              type="button"
              onClick={() => setAutoRefresh((v) => !v)}
              className={`inline-flex min-h-[40px] items-center gap-1.5 rounded-md border px-3 py-2 text-xs font-medium cursor-pointer transition-colors ${
                autoRefresh
                  ? "border-emerald-500/40 bg-emerald-500/10 text-emerald-300"
                  : "border-white/10 bg-[#121722] text-slate-400 hover:bg-white/10"
              }`}
            >
              Auto-sync 10s: {autoRefresh ? "ON" : "OFF"}
            </button>
          )}
          <button
            type="button"
            onClick={handleRefresh}
            disabled={loading}
            className="inline-flex min-h-[40px] items-center gap-2 rounded-md border border-white/10 bg-[#121722] px-3.5 py-2 text-xs font-medium text-slate-200 hover:bg-white/10 disabled:opacity-50 cursor-pointer"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
            Refresh Probe
          </button>
        </div>
      </div>

      {restricted && (
        <div className="space-y-4">
          <div className="rounded-lg border border-white/10 bg-[#121722] p-5 flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
            <div className="space-y-1">
              <div className="flex items-center gap-2 text-sm font-semibold text-slate-100">
                <Lock className="h-4 w-4 text-indigo-400" />
                Host &amp; Database Telemetry Protected
              </div>
              <p className="text-xs text-slate-400 max-w-xl">
                {authenticated
                  ? "Host binary versions, database paths, and server-wide counts are restricted to the bot application owner."
                  : status?.publicStatus
                    ? "Public status mode shares only overall bot availability without host details or listening history."
                    : "Host binary versions, database paths, and server-wide counts require a bot owner Discord OAuth2 session."}{" "}
                Heartbeat status:{" "}
                <span className="font-mono text-slate-200">
                  {status?.heartbeat.healthy ? "ONLINE" : "OFFLINE"}
                </span>
                .
              </p>
            </div>
            {!authenticated && oauthConfigured && onLogin && (
              <button
                type="button"
                onClick={onLogin}
                className="inline-flex min-h-[40px] shrink-0 items-center justify-center rounded-md bg-indigo-500 px-4 py-2 text-xs font-semibold text-white hover:bg-indigo-400 transition-colors cursor-pointer"
              >
                Sign in with Discord
              </button>
            )}
          </div>

          {authenticated && (status?.scopedTopTracks?.length ?? 0) > 0 && (
            <div className="rounded-lg border border-white/10 bg-[#121722] p-4 space-y-2">
              <div className="text-xs font-medium uppercase tracking-wider text-slate-400">
                Top Tracks in Your Servers
              </div>
              <ul className="space-y-1.5 text-xs">
                {(status?.scopedTopTracks ?? []).map((t, i) => (
                  <li key={`${t.title}-${i}`} className="flex justify-between gap-2">
                    <span className="truncate text-slate-200">{t.title}</span>
                    <span className="shrink-0 font-mono text-[11px] text-indigo-300 tabular-nums">
                      {t.plays}x
                    </span>
                  </li>
                ))}
              </ul>
            </div>
          )}
        </div>
      )}

      {!restricted && (
        <>
          <div className="grid gap-4 md:grid-cols-2">
            <div className="rounded-lg border border-white/10 bg-[#121722] p-4 space-y-3">
              <div className="flex items-center gap-2 text-xs font-medium uppercase tracking-wider text-slate-400">
                <Server className="h-3.5 w-3.5 text-indigo-400" />
                Audio &amp; Extraction Toolchain
              </div>
              <div className="space-y-2">
                {(status?.binaries ?? []).map((bin) => (
                  <div
                    key={bin.name}
                    className="flex items-center justify-between rounded-md border border-white/5 bg-[#0D111A] px-3 py-2 text-xs"
                  >
                    <div className="min-w-0 pr-3">
                      <span className="font-medium text-slate-200">{bin.name}</span>
                      {bin.version && (
                        <p className="font-mono text-[11px] text-slate-500 truncate max-w-[260px]">
                          {bin.version}
                        </p>
                      )}
                    </div>
                    <span
                      className={`shrink-0 font-mono text-[11px] ${
                        bin.available ? "text-emerald-400" : "text-slate-500"
                      }`}
                    >
                      {bin.available ? "FOUND" : "MISSING"}
                    </span>
                  </div>
                ))}
              </div>
            </div>

            <div className="rounded-lg border border-white/10 bg-[#121722] p-4 space-y-3">
              <div className="flex items-center gap-2 text-xs font-medium uppercase tracking-wider text-slate-400">
                <ShieldCheck className="h-3.5 w-3.5 text-emerald-400" />
                Bot Process &amp; Environment
              </div>
              <div className="space-y-2 text-xs">
                <div className="flex items-center justify-between rounded-md border border-white/5 bg-[#0D111A] px-3 py-2">
                  <span className="text-slate-300">Bot Heartbeat</span>
                  <span
                    className={`font-mono text-[11px] tabular-nums ${
                      status?.heartbeat.healthy
                        ? "text-emerald-400"
                        : status?.heartbeat.present
                          ? "text-amber-400"
                          : "text-slate-400"
                    }`}
                  >
                    {status?.heartbeat.healthy
                      ? `ONLINE (${status.heartbeat.ageSeconds}s ago)`
                      : status?.heartbeat.present
                        ? `STALE (${status.heartbeat.ageSeconds}s ago)`
                        : "NOT RUNNING"}
                  </span>
                </div>
                <div className="flex items-center justify-between rounded-md border border-white/5 bg-[#0D111A] px-3 py-2">
                  <span className="text-slate-300">DISCORD_TOKEN</span>
                  <span
                    className={`font-mono text-[11px] ${
                      status?.env?.discordTokenConfigured ? "text-emerald-400" : "text-amber-400"
                    }`}
                  >
                    {status?.env?.discordTokenConfigured ? "CONFIGURED" : "UNSET"}
                  </span>
                </div>
                <div className="flex items-center justify-between rounded-md border border-white/5 bg-[#0D111A] px-3 py-2">
                  <span className="text-slate-300">Audio Backend</span>
                  <span className="font-mono text-[11px] uppercase text-indigo-300">
                    {status?.env?.audioBackend ?? "ffmpeg"}
                  </span>
                </div>
                <div className="flex items-center justify-between rounded-md border border-white/5 bg-[#0D111A] px-3 py-2">
                  <span className="text-slate-300">Lavalink Nodes</span>
                  <span
                    className={`font-mono text-[11px] ${
                      status?.env?.lavalinkNodesConfigured ? "text-emerald-400" : "text-slate-500"
                    }`}
                  >
                    {status?.env?.lavalinkNodesConfigured ? "CONFIGURED" : "UNSET"}
                  </span>
                </div>
                <div className="flex items-center justify-between rounded-md border border-white/5 bg-[#0D111A] px-3 py-2">
                  <span className="text-slate-300">SponsorBlock API</span>
                  <span className="font-mono text-[11px] text-slate-300">
                    {status?.env?.sponsorblockEnabled ? "ENABLED" : "DISABLED"}
                  </span>
                </div>
                <div className="flex items-center justify-between rounded-md border border-white/5 bg-[#0D111A] px-3 py-2">
                  <span className="text-slate-300">Log Level</span>
                  <span className="font-mono text-[11px] text-slate-300">
                    {status?.env?.logLevel ?? "INFO"}
                  </span>
                </div>
              </div>
            </div>
          </div>

          {authenticated && (bufferHealth || lavalinkStatus) && (
            <div className="rounded-lg border border-white/10 bg-[#121722] p-5 space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-2 text-xs font-medium uppercase tracking-wider text-slate-400">
                  <Radio className="h-3.5 w-3.5 text-indigo-400" />
                  Live Audio &amp; Lavalink Health
                </div>
                {lavalinkStatus && (
                  <span
                    className={`font-mono text-xs tabular-nums ${
                      lavalinkStatus.healthy
                        ? "text-emerald-400"
                        : lavalinkStatus.configured
                          ? "text-amber-400"
                          : "text-slate-400"
                    }`}
                  >
                    {lavalinkStatus.healthyNodes}/{lavalinkStatus.nodeCount} nodes ready ·{" "}
                    {lavalinkStatus.failoverEvents} failovers
                  </span>
                )}
              </div>

              {(bufferHealth || playerState?.lavalinkHealth || lavalinkStatus) && (() => {
                const isLavalinkActive =
                  (playerState?.activeBackend ?? "").toLowerCase() === "lavalink";
                const llHealth = playerState?.lavalinkHealth;
                const fallbackNode =
                  lavalinkStatus?.nodes.find((n) => n.connected && !n.draining) ??
                  lavalinkStatus?.nodes.find((n) => n.connected) ??
                  lavalinkStatus?.nodes[0];
                const metrics: Array<[string, string]> = isLavalinkActive
                  ? [
                      [
                        "Backend",
                        llHealth?.sourceMode === "http-bridge"
                          ? "LAVALINK (BRIDGE)"
                          : "LAVALINK",
                      ],
                      [
                        "Node Ping",
                        (llHealth?.pingMs ?? fallbackNode?.pingMs) != null
                          ? `${llHealth?.pingMs ?? fallbackNode?.pingMs} ms`
                          : "—",
                      ],
                      [
                        "Frames Sent",
                        String(llHealth?.framesSent ?? fallbackNode?.framesSent ?? 0),
                      ],
                      [
                        "Deficit / Nulled",
                        `${llHealth?.framesDeficit ?? fallbackNode?.framesDeficit ?? 0} / ${llHealth?.framesNulled ?? fallbackNode?.framesNulled ?? 0}`,
                      ],
                      [
                        "Audio Node",
                        llHealth?.nodeName || fallbackNode?.name || "—",
                      ],
                    ]
                  : [
                      ["Backend", (playerState?.activeBackend ?? "ffmpeg").toUpperCase()],
                      ["Buffer Cushion", `${(bufferHealth?.bufferFrames ?? 0) * 20} ms`],
                      ["Underruns", String(bufferHealth?.underruns ?? 0)],
                      ["PCM Frames", String(bufferHealth?.pcmFrames ?? 0)],
                      [
                        "Level (RMS/Pk)",
                        audioLevel
                          ? `${Math.round(audioLevel.rms * 100)}% / ${Math.round(audioLevel.peak * 100)}%`
                          : "—",
                      ],
                    ];
                return (
                  <div className="grid grid-cols-2 gap-3 sm:grid-cols-5">
                    {metrics.map(([label, val]) => (
                      <div
                        key={label}
                        className="rounded-md border border-white/5 bg-[#0D111A] p-3"
                      >
                        <div className="text-[11px] uppercase tracking-wider text-slate-500">
                          {label}
                        </div>
                        <div className="mt-1 truncate font-mono text-sm font-semibold text-slate-100 tabular-nums">
                          {val}
                        </div>
                      </div>
                    ))}
                  </div>
                );
              })()}

              {opsNotice && (
                <div
                  className={`flex items-center justify-between gap-2 rounded-md border px-3 py-2 text-xs ${
                    opsNotice.kind === "ok"
                      ? "border-emerald-500/30 bg-emerald-500/10 text-emerald-200"
                      : "border-rose-500/30 bg-rose-500/10 text-rose-200"
                  }`}
                >
                  <span>{opsNotice.text}</span>
                  <button
                    type="button"
                    onClick={() => setOpsNotice(null)}
                    className="shrink-0 text-current/70 hover:text-current cursor-pointer"
                    aria-label="Dismiss notice"
                  >
                    <XCircle className="h-3.5 w-3.5" />
                  </button>
                </div>
              )}

              {cooldownEntries.length > 0 && (
                <div className="flex flex-wrap items-center justify-between gap-2 rounded-md border border-amber-500/30 bg-amber-500/10 px-3 py-2 text-xs text-amber-200">
                  <div>
                    Native Lavalink source cooldown active:{" "}
                    <span className="font-mono">
                      {cooldownEntries.map(([k, secs]) => `${k} (${secs}s)`).join(", ")}
                    </span>
                  </div>
                  {canManageLavalink && (
                    <button
                      type="button"
                      disabled={busyAction !== null}
                      onClick={() =>
                        void runLavalinkAction(
                          "clear-cooldowns",
                          "/lavalink/cooldowns/clear",
                          {},
                          (res) =>
                            res.cleared && res.cleared.length > 0
                              ? `Cleared cooldown(s): ${res.cleared.join(", ")}.`
                              : "No active provider cooldowns remained.",
                        )
                      }
                      className="inline-flex items-center gap-1 rounded border border-amber-400/40 bg-amber-500/20 px-2.5 py-1 text-[11px] font-semibold text-amber-100 hover:bg-amber-500/30 disabled:opacity-50 cursor-pointer"
                    >
                      Clear Cooldowns
                    </button>
                  )}
                </div>
              )}

              {lavalinkStatus && lavalinkStatus.nodes.length > 0 && (
                <div className="space-y-3">
                  <div className="grid gap-3 md:grid-cols-2">
                    {lavalinkStatus.nodes.map((node) => {
                      const assigned = node.assignedGuilds ?? 0;
                      const otherReady = lavalinkStatus.nodes.some(
                        (peer) => peer.name !== node.name && peer.connected,
                      );
                      const isDraining = Boolean(node.draining);
                      const encodedName = encodeURIComponent(node.name);
                      const drainBusy = busyAction === `drain:${node.name}`;
                      const migrateBusy = busyAction === `migrate:${node.name}`;
                      const reconnectBusy = busyAction === `reconnect:${node.name}`;

                      return (
                        <div
                          key={node.name}
                          className="rounded-md border border-white/5 bg-[#0D111A] p-3 space-y-2.5 text-xs"
                        >
                          <div className="flex items-center justify-between gap-2">
                            <span className="font-mono font-semibold text-slate-100 truncate">
                              {node.name}
                            </span>
                            <span
                              className={`font-mono text-[11px] ${
                                !node.connected
                                  ? "text-rose-400"
                                  : isDraining
                                    ? "text-amber-400"
                                    : "text-emerald-400"
                              }`}
                            >
                              {!node.connected ? "OFFLINE" : isDraining ? "DRAINING" : "READY"}
                            </span>
                          </div>
                          <div className="grid grid-cols-2 gap-x-3 gap-y-1 font-mono text-[11px] text-slate-400 tabular-nums">
                            <span>Ping: {node.pingMs != null ? `${node.pingMs} ms` : "—"}</span>
                            <span>
                              Players: {node.playingPlayers}/{node.players}
                            </span>
                            <span>Pinned Guilds: {assigned}</span>
                            <span>
                              Deficit / Nulled: {node.framesDeficit ?? 0}/{node.framesNulled ?? 0}
                            </span>
                            <span>
                              CPU:{" "}
                              {node.lavalinkLoad != null
                                ? `${(node.lavalinkLoad * 100).toFixed(1)}%`
                                : "—"}
                            </span>
                            <span>
                              RAM: {node.memoryUsedMb != null ? `${node.memoryUsedMb} MB` : "—"}
                            </span>
                          </div>
                          {(node.pluginFeatures?.sponsorblock || node.pluginFeatures?.lavasrc) && (
                            <div className="font-mono text-[10px] text-indigo-300">
                              Plugins:{" "}
                              {[
                                node.pluginFeatures.sponsorblock ? "SponsorBlock" : null,
                                node.pluginFeatures.lavasrc ? "LavaSrc" : null,
                              ]
                                .filter(Boolean)
                                .join(" · ")}
                            </div>
                          )}
                          {node.lastError && !node.connected && (
                            <p className="font-mono text-[10px] text-rose-300 truncate">
                              {node.lastError}
                            </p>
                          )}

                          {canManageLavalink && (
                            <div className="flex flex-wrap items-center gap-1.5 pt-1 border-t border-white/5">
                              <button
                                type="button"
                                disabled={busyAction !== null}
                                onClick={() =>
                                  void runLavalinkAction(
                                    `drain:${node.name}`,
                                    `/lavalink/nodes/${encodedName}/drain`,
                                    { draining: !isDraining },
                                    () =>
                                      !isDraining
                                        ? `Node ${node.name} marked DRAINING.`
                                        : `Node ${node.name} resumed accepting new guilds.`,
                                  )
                                }
                                className={`inline-flex items-center gap-1 rounded border px-2 py-1 text-[11px] font-medium cursor-pointer disabled:opacity-50 ${
                                  isDraining
                                    ? "border-emerald-500/40 bg-emerald-500/10 text-emerald-300 hover:bg-emerald-500/20"
                                    : "border-amber-500/40 bg-amber-500/10 text-amber-200 hover:bg-amber-500/20"
                                }`}
                              >
                                {isDraining ? (
                                  <PlayCircle className="h-3 w-3" />
                                ) : (
                                  <PauseCircle className="h-3 w-3" />
                                )}
                                {drainBusy ? "Working…" : isDraining ? "Resume" : "Drain"}
                              </button>

                              <button
                                type="button"
                                disabled={busyAction !== null || assigned === 0 || !otherReady}
                                title={
                                  assigned === 0
                                    ? "No guilds pinned to this node"
                                    : !otherReady
                                      ? "Need another connected node to migrate onto"
                                      : "Move pinned guilds onto healthy peers"
                                }
                                onClick={() =>
                                  void runLavalinkAction(
                                    `migrate:${node.name}`,
                                    `/lavalink/nodes/${encodedName}/migrate`,
                                    {},
                                    (res) => {
                                      const m = res.migration;
                                      if (!m) return `Migration completed for ${node.name}.`;
                                      return `Migrated ${m.migrated} guild(s) from ${node.name}${m.targets.length ? ` to ${m.targets.join(", ")}` : ""}${m.skipped ? ` (${m.skipped} skipped)` : ""}${m.failed ? ` (${m.failed} failed)` : ""}.`;
                                    },
                                  )
                                }
                                className="inline-flex items-center gap-1 rounded border border-indigo-500/30 bg-indigo-500/10 px-2 py-1 text-[11px] font-medium text-indigo-200 hover:bg-indigo-500/20 cursor-pointer disabled:opacity-40 disabled:cursor-not-allowed"
                              >
                                <ArrowRightLeft className="h-3 w-3" />
                                {migrateBusy ? "Moving…" : "Migrate"}
                              </button>

                              <button
                                type="button"
                                disabled={busyAction !== null}
                                onClick={() =>
                                  void runLavalinkAction(
                                    `reconnect:${node.name}`,
                                    `/lavalink/nodes/${encodedName}/reconnect`,
                                    {},
                                    () => `Reconnect triggered for ${node.name}.`,
                                  )
                                }
                                className="inline-flex items-center gap-1 rounded border border-white/10 bg-white/5 px-2 py-1 text-[11px] font-medium text-slate-200 hover:bg-white/10 cursor-pointer disabled:opacity-50"
                              >
                                <RotateCw
                                  className={`h-3 w-3 ${reconnectBusy ? "animate-spin" : ""}`}
                                />
                                {reconnectBusy ? "Reconnecting…" : "Reconnect"}
                              </button>
                            </div>
                          )}
                        </div>
                      );
                    })}
                  </div>
                  {!canManageLavalink && (
                    <p className="text-[11px] text-slate-500">
                      Read-only view — node drain, migration, and reconnect require the bot
                      application owner.
                    </p>
                  )}
                </div>
              )}
            </div>
          )}

          <div className="rounded-lg border border-white/10 bg-[#121722] p-5 space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2 text-xs font-medium uppercase tracking-wider text-slate-400">
                <Database className="h-3.5 w-3.5 text-indigo-400" />
                SQLite Persistence Store
              </div>
              {status?.database?.exists && (
                <span className="font-mono text-xs text-emerald-400 tabular-nums">
                  {status.database.schemaReady
                    ? `Canonical · ${status.database.tableCount} tables`
                    : "Initializing"}
                </span>
              )}
            </div>

            {!status?.database?.exists ? (
              <div className="rounded-md border border-dashed border-white/10 bg-[#0D111A] p-5 text-sm text-slate-400 space-y-2">
                <p className="font-medium text-slate-200">No SQLite database detected yet</p>
                <p className="text-xs leading-relaxed">
                  Expected database file at{" "}
                  <code className="font-mono text-slate-300">
                    {status?.database?.path ?? "data/szeckbot.db"}
                  </code>
                  . Once the Python Discord bot starts (
                  <code className="font-mono text-indigo-300">python -m szeckbot</code> or{" "}
                  <code className="font-mono text-indigo-300">docker compose up</code>), live guild
                  counts, playlists, queue snapshots, and play history appear automatically.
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
                      className="rounded-md border border-white/5 bg-[#0D111A] p-3"
                    >
                      <div className="text-[11px] uppercase tracking-wider text-slate-500">
                        {label}
                      </div>
                      <div className="mt-1 font-mono text-xl font-semibold text-slate-100 tabular-nums">
                        {val}
                      </div>
                    </div>
                  ))}
                </div>

                <div className="grid gap-4 md:grid-cols-2">
                  <div className="rounded-md border border-white/5 bg-[#0D111A] p-3">
                    <div className="mb-2 text-xs font-medium text-slate-400">Recent Plays</div>
                    {status.database.recentTracks.length === 0 ? (
                      <p className="text-xs text-slate-500">No plays recorded yet.</p>
                    ) : (
                      <ul className="space-y-1.5 text-xs">
                        {status.database.recentTracks.map((t, i) => (
                          <li key={`${t.title}-${i}`} className="flex justify-between gap-2">
                            <span className="truncate text-slate-200">{t.title}</span>
                            <span className="shrink-0 font-mono text-[11px] text-slate-500">
                              {t.provider}
                            </span>
                          </li>
                        ))}
                      </ul>
                    )}
                  </div>

                  <div className="rounded-md border border-white/5 bg-[#0D111A] p-3">
                    <div className="mb-2 text-xs font-medium text-slate-400">Top Played Tracks</div>
                    {status.database.topTracks.length === 0 ? (
                      <p className="text-xs text-slate-500">No top tracks yet.</p>
                    ) : (
                      <ul className="space-y-1.5 text-xs">
                        {status.database.topTracks.map((t, i) => (
                          <li key={`${t.title}-${i}`} className="flex justify-between gap-2">
                            <span className="truncate text-slate-200">{t.title}</span>
                            <span className="shrink-0 font-mono text-[11px] text-indigo-300 tabular-nums">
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
        </>
      )}
    </div>
  );
}
