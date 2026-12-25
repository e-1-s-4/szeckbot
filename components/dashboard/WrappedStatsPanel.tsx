"use client";

import React, { useEffect, useState } from "react";
import { BarChart3, Check, Clock, Copy, Disc3, Download, Flame, Headphones, RefreshCw, Trophy, Users } from "lucide-react";
import {
  ApiClientOptions,
  AuthMePayload,
  GuildStatsResponse,
  GuildSummary,
  RankedStatsEntry,
  WrappedSummaryPayload,
  apiRequest,
} from "@/lib/bot-api";

interface WrappedStatsPanelProps {
  auth: AuthMePayload | null;
  guilds: GuildSummary[];
  selectedGuildId: string | null;
  onSelectGuild: (guildId: string) => void;
  apiOpts: ApiClientOptions;
  onLogin: () => void;
}

const PERIOD_OPTIONS: Array<{ value: GuildStatsResponse["period"]; label: string }> = [
  { value: "7", label: "7 days" },
  { value: "30", label: "30 days" },
  { value: "90", label: "90 days" },
  { value: "365", label: "1 year" },
  { value: "all", label: "All time" },
];

function formatListeningTime(seconds: number): string {
  if (!Number.isFinite(seconds) || seconds <= 0) {
    return "0m";
  }
  const hrs = Math.floor(seconds / 3600);
  const mins = Math.floor((seconds % 3600) / 60);
  if (hrs >= 24) {
    const days = Math.floor(hrs / 24);
    const remHrs = hrs % 24;
    return remHrs > 0 ? `${days}d ${remHrs}h` : `${days}d`;
  }
  if (hrs > 0) {
    return `${hrs}h ${mins}m`;
  }
  return `${Math.max(1, mins)}m`;
}

