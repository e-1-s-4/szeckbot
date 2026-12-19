"use client";

import Link from "next/link";
import React, { useCallback, useEffect, useMemo, useRef, useState, useSyncExternalStore } from "react";
import {
  ArrowDown,
  ArrowUp,
  Bot,
  Disc3,
  GripVertical,
  Headphones,
  Heart,
  ListMusic,
  Mic2,
  Pause,
  Play,
  Plus,
  Repeat,
  Repeat1,
  Search,
  Shuffle,
  SkipBack,
  SkipForward,
  Sparkles,
  Trash2,
  Trophy,
  Users,
  Volume2,
  X,
} from "lucide-react";
import {
  ApiClientOptions,
  GuildSummary,
  LyricsPayload,
  PlayerStatePayload,
  TrackItem,
  apiRequest,
  formatDuration,
  resolveWebSocketUrl,
} from "@/lib/bot-api";
import { ActivityBootstrapResult, bootstrapDiscordActivity } from "@/lib/discord-activity";
import { BUILTIN_PRESETS } from "@/lib/filter-engine";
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

type ActivityTab = "queue" | "lyrics" | "trivia" | "room";

const getServerLocale = (): UiLocale => "en";

interface FloatingBurst {
  id: number;
  emoji: string;
  user: string;
  leftPct: number;
}

interface QuizStatePayload {
  active: boolean;
  question?: string | null;
  prompt?: string | null;
  hint?: string;
  round?: number;
  totalRounds?: number;
  options?: string[];
  scores?: Record<string, number> | Array<{ name: string; score: number }>;
  lastWinner?: string | null;
}

function normalizeQuizScores(
  raw?: Record<string, number> | Array<{ name: string; score: number }>,
): Array<{ name: string; score: number }> {
  if (!raw) {
    return [];
  }
  if (Array.isArray(raw)) {
    return raw;
  }
  return Object.entries(raw)
    .map(([name, score]) => ({ name, score: Number(score) || 0 }))
    .sort((a, b) => b.score - a.score);
}

const REACTION_EMOJIS = ["🔥", "🎵", "👏", "💜"] as const;

