"use client";

import React, { useCallback, useEffect, useMemo, useRef, useState, useSyncExternalStore } from "react";
import {
  Activity,
  BookOpen,
  Disc3,
  LogOut,
  Pause,
  Play,
  Radio,
  SkipForward,
  Sliders,
  Terminal,
} from "lucide-react";
import { CommandExplorer } from "@/components/dashboard/CommandExplorer";
import { DeploymentGuide } from "@/components/dashboard/DeploymentGuide";
import { FilterStudio } from "@/components/dashboard/FilterStudio";
import { LivePlayerConsole } from "@/components/dashboard/LivePlayerConsole";
import { StatusPayload, TelemetryPanel } from "@/components/dashboard/TelemetryPanel";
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

type TabId = "player" | "filters" | "overview" | "commands" | "deploy";

const TAB_ITEMS: Array<{ id: TabId; icon: React.ComponentType<{ className?: string }> }> = [
  { id: "player", icon: Radio },
  { id: "filters", icon: Sliders },
  { id: "overview", icon: Activity },
  { id: "commands", icon: Terminal },
  { id: "deploy", icon: BookOpen },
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

    apiRequest<AuthMePayload>("/auth/me", { method: "GET" })
      .then(async (me) => {
        if (!active) {
          return;
        }
        setAuth(me);
        if (me.authenticated) {
          const gRes = await apiRequest<{ guilds: GuildSummary[] }>("/guilds", { method: "GET" });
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
        }
      })
      .catch(() => {
        if (active) {
          setAuth({
            authenticated: false,
            oauthConfigured: false,
            discordClientId: null,
            wsUrl: "",
          });
        }
      })
      .finally(() => {
        if (active) {
          setAuthLoading(false);
        }
      });

    return () => {
      active = false;
    };
  }, []);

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
    if (!auth?.authenticated || !selectedGuildId || !auth.wsUrl) {
      return;
    }
    let cancelled = false;
    let attempt = 0;
    let reconnectTimer: number | null = null;
    let pollTimer: number | null = null;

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
      if (reconnectTimer !== null) {
        window.clearTimeout(reconnectTimer);
      }
      if (pollTimer !== null) {
        window.clearInterval(pollTimer);
      }
      wsRef.current?.close();
      wsRef.current = null;
    };
  }, [auth?.authenticated, auth?.wsUrl, selectedGuildId, selectedBotIndex, applyPlayerState, fetchPlayerState]);

  const handleLogin = () => {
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

  const showMiniBar = Boolean(
    activeTab !== "player" && auth?.authenticated && playerState?.current,
  );

  return (
    <div className="min-h-screen bg-[#0B0E14] text-[#F1F5F9]">
      {/* 3-Zone Top Studio Bar */}
      <header className="sticky top-0 z-20 border-b border-white/10 bg-[#0B0E14]/92 backdrop-blur-md">
        <div className="mx-auto flex max-w-6xl items-center justify-between gap-2 sm:gap-4 px-3 py-2.5 sm:px-6 sm:py-3">
          {/* Zone 1: Brand */}
          <div className="flex items-center gap-2 sm:gap-3 min-w-0 shrink-0">
            <div className="flex h-8 w-8 sm:h-9 sm:w-9 items-center justify-center rounded-md border border-indigo-500/35 bg-indigo-500/15 shrink-0">
              <Disc3 className="h-4 w-4 sm:h-5 sm:w-5 text-indigo-400" />
            </div>
            <div className="min-w-0">
              <div className="text-sm font-semibold tracking-tight text-slate-100 truncate">
                Szeckbot
              </div>
              <div className="hidden sm:block font-mono text-[11px] text-slate-400">
                DAVE E2EE · Multi-Bot DSP
              </div>
            </div>
          </div>

          {/* Zone 2: Navigation */}
          <nav className="hidden md:flex items-center gap-1 overflow-x-auto">
            {TAB_ITEMS.map((tab) => {
              const Icon = tab.icon;
              const active = activeTab === tab.id;
              return (
                <button
                  key={tab.id}
                  type="button"
                  aria-current={active ? "page" : undefined}
                  onClick={() => setActiveTab(tab.id)}
                  className={`inline-flex h-10 items-center gap-2 rounded-md px-3 text-xs font-medium whitespace-nowrap transition-colors cursor-pointer ${
                    active
                      ? "bg-white/10 text-slate-100"
                      : "text-slate-400 hover:text-slate-200 hover:bg-white/[0.04]"
                  }`}
                >
                  <Icon className="h-3.5 w-3.5 text-indigo-400" />
                  {dict.tabs[tab.id]}
                </button>
              );
            })}
          </nav>

          {/* Zone 3: Locale Switcher + Single Primary Auth CTA */}
          <div className="flex items-center gap-1.5 sm:gap-2 shrink-0">
            <select
              aria-label={dict.auth.languageLabel}
              value={locale}
              onChange={(e) => handleLocaleChange(resolveUiLocale(e.target.value))}
              className="h-9 max-w-[98px] sm:max-w-none rounded-md border border-white/10 bg-[#121722] px-1.5 sm:px-2 text-[11px] text-slate-300 focus:border-indigo-400 focus:outline-none cursor-pointer"
            >
              {SUPPORTED_UI_LOCALES.map((loc) => (
                <option key={loc} value={loc}>
                  {LOCALE_LABELS[loc]}
                </option>
              ))}
            </select>
            {auth?.authenticated && auth.user ? (
              <div className="flex items-center gap-2 rounded-md border border-white/10 bg-[#121722] px-2.5 py-1.5">
                {auth.user.avatarUrl && (
                  // eslint-disable-next-line @next/next/no-img-element
                  <img
                    src={auth.user.avatarUrl}
                    alt={auth.user.username}
                    className="h-6 w-6 rounded object-cover"
                  />
                )}
                <span className="max-w-[96px] sm:max-w-[120px] truncate text-xs font-medium text-slate-200">
                  {auth.user.username}
                </span>
                <button
                  type="button"
                  onClick={() => void handleLogout()}
                  aria-label={dict.auth.signOut}
                  className="inline-flex h-7 w-7 items-center justify-center rounded text-slate-400 hover:text-slate-100 hover:bg-white/10 cursor-pointer"
                >
                  <LogOut className="h-3.5 w-3.5" />
                </button>
              </div>
            ) : (
              <button
                type="button"
                disabled={authLoading || !auth?.oauthConfigured}
                onClick={handleLogin}
                className="inline-flex h-9 sm:h-10 items-center justify-center rounded-md bg-indigo-500 px-2.5 sm:px-3.5 text-xs font-semibold text-white whitespace-nowrap hover:bg-indigo-400 disabled:opacity-45 transition-colors cursor-pointer"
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
        <div className="flex md:hidden border-t border-white/10 overflow-x-auto px-2">
          {TAB_ITEMS.map((tab) => {
            const Icon = tab.icon;
            const active = activeTab === tab.id;
            return (
              <button
                key={tab.id}
                type="button"
                aria-current={active ? "page" : undefined}
                onClick={() => setActiveTab(tab.id)}
                className={`inline-flex items-center gap-1.5 border-b-2 px-3 py-2.5 text-xs font-medium whitespace-nowrap cursor-pointer ${
                  active
                    ? "border-indigo-400 text-indigo-200"
                    : "border-transparent text-slate-400"
                }`}
              >
                <Icon className="h-3.5 w-3.5" />
                {dict.tabs[tab.id]}
              </button>
            );
          })}
        </div>
      </header>

      {/* Main Content */}
      <main className={`mx-auto max-w-6xl px-4 py-6 sm:px-6 ${showMiniBar ? "pb-24" : ""}`}>
        {activeTab === "player" && (
          <LivePlayerConsole
            auth={auth}
            authLoading={authLoading}
            guilds={guilds}
            selectedGuildId={selectedGuildId}
            onSelectGuild={setSelectedGuildId}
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
        <div className="fixed bottom-0 inset-x-0 z-30 border-t border-white/10 bg-[#121722]/95 backdrop-blur-md">
          <div className="mx-auto flex max-w-6xl items-center justify-between gap-4 px-4 py-2.5 sm:px-6">
            <button
              type="button"
              onClick={() => setActiveTab("player")}
              className="min-w-0 text-left cursor-pointer"
            >
              <div className="truncate text-xs font-semibold text-slate-100">
                {playerState.current.title}
              </div>
              <div className="truncate font-mono text-[11px] text-slate-400 tabular-nums">
                {playerState.current.artist} · {formatDuration(displayPosition)} /{" "}
                {formatDuration(playerState.current.duration)}
              </div>
            </button>

            <div className="flex items-center gap-2 shrink-0">
              {playerState.permissions.canControl && (
                <button
                  type="button"
                  onClick={() =>
                    void miniControl(playerState.state === "playing" ? "pause" : "resume")
                  }
                  aria-label={playerState.state === "playing" ? "Pause" : "Resume"}
                  className="inline-flex h-9 w-9 items-center justify-center rounded-md bg-indigo-500 text-white hover:bg-indigo-400 cursor-pointer"
                >
                  {playerState.state === "playing" ? (
                    <Pause className="h-4 w-4" />
                  ) : (
                    <Play className="h-4 w-4" />
                  )}
                </button>
              )}
              <button
                type="button"
                onClick={() => void miniControl("skip")}
                aria-label="Skip track"
                className="inline-flex h-9 w-9 items-center justify-center rounded-md border border-white/10 bg-[#0D111A] text-slate-200 hover:bg-white/10 cursor-pointer"
              >
                <SkipForward className="h-4 w-4" />
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
