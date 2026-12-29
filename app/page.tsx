"use client";

import React, { useCallback, useEffect, useMemo, useRef, useState, useSyncExternalStore } from "react";
import Image from "next/image";
import Link from "next/link";
import {
  Disc3,
  LogOut,
  Pause,
  Play,
  SkipForward,
  Volume2,
  VolumeX,
} from "lucide-react";
import { MotionProvider } from "@/components/motion-provider";
import { CommandExplorer } from "@/components/dashboard/CommandExplorer";
import { DeploymentGuide } from "@/components/dashboard/DeploymentGuide";
import { FilterStudio } from "@/components/dashboard/FilterStudio";
import { LivePlayerConsole } from "@/components/dashboard/LivePlayerConsole";
import { StatusPayload, TelemetryPanel } from "@/components/dashboard/TelemetryPanel";
import { WrappedStatsPanel } from "@/components/dashboard/WrappedStatsPanel";
import {
  ApiClientOptions,
  AuthMePayload,
  GuildSummary,
  PlayerStatePayload,
  apiRequest,
  formatDuration,
  resolveEffectiveSpeed,
  resolveWebSocketUrl,
} from "@/lib/bot-api";

import {
  LOCALE_LABELS,
  SUPPORTED_UI_LOCALES,
  UiLocale,
  getUiDictionary,
  readStoredUiLocale,
  resolveUiLocale,
  subscribeUiLocale,
  writeStoredUiLocale,
} from "@/lib/i18n";

type TabId = "player" | "filters" | "stats" | "overview" | "commands" | "deploy";

const TAB_ITEMS: Array<{ id: TabId }> = [
  { id: "player" },
  { id: "filters" },
  { id: "stats" },
  { id: "overview" },
  { id: "commands" },
  { id: "deploy" },
];

const getServerLocale = (): UiLocale => "en";