function RankedList({
  title,
  entries,
  accentClass,
  emptyText,
}: {
  title: string;
  entries: RankedStatsEntry[];
  accentClass: string;
  emptyText: string;
}) {
  const maxCount = entries.reduce((max, item) => Math.max(max, item.count), 1);

  return (
    <div className="space-y-2.5">
      <h4 className="text-[11px] font-medium uppercase tracking-wider text-slate-400">{title}</h4>
      {entries.length === 0 ? (
        <p className="rounded-md border border-dashed border-white/10 bg-[#0D111A] px-3 py-4 text-center text-xs text-slate-500">
          {emptyText}
        </p>
      ) : (
        <ul className="space-y-2">
          {entries.map((entry, idx) => {
            const pct = Math.max(6, Math.round((entry.count / maxCount) * 100));
            return (
              <li
                key={`${entry.label}-${idx}`}
                className="rounded-md border border-white/5 bg-[#0D111A] px-3 py-2 space-y-1.5"
              >
                <div className="flex items-center justify-between gap-2 text-xs">
                  <span className="min-w-0 truncate text-slate-200">
                    <span className="mr-2 font-mono text-[11px] text-slate-500">#{idx + 1}</span>
                    {entry.label}
                  </span>
                  <span className="shrink-0 font-mono text-[11px] text-slate-300 tabular-nums">
                    {entry.count} {entry.count === 1 ? "play" : "plays"}
                  </span>
                </div>
                <div className="h-1 w-full overflow-hidden rounded-full bg-white/10">
                  <div
                    className={`h-full rounded-full ${accentClass}`}
                    style={{ width: `${pct}%` }}
                  />
                </div>
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}

function WrappedCard({
  title,
  subtitle,
  data,
  icon,
  accentClass,
}: {
  title: string;
  subtitle: string;
  data: WrappedSummaryPayload;
  icon: React.ReactNode;
  accentClass: string;
}) {
  return (
    <section className="rounded-lg border border-white/10 bg-[#121722] p-5 space-y-5">
      <div className="flex items-center justify-between gap-3">
        <div className="flex items-center gap-2.5 min-w-0">
          <div className="inline-flex h-9 w-9 shrink-0 items-center justify-center rounded-md border border-white/10 bg-[#0D111A]">
            {icon}
          </div>
          <div className="min-w-0">
            <h3 className="truncate text-sm font-semibold text-slate-100">{title}</h3>
            <p className="truncate text-xs text-slate-400">{subtitle}</p>
          </div>
        </div>
        {data.topProvider && data.topProvider !== "none" && (
          <span className="shrink-0 font-mono text-[11px] uppercase tracking-wider text-slate-400">
            Top: <span className="text-slate-200">{data.topProvider}</span>
          </span>
        )}
      </div>

      <div className={`grid gap-3 ${typeof data.streakDays === "number" ? "grid-cols-3" : "grid-cols-2"}`}>
        <div className="rounded-md border border-white/5 bg-[#0D111A] p-3 space-y-1">
          <div className="flex items-center gap-1.5 text-[11px] text-slate-400">
            <Headphones className="h-3.5 w-3.5 text-indigo-400" />
            <span>Total plays</span>
          </div>
          <div className="font-mono text-xl font-semibold text-slate-100 tabular-nums">
            {data.totalPlays.toLocaleString()}
          </div>
        </div>
        <div className="rounded-md border border-white/5 bg-[#0D111A] p-3 space-y-1">
          <div className="flex items-center gap-1.5 text-[11px] text-slate-400">
            <Clock className="h-3.5 w-3.5 text-emerald-400" />
            <span>Listening time</span>
          </div>
          <div className="font-mono text-xl font-semibold text-slate-100 tabular-nums">
            {formatListeningTime(data.totalDurationSeconds)}
          </div>
        </div>
        {typeof data.streakDays === "number" && (
          <div className="rounded-md border border-white/5 bg-[#0D111A] p-3 space-y-1">
            <div className="flex items-center gap-1.5 text-[11px] text-slate-400">
              <Flame className="h-3.5 w-3.5 text-amber-400" />
              <span>Day streak</span>
            </div>
            <div className="font-mono text-xl font-semibold text-slate-100 tabular-nums">
              {data.streakDays} {data.streakDays === 1 ? "day" : "days"}
            </div>
          </div>
        )}
      </div>

      <div className="space-y-4">
        <RankedList
          title="Top Tracks"
          entries={data.topTracks}
          accentClass={accentClass}
          emptyText="No track history recorded in this window."
        />
        <RankedList
          title="Top Artists"
          entries={data.topArtists}
          accentClass="bg-emerald-400"
          emptyText="No artist history recorded in this window."
        />
      </div>
    </section>
  );
}

export function WrappedStatsPanel({
  auth,
  guilds,
  selectedGuildId,
  onSelectGuild,
  apiOpts,
  onLogin,
}: WrappedStatsPanelProps) {
  const [period, setPeriod] = useState<GuildStatsResponse["period"]>("30");
  const [stats, setStats] = useState<GuildStatsResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [refreshTick, setRefreshTick] = useState(0);
  const [copiedRecap, setCopiedRecap] = useState(false);

  useEffect(() => {
    if (!auth?.authenticated || !selectedGuildId) {
      return;
    }
    let active = true;
    const timer = window.setTimeout(() => {
      if (active) {
        setLoading(true);
        setError(null);
      }
    }, 0);

    apiRequest<GuildStatsResponse>(
      `/guilds/${selectedGuildId}/stats?days=${period}`,
      { method: "GET" },
      apiOpts,
    )
      .then((res) => {
        if (active) {
          setStats(res);
          setError(null);
        }
      })
      .catch((err) => {
        if (active) {
          setStats(null);
          setError(err instanceof Error ? err.message : "Could not load server stats.");
        }
      })
      .finally(() => {
        if (active) {
          setLoading(false);
        }
      });

    return () => {
      active = false;
      window.clearTimeout(timer);
    };
  }, [auth?.authenticated, selectedGuildId, period, apiOpts, refreshTick]);

  if (!auth?.authenticated) {
    return (
      <div className="rounded-lg border border-white/10 bg-[#121722] p-8 text-center space-y-4">
        <BarChart3 className="mx-auto h-9 w-9 text-indigo-400" />
        <div className="space-y-1">
          <h2 className="text-base font-semibold text-slate-100">Wrapped &amp; Leaderboards</h2>
          <p className="mx-auto max-w-md text-xs text-slate-400 leading-relaxed">
            Sign in with Discord to view live listening summaries, top tracks and artists, server
            listener rankings, and Music Trivia standings straight from your bot database.
          </p>
        </div>
        <button
          type="button"
          disabled={!auth?.oauthConfigured}
          onClick={onLogin}
          className="inline-flex h-10 items-center justify-center rounded-md bg-indigo-500 px-5 text-xs font-semibold text-white hover:bg-indigo-400 disabled:opacity-45 cursor-pointer"
        >
          Sign in with Discord
        </button>
      </div>
    );
  }

  if (guilds.length === 0 || !selectedGuildId) {
    return (
      <div className="rounded-lg border border-white/10 bg-[#121722] p-8 text-center space-y-2">
        <p className="text-sm font-semibold text-slate-100">No shared Discord servers found</p>
        <p className="text-xs text-slate-400">
          Join a server running Szeckbot to see listening history and leaderboards.
        </p>
      </div>
    );
  }

  const periodLabel = PERIOD_OPTIONS.find((opt) => opt.value === period)?.label ?? "30 days";

  return (
    <div className="space-y-5">
      {/* Header Controls */}
      <div className="rounded-lg border border-white/10 bg-[#121722] p-4 flex flex-col gap-4 lg:flex-row lg:items-center lg:justify-between">
        <div className="flex flex-wrap items-center gap-3">
          <div className="space-y-1">
            <label
              htmlFor="stats-guild-select"
              className="block text-[11px] font-medium uppercase tracking-wider text-slate-400"
            >
              Server
            </label>
            <select
              id="stats-guild-select"
              value={selectedGuildId}
              onChange={(e) => onSelectGuild(e.target.value)}
              className="h-9 rounded-md border border-white/10 bg-[#0D111A] px-3 text-xs font-medium text-slate-100 focus:border-indigo-400 focus:outline-none"
            >
              {guilds.map((g) => (
                <option key={g.id} value={g.id}>
                  {g.name}
                </option>
              ))}
            </select>
          </div>
          <div className="space-y-1">
            <span className="block text-[11px] font-medium uppercase tracking-wider text-slate-400">
              Time Window
            </span>
            <div className="flex flex-wrap gap-1">
              {PERIOD_OPTIONS.map((opt) => {
                const active = period === opt.value;
                return (
                  <button
                    key={opt.value}
                    type="button"
                    onClick={() => setPeriod(opt.value)}
                    className={`h-9 rounded-md border px-2.5 text-xs font-medium transition-colors cursor-pointer ${
                      active
                        ? "border-indigo-400/70 bg-indigo-500/20 text-indigo-100"
                        : "border-white/10 bg-[#0D111A] text-slate-300 hover:bg-white/5"
                    }`}
                  >
                    {opt.label}
                  </button>
                );
              })}
            </div>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2 self-start lg:self-end">
          {stats && (
            <button
              type="button"
              onClick={() => {
                const guildName = guilds.find((g) => g.id === selectedGuildId)?.name ?? "Server";
                const topTrack = stats.guild.topTracks[0]?.label ?? "—";
                const topArtist = stats.guild.topArtists[0]?.label ?? "—";
                const myTopTrack = stats.personal.topTracks[0]?.label ?? "—";
                const lines = [
                  `${guildName} Wrapped (${periodLabel})`,
                  `Server: ${stats.guild.totalPlays.toLocaleString()} plays · ${formatListeningTime(stats.guild.totalDurationSeconds)}`,
                  `Top track: ${topTrack}`,
                  `Top artist: ${topArtist}`,
                  `My plays: ${stats.personal.totalPlays.toLocaleString()} (${formatListeningTime(stats.personal.totalDurationSeconds)}) · Favorite: ${myTopTrack}`,
                ];
                navigator.clipboard?.writeText(lines.join("\n")).then(() => {
                  setCopiedRecap(true);
                  window.setTimeout(() => setCopiedRecap(false), 2000);
                }).catch(() => undefined);
              }}
              className="inline-flex h-9 items-center gap-1.5 rounded-md border border-white/10 bg-[#0D111A] px-3 text-xs font-medium text-slate-200 hover:bg-white/10 cursor-pointer"
            >
              {copiedRecap ? (
                <>
                  <Check className="h-3.5 w-3.5 text-emerald-400" />
                  Copied
                </>
              ) : (
                <>
                  <Copy className="h-3.5 w-3.5" />
                  Copy recap
                </>
              )}
            </button>
          )}
          {stats && (
            <button
              type="button"
              onClick={() => {
                const guildName = guilds.find((g) => g.id === selectedGuildId)?.name ?? "Server";
                const canvas = document.createElement("canvas");
                canvas.width = 960;
                canvas.height = 540;
                const ctx = canvas.getContext("2d");
                if (!ctx) return;
                const grad = ctx.createLinearGradient(0, 0, 960, 540);
                grad.addColorStop(0, "#0D111A");
                grad.addColorStop(0.55, "#171E30");
                grad.addColorStop(1, "#1E1B4B");
                ctx.fillStyle = grad;
                ctx.fillRect(0, 0, 960, 540);

                ctx.fillStyle = "#818CF8";
                ctx.font = "600 18px system-ui, -apple-system, sans-serif";
                ctx.fillText(`SZECKBOT WRAPPED · ${periodLabel.toUpperCase()}`, 56, 68);

                ctx.fillStyle = "#F8FAFC";
                ctx.font = "700 44px system-ui, -apple-system, sans-serif";
                ctx.fillText(guildName.slice(0, 28), 56, 128);

                ctx.fillStyle = "#94A3B8";
                ctx.font = "500 22px system-ui, -apple-system, sans-serif";
                ctx.fillText(
                  `${stats.guild.totalPlays.toLocaleString()} server plays  ·  ${formatListeningTime(stats.guild.totalDurationSeconds)} total listening`,
                  56,
                  172,
                );

                ctx.strokeStyle = "rgba(255,255,255,0.12)";
                ctx.beginPath();
                ctx.moveTo(56, 206);
                ctx.lineTo(904, 206);
                ctx.stroke();

                const drawCol = (heading: string, items: RankedStatsEntry[], x: number) => {
                  ctx.fillStyle = "#A5B4FC";
                  ctx.font = "600 16px system-ui, -apple-system, sans-serif";
                  ctx.fillText(heading, x, 248);
                  if (!items.length) {
                    ctx.fillStyle = "#64748B";
                    ctx.font = "400 18px system-ui, -apple-system, sans-serif";
                    ctx.fillText("No data yet", x, 292);
                    return;
                  }
                  items.slice(0, 5).forEach((entry, idx) => {
                    ctx.fillStyle = "#E2E8F0";
                    ctx.font = "500 19px system-ui, -apple-system, sans-serif";
                    ctx.fillText(`${idx + 1}. ${entry.label.slice(0, 30)}`, x, 292 + idx * 42);
                  });
                };

                drawCol("TOP TRACKS", stats.guild.topTracks, 56);
                drawCol("TOP ARTISTS", stats.guild.topArtists, 500);

                const link = document.createElement("a");
                link.download = `szeckbot-wrapped-${period}.png`;
                link.href = canvas.toDataURL("image/png");
                link.click();
              }}
              className="inline-flex h-9 items-center gap-1.5 rounded-md border border-indigo-400/35 bg-indigo-500/15 px-3 text-xs font-medium text-indigo-100 hover:bg-indigo-500/25 cursor-pointer"
            >
              <Download className="h-3.5 w-3.5" />
              Save card
            </button>
          )}
          <button
            type="button"
            disabled={loading}
            onClick={() => setRefreshTick((n) => n + 1)}
            className="inline-flex h-9 items-center gap-1.5 rounded-md border border-white/10 bg-[#0D111A] px-3 text-xs font-medium text-slate-200 hover:bg-white/10 disabled:opacity-50 cursor-pointer"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
            Refresh
          </button>
        </div>
      </div>

      {error && (
        <div
          role="alert"
          className="rounded-md border border-rose-500/30 bg-rose-500/10 px-4 py-3 text-xs text-rose-200"
        >
          {error}
        </div>
      )}

      {loading && !stats ? (
        <div className="rounded-lg border border-white/10 bg-[#121722] p-10 text-center text-xs text-slate-400">
          Loading listening history and leaderboards...
        </div>
      ) : stats ? (
        <>
          {/* Wrapped Summary Cards */}
          <div className="grid gap-5 lg:grid-cols-2">
            <WrappedCard
              title="Server Wrapped"
              subtitle={`All listeners over the past ${periodLabel}`}
              data={stats.guild}
              icon={<Disc3 className="h-4 w-4 text-indigo-400" />}
              accentClass="bg-indigo-400"
            />
            <WrappedCard
              title="Your Wrapped"
              subtitle={`Personal plays over the past ${periodLabel}`}
              data={stats.personal}
              icon={<BarChart3 className="h-4 w-4 text-emerald-400" />}
              accentClass="bg-emerald-400"
            />
          </div>

          {/* Leaderboards */}
          <div className="grid gap-5 lg:grid-cols-2">
            <section className="rounded-lg border border-white/10 bg-[#121722] p-5 space-y-3">
              <div className="flex items-center gap-2">
                <Users className="h-4 w-4 text-indigo-400" />
                <h3 className="text-sm font-semibold text-slate-100">Top Listeners</h3>
              </div>
              {stats.listeners.length === 0 ? (
                <p className="rounded-md border border-dashed border-white/10 bg-[#0D111A] p-6 text-center text-xs text-slate-500">
                  No server listener rankings yet. Play tracks in voice to start tracking.
                </p>
              ) : (
                <ul className="space-y-1.5">
                  {stats.listeners.map((entry) => (
                    <li
                      key={entry.userId}
                      className="flex items-center justify-between gap-3 rounded-md border border-white/5 bg-[#0D111A] px-3 py-2 text-xs"
                    >
                      <span className="min-w-0 truncate text-slate-200">
                        <span className="mr-2 font-mono text-[11px] text-slate-500">
                          #{entry.rank}
                        </span>
                        {entry.name}
                      </span>
                      <span className="shrink-0 font-mono text-[11px] text-slate-300 tabular-nums">
                        {entry.plays} plays · {formatListeningTime(entry.durationSeconds)}
                      </span>
                    </li>
                  ))}
                </ul>
              )}
            </section>

            <section className="rounded-lg border border-white/10 bg-[#121722] p-5 space-y-3">
              <div className="flex items-center gap-2">
                <Trophy className="h-4 w-4 text-amber-400" />
                <h3 className="text-sm font-semibold text-slate-100">Music Trivia Leaderboard</h3>
              </div>
              {stats.quizLeaderboard.length === 0 ? (
                <p className="rounded-md border border-dashed border-white/10 bg-[#0D111A] p-6 text-center text-xs text-slate-500">
                  No trivia scores yet. Launch Music Trivia in Discord or the Activity tab.
                </p>
              ) : (
                <ul className="space-y-1.5">
                  {stats.quizLeaderboard.map((entry) => (
                    <li
                      key={entry.userId}
                      className="flex items-center justify-between gap-3 rounded-md border border-white/5 bg-[#0D111A] px-3 py-2 text-xs"
                    >
                      <span className="min-w-0 truncate text-slate-200">
                        <span className="mr-2 font-mono text-[11px] text-slate-500">
                          #{entry.rank}
                        </span>
                        {entry.name}
                      </span>
                      <span className="shrink-0 font-mono text-[11px] text-amber-300 tabular-nums">
                        {entry.points} pts · {entry.wins}W / {entry.gamesPlayed}G
                      </span>
                    </li>
                  ))}
                </ul>
              )}
            </section>
          </div>
        </>
      ) : null}
    </div>
  );
}