export function ActivityApp() {
  const locale = useSyncExternalStore(subscribeUiLocale, readStoredUiLocale, getServerLocale);
  const [boot, setBoot] = useState<ActivityBootstrapResult | null>(null);
  const [booting, setBooting] = useState(true);
  const [guilds, setGuilds] = useState<GuildSummary[]>([]);
  const [selectedGuildId, setSelectedGuildId] = useState<string | null>(null);
  const [selectedBotIndex, setSelectedBotIndex] = useState<number>(0);
  const [playerState, setPlayerState] = useState<PlayerStatePayload | null>(null);
  const [wsConnected, setWsConnected] = useState(false);

  const [activeTab, setActiveTab] = useState<ActivityTab>("queue");
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [searchQuery, setSearchQuery] = useState("");
  const [searchSource, setSearchSource] = useState<"youtube" | "soundcloud" | "bandcamp" | "radio">("youtube");
  const [searchResults, setSearchResults] = useState<TrackItem[]>([]);
  const [searching, setSearching] = useState(false);
  const [dragFromPos, setDragFromPos] = useState<number | null>(null);

  // Synced position clock
  const syncAnchorRef = useRef<{ pos: number; atMs: number; speed: number }>({
    pos: 0,
    atMs: 0,
    speed: 1,
  });
  const [displayPosition, setDisplayPosition] = useState(0);

  // Synced browser <audio> listen-along (ONLY for browserPlayable open tracks)
  const [listenAlongEnabled, setListenAlongEnabled] = useState(false);
  const audioRef = useRef<HTMLAudioElement | null>(null);

  // Lyrics & Karaoke
  const [lyrics, setLyrics] = useState<LyricsPayload | null>(null);
  const [lyricsTrackUrl, setLyricsTrackUrl] = useState("");
  const activeLyricRef = useRef<HTMLButtonElement | null>(null);

  // Reactions, Favorites & Trivia
  const [favoriteUrls, setFavoriteUrls] = useState<Set<string>>(() => new Set());
  const [bursts, setBursts] = useState<FloatingBurst[]>([]);
  const burstSeqRef = useRef(0);
  const [quiz, setQuiz] = useState<QuizStatePayload>({ active: false });

  // Visualizer canvas
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const wsRef = useRef<WebSocket | null>(null);

  const apiOpts: ApiClientOptions = useMemo(
    () => ({
      apiBase: boot?.apiBase || "/api/bot",
      bearerToken: boot?.bearerToken ?? null,
      csrfToken: boot?.csrfToken ?? null,
    }),
    [boot?.apiBase, boot?.bearerToken, boot?.csrfToken],
  );

  const applyPlayerState = useCallback((next: PlayerStatePayload) => {
    setPlayerState(next);
    const pos = next.positionSeconds || 0;
    syncAnchorRef.current = {
      pos,
      atMs: Date.now(),
      speed: next.filterProfile?.speed || 1,
    };
    setDisplayPosition(pos);
  }, []);

  const fetchPlayerState = useCallback(async () => {
    if (!boot || boot.mode === "unconfigured" || !selectedGuildId) {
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
  }, [boot, selectedGuildId, selectedBotIndex, apiOpts, applyPlayerState]);

  const dict = useMemo(() => getUiDictionary(locale), [locale]);

  const handleLocaleChange = useCallback((nextLocale: UiLocale) => {
    writeStoredUiLocale(nextLocale);
  }, []);

  // Bootstrap Activity SDK or OAuth fallback on mount
  useEffect(() => {
    let active = true;
    bootstrapDiscordActivity()
      .then(async (res) => {
        if (!active) {
          return;
        }
        setBoot(res);
        if (res.mode !== "unconfigured") {
          const gRes = await apiRequest<{ guilds: GuildSummary[] }>(
            "/guilds",
            { method: "GET" },
            {
              apiBase: res.apiBase,
              bearerToken: res.bearerToken,
              csrfToken: res.csrfToken,
            },
          );
          if (!active) {
            return;
          }
          const list = gRes.guilds ?? [];
          setGuilds(list);
          const preferred =
            (res.guildId && list.find((g) => g.id === res.guildId)) ||
            list.find((g) => g.activePlayers > 0) ||
            list[0] ||
            null;
          setSelectedGuildId(preferred?.id ?? null);
          apiRequest<{ favorites: Array<{ url: string }> }>(
            "/favorites",
            { method: "GET" },
            {
              apiBase: res.apiBase,
              bearerToken: res.bearerToken,
              csrfToken: res.csrfToken,
            },
          )
            .then((favRes) => {
              if (active) {
                setFavoriteUrls(new Set((favRes.favorites ?? []).map((f) => f.url)));
              }
            })
            .catch(() => {
              // ignore transient favorites load failure
            });
        }
      })
      .catch(() => {
        // Boot errors captured inside boot object
      })
      .finally(() => {
        if (active) {
          setBooting(false);
        }
      });
    return () => {
      active = false;
    };
  }, []);

  // Fetch initial state when guild/botIndex changes
  useEffect(() => {
    if (!boot || boot.mode === "unconfigured" || !selectedGuildId) {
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
        // ignore transient fetch failure
      });
    return () => {
      active = false;
    };
  }, [boot, selectedGuildId, selectedBotIndex, apiOpts, applyPlayerState]);

  const playbackState = playerState?.state;
  const trackDuration = playerState?.current?.duration ?? 0;

  // Smooth 250ms playback timer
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

  // WebSocket live subscription
  useEffect(() => {
    if (!boot || boot.mode === "unconfigured" || !selectedGuildId || !boot.wsUrl) {
      return;
    }
    let cancelled = false;
    let attempt = 0;
    let timer: number | null = null;

    const connect = () => {
      if (cancelled) {
        return;
      }
      const wsUrl = resolveWebSocketUrl(boot.wsUrl, boot.bearerToken);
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
            data?: PlayerStatePayload;
            state?: PlayerStatePayload;
            emoji?: string;
            user?: string;
            username?: string;
            quiz?: QuizStatePayload;
            round?: number;
            totalRounds?: number;
            prompt?: string;
            question?: string;
            options?: string[];
            scores?: Record<string, number> | Array<{ name: string; score: number }>;
            lastWinner?: string | null;
          };
          const nextState = msg.data ?? msg.state;
          if (msg.type === "state_update" && nextState) {
            if (
              nextState.guildId === selectedGuildId &&
              nextState.botIndex === selectedBotIndex
            ) {
              applyPlayerState(nextState);
            }
          } else if (msg.type === "reaction" && msg.emoji) {
            burstSeqRef.current += 1;
            const id = burstSeqRef.current;
            const leftPct = 15 + ((id * 29) % 70);
            setBursts((prev) => [
              ...prev.slice(-10),
              {
                id,
                emoji: msg.emoji as string,
                user: msg.username || msg.user || "Listener",
                leftPct,
              },
            ]);
            window.setTimeout(() => {
              setBursts((prev) => prev.filter((b) => b.id !== id));
            }, 2200);
          } else if (msg.type === "quiz_update") {
            if (msg.quiz) {
              setQuiz({
                ...msg.quiz,
                question: msg.quiz.question ?? msg.quiz.prompt ?? null,
              });
            } else {
              setQuiz({
                active: Boolean(msg.prompt || msg.question),
                round: msg.round,
                totalRounds: msg.totalRounds,
                question: msg.question ?? msg.prompt ?? null,
                options: msg.options ?? [],
                scores: msg.scores,
                lastWinner: msg.lastWinner ?? null,
              });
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

      ws.onerror = () => ws.close();
    };

    const scheduleReconnect = () => {
      attempt = Math.min(attempt + 1, 5);
      timer = window.setTimeout(connect, Math.min(15000, 800 * 2 ** (attempt - 1)));
    };

    connect();
    const pollTimer = window.setInterval(() => {
      if (!wsRef.current || wsRef.current.readyState !== WebSocket.OPEN) {
        void fetchPlayerState();
      }
    }, 12000);
    return () => {
      cancelled = true;
      setWsConnected(false);
      if (timer !== null) {
        window.clearTimeout(timer);
      }
      window.clearInterval(pollTimer);
      wsRef.current?.close();
      wsRef.current = null;
    };
  }, [boot, selectedGuildId, selectedBotIndex, applyPlayerState, fetchPlayerState]);

  // Fetch lyrics on track change when Lyrics tab is open
  const currentTrackUrl = playerState?.current?.webpageUrl ?? "";
  useEffect(() => {
    if (
      activeTab !== "lyrics" ||
      !selectedGuildId ||
      !currentTrackUrl ||
      currentTrackUrl === lyricsTrackUrl
    ) {
      return;
    }
    let active = true;
    apiRequest<{ lyrics: LyricsPayload | null }>(
      `/guilds/${selectedGuildId}/lyrics?bot_index=${selectedBotIndex}`,
      { method: "GET" },
      apiOpts,
    )
      .then((res) => {
        if (active) {
          setLyrics(res.lyrics);
          setLyricsTrackUrl(currentTrackUrl);
        }
      })
      .catch(() => {
        if (active) {
          setLyrics(null);
        }
      });
    return () => {
      active = false;
    };
  }, [activeTab, selectedGuildId, selectedBotIndex, currentTrackUrl, lyricsTrackUrl, apiOpts]);

  const activeLyricIndex = useMemo(() => {
    const lines = lyrics?.syncedLines ?? [];
    let idx = -1;
    for (let i = 0; i < lines.length; i += 1) {
      if (lines[i].time <= displayPosition + 0.35) {
        idx = i;
      } else {
        break;
      }
    }
    return idx;
  }, [lyrics, displayPosition]);

  useEffect(() => {
    if (activeTab === "lyrics" && activeLyricRef.current) {
      activeLyricRef.current.scrollIntoView({ behavior: "smooth", block: "center" });
    }
  }, [activeLyricIndex, activeTab]);

  // Synced <audio> element lifecycle (STRICT: ONLY browserPlayable === true)
  const canBrowserPlay = Boolean(playerState?.current?.browserPlayable);
  const currentTrackId = playerState?.current?.trackId || "stream";
  const currentIsLive = Boolean(playerState?.current?.isLive);
  const streamSrc = useMemo(() => {
    if (!listenAlongEnabled || !canBrowserPlay || !selectedGuildId || !boot) {
      return null;
    }
    const base = boot.apiBase.replace(/\/$/, "");
    const tokPart = boot.bearerToken ? `&token=${encodeURIComponent(boot.bearerToken)}` : "";
    const trackSeed = encodeURIComponent(currentTrackId);
    return `${base}/guilds/${selectedGuildId}/stream?bot_index=${selectedBotIndex}&t=${trackSeed}${tokPart}`;
  }, [
    listenAlongEnabled,
    canBrowserPlay,
    selectedGuildId,
    boot,
    selectedBotIndex,
    currentTrackId,
  ]);

  useEffect(() => {
    const el = audioRef.current;
    if (!el || !streamSrc) {
      return;
    }
    if (playbackState === "playing") {
      el.play().catch(() => {
        // Browser autoplay blocked until user gesture
      });
    } else {
      el.pause();
    }
    if (!currentIsLive && el.readyState >= 1 && Number.isFinite(el.currentTime)) {
      const drift = Math.abs(el.currentTime - displayPosition);
      if (drift > 1.8) {
        el.currentTime = displayPosition;
      }
    }
  }, [streamSrc, playbackState, currentIsLive, displayPosition]);

  // Interactive HTML5 Canvas spectrum visualizer
  const speedFactor = playerState?.filterProfile?.speed ?? 1;
  const bassBoost = playerState?.filterProfile?.bass ?? 0;
  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) {
      return;
    }
    const ctx = canvas.getContext("2d");
    if (!ctx) {
      return;
    }
    const reducedMotion =
      typeof window !== "undefined" &&
      window.matchMedia("(prefers-reduced-motion: reduce)").matches;

    let rafId = 0;
    let phase = 0;

    const drawFrame = () => {
      const w = canvas.width;
      const h = canvas.height;
      ctx.clearRect(0, 0, w, h);
      const bars = 36;
      const gap = 3;
      const barWidth = Math.max(3, (w - gap * (bars - 1)) / bars);
      const isPlaying = playbackState === "playing";
      if (isPlaying && !reducedMotion) {
        phase += 0.085 * speedFactor;
      }

      for (let i = 0; i < bars; i += 1) {
        const bassWeight = i < 10 ? 1 + Math.max(0, bassBoost) * 0.04 : 1;
        const energy = isPlaying
          ? (0.28 +
              0.38 * Math.abs(Math.sin(phase + i * 0.42)) +
              0.24 * Math.abs(Math.cos(phase * 0.7 - i * 0.25))) *
            bassWeight
          : 0.12;
        const clamped = Math.min(0.95, Math.max(0.08, energy));
        const barH = Math.round(clamped * (h - 6));
        const x = i * (barWidth + gap);
        const y = h - barH;
        ctx.fillStyle = isPlaying
          ? i % 3 === 0
            ? "#818CF8"
            : "#6366F1"
          : "rgba(148, 163, 184, 0.25)";
        ctx.fillRect(x, y, barWidth, barH);
      }

      if (isPlaying && !reducedMotion) {
        rafId = window.requestAnimationFrame(drawFrame);
      }
    };

    drawFrame();
    return () => {
      if (rafId) {
        window.cancelAnimationFrame(rafId);
      }
    };
  }, [playbackState, speedFactor, bassBoost]);

  const postAction = async (subpath: string, body?: Record<string, unknown>, method: "POST" | "DELETE" = "POST") => {
    if (!selectedGuildId) {
      return;
    }
    setBusy(true);
    setNotice(null);
    try {
      const sep = subpath.includes("?") ? "&" : "?";
      const res = await apiRequest<{ state?: PlayerStatePayload; message?: string }>(
        `${subpath}${sep}bot_index=${selectedBotIndex}`,
        {
          method,
          ...(method !== "DELETE"
            ? { body: JSON.stringify({ botIndex: selectedBotIndex, ...(body || {}) }) }
            : {}),
        },
        apiOpts,
      );
      if (res.state) {
        applyPlayerState(res.state);
      }
      if (res.message) {
        setNotice(res.message);
      }
    } catch (err) {
      setNotice(err instanceof Error ? err.message : "Action failed.");
    } finally {
      setBusy(false);
    }
  };

  const sendReaction = (emoji: string) => {
    if (wsRef.current?.readyState === WebSocket.OPEN && selectedGuildId) {
      wsRef.current.send(
        JSON.stringify({
          type: "reaction",
          guildId: selectedGuildId,
          emoji,
        }),
      );
    } else {
      setNotice("Live connection is reconnecting — try reacting in a moment.");
    }
  };

  const handleSearch = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedGuildId || !searchQuery.trim()) {
      return;
    }
    setSearching(true);
    setNotice(null);
    try {
      const res = await apiRequest<{ results: TrackItem[] }>(
        `/guilds/${selectedGuildId}/search?q=${encodeURIComponent(searchQuery.trim())}&source=${searchSource}`,
        { method: "GET" },
        apiOpts,
      );
      setSearchResults(res.results ?? []);
    } catch (err) {
      setNotice(err instanceof Error ? err.message : "Search failed.");
    } finally {
      setSearching(false);
    }
  };

  const handleToggleFav = async () => {
    if (!playerState?.current) {
      return;
    }
    const cur = playerState.current;
    try {
      const res = await apiRequest<{ favorited: boolean }>(
        "/favorites/toggle",
        {
          method: "POST",
          body: JSON.stringify({
            guildId: selectedGuildId,
            botIndex: selectedBotIndex,
            url: cur.webpageUrl,
            title: cur.title,
            artist: cur.artist,
            provider: cur.provider,
            duration: cur.duration,
            thumbnailUrl: cur.thumbnailUrl,
          }),
        },
        apiOpts,
      );
      setFavoriteUrls((prev) => {
        const next = new Set(prev);
        if (res.favorited) {
          next.add(cur.webpageUrl);
        } else {
          next.delete(cur.webpageUrl);
        }
        return next;
      });
      setNotice(res.favorited ? `Saved '${cur.title}'` : `Removed '${cur.title}'`);
    } catch (err) {
      setNotice(err instanceof Error ? err.message : "Favorite toggle failed.");
    }
  };

  if (booting) {
    return (
      <div className="flex min-h-screen items-center justify-center p-6 text-sm text-slate-400">
        {dict.activity.connecting}
      </div>
    );
  }

  if (!boot || boot.mode === "unconfigured" || !selectedGuildId) {
    return (
      <div className="flex min-h-screen items-center justify-center p-6">
        <div className="max-w-md w-full rounded-lg border border-white/10 bg-[#121722] p-6 space-y-4 text-center">
          <div className="flex justify-end">
            <select
              aria-label={dict.auth.languageLabel}
              value={locale}
              onChange={(e) => handleLocaleChange(resolveUiLocale(e.target.value))}
              className="h-8 rounded border border-white/10 bg-[#0D111A] px-2 text-[11px] text-slate-300 cursor-pointer"
            >
              {SUPPORTED_UI_LOCALES.map((loc) => (
                <option key={loc} value={loc}>
                  {LOCALE_LABELS[loc]}
                </option>
              ))}
            </select>
          </div>
          <Disc3 className="h-9 w-9 text-indigo-400 mx-auto" />
          <h1 className="text-base font-semibold text-slate-100">Szeckbot Discord Activity</h1>
          <p className="text-xs text-slate-400 leading-relaxed">
            {boot?.error || "No active Discord server found for this session."}
          </p>
          <Link
            href="/"
            className="inline-flex h-10 items-center justify-center rounded-md border border-white/10 bg-[#0D111A] px-4 text-xs font-medium text-slate-200 hover:bg-white/10"
          >
            {dict.activity.openConsole}
          </Link>
        </div>
      </div>
    );
  }

  const current = playerState?.current ?? null;
  const duration = current?.duration ?? 0;
  const canControl = Boolean(playerState?.permissions.canControl);
  const isPlaying = playerState?.state === "playing";
  const isActive = isPlaying || playerState?.state === "paused";
  const activeGuild = guilds.find((g) => g.id === selectedGuildId) ?? null;
  const isCurrentFavorited = Boolean(current && favoriteUrls.has(current.webpageUrl));
  const progressPct =
    duration > 0 && !current?.isLive
      ? Math.min(100, Math.max(0, (displayPosition / duration) * 100))
      : 0;
  const totalQueueSeconds = (playerState?.queue ?? []).reduce(
    (sum, item) => sum + (item.duration ?? 0),
    0,
  );

  return (
    <div className="relative mx-auto max-w-4xl px-3 py-4 sm:px-5 space-y-4">
      {/* Floating Reaction Burst Layer */}
      <div className="pointer-events-none fixed inset-x-0 bottom-20 z-40 h-44 overflow-hidden">
        {bursts.map((b) => (
          <div
            key={b.id}
            style={{ left: `${b.leftPct}%` }}
            className="absolute bottom-0 animate-bounce text-center"
          >
            <span className="text-2xl">{b.emoji}</span>
          </div>
        ))}
      </div>

      {/* Compact Top Activity Header */}
      <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-white/10 bg-[#121722] px-4 py-2.5">
        <div className="flex items-center gap-2.5 min-w-0">
          <Disc3 className="h-5 w-5 text-indigo-400 shrink-0" />
          <div className="min-w-0">
            <div className="truncate text-xs font-semibold text-slate-100">
              {activeGuild?.name || "Szeckbot Stage"}
            </div>
            <div className="font-mono text-[10px] text-slate-400">
              {wsConnected ? "LIVE" : "SYNCING"} · {boot.username || "Listener"}
            </div>
          </div>
        </div>

        <div className="flex items-center gap-1.5 flex-wrap">
          <select
            aria-label={dict.auth.languageLabel}
            value={locale}
            onChange={(e) => handleLocaleChange(resolveUiLocale(e.target.value))}
            className="h-8 rounded border border-white/10 bg-[#0D111A] px-2 text-[11px] text-slate-300 cursor-pointer"
          >
            {SUPPORTED_UI_LOCALES.map((loc) => (
              <option key={loc} value={loc}>
                {LOCALE_LABELS[loc]}
              </option>
            ))}
          </select>
          {(playerState?.orchestra ?? [{ botIndex: 0, name: "Primary", voiceChannelId: null }]).map(
            (b) => (
              <button
                key={b.botIndex}
                type="button"
                onClick={() => setSelectedBotIndex(b.botIndex)}
                className={`inline-flex h-8 items-center gap-1 rounded border px-2.5 text-[11px] font-medium cursor-pointer ${
                  selectedBotIndex === b.botIndex
                    ? "border-indigo-400 bg-indigo-500/20 text-indigo-100"
                    : "border-white/10 bg-[#0D111A] text-slate-400"
                }`}
              >
                <Bot className="h-3 w-3" />
                {b.botIndex === 0 ? "Primary" : `#${b.botIndex + 1}`}
              </button>
            ),
          )}
        </div>
      </div>

      {notice && (
        <div
          role="status"
          aria-live="polite"
          className="flex items-center justify-between gap-2 rounded-md border border-white/10 bg-[#121722] px-3.5 py-2 text-xs text-slate-200"
        >
          <span>{notice}</span>
          <button
            type="button"
            onClick={() => setNotice(null)}
            aria-label="Dismiss notification"
            className="inline-flex h-5 w-5 shrink-0 items-center justify-center rounded text-slate-400 hover:bg-white/10 hover:text-slate-100 cursor-pointer"
          >
            <X className="h-3.5 w-3.5" />
          </button>
        </div>
      )}

      {/* Now Playing + Visualizer Stage */}
      <div className="rounded-lg border border-white/10 bg-[#121722] p-4 space-y-4">
        <div className="flex flex-col gap-4 sm:flex-row sm:items-center">
          <div className="h-20 w-20 shrink-0 overflow-hidden rounded-md border border-white/10 bg-[#0D111A] flex items-center justify-center">
            {current?.thumbnailUrl ? (
              // eslint-disable-next-line @next/next/no-img-element
              <img
                src={current.thumbnailUrl}
                alt={current.title}
                className="h-full w-full object-cover"
              />
            ) : (
              <Disc3 className="h-9 w-9 text-slate-600" />
            )}
          </div>

          <div className="min-w-0 flex-1 space-y-1">
            <div className="flex items-start justify-between gap-2">
              <div className="min-w-0">
                <h1 className="truncate text-base font-semibold text-slate-100">
                  {current ? current.title : dict.activity.stageReady}
                </h1>
                <p className="truncate text-xs text-slate-400">
                  {current ? current.artist : dict.activity.stageHint}
                </p>
              </div>
              {current && (
                <button
                  type="button"
                  onClick={() => void handleToggleFav()}
                  aria-label={isCurrentFavorited ? "Remove from favorites" : "Favorite track"}
                  className={`inline-flex h-9 w-9 items-center justify-center rounded border border-white/10 bg-[#0D111A] hover:text-rose-400 cursor-pointer ${
                    isCurrentFavorited ? "text-rose-400" : "text-slate-300"
                  }`}
                >
                  <Heart className={`h-4 w-4 ${isCurrentFavorited ? "fill-rose-400" : ""}`} />
                </button>
              )}
            </div>

            {current && (
              <p className="font-mono text-[11px] text-slate-400 truncate">
                {current.provider.toUpperCase()} · {formatDuration(displayPosition)} /{" "}
                {current.isLive ? "LIVE" : formatDuration(duration)} · req. {current.requesterName}
              </p>
            )}
          </div>
        </div>

        {/* Live Canvas Spectrum Visualizer */}
        <div className="rounded-md border border-white/5 bg-[#0B0E14] px-3 py-2">
          <canvas
            ref={canvasRef}
            width={680}
            height={52}
            className="h-12 w-full"
            aria-label="Live audio spectrum visualizer"
          />
        </div>

        {/* Progress Bar */}
        {current && duration > 0 && !current.isLive && (
          <div className="space-y-1">
            <div className="h-1.5 w-full overflow-hidden rounded-full bg-white/10">
              <div
                className="h-full bg-indigo-400 transition-[width] duration-200"
                style={{ width: `${progressPct}%` }}
              />
            </div>
            <div className="flex justify-between font-mono text-[10px] text-slate-400 tabular-nums">
              <span>{formatDuration(displayPosition)}</span>
              <span>{formatDuration(duration)}</span>
            </div>
          </div>
        )}

        {/* Transport & Reaction Row */}
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex flex-wrap items-center gap-1.5">
            <button
              type="button"
              disabled={!canControl || busy}
              onClick={() => void postAction(`/guilds/${selectedGuildId}/player/previous`)}
              aria-label="Previous"
              className="inline-flex h-10 w-10 items-center justify-center rounded-md border border-white/10 bg-[#0D111A] text-slate-200 disabled:opacity-40 cursor-pointer"
            >
              <SkipBack className="h-4 w-4" />
            </button>
            <button
              type="button"
              disabled={!isActive || !canControl || busy}
              onClick={() =>
                void postAction(
                  `/guilds/${selectedGuildId}/player/${isPlaying ? "pause" : "resume"}`,
                )
              }
              aria-label={isPlaying ? "Pause" : "Play"}
              className="inline-flex h-10 w-11 items-center justify-center rounded-md bg-indigo-500 text-white hover:bg-indigo-400 disabled:opacity-40 cursor-pointer"
            >
              {isPlaying ? <Pause className="h-4 w-4" /> : <Play className="h-4 w-4" />}
            </button>
            <button
              type="button"
              disabled={!current || busy}
              onClick={() => void postAction(`/guilds/${selectedGuildId}/player/skip`)}
              className="inline-flex h-10 items-center gap-1.5 rounded-md border border-white/10 bg-[#0D111A] px-3 text-xs font-medium text-slate-200 disabled:opacity-40 cursor-pointer"
            >
              <SkipForward className="h-4 w-4" />
              {canControl
                ? dict.activity.skip
                : `${dict.activity.vote} (${playerState?.voteSkips.count ?? 0}/${playerState?.voteSkips.threshold ?? 1})`}
            </button>
            {canControl && (
              <>
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => {
                    if (!playerState) return;
                    const nextLoop =
                      playerState.loopMode === "off"
                        ? "track"
                        : playerState.loopMode === "track"
                          ? "queue"
                          : "off";
                    void postAction(`/guilds/${selectedGuildId}/player/loop`, { mode: nextLoop });
                  }}
                  title={`Loop: ${playerState?.loopMode ?? "off"}`}
                  className={`inline-flex h-10 items-center gap-1 rounded-md border px-2.5 text-xs font-medium disabled:opacity-40 cursor-pointer ${
                    playerState?.loopMode !== "off"
                      ? "border-indigo-400/60 bg-indigo-500/20 text-indigo-200"
                      : "border-white/10 bg-[#0D111A] text-slate-300"
                  }`}
                >
                  {playerState?.loopMode === "track" ? (
                    <Repeat1 className="h-3.5 w-3.5" />
                  ) : (
                    <Repeat className="h-3.5 w-3.5" />
                  )}
                  <span className="capitalize hidden sm:inline">{playerState?.loopMode ?? "off"}</span>
                </button>
                <button
                  type="button"
                  disabled={busy}
                  onClick={() =>
                    playerState &&
                    void postAction(`/guilds/${selectedGuildId}/player/autoplay`, {
                      enabled: !playerState.autoplay,
                    })
                  }
                  title="Toggle Autoplay"
                  className={`inline-flex h-10 items-center gap-1 rounded-md border px-2.5 text-xs font-medium disabled:opacity-40 cursor-pointer ${
                    playerState?.autoplay
                      ? "border-emerald-500/50 bg-emerald-500/15 text-emerald-200"
                      : "border-white/10 bg-[#0D111A] text-slate-300"
                  }`}
                >
                  <Sparkles className="h-3.5 w-3.5" />
                  <span className="hidden sm:inline">Auto</span>
                </button>
              </>
            )}
          </div>

          {/* Live Reactions */}
          <div className="flex items-center gap-1.5">
            {REACTION_EMOJIS.map((emoji) => (
              <button
                key={emoji}
                type="button"
                disabled={!wsConnected}
                title={wsConnected ? `Send ${emoji} reaction` : "Reconnecting live reactions..."}
                onClick={() => sendReaction(emoji)}
                className="inline-flex h-9 w-9 items-center justify-center rounded-md border border-white/10 bg-[#0D111A] text-sm hover:bg-white/10 disabled:opacity-40 cursor-pointer"
              >
                {emoji}
              </button>
            ))}
          </div>
        </div>

        {/* Browser Listen-Along Compliance Banner / Audio Element */}
        {current && (
          <div className="rounded-md border border-white/10 bg-[#0D111A] px-3 py-2.5 flex flex-wrap items-center justify-between gap-2 text-xs">
            {canBrowserPlay ? (
              <>
                <div className="flex items-center gap-2 text-emerald-300">
                  <Headphones className="h-4 w-4 shrink-0" />
                  <span>Open audio source eligible for synced browser listen-along.</span>
                </div>
                <button
                  type="button"
                  onClick={() => setListenAlongEnabled((v) => !v)}
                  className={`h-8 rounded border px-3 text-[11px] font-medium cursor-pointer ${
                    listenAlongEnabled
                      ? "border-emerald-400 bg-emerald-500/20 text-emerald-100"
                      : "border-white/10 bg-white/5 text-slate-200"
                  }`}
                >
                  {listenAlongEnabled ? dict.activity.muteBrowser : dict.activity.listenBrowser}
                </button>
                {streamSrc && (
                  <audio
                    ref={audioRef}
                    src={streamSrc}
                    controls
                    onLoadedMetadata={(e) => {
                      if (!currentIsLive && Number.isFinite(displayPosition)) {
                        e.currentTarget.currentTime = displayPosition;
                      }
                    }}
                    className="w-full mt-2 h-8"
                  />
                )}
              </>
            ) : (
              <div className="flex items-center gap-2 text-slate-400">
                <Volume2 className="h-4 w-4 shrink-0 text-indigo-400" />
                <span>
                  {current.listenAlongNote ||
                    "Playing in Discord Voice — browser listen-along disabled for third-party/yt-dlp sources."}
                </span>
              </div>
            )}
          </div>
        )}
      </div>

      {/* Activity Tabs */}
      <div className="rounded-lg border border-white/10 bg-[#121722] overflow-hidden">
        <div className="flex border-b border-white/10">
          {(
            [
              {
                id: "queue",
                label: `${dict.activity.tabs.queue} (${playerState?.queueLength ?? 0})`,
                icon: ListMusic,
              },
              { id: "lyrics", label: dict.activity.tabs.lyrics, icon: Mic2 },
              { id: "trivia", label: dict.activity.tabs.trivia, icon: Trophy },
              { id: "room", label: dict.activity.tabs.room, icon: Users },
            ] as const
          ).map((t) => {
            const Icon = t.icon;
            const active = activeTab === t.id;
            return (
              <button
                key={t.id}
                type="button"
                onClick={() => setActiveTab(t.id)}
                className={`flex flex-1 min-h-[42px] items-center justify-center gap-1.5 border-b-2 px-2 py-2 text-xs font-medium cursor-pointer ${
                  active
                    ? "border-indigo-400 bg-white/[0.03] text-indigo-200"
                    : "border-transparent text-slate-400 hover:text-slate-200"
                }`}
              >
                <Icon className="h-3.5 w-3.5" />
                <span>{t.label}</span>
              </button>
            );
          })}
        </div>

        <div className="p-4 space-y-4">
          {activeTab === "queue" && (
            <div className="space-y-4">
              <form onSubmit={(e) => void handleSearch(e)} className="flex flex-wrap gap-2">
                <select
                  aria-label="Search provider"
                  value={searchSource}
                  onChange={(e) =>
                    setSearchSource(
                      e.target.value as "youtube" | "soundcloud" | "bandcamp" | "radio",
                    )
                  }
                  className="h-10 rounded-md border border-white/10 bg-[#0D111A] px-2.5 text-xs text-slate-300 focus:border-indigo-400 focus:outline-none cursor-pointer"
                >
                  <option value="youtube">YouTube</option>
                  <option value="soundcloud">SoundCloud</option>
                  <option value="bandcamp">Bandcamp</option>
                  <option value="radio">Radio</option>
                </select>
                <input
                  type="text"
                  value={searchQuery}
                  onChange={(e) => setSearchQuery(e.target.value)}
                  placeholder={dict.activity.searchPlaceholder}
                  className="h-10 min-w-[160px] flex-1 rounded-md border border-white/10 bg-[#0D111A] px-3 text-xs text-slate-100 placeholder:text-slate-500 focus:border-indigo-400 focus:outline-none"
                />
                <button
                  type="submit"
                  disabled={searching || !searchQuery.trim()}
                  className="inline-flex h-10 items-center gap-1.5 rounded-md bg-indigo-500 px-3.5 text-xs font-semibold text-white hover:bg-indigo-400 disabled:opacity-45 cursor-pointer"
                >
                  <Search className="h-3.5 w-3.5" />
                  {searching ? "..." : dict.activity.find}
                </button>
              </form>

              {searchResults.length > 0 && (
                <ul className="space-y-1.5 max-h-44 overflow-y-auto">
                  {searchResults.map((track, idx) => (
                    <li
                      key={`${track.trackId}-${idx}`}
                      className="flex items-center justify-between gap-2 rounded border border-white/10 bg-[#0D111A] px-3 py-2 text-xs"
                    >
                      <div className="min-w-0">
                        <div className="truncate font-medium text-slate-200">{track.title}</div>
                        <div className="font-mono text-[11px] text-slate-500">
                          {track.artist} · {formatDuration(track.duration)}
                        </div>
                      </div>
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() =>
                          void postAction(`/guilds/${selectedGuildId}/play`, {
                            query: track.webpageUrl,
                          })
                        }
                        className="inline-flex h-8 shrink-0 items-center gap-1 rounded border border-indigo-400/50 bg-indigo-500/15 px-2.5 text-[11px] font-medium text-indigo-200 cursor-pointer"
                      >
                        <Plus className="h-3 w-3" />
                        {dict.activity.add}
                      </button>
                    </li>
                  ))}
                </ul>
              )}

              <div className="flex items-center justify-between">
                <span className="text-xs font-medium text-slate-300">
                  {dict.activity.upcomingTracks}
                  {totalQueueSeconds > 0 && (
                    <span className="ml-1.5 font-mono text-[11px] text-slate-400 tabular-nums">
                      · {formatDuration(totalQueueSeconds)}
                    </span>
                  )}
                </span>
                {canControl && (playerState?.queueLength ?? 0) > 1 && (
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() =>
                      void postAction(`/guilds/${selectedGuildId}/queue/shuffle`, { smart: true })
                    }
                    className="inline-flex h-8 items-center gap-1 rounded border border-white/10 bg-[#0D111A] px-2.5 text-[11px] text-slate-200 cursor-pointer"
                  >
                    <Shuffle className="h-3 w-3" />
                    {dict.activity.smartShuffle}
                  </button>
                )}
              </div>

              {!playerState?.queue.length ? (
                <p className="py-6 text-center text-xs text-slate-500">
                  {dict.activity.queueEmpty}
                </p>
              ) : (
                <ul className="space-y-1.5 max-h-64 overflow-y-auto">
                  {playerState.queue.map((item) => (
                    <li
                      key={`${item.trackId}-${item.position}`}
                      draggable={canControl}
                      onDragStart={() => setDragFromPos(item.position)}
                      onDragOver={(e) => {
                        if (canControl) {
                          e.preventDefault();
                        }
                      }}
                      onDrop={(e) => {
                        e.preventDefault();
                        if (dragFromPos != null && dragFromPos !== item.position) {
                          const from = dragFromPos;
                          setDragFromPos(null);
                          void postAction(`/guilds/${selectedGuildId}/queue/reorder`, {
                            fromPos: from,
                            toPos: item.position,
                          });
                        }
                      }}
                      className="flex items-center gap-2 rounded border border-white/5 bg-[#0D111A] px-3 py-2 text-xs"
                    >
                      {canControl && <GripVertical className="h-4 w-4 text-slate-500 shrink-0" />}
                      <span className="font-mono text-[11px] text-slate-500 w-5">
                        #{item.position}
                      </span>
                      <div className="min-w-0 flex-1">
                        <div className="truncate font-medium text-slate-200">{item.title}</div>
                        <div className="truncate font-mono text-[11px] text-slate-500">
                          {item.artist} · {formatDuration(item.duration)}
                        </div>
                      </div>
                      {canControl && (
                        <div className="flex items-center gap-1">
                          {item.position > 1 && (
                            <button
                              type="button"
                              aria-label="Move up"
                              onClick={() =>
                                void postAction(`/guilds/${selectedGuildId}/queue/reorder`, {
                                  fromPos: item.position,
                                  toPos: item.position - 1,
                                })
                              }
                              className="inline-flex h-7 w-7 items-center justify-center rounded border border-white/10 text-slate-400 cursor-pointer"
                            >
                              <ArrowUp className="h-3 w-3" />
                            </button>
                          )}
                          {item.position < playerState.queue.length && (
                            <button
                              type="button"
                              aria-label="Move down"
                              onClick={() =>
                                void postAction(`/guilds/${selectedGuildId}/queue/reorder`, {
                                  fromPos: item.position,
                                  toPos: item.position + 1,
                                })
                              }
                              className="inline-flex h-7 w-7 items-center justify-center rounded border border-white/10 text-slate-400 cursor-pointer"
                            >
                              <ArrowDown className="h-3 w-3" />
                            </button>
                          )}
                          <button
                            type="button"
                            aria-label="Remove"
                            onClick={() =>
                              void postAction(
                                `/guilds/${selectedGuildId}/queue/${item.position}`,
                                undefined,
                                "DELETE",
                              )
                            }
                            className="inline-flex h-7 w-7 items-center justify-center rounded border border-white/10 text-slate-400 hover:text-rose-400 cursor-pointer"
                          >
                            <Trash2 className="h-3 w-3" />
                          </button>
                        </div>
                      )}
                    </li>
                  ))}
                </ul>
              )}
            </div>
          )}

          {activeTab === "lyrics" && (
            <div className="max-h-80 overflow-y-auto space-y-1 rounded border border-white/5 bg-[#0D111A] p-3">
              {!lyrics ? (
                <p className="py-8 text-center text-xs text-slate-500">
                  {current ? dict.activity.noLyrics : dict.activity.startForLyrics}
                </p>
              ) : lyrics.syncedLines.length > 0 ? (
                lyrics.syncedLines.map((line, idx) => {
                  const isCurrent = idx === activeLyricIndex;
                  return (
                    <button
                      key={`${line.time}-${idx}`}
                      ref={isCurrent ? activeLyricRef : null}
                      type="button"
                      disabled={!canControl}
                      onClick={() =>
                        canControl &&
                        void postAction(`/guilds/${selectedGuildId}/player/seek`, {
                          seconds: Math.floor(line.time),
                        })
                      }
                      className={`w-full text-left rounded px-2.5 py-1.5 text-xs flex gap-2.5 ${
                        isCurrent
                          ? "bg-indigo-500/20 text-indigo-100 font-semibold"
                          : "text-slate-300"
                      }`}
                    >
                      <span className="font-mono text-[10px] text-slate-500 tabular-nums shrink-0">
                        {formatDuration(line.time)}
                      </span>
                      <span>{line.text || "♪"}</span>
                    </button>
                  );
                })
              ) : (
                <pre className="whitespace-pre-wrap text-xs text-slate-300">{lyrics.plainLyrics}</pre>
              )}
            </div>
          )}

          {activeTab === "trivia" && (
            <div className="space-y-3">
              {!quiz.active ? (
                <div className="rounded-md border border-dashed border-white/10 bg-[#0D111A] p-6 text-center space-y-3">
                  <Sparkles className="h-6 w-6 text-indigo-400 mx-auto" />
                  <div className="text-xs font-semibold text-slate-200">
                    {dict.activity.triviaStage}
                  </div>
                  {quiz.lastWinner && (
                    <p className="text-xs text-emerald-300">
                      Last game winner: <span className="font-semibold">{quiz.lastWinner}</span>
                    </p>
                  )}
                  {normalizeQuizScores(quiz.scores).length > 0 && (
                    <ul className="mx-auto max-w-xs space-y-1 text-left text-xs">
                      {normalizeQuizScores(quiz.scores).slice(0, 5).map((entry, idx) => (
                        <li
                          key={`${entry.name}-${idx}`}
                          className="flex items-center justify-between rounded border border-white/5 bg-[#121722] px-3 py-1.5"
                        >
                          <span className="text-slate-200">
                            #{idx + 1} {entry.name}
                          </span>
                          <span className="font-mono text-indigo-300">{entry.score} pts</span>
                        </li>
                      ))}
                    </ul>
                  )}
                  <p className="text-xs text-slate-400">
                    Run <code className="font-mono text-indigo-300">/quiz</code> in Discord text
                    chat to launch a live round synced directly into this Activity panel.
                  </p>
                </div>
              ) : (
                <div className="space-y-3 rounded-md border border-white/10 bg-[#0D111A] p-4">
                  <div className="flex items-center justify-between gap-2 text-xs">
                    <span className="font-semibold text-indigo-300">
                      Round {quiz.round}/{quiz.totalRounds}
                    </span>
                    {quiz.lastWinner && (
                      <span className="text-emerald-300">Previous fastest: {quiz.lastWinner}</span>
                    )}
                  </div>
                  <div className="text-sm font-medium text-slate-100">
                    {quiz.question || quiz.prompt}
                  </div>
                  {quiz.hint && <div className="text-xs text-slate-400">Hint: {quiz.hint}</div>}
                  {quiz.options && quiz.options.length > 0 && (
                    <ul className="grid grid-cols-1 gap-1.5 sm:grid-cols-2">
                      {quiz.options.map((opt, idx) => (
                        <li
                          key={`${idx}-${opt}`}
                          className="rounded border border-white/10 bg-[#121722] px-3 py-2 text-xs text-slate-200"
                        >
                          <span className="mr-2 font-mono text-indigo-400">
                            {["A", "B", "C", "D"][idx] ?? idx + 1}.
                          </span>
                          {opt}
                        </li>
                      ))}
                    </ul>
                  )}
                  {normalizeQuizScores(quiz.scores).length > 0 && (
                    <div className="flex flex-wrap gap-2 pt-1 text-[11px] text-slate-300">
                      {normalizeQuizScores(quiz.scores).slice(0, 5).map((entry) => (
                        <span
                          key={entry.name}
                          className="rounded border border-white/10 bg-[#121722] px-2 py-1"
                        >
                          {entry.name}: <span className="font-mono text-indigo-300">{entry.score}</span>
                        </span>
                      ))}
                    </div>
                  )}
                  <p className="text-[11px] text-slate-400">
                    Submit your answer using the A / B / C / D buttons in Discord chat.
                  </p>
                </div>
              )}
            </div>
          )}

          {activeTab === "room" && (
            <div className="space-y-4">
              <div>
                <div className="mb-2 text-[11px] font-medium uppercase tracking-wider text-slate-400">
                  {dict.activity.voiceListeners} ({playerState?.voiceChannel?.members.length ?? 0})
                </div>
                <div className="flex flex-wrap gap-2">
                  {(playerState?.voiceChannel?.members ?? []).map((m) => (
                    <div
                      key={m.id}
                      className="inline-flex items-center gap-2 rounded border border-white/10 bg-[#0D111A] px-2.5 py-1.5 text-xs text-slate-200"
                    >
                      {m.avatarUrl && (
                        // eslint-disable-next-line @next/next/no-img-element
                        <img
                          src={m.avatarUrl}
                          alt={m.name}
                          className="h-5 w-5 rounded object-cover"
                        />
                      )}
                      <span>{m.name}</span>
                      {m.deaf && <span className="font-mono text-[10px] text-amber-400">DEAF</span>}
                    </div>
                  ))}
                </div>
              </div>

              {canControl && (
                <div>
                  <div className="mb-2 text-[11px] font-medium uppercase tracking-wider text-slate-400">
                    {dict.activity.quickFilters}
                  </div>
                  <div className="flex flex-wrap gap-1.5">
                    {BUILTIN_PRESETS.map((p) => (
                      <button
                        key={p.key}
                        type="button"
                        disabled={busy}
                        onClick={() =>
                          void postAction(`/guilds/${selectedGuildId}/player/filter`, {
                            preset: p.key,
                          })
                        }
                        className={`h-8 rounded border px-2.5 text-xs cursor-pointer ${
                          playerState?.filterProfile.key === p.key
                            ? "border-indigo-400 bg-indigo-500/20 text-indigo-100"
                            : "border-white/10 bg-[#0D111A] text-slate-300"
                        }`}
                      >
                        {p.label}
                      </button>
                    ))}
                  </div>
                </div>
              )}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