export default function SzeckbotCompanionPage() {
  const [activeTab, setActiveTab] = useState<TabId>("player");
  const locale = useSyncExternalStore(subscribeUiLocale, readStoredUiLocale, getServerLocale);
  const [status, setStatus] = useState<StatusPayload | null>(null);
  const [statusLoading, setStatusLoading] = useState(true);

  // Auth & live bot control state
  const [auth, setAuth] = useState<AuthMePayload | null>(null);
  const [authLoading, setAuthLoading] = useState(true);
  const [bootError, setBootError] = useState<string | null>(null);
  const [guildsError, setGuildsError] = useState<string | null>(null);
  const [bootAttempt, setBootAttempt] = useState(0);
  const [guilds, setGuilds] = useState<GuildSummary[]>([]);
  const [selectedGuildId, setSelectedGuildId] = useState<string | null>(null);
  const [selectedBotIndex, setSelectedBotIndex] = useState<number>(0);
  const [playerState, setPlayerState] = useState<PlayerStatePayload | null>(null);
  const [wsConnected, setWsConnected] = useState(false);

  // Live position clock interpolated via ref + 250ms interval
  const syncAnchorRef = useRef<{ pos: number; atMs: number; speed: number }>({
    pos: 0,
    atMs: 0,
    speed: 1,
  });
  const [displayPosition, setDisplayPosition] = useState(0);
  const lastSeqRef = useRef<number>(0);
  const lastNonZeroVolumeRef = useRef<number>(80);

  const apiOpts: ApiClientOptions = useMemo(
    () => ({
      apiBase: "/api/bot",
      csrfToken: auth?.csrfToken ?? null,
    }),
    [auth?.csrfToken],
  );

  const applyPlayerState = useCallback((next: PlayerStatePayload, fromWs = false) => {
    const seq = typeof next.seq === "number" && next.seq > 0 ? next.seq : null;
    if (fromWs && seq !== null && seq < lastSeqRef.current) {
      return;
    }
    if (seq !== null && seq > lastSeqRef.current) {
      lastSeqRef.current = seq;
    }
    setPlayerState(next);
    if (typeof next.volume === "number" && next.volume > 0) {
      lastNonZeroVolumeRef.current = next.volume;
    }
    const pos = next.positionSeconds || 0;
    syncAnchorRef.current = {
      pos,
      atMs: Date.now(),
      speed: resolveEffectiveSpeed(next),
    };
    setDisplayPosition(pos);
  }, []);

  const loadStatus = useCallback(async (showSpinner: boolean) => {
    if (showSpinner) {
      setStatusLoading(true);
    }
    try {
      const res = await fetch("/api/status", { cache: "no-store" });
      if (res.ok) {
        const data = (await res.json()) as StatusPayload;
        setStatus(data);
      }
    } catch {
      // keep previous status if transient network error
    } finally {
      setStatusLoading(false);
    }
  }, []);

  const fetchPlayerState = useCallback(async () => {
    if (!auth?.authenticated || !selectedGuildId) {
      return;
    }
    try {
      const st = await apiRequest<PlayerStatePayload>(
        `/guilds/${selectedGuildId}/state?bot_index=${selectedBotIndex}`,
        { method: "GET" },
        apiOpts,
      );
      applyPlayerState(st);
    } catch {
      // keep last known state on transient failure
    }
  }, [auth?.authenticated, selectedGuildId, selectedBotIndex, apiOpts, applyPlayerState]);

  const dict = useMemo(() => getUiDictionary(locale), [locale]);

  useEffect(() => {
    document.documentElement.lang = locale;
  }, [locale]);

  const handleLocaleChange = useCallback((nextLocale: UiLocale) => {
    writeStoredUiLocale(nextLocale);
  }, []);

  useEffect(() => {
    let active = true;
    fetch("/api/status", { cache: "no-store" })
      .then(async (res) => {
        if (res.ok && active) {
          const data = (await res.json()) as StatusPayload;
          if (active) {
            setStatus(data);
          }
        }
      })
      .catch(() => {
        // ignore transient network failure
      })
      .finally(() => {
        if (active) {
          setStatusLoading(false);
        }
      });

    const bootstrapAuth = async () => {
      setBootError(null);
      setGuildsError(null);
      try {
        const me = await apiRequest<AuthMePayload>("/auth/me", { method: "GET" });
        if (!active) {
          return;
        }
        setAuth(me);
        if (me.authenticated) {
          try {
            const gRes = await apiRequest<{ guilds: GuildSummary[] }>("/guilds", {
              method: "GET",
            });
            if (!active) {
              return;
            }
            const list = gRes.guilds ?? [];
            setGuilds(list);
            setSelectedGuildId((prev) => {
              if (prev && list.some((g) => g.id === prev)) {
                return prev;
              }
              const activeGuild = list.find((g) => g.activePlayers > 0);
              return (activeGuild ?? list[0])?.id ?? null;
            });
          } catch {
            if (active) {
              setGuilds([]);
              setGuildsError(
                "Could not load your Discord servers. The bot API may be restarting — retry in a moment.",
              );
            }
          }
        }
      } catch {
        if (active) {
          setBootError(
            "Could not reach the Szeckbot API. Make sure the bot and web proxy are running, then retry.",
          );
          setAuth({
            authenticated: false,
            oauthConfigured: false,
            discordClientId: null,
            wsUrl: "",
          });
        }
      } finally {
        if (active) {
          setAuthLoading(false);
        }
      }
    };
    void bootstrapAuth();

    return () => {
      active = false;
    };
  }, [bootAttempt]);

  useEffect(() => {
    lastSeqRef.current = 0;
    if (!auth?.authenticated || !selectedGuildId) {
      return;
    }
    let active = true;
    apiRequest<PlayerStatePayload>(
      `/guilds/${selectedGuildId}/state?bot_index=${selectedBotIndex}`,
      { method: "GET" },
      apiOpts,
    )
      .then((st) => {
        if (active) {
          applyPlayerState(st);
        }
      })
      .catch(() => {
        // keep last known state on transient failure
      });
    return () => {
      active = false;
    };
  }, [auth?.authenticated, selectedGuildId, selectedBotIndex, apiOpts, applyPlayerState]);

  const playbackState = playerState?.state;
  const trackDuration = playerState?.current?.duration ?? 0;

  // Smooth 250ms playback timer while playing
  useEffect(() => {
    if (playbackState !== "playing") {
      return;
    }
    const id = window.setInterval(() => {
      const anchor = syncAnchorRef.current;
      const raw = anchor.pos + ((Date.now() - anchor.atMs) / 1000) * anchor.speed;
      const clamped =
        trackDuration > 0 ? Math.min(trackDuration, Math.max(0, raw)) : Math.max(0, raw);
      setDisplayPosition(clamped);
    }, 250);
    return () => window.clearInterval(id);
  }, [playbackState, trackDuration]);

  // Live WebSocket subscription with exponential backoff
  const wsRef = useRef<WebSocket | null>(null);
  useEffect(() => {
    if (!auth?.authenticated || !selectedGuildId || auth.mockMode) {
      return;
    }
    let cancelled = false;
    let attempt = 0;
    let reconnectTimer: number | null = null;
    let pollTimer: number | null = null;
    let pingTimer: number | null = null;

    const clearPing = () => {
      if (pingTimer !== null) {
        window.clearInterval(pingTimer);
        pingTimer = null;
      }
    };

    const connect = () => {
      if (cancelled) {
        return;
      }
      const wsUrl = resolveWebSocketUrl(auth.wsUrl, null);
      let ws: WebSocket;
      try {
        ws = new WebSocket(wsUrl);
      } catch {
        scheduleReconnect();
        return;
      }
      wsRef.current = ws;

      ws.onopen = () => {
        if (cancelled) {
          ws.close();
          return;
        }
        attempt = 0;
        lastSeqRef.current = 0;
        setWsConnected(true);
        ws.send(
          JSON.stringify({
            type: "subscribe",
            guildId: selectedGuildId,
            botIndex: selectedBotIndex,
          }),
        );
        clearPing();
        pingTimer = window.setInterval(() => {
          if (ws.readyState === WebSocket.OPEN) {
            ws.send(JSON.stringify({ type: "ping" }));
          }
        }, 25000);
      };

      ws.onmessage = (evt) => {
        try {
          const msg = JSON.parse(String(evt.data)) as {
            type?: string;
            seq?: number;
            data?: PlayerStatePayload;
            state?: PlayerStatePayload;
          };
          const nextState = msg.data ?? msg.state;
          if (msg.type === "state_update" && nextState) {
            if (
              nextState.guildId === selectedGuildId &&
              nextState.botIndex === selectedBotIndex
            ) {
              const merged =
                nextState.seq === undefined && typeof msg.seq === "number"
                  ? { ...nextState, seq: msg.seq }
                  : nextState;
              applyPlayerState(merged, true);
            }
          }
        } catch {
          // ignore malformed messages
        }
      };

      ws.onclose = () => {
        clearPing();
        setWsConnected(false);
        wsRef.current = null;
        if (!cancelled) {
          scheduleReconnect();
        }
      };

      ws.onerror = () => {
        ws.close();
      };
    };

    const scheduleReconnect = () => {
      attempt = Math.min(attempt + 1, 5);
      const delayMs = Math.min(15000, 800 * 2 ** (attempt - 1));
      reconnectTimer = window.setTimeout(connect, delayMs);
    };

    connect();
    pollTimer = window.setInterval(() => {
      if (!wsRef.current || wsRef.current.readyState !== WebSocket.OPEN) {
        void fetchPlayerState();
      }
    }, 12000);

    return () => {
      cancelled = true;
      setWsConnected(false);
      clearPing();
      if (reconnectTimer !== null) {
        window.clearTimeout(reconnectTimer);
      }
      if (pollTimer !== null) {
        window.clearInterval(pollTimer);
      }
      wsRef.current?.close();
      wsRef.current = null;
    };
  }, [auth?.authenticated, auth?.mockMode, auth?.wsUrl, selectedGuildId, selectedBotIndex, applyPlayerState, fetchPlayerState]);

  const handleLogin = () => {
    // Full-page redirect required for the backend OAuth handshake API route.
    // eslint-disable-next-line @next/next/no-location-assign-relative-destination
    window.location.href = "/api/bot/auth/login";
  };

  const handleLogout = async () => {
    try {
      await apiRequest("/auth/logout", { method: "POST" }, apiOpts);
    } finally {
      setAuth({
        authenticated: false,
        oauthConfigured: Boolean(auth?.oauthConfigured),
        discordClientId: auth?.discordClientId ?? null,
        wsUrl: auth?.wsUrl ?? "",
      });
      setGuilds([]);
      setSelectedGuildId(null);
      setSelectedBotIndex(0);
      setPlayerState(null);
      void loadStatus(false);
    }
  };

  const miniControl = async (action: "pause" | "resume" | "skip") => {
    if (!selectedGuildId) {
      return;
    }
    try {
      const res = await apiRequest<{ state?: PlayerStatePayload }>(
        `/guilds/${selectedGuildId}/player/${action}?bot_index=${selectedBotIndex}`,
        {
          method: "POST",
          body: JSON.stringify({ botIndex: selectedBotIndex }),
        },
        apiOpts,
      );
      if (res.state) {
        applyPlayerState(res.state);
      }
    } catch {
      // handled cleanly inside full player tab
    }
  };

  const miniToggleMute = async () => {
    if (!selectedGuildId || !playerState) {
      return;
    }
    const nextVol = playerState.volume === 0 ? lastNonZeroVolumeRef.current || 80 : 0;
    try {
      const res = await apiRequest<{ state?: PlayerStatePayload }>(
        `/guilds/${selectedGuildId}/player/volume?bot_index=${selectedBotIndex}`,
        {
          method: "POST",
          body: JSON.stringify({ botIndex: selectedBotIndex, volume: nextVol }),
        },
        apiOpts,
      );
      if (res.state) {
        applyPlayerState(res.state);
      }
    } catch {
      // handled cleanly inside full player tab
    }
  };

  const showMiniBar = Boolean(
    activeTab !== "player" && auth?.authenticated && playerState?.current,
  );
  const miniProgressPct =
    trackDuration > 0 && !playerState?.current?.isLive
      ? Math.min(100, Math.max(0, (displayPosition / trackDuration) * 100))
      : 0;

  return (
    <MotionProvider>
      <div className="min-h-screen bg-[#0B0E14] text-[#F1F5F9]">
      {/* 3-Zone Top Navigation Bar */}
      <header className="sticky top-0 z-20 border-b border-white/10 bg-[#0B0E14]/95 backdrop-blur-md">
        <div className="mx-auto flex max-w-6xl items-center justify-between gap-8 px-4 py-3 sm:px-6">
          {/* Zone 1: Single-line Brand Wordmark */}
          <button
            type="button"
            onClick={() => setActiveTab("player")}
            className="flex items-center gap-2.5 text-left whitespace-nowrap shrink-0 cursor-pointer"
          >
            <Image
              src="/images/szeckbot-vinyl-emblem.jpg"
              alt="Szeckbot"
              width={28}
              height={28}
              referrerPolicy="no-referrer"
              className="h-7 w-7 rounded object-cover"
            />
            <span className="text-base font-semibold tracking-tight text-slate-100 whitespace-nowrap">
              Szeckbot
            </span>
          </button>

          {/* Zone 2: Clean Typography Navigation Links */}
          <nav aria-label="Primary navigation" className="hidden md:flex items-center gap-6">
            {TAB_ITEMS.map((tab) => {
              const active = activeTab === tab.id;
              return (
                <button
                  key={tab.id}
                  type="button"
                  aria-current={active ? "page" : undefined}
                  onClick={() => setActiveTab(tab.id)}
                  className={`relative py-2 text-sm font-medium whitespace-nowrap shrink-0 transition-colors cursor-pointer ${
                    active ? "text-slate-100" : "text-slate-400 hover:text-slate-100"
                  }`}
                >
                  {dict.tabs[tab.id]}
                  {active && (
                    <span
                      aria-hidden="true"
                      className="absolute inset-x-0 -bottom-[13px] h-[2px] bg-indigo-400"
                    />
                  )}
                </button>
              );
            })}
          </nav>

          {/* Zone 3: Single Primary Action */}
          <div className="flex items-center gap-2 shrink-0">
            {auth?.authenticated && auth.user ? (
              <div className="flex items-center gap-2.5">
                {auth.user.avatarUrl && (
                  // eslint-disable-next-line @next/next/no-img-element
                  <img
                    src={auth.user.avatarUrl}
                    alt={auth.user.username}
                    referrerPolicy="no-referrer"
                    className="h-7 w-7 rounded object-cover"
                  />
                )}
                <span className="hidden sm:inline max-w-[120px] truncate text-xs font-medium text-slate-200 whitespace-nowrap">
                  {auth.user.username}
                </span>
                <button
                  type="button"
                  onClick={() => void handleLogout()}
                  aria-label={dict.auth.signOut}
                  className="inline-flex h-9 w-9 items-center justify-center rounded-md border border-white/10 text-slate-400 hover:text-slate-100 hover:bg-white/5 transition-colors cursor-pointer"
                >
                  <LogOut className="h-3.5 w-3.5" />
                </button>
              </div>
            ) : (
              <button
                type="button"
                disabled={authLoading || !auth?.oauthConfigured}
                onClick={handleLogin}
                className="inline-flex h-9 items-center justify-center rounded-md bg-indigo-500 px-4 text-xs font-semibold text-white whitespace-nowrap shrink-0 hover:bg-indigo-400 disabled:opacity-50 transition-colors cursor-pointer"
              >
                {auth?.oauthConfigured
                  ? dict.auth.signIn
                  : status?.heartbeat.healthy
                    ? dict.auth.botOnline
                    : dict.auth.botOffline}
              </button>
            )}
          </div>
        </div>

        {/* Mobile Tab Strip */}
        <nav
          aria-label="Mobile navigation"
          className="flex md:hidden border-t border-white/10 overflow-x-auto px-3 gap-1"
        >
          {TAB_ITEMS.map((tab) => {
            const active = activeTab === tab.id;
            return (
              <button
                key={tab.id}
                type="button"
                aria-current={active ? "page" : undefined}
                onClick={() => setActiveTab(tab.id)}
                className={`border-b-2 px-3 py-2.5 text-xs font-medium whitespace-nowrap shrink-0 cursor-pointer ${
                  active
                    ? "border-indigo-400 text-slate-100"
                    : "border-transparent text-slate-400"
                }`}
              >
                {dict.tabs[tab.id]}
              </button>
            );
          })}
        </nav>
      </header>

      {(bootError || guildsError) && (
        <div className="mx-auto max-w-6xl px-4 pt-4 sm:px-6">
          <div
            role="alert"
            className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-rose-500/30 bg-rose-500/10 px-3 py-2.5 text-xs text-rose-100"
          >
            <span>{bootError ?? guildsError}</span>
            <button
              type="button"
              onClick={() => setBootAttempt((n) => n + 1)}
              className="inline-flex h-10 items-center rounded-md border border-rose-300/40 px-3 font-medium text-rose-50 hover:bg-rose-500/25 cursor-pointer"
            >
              Retry
            </button>
          </div>
        </div>
      )}

      {/* Main Content */}
      <main
        id="main-content"
        tabIndex={-1}
        className={`mx-auto max-w-6xl px-4 py-6 sm:px-6 focus:outline-none ${showMiniBar ? "pb-24" : ""}`}
      >
        {activeTab === "player" && (
          <LivePlayerConsole
            auth={auth}
            authLoading={authLoading}
            guilds={guilds}
            selectedGuildId={selectedGuildId}
            onSelectGuild={(gid) => {
              setSelectedGuildId(gid);
              setSelectedBotIndex(0);
            }}
            selectedBotIndex={selectedBotIndex}
            onSelectBotIndex={setSelectedBotIndex}
            playerState={playerState}
            displayPosition={displayPosition}
            wsConnected={wsConnected}
            apiOpts={apiOpts}
            onStateUpdated={applyPlayerState}
            onRequestRefresh={() => void fetchPlayerState()}
            onLogin={handleLogin}
            onOpenFilterStudio={() => setActiveTab("filters")}
            onOpenCommands={() => setActiveTab("commands")}
            onOpenDeployGuide={() => setActiveTab("deploy")}
          />
        )}
        {activeTab === "filters" && (
          <FilterStudio
            guildId={selectedGuildId}
            botIndex={selectedBotIndex}
            authenticated={Boolean(auth?.authenticated)}
            canControl={Boolean(playerState?.permissions.canControl)}
            activeProfile={playerState?.filterProfile ?? null}
            apiOpts={apiOpts}
            onApplied={() => void fetchPlayerState()}
          />
        )}
        {activeTab === "stats" && (
          <WrappedStatsPanel
            auth={auth}
            guilds={guilds}
            selectedGuildId={selectedGuildId}
            onSelectGuild={(gid) => {
              setSelectedGuildId(gid);
              setSelectedBotIndex(0);
            }}
            apiOpts={apiOpts}
            onLogin={handleLogin}
          />
        )}
        {activeTab === "overview" && (
          <TelemetryPanel
            status={status}
            loading={statusLoading}
            onRefresh={() => void loadStatus(true)}
            onLogin={handleLogin}
            oauthConfigured={Boolean(auth?.oauthConfigured)}
            authenticated={Boolean(auth?.authenticated)}
            apiOpts={apiOpts}
            playerState={playerState}
          />
        )}
        {activeTab === "commands" && <CommandExplorer />}
        {activeTab === "deploy" && <DeploymentGuide />}
      </main>

      {/* Persistent Compact Mini-Player Bar on Secondary Tabs */}
      {showMiniBar && playerState?.current && (
        <div className="fixed bottom-0 inset-x-0 z-30 border-t border-white/10 bg-[#121722]/95 backdrop-blur-md pb-[env(safe-area-inset-bottom)]">
          <div className="h-[2px] w-full bg-white/10">
            <div
              className="h-full bg-indigo-400 transition-[width] duration-200"
              style={{ width: `${playerState.current.isLive ? 100 : miniProgressPct}%` }}
            />
          </div>
          <div className="mx-auto flex max-w-6xl items-center justify-between gap-4 px-4 py-2.5 sm:px-6">
            <button
              type="button"
              onClick={() => setActiveTab("player")}
              className="flex min-w-0 items-center gap-3 text-left cursor-pointer"
            >
              <div className="flex h-9 w-9 shrink-0 items-center justify-center overflow-hidden rounded border border-white/10 bg-[#0D111A]">
                {playerState.current.thumbnailUrl ? (
                  // eslint-disable-next-line @next/next/no-img-element
                  <img
                    src={playerState.current.thumbnailUrl}
                    alt={playerState.current.title}
                    referrerPolicy="no-referrer"
                    className="h-full w-full object-cover"
                  />
                ) : (
                  <Disc3 className="h-4 w-4 text-slate-500" />
                )}
              </div>
              <div className="min-w-0">
                <div className="truncate text-xs font-semibold text-slate-100">
                  {playerState.current.title}
                </div>
                <div className="truncate font-mono text-[11px] text-slate-400 tabular-nums">
                  {playerState.current.artist} · {formatDuration(displayPosition)} /{" "}
                  {playerState.current.isLive ? "LIVE" : formatDuration(playerState.current.duration)}{" "}
                  · {(playerState.activeBackend ?? playerState.audioBackend ?? "ffmpeg").toUpperCase()}
                </div>
              </div>
            </button>

            <div className="flex items-center gap-2 shrink-0">
              {playerState.permissions.canControl && (
                <>
                  <button
                    type="button"
                    onClick={() => void miniToggleMute()}
                    aria-label={playerState.volume === 0 ? "Unmute" : "Mute"}
                    title={`Volume: ${playerState.volume}%`}
                    className="hidden sm:inline-flex h-11 items-center gap-1.5 rounded-md border border-white/10 bg-[#0D111A] px-3 font-mono text-[11px] text-slate-300 hover:bg-white/10 cursor-pointer"
                  >
                    {playerState.volume === 0 ? (
                      <VolumeX className="h-3.5 w-3.5 text-rose-400" />
                    ) : (
                      <Volume2 className="h-3.5 w-3.5 text-slate-400" />
                    )}
                    <span className="tabular-nums">{playerState.volume}%</span>
                  </button>
                  <button
                    type="button"
                    onClick={() =>
                      void miniControl(playerState.state === "playing" ? "pause" : "resume")
                    }
                    aria-label={playerState.state === "playing" ? "Pause" : "Resume"}
                    className="inline-flex h-11 w-11 items-center justify-center rounded-md bg-indigo-500 text-white hover:bg-indigo-400 cursor-pointer"
                  >
                    {playerState.state === "playing" ? (
                      <Pause className="h-4 w-4" />
                    ) : (
                      <Play className="h-4 w-4" />
                    )}
                  </button>
                </>
              )}
              <button
                type="button"
                onClick={() => void miniControl("skip")}
                aria-label={
                  playerState.permissions.canControl ? "Skip track" : "Vote skip track"
                }
                title={
                  playerState.permissions.canControl
                    ? "Skip track"
                    : `Vote skip (${playerState.voteSkips.count}/${playerState.voteSkips.threshold})`
                }
                className="inline-flex h-11 w-11 items-center justify-center rounded-md border border-white/10 bg-[#0D111A] text-slate-200 hover:bg-white/10 cursor-pointer"
              >
                <SkipForward className="h-4 w-4" />
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Quiet Studio Footer */}
      <footer
        className={`mt-12 border-t border-white/10 ${showMiniBar ? "pb-24 sm:pb-28" : ""}`}
      >
        <div className="mx-auto flex max-w-6xl flex-col gap-3 px-4 py-6 sm:flex-row sm:items-center sm:justify-between sm:px-6">
          <div className="flex flex-wrap items-center gap-3 text-xs text-slate-400">
            <span className="font-medium text-slate-300">Szeckbot</span>
            <span aria-hidden="true">·</span>
            <Link href="/activity" className="hover:text-slate-100 transition-colors">
              Discord Activity
            </Link>
            <span aria-hidden="true">·</span>
            <span>MIT License</span>
          </div>
          <label className="inline-flex items-center gap-2 text-xs text-slate-400">
            <span>{dict.auth.languageLabel}</span>
            <select
              aria-label={dict.auth.languageLabel}
              value={locale}
              onChange={(e) => handleLocaleChange(resolveUiLocale(e.target.value))}
              className="h-8 rounded-md border border-white/10 bg-[#121722] px-2 text-xs text-slate-200 focus:border-indigo-400 focus:outline-none cursor-pointer"
            >
              {SUPPORTED_UI_LOCALES.map((loc) => (
                <option key={loc} value={loc}>
                  {LOCALE_LABELS[loc]}
                </option>
              ))}
            </select>
          </label>
        </div>
      </footer>
      </div>
    </MotionProvider>
  );
}
