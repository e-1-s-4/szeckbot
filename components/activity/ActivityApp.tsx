"use client";

import Link from "next/link";
import React, { useCallback, useEffect, useMemo, useRef, useState, useSyncExternalStore } from "react";
import {
  ArrowDown,
  ArrowUp,
  ArrowUpDown,
  Bot,
  ChevronDown,
  ChevronUp,
  Disc3,
  GripVertical,
  Headphones,
  Heart,
  ListMusic,
  Maximize2,
  Mic2,
  Pause,
  Pencil,
  Play,
  Plus,
  Radio,
  Repeat,
  Repeat1,
  Search,
  Shuffle,
  SkipBack,
  SkipForward,
  SlidersHorizontal,
  Sparkles,
  Square,
  ThumbsDown,
  ThumbsUp,
  Timer,
  Trash2,
  Trophy,
  Undo2,
  Users,
  Volume2,
  VolumeX,
  X,
} from "lucide-react";
import { DislikesManagerModal } from "@/components/dashboard/DislikesManagerModal";
import { KaraokeStageModal } from "@/components/dashboard/KaraokeStageModal";
import { PlaylistEditorModal } from "@/components/dashboard/PlaylistEditorModal";
import {
  ApiClientOptions,
  DislikeResponse,
  FavoriteItem,
  GuildSummary,
  LyricsPayload,
  PlayerStatePayload,
  PlaylistItem,
  QueueBulkResponse,
  QueueVoteResponse,
  QuizLeaderboardEntry,
  QuizSnapshotResponse,
  QuizStatePayload,
  RadioStationItem,
  SmartDjResponse,
  TrackItem,
  apiRequest,
  clampLyricOffset,
  findActiveLyricIndex,
  formatDuration,
  readStoredLyricOffset,
  resolveEffectiveSpeed,
  resolveWebSocketUrl,
  writeStoredLyricOffset,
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
type VisualizerMode = "spectrum" | "wave" | "orb";

const getServerLocale = (): UiLocale => "en";

const SMART_DJ_MOODS = [
  "Chill Lo-Fi",
  "Late-Night Synthwave",
  "High-Energy Workout",
  "Focus Instrumental",
  "Indie Sunset",
  "Party Hits",
] as const;

interface FloatingBurst {
  id: number;
  emoji: string;
  user: string;
  leftPct: number;
}

interface CustomDspDraft {
  speed: number;
  pitch: number;
  bass: number;
  treble: number;
  stereoWidth: number;
  loudnorm: boolean;
  vocalBoost: boolean;
  compressor: boolean;
  echo: boolean;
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

function ProxiedArtworkImage({
  src,
  alt,
  apiOpts,
  className,
  fallback,
}: {
  src: string | null | undefined;
  alt: string;
  apiOpts: ApiClientOptions;
  className: string;
  fallback: React.ReactNode;
}) {
  const [state, setState] = useState<{
    key: string;
    url: string | null;
    failed: boolean;
  }>({ key: "", url: null, failed: false });

  const isLocalOrBlob =
    typeof src === "string" &&
    ((src.startsWith("/") && !src.startsWith("//")) || src.startsWith("blob:"));
  const isSafeExternalHttp =
    typeof src === "string" &&
    (src.startsWith("https://") || src.startsWith("http://"));
  const base = (apiOpts.apiBase || "/api/bot").replace(/\/$/, "");
  const requestKey = `${base}|${apiOpts.bearerToken || ""}|${src || ""}`;

  useEffect(() => {
    if (!src || isLocalOrBlob || !isSafeExternalHttp) {
      return;
    }

    let cancelled = false;
    let objectUrl: string | null = null;
    const controller = new AbortController();
    const headers: Record<string, string> = {};
    if (apiOpts.bearerToken) {
      headers.Authorization = `Bearer ${apiOpts.bearerToken}`;
    }

    void fetch(`${base}/artwork?url=${encodeURIComponent(src)}`, {
      method: "GET",
      headers,
      credentials: "include",
      signal: controller.signal,
    })
      .then(async (res) => {
        if (!res.ok) {
          throw new Error(`HTTP ${res.status}`);
        }
        const blob = await res.blob();
        const mime = blob.type.toLowerCase();
        if (!mime.startsWith("image/") || mime.includes("svg")) {
          throw new Error("Unsupported image type");
        }
        if (cancelled) {
          return;
        }
        objectUrl = URL.createObjectURL(blob);
        setState({ key: requestKey, url: objectUrl, failed: false });
      })
      .catch(() => {
        if (!cancelled) {
          setState({ key: requestKey, url: null, failed: true });
        }
      });

    return () => {
      cancelled = true;
      controller.abort();
      if (objectUrl) {
        URL.revokeObjectURL(objectUrl);
      }
    };
  }, [src, isLocalOrBlob, isSafeExternalHttp, base, requestKey, apiOpts.bearerToken]);

  const activeSrc = !src
    ? null
    : isLocalOrBlob
      ? src
      : isSafeExternalHttp && state.key === requestKey && !state.failed
        ? state.url
        : null;

  if (!activeSrc || (state.key === requestKey && state.failed)) {
    return <>{fallback}</>;
  }

  return (
    // eslint-disable-next-line @next/next/no-img-element
    <img
      src={activeSrc}
      alt={alt}
      referrerPolicy="no-referrer"
      onError={() => setState({ key: requestKey, url: null, failed: true })}
      className={className}
    />
  );
}

const REACTION_EMOJIS = ["🔥", "🎵", "👏", "💜"] as const;

export function ActivityApp() {
  const locale = useSyncExternalStore(subscribeUiLocale, readStoredUiLocale, getServerLocale);
  const [boot, setBoot] = useState<ActivityBootstrapResult | null>(null);
  const [booting, setBooting] = useState(true);
  const [guilds, setGuilds] = useState<GuildSummary[]>([]);
  const [selectedGuildId, setSelectedGuildId] = useState<string | null>(null);
  const [selectedBotIndex, setSelectedBotIndex] = useState<number>(0);
  const [selectedVoiceChannelId, setSelectedVoiceChannelId] = useState<string>("");
  const [playerState, setPlayerState] = useState<PlayerStatePayload | null>(null);
  const [wsConnected, setWsConnected] = useState(false);

  const [activeTab, setActiveTab] = useState<ActivityTab>("queue");
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [searchQuery, setSearchQuery] = useState("");
  const [searchSource, setSearchSource] = useState<"youtube" | "soundcloud" | "bandcamp" | "radio">(
    "youtube",
  );
  const [searchResults, setSearchResults] = useState<TrackItem[]>([]);
  const [playlistInfo, setPlaylistInfo] = useState<{
    title: string;
    count: number;
    url: string;
    truncated: boolean;
  } | null>(null);
  const [searching, setSearching] = useState(false);
  const [radioStations, setRadioStations] = useState<RadioStationItem[]>([]);
  const [showRadioPicker, setShowRadioPicker] = useState(false);
  const [djPrompt, setDjPrompt] = useState("");
  const [djApplyFilter, setDjApplyFilter] = useState(false);
  const [dragFromPos, setDragFromPos] = useState<number | null>(null);
  const [dragOverPos, setDragOverPos] = useState<number | null>(null);
  const [queueFilter, setQueueFilter] = useState("");
  const [confirmClear, setConfirmClear] = useState(false);

  // Synced position clock + interactive seek/volume drafts
  const syncAnchorRef = useRef<{ pos: number; atMs: number; speed: number }>({
    pos: 0,
    atMs: 0,
    speed: 1,
  });
  const [displayPosition, setDisplayPosition] = useState(0);
  const [seekDraft, setSeekDraft] = useState<number | null>(null);
  const isSeekingRef = useRef(false);
  const [volumeDraft, setVolumeDraft] = useState<number | null>(null);
  const lastNonZeroVolumeRef = useRef(80);

  // Synced browser <audio> listen-along (ONLY for browserPlayable open tracks)
  const [listenAlongEnabled, setListenAlongEnabled] = useState(false);
  const audioRef = useRef<HTMLAudioElement | null>(null);
  const audioCtxRef = useRef<AudioContext | null>(null);
  const analyserRef = useRef<AnalyserNode | null>(null);
  const mediaSrcNodeRef = useRef<{ el: HTMLAudioElement; node: MediaElementAudioSourceNode } | null>(null);
  const fftBinsRef = useRef<Uint8Array<ArrayBuffer> | null>(null);
  const [vizMode, setVizMode] = useState<VisualizerMode>(() => {
    if (typeof window === "undefined") {
      return "spectrum";
    }
    try {
      const saved = window.localStorage.getItem("szeckbot:viz-mode");
      if (saved === "spectrum" || saved === "wave" || saved === "orb") {
        return saved;
      }
    } catch {
      // ignore storage errors
    }
    return "spectrum";
  });
  const vizBarsRef = useRef<Float32Array>(new Float32Array(56));
  const vizPeaksRef = useRef<Float32Array>(new Float32Array(56));
  const vizPeakHoldRef = useRef<Float32Array>(new Float32Array(56));

  // Lyrics & Karaoke
  const [lyrics, setLyrics] = useState<LyricsPayload | null>(null);
  const [lyricsTrackUrl, setLyricsTrackUrl] = useState("");
  const [karaokeOpen, setKaraokeOpen] = useState(false);
  const [lyricOffsetMap, setLyricOffsetMap] = useState<Record<string, number>>({});
  const [dislikedUrls, setDislikedUrls] = useState<Record<string, boolean>>({});
  const [dislikesModalOpen, setDislikesModalOpen] = useState(false);
  const [editingPlaylistName, setEditingPlaylistName] = useState<string | null>(null);
  const [cloneShareCode, setCloneShareCode] = useState("");
  const [libraryTick, setLibraryTick] = useState(0);
  const [queueChip, setQueueChip] = useState<"all" | "mine" | "autoplay" | "upvoted">("all");
  const [selectedPositions, setSelectedPositions] = useState<number[]>([]);
  const activeLyricRef = useRef<HTMLButtonElement | null>(null);

  // Library (Playlists & Favorites)
  const [showLibrary, setShowLibrary] = useState(false);
  const [playlists, setPlaylists] = useState<PlaylistItem[]>([]);
  const [favorites, setFavorites] = useState<FavoriteItem[]>([]);
  const [favoriteUrls, setFavoriteUrls] = useState<Set<string>>(() => new Set());
  const [brokenAvatars, setBrokenAvatars] = useState<Set<string>>(() => new Set());

  // Reactions & Trivia
  const [bursts, setBursts] = useState<FloatingBurst[]>([]);
  const burstSeqRef = useRef(0);
  const [quiz, setQuiz] = useState<QuizStatePayload>({ active: false });
  const [quizLeaderboard, setQuizLeaderboard] = useState<QuizLeaderboardEntry[]>([]);
  const [quizRounds, setQuizRounds] = useState<number>(5);
  const [quizNowMs, setQuizNowMs] = useState<number>(() => Date.now());
  const [answeredRound, setAnsweredRound] = useState<number | null>(null);
  const [selectedOptionIdx, setSelectedOptionIdx] = useState<number | null>(null);
  const [quizFeedback, setQuizFeedback] = useState<string | null>(null);
  const lastQuizRoundRef = useRef<number | undefined>(undefined);

  // Custom DSP controls in Room & Filters
  const [dspDraft, setDspDraft] = useState<CustomDspDraft>({
    speed: 1,
    pitch: 1,
    bass: 0,
    treble: 0,
    stereoWidth: 1,
    loudnorm: false,
    vocalBoost: false,
    compressor: false,
    echo: false,
  });

  // Visualizer canvas & socket ref
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const wsRef = useRef<WebSocket | null>(null);
  const lastSeqRef = useRef<number>(0);
  const audioLevelRef = useRef<{ rms: number; peak: number; live: boolean }>({
    rms: 0,
    peak: 0,
    live: false,
  });

  const apiOpts: ApiClientOptions = useMemo(
    () => ({
      apiBase: boot?.apiBase || "/api/bot",
      bearerToken: boot?.bearerToken ?? null,
      csrfToken: boot?.csrfToken ?? null,
    }),
    [boot?.apiBase, boot?.bearerToken, boot?.csrfToken],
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
    const isPlaying = next.state === "playing";
    const lvl = next.audioLevel;
    const hasLiveTelemetry = Boolean(
      lvl &&
        typeof lvl.rms === "number" &&
        typeof lvl.peak === "number" &&
        (next.activeBackend === "ffmpeg" || lvl.rms > 0 || lvl.peak > 0),
    );
    audioLevelRef.current = isPlaying && lvl
      ? {
          rms: Math.max(0, Math.min(1, lvl.rms)),
          peak: Math.max(0, Math.min(1, lvl.peak)),
          live: hasLiveTelemetry,
        }
      : { rms: 0, peak: 0, live: hasLiveTelemetry };
    if (!isSeekingRef.current) {
      setDisplayPosition(pos);
    }
    if (next.filterProfile) {
      setDspDraft({
        speed: next.filterProfile.speed,
        pitch: next.filterProfile.pitch,
        bass: next.filterProfile.bass,
        treble: next.filterProfile.treble,
        stereoWidth: next.filterProfile.stereoWidth,
        loudnorm: next.filterProfile.loudnorm,
        vocalBoost: next.filterProfile.vocalBoost,
        compressor: next.filterProfile.compressor,
        echo: next.filterProfile.echo,
      });
    }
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

  const fetchQuizSnapshot = useCallback(async () => {
    if (!boot || boot.mode === "unconfigured" || !selectedGuildId) {
      return;
    }
    try {
      const res = await apiRequest<QuizSnapshotResponse>(
        `/guilds/${selectedGuildId}/quiz`,
        { method: "GET" },
        apiOpts,
      );
      setQuiz(res.quiz ?? { active: false });
      setQuizLeaderboard(res.leaderboard ?? []);
    } catch {
      // ignore transient quiz load failure
    }
  }, [boot, selectedGuildId, apiOpts]);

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
          setSelectedVoiceChannelId(preferred?.voiceChannels?.[0]?.id ?? "");
          apiRequest<{ favorites: FavoriteItem[] }>(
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
                const favs = favRes.favorites ?? [];
                setFavorites(favs);
                setFavoriteUrls(new Set(favs.map((f) => f.url)));
              }
            })
            .catch(() => {
              // ignore transient favorites load failure
            });
          apiRequest<{ stations: RadioStationItem[] }>(
            "/radio/stations",
            { method: "GET" },
            {
              apiBase: res.apiBase,
              bearerToken: res.bearerToken,
              csrfToken: res.csrfToken,
            },
          )
            .then((stRes) => {
              if (active) {
                setRadioStations(stRes.stations ?? []);
              }
            })
            .catch(() => {
              // ignore transient radio station load failure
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
    lastSeqRef.current = 0;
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

  // Smooth 250ms playback clock
  useEffect(() => {
    if (playbackState !== "playing") {
      return;
    }
    const id = window.setInterval(() => {
      if (isSeekingRef.current) {
        return;
      }
      const anchor = syncAnchorRef.current;
      const raw = anchor.pos + ((Date.now() - anchor.atMs) / 1000) * anchor.speed;
      const clamped =
        trackDuration > 0 ? Math.min(trackDuration, Math.max(0, raw)) : Math.max(0, raw);
      setDisplayPosition(clamped);
    }, 250);
    return () => window.clearInterval(id);
  }, [playbackState, trackDuration]);

  // Quiz countdown ticker when Trivia tab is open and round is active
  useEffect(() => {
    if (activeTab !== "trivia" || !quiz.active || quiz.phase !== "question") {
      return;
    }
    const immediate = window.setTimeout(() => setQuizNowMs(Date.now()), 0);
    const id = window.setInterval(() => setQuizNowMs(Date.now()), 250);
    return () => {
      window.clearTimeout(immediate);
      window.clearInterval(id);
    };
  }, [activeTab, quiz.active, quiz.phase, quiz.round]);

  // Load quiz snapshot when Trivia tab opens
  useEffect(() => {
    if (activeTab !== "trivia" || !boot || boot.mode === "unconfigured" || !selectedGuildId) {
      return;
    }
    let active = true;
    apiRequest<QuizSnapshotResponse>(
      `/guilds/${selectedGuildId}/quiz`,
      { method: "GET" },
      apiOpts,
    )
      .then((res) => {
        if (active) {
          setQuiz(res.quiz ?? { active: false });
          setQuizLeaderboard(res.leaderboard ?? []);
        }
      })
      .catch(() => {
        // ignore transient quiz load failure
      });
    return () => {
      active = false;
    };
  }, [activeTab, boot, selectedGuildId, apiOpts]);

  // Load library when Library drawer opens
  useEffect(() => {
    if (
      activeTab !== "queue" ||
      !showLibrary ||
      !boot ||
      boot.mode === "unconfigured" ||
      !selectedGuildId
    ) {
      return;
    }
    let active = true;
    Promise.all([
      apiRequest<{ playlists: PlaylistItem[] }>(
        `/guilds/${selectedGuildId}/playlists`,
        { method: "GET" },
        apiOpts,
      ),
      apiRequest<{ favorites: FavoriteItem[] }>("/favorites", { method: "GET" }, apiOpts),
    ])
      .then(([plRes, favRes]) => {
        if (!active) {
          return;
        }
        setPlaylists(plRes.playlists ?? []);
        const favs = favRes.favorites ?? [];
        setFavorites(favs);
        setFavoriteUrls(new Set(favs.map((f) => f.url)));
      })
      .catch(() => {
        // ignore transient failure
      });
    return () => {
      active = false;
    };
  }, [activeTab, showLibrary, boot, selectedGuildId, apiOpts, libraryTick]);

  // WebSocket live subscription
  useEffect(() => {
    if (!boot || boot.mode === "unconfigured" || !selectedGuildId) {
      return;
    }
    let cancelled = false;
    let attempt = 0;
    let timer: number | null = null;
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
              const merged =
                nextState.seq === undefined && typeof msg.seq === "number"
                  ? { ...nextState, seq: msg.seq }
                  : nextState;
              applyPlayerState(merged, true);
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
            const incomingQuiz: QuizStatePayload = msg.quiz
              ? {
                  ...msg.quiz,
                  question: msg.quiz.question ?? msg.quiz.prompt ?? null,
                }
              : {
                  active: Boolean(msg.prompt || msg.question),
                  round: msg.round,
                  totalRounds: msg.totalRounds,
                  question: msg.question ?? msg.prompt ?? null,
                  options: msg.options ?? [],
                  scores: msg.scores,
                  lastWinner: msg.lastWinner ?? null,
                };
            if (lastQuizRoundRef.current !== incomingQuiz.round) {
              lastQuizRoundRef.current = incomingQuiz.round;
              setSelectedOptionIdx(null);
              setQuizFeedback(null);
              setAnsweredRound(null);
            }
            setQuiz(incomingQuiz);
            if (incomingQuiz.phase === "finished") {
              void fetchQuizSnapshot();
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
      clearPing();
      if (timer !== null) {
        window.clearTimeout(timer);
      }
      window.clearInterval(pollTimer);
      wsRef.current?.close();
      wsRef.current = null;
    };
  }, [boot, selectedGuildId, selectedBotIndex, applyPlayerState, fetchPlayerState, fetchQuizSnapshot]);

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

  const lyricOffset = currentTrackUrl
    ? (lyricOffsetMap[currentTrackUrl] ?? readStoredLyricOffset(currentTrackUrl))
    : 0;

  const activeLyricIndex = useMemo(
    () => findActiveLyricIndex(lyrics?.syncedLines, displayPosition, lyricOffset),
    [lyrics, displayPosition, lyricOffset],
  );

  const adjustLyricOffset = useCallback(
    (delta: number) => {
      if (!currentTrackUrl) {
        return;
      }
      setLyricOffsetMap((prev) => {
        const base = prev[currentTrackUrl] ?? readStoredLyricOffset(currentTrackUrl);
        const next = clampLyricOffset(base + delta);
        writeStoredLyricOffset(currentTrackUrl, next);
        return { ...prev, [currentTrackUrl]: next };
      });
    },
    [currentTrackUrl],
  );

  const resetLyricOffset = useCallback(() => {
    if (!currentTrackUrl) {
      return;
    }
    writeStoredLyricOffset(currentTrackUrl, 0);
    setLyricOffsetMap((prev) => ({ ...prev, [currentTrackUrl]: 0 }));
  }, [currentTrackUrl]);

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

  // Play/pause effect + lazy Web Audio AnalyserNode attachment for true FFT spectrum
  useEffect(() => {
    const el = audioRef.current;
    if (!el || !streamSrc) {
      return;
    }
    if (playbackState === "playing") {
      try {
        const AudioCtx =
          window.AudioContext ||
          (window as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext;
        if (AudioCtx) {
          let ctx = audioCtxRef.current;
          if (!ctx || ctx.state === "closed") {
            ctx = new AudioCtx();
            audioCtxRef.current = ctx;
            const analyser = ctx.createAnalyser();
            analyser.fftSize = 128;
            analyser.smoothingTimeConstant = 0.78;
            analyserRef.current = analyser;
            fftBinsRef.current = new Uint8Array(new ArrayBuffer(analyser.frequencyBinCount));
            analyser.connect(ctx.destination);
          }
          const analyser = analyserRef.current;
          if (analyser && mediaSrcNodeRef.current?.el !== el) {
            mediaSrcNodeRef.current?.node.disconnect();
            const srcNode = ctx.createMediaElementSource(el);
            srcNode.connect(analyser);
            mediaSrcNodeRef.current = { el, node: srcNode };
          }
          if (ctx.state === "suspended") {
            void ctx.resume().catch(() => {
              // Autoplay policy will resume on next user gesture
            });
          }
        }
      } catch {
        // Unsupported Web Audio / CORS restriction: fall back to backend RMS/peak envelope
      }
      el.play().catch(() => {
        // Browser autoplay blocked until user gesture
      });
    } else {
      el.pause();
    }
  }, [streamSrc, playbackState]);

  useEffect(() => {
    return () => {
      try {
        mediaSrcNodeRef.current?.node.disconnect();
        mediaSrcNodeRef.current = null;
        if (audioCtxRef.current && audioCtxRef.current.state !== "closed") {
          void audioCtxRef.current.close();
        }
      } catch {
        // Ignore teardown errors
      }
    };
  }, []);

  // Drift check only fires when authoritative server state updates
  const serverTimeMs = playerState?.serverTimeMs ?? 0;
  useEffect(() => {
    const el = audioRef.current;
    if (!el || !streamSrc || currentIsLive || playbackState !== "playing") {
      return;
    }
    if (el.readyState >= 1 && Number.isFinite(el.currentTime)) {
      const anchor = syncAnchorRef.current;
      const expected = anchor.pos + ((Date.now() - anchor.atMs) / 1000) * anchor.speed;
      if (Math.abs(el.currentTime - expected) > 2.0) {
        el.currentTime = Math.max(0, expected);
      }
    }
  }, [streamSrc, playbackState, currentIsLive, serverTimeMs]);

  // HiDPI multi-mode HTML5 Canvas visualizer driven by Web Audio FFT, live PCM levels, or beat-synced harmonics
  const effectiveSpeed = playerState ? resolveEffectiveSpeed(playerState) : 1;
  const bassBoost = playerState?.filterProfile?.bass ?? 0;
  const activeFilterKey = playerState?.filterProfile?.key ?? "off";
  const activeBackendName = playerState?.activeBackend ?? "ffmpeg";
  const handleVizModeChange = useCallback((mode: VisualizerMode) => {
    setVizMode(mode);
    try {
      window.localStorage.setItem("szeckbot:viz-mode", mode);
    } catch {
      // ignore storage errors
    }
  }, []);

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

    const palette = currentIsLive
      ? { a: "#FB7185", b: "#F43F5E", c: "#FBBF24", glow: "rgba(244, 63, 94, 0.35)" }
      : activeFilterKey === "lofi" || activeFilterKey === "soft" || activeFilterKey === "jazz"
        ? { a: "#34D399", b: "#22D3EE", c: "#818CF8", glow: "rgba(34, 211, 238, 0.30)" }
        : activeFilterKey === "nightcore" ||
            activeFilterKey === "party" ||
            activeFilterKey === "bassboost" ||
            activeFilterKey === "bassboost_high" ||
            activeFilterKey === "electronic"
          ? { a: "#C084FC", b: "#6366F1", c: "#38BDF8", glow: "rgba(168, 85, 247, 0.36)" }
          : { a: "#818CF8", b: "#6366F1", c: "#22D3EE", glow: "rgba(99, 102, 241, 0.32)" };

    const syncCanvasSize = () => {
      const rect = canvas.getBoundingClientRect();
      const dpr = Math.min(2.5, window.devicePixelRatio || 1);
      const cssW = Math.max(200, Math.round(rect.width || 680));
      const cssH = Math.max(76, Math.round(rect.height || 104));
      const targetW = Math.round(cssW * dpr);
      const targetH = Math.round(cssH * dpr);
      if (canvas.width !== targetW || canvas.height !== targetH) {
        canvas.width = targetW;
        canvas.height = targetH;
      }
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      return { w: cssW, h: cssH };
    };

    let dims = syncCanvasSize();
    let ro: ResizeObserver | null = null;
    if (typeof ResizeObserver !== "undefined") {
      ro = new ResizeObserver(() => {
        dims = syncCanvasSize();
      });
      ro.observe(canvas);
    }

    const barCount = 48;
    const smoothBars = vizBarsRef.current;
    const peakCaps = vizPeaksRef.current;
    const peakHold = vizPeakHoldRef.current;

    let rafId = 0;
    let phase = 0;
    let smoothRms = 0;
    let smoothPeak = 0;
    let lastTime = performance.now();

    const drawRoundRect = (x: number, y: number, w: number, h: number, r: number) => {
      const radius = Math.min(r, w / 2, h / 2);
      ctx.beginPath();
      ctx.moveTo(x + radius, y);
      ctx.lineTo(x + w - radius, y);
      ctx.quadraticCurveTo(x + w, y, x + w, y + radius);
      ctx.lineTo(x + w, y + h - radius);
      ctx.quadraticCurveTo(x + w, y + h, x + w - radius, y + h);
      ctx.lineTo(x + radius, y + h);
      ctx.quadraticCurveTo(x, y + h, x, y + h - radius);
      ctx.lineTo(x, y + radius);
      ctx.quadraticCurveTo(x, y, x + radius, y);
      ctx.closePath();
    };

    const drawFrame = (now: number) => {
      const dt = Math.min(0.05, Math.max(0.008, (now - lastTime) / 1000));
      lastTime = now;
      const { w, h } = dims;
      ctx.clearRect(0, 0, w, h);

      const isPlaying = playbackState === "playing";
      const liveLevel = audioLevelRef.current;

      if (isPlaying && liveLevel.live) {
        const targetRms = liveLevel.rms;
        const targetPeak = liveLevel.peak;
        smoothRms += (targetRms - smoothRms) * (targetRms > smoothRms ? 0.38 : 0.14);
        smoothPeak += (targetPeak - smoothPeak) * (targetPeak > smoothPeak ? 0.45 : 0.12);
      } else {
        smoothRms *= 0.9;
        smoothPeak *= 0.9;
      }

      if (!reducedMotion) {
        phase += dt * (isPlaying ? 3.2 * effectiveSpeed : 0.75);
      }

      const analyser = analyserRef.current;
      const fftBins = fftBinsRef.current;
      let useFft = false;
      if (isPlaying && streamSrc && analyser && fftBins && audioCtxRef.current?.state === "running") {
        analyser.getByteFrequencyData(fftBins);
        let energySum = 0;
        for (let k = 0; k < fftBins.length; k += 1) {
          energySum += fftBins[k];
        }
        useFft = energySum > 32;
      }

      // Compute smooth per-band energy in [0..1]
      const kickPulse = isPlaying
        ? Math.pow(Math.max(0, Math.sin(phase * 1.65)), 6) * (0.28 + Math.max(0, bassBoost) * 0.025)
        : 0;
      const liveDrive = liveLevel.live
        ? Math.min(1.35, Math.max(0.18, smoothRms * 2.15 + smoothPeak * 0.48))
        : 1.0;

      for (let i = 0; i < barCount; i += 1) {
        const t = i / (barCount - 1);
        let target: number;
        if (useFft && fftBins) {
          // Logarithmic bin spacing so bass, mids, and sparkling highs stay balanced
          const maxBin = Math.max(1, Math.floor(fftBins.length * 0.82));
          const lo = Math.floor(Math.pow(i / barCount, 1.45) * maxBin);
          const hi = Math.max(lo + 1, Math.floor(Math.pow((i + 1) / barCount, 1.45) * maxBin));
          let sum = 0;
          let count = 0;
          for (let b = lo; b < Math.min(hi, fftBins.length); b += 1) {
            sum += fftBins[b];
            count += 1;
          }
          const avg = count > 0 ? sum / (count * 255) : 0;
          const bassTilt = t < 0.28 ? 1 + (0.28 - t) * (0.45 + Math.max(0, bassBoost) * 0.04) : 1 + t * 0.16;
          target = Math.min(0.98, Math.max(0.05, avg * bassTilt));
        } else if (isPlaying) {
          const bell = 1 - Math.abs(t - 0.5) * 1.15;
          const wave1 = Math.sin(phase * 1.35 + i * 0.34) * 0.5 + 0.5;
          const wave2 = Math.cos(phase * 0.82 - i * 0.22) * 0.5 + 0.5;
          const wave3 = Math.sin(phase * 2.1 + i * 0.67) * 0.5 + 0.5;
          const subWeight = t < 0.25 ? 1.18 + Math.max(0, bassBoost) * 0.03 : t > 0.78 ? 0.78 : 1.0;
          const raw =
            (0.16 + wave1 * 0.34 + wave2 * 0.24 + wave3 * 0.16 + (t < 0.32 ? kickPulse * 0.9 : kickPulse * 0.3)) *
            (0.58 + 0.52 * bell) *
            subWeight *
            liveDrive;
          target = Math.min(0.96, Math.max(0.07, raw));
        } else {
          // Calm ambient breathing line when paused/idle
          target = 0.06 + (Math.sin(phase * 0.9 + i * 0.28) * 0.5 + 0.5) * 0.05;
        }

        const prev = smoothBars[i] || 0;
        const rate = target > prev ? 0.36 : 0.14;
        smoothBars[i] = prev + (target - prev) * rate;

        if (smoothBars[i] >= (peakCaps[i] || 0)) {
          peakCaps[i] = smoothBars[i];
          peakHold[i] = 14;
        } else if ((peakHold[i] || 0) > 0) {
          peakHold[i] = (peakHold[i] || 0) - 1;
        } else {
          peakCaps[i] = Math.max(smoothBars[i], (peakCaps[i] || 0) - dt * 0.85);
        }
      }

      // Subtle horizon background grid line
      const avgEnergy = smoothBars.reduce((acc, v) => acc + v, 0) / barCount;
      const ambientGrad = ctx.createRadialGradient(w / 2, h * 0.72, 8, w / 2, h * 0.72, w * 0.55);
      ambientGrad.addColorStop(0, isPlaying ? palette.glow.replace(/[\d.]+\)$/, `${(0.12 + avgEnergy * 0.22).toFixed(2)})`) : "rgba(99, 102, 241, 0.05)");
      ambientGrad.addColorStop(1, "rgba(0, 0, 0, 0)");
      ctx.fillStyle = ambientGrad;
      ctx.fillRect(0, 0, w, h);

      if (vizMode === "spectrum") {
        const horizon = Math.round(h * 0.78);
        const gap = w >= 420 ? 3.5 : 2;
        const barW = Math.max(2.5, (w - gap * (barCount - 1)) / barCount);

        const barGrad = ctx.createLinearGradient(0, 6, 0, horizon);
        barGrad.addColorStop(0, palette.c);
        barGrad.addColorStop(0.45, palette.a);
        barGrad.addColorStop(1, palette.b);

        const reflGrad = ctx.createLinearGradient(0, horizon, 0, h);
        reflGrad.addColorStop(0, palette.b + "55");
        reflGrad.addColorStop(1, "rgba(0,0,0,0)");

        // Hairline baseline
        ctx.fillStyle = "rgba(148, 163, 184, 0.14)";
        ctx.fillRect(0, horizon, w, 1);

        for (let i = 0; i < barCount; i += 1) {
          const val = smoothBars[i] || 0;
          const peakVal = peakCaps[i] || val;
          const barH = Math.max(3, val * (horizon - 10));
          const x = i * (barW + gap);
          const y = horizon - barH;

          // Main rounded bar
          ctx.fillStyle = isPlaying ? barGrad : "rgba(148, 163, 184, 0.28)";
          drawRoundRect(x, y, barW, barH, Math.min(3, barW / 2));
          ctx.fill();

          // Soft mirror reflection below horizon
          if (isPlaying) {
            const reflH = Math.min(h - horizon - 2, barH * 0.34);
            ctx.fillStyle = reflGrad;
            drawRoundRect(x, horizon + 2, barW, reflH, 2);
            ctx.fill();

            // Glowing peak-hold cap
            const capY = Math.max(2, horizon - peakVal * (horizon - 10) - 3);
            ctx.fillStyle = peakVal > 0.72 ? "#F8FAFC" : palette.c;
            ctx.globalAlpha = Math.min(1, 0.45 + peakVal * 0.55);
            drawRoundRect(x, capY, barW, 2.2, 1.1);
            ctx.fill();
            ctx.globalAlpha = 1;
          }
        }
      } else if (vizMode === "wave") {
        const midY = h / 2;
        const ampMax = h * 0.43;

        const strokeGrad = ctx.createLinearGradient(0, 0, w, 0);
        strokeGrad.addColorStop(0, palette.b);
        strokeGrad.addColorStop(0.5, palette.c);
        strokeGrad.addColorStop(1, palette.a);

        // Filled symmetrical harmonic ribbon
        ctx.beginPath();
        for (let i = 0; i < barCount; i += 1) {
          const x = (i / (barCount - 1)) * w;
          const val = smoothBars[i] || 0;
          const mod = Math.sin(phase * 1.4 + i * 0.4) * 0.12;
          const y = midY - Math.max(2, (val + mod * (isPlaying ? 0.5 : 0)) * ampMax);
          if (i === 0) ctx.moveTo(x, y);
          else {
            const prevX = ((i - 1) / (barCount - 1)) * w;
            ctx.quadraticCurveTo(prevX, midY - (smoothBars[i - 1] || 0) * ampMax, (prevX + x) / 2, (y + midY - (smoothBars[i - 1] || 0) * ampMax) / 2);
          }
        }
        for (let i = barCount - 1; i >= 0; i -= 1) {
          const x = (i / (barCount - 1)) * w;
          const val = smoothBars[i] || 0;
          const mod = Math.cos(phase * 1.15 - i * 0.35) * 0.1;
          const y = midY + Math.max(2, (val + mod * (isPlaying ? 0.45 : 0)) * ampMax);
          ctx.lineTo(x, y);
        }
        ctx.closePath();

        const ribbonFill = ctx.createLinearGradient(0, midY - ampMax, 0, midY + ampMax);
        ribbonFill.addColorStop(0, palette.c + "42");
        ribbonFill.addColorStop(0.5, palette.b + "22");
        ribbonFill.addColorStop(1, palette.a + "42");
        ctx.fillStyle = isPlaying ? ribbonFill : "rgba(148, 163, 184, 0.12)";
        ctx.fill();

        // Crisp luminous center waveform line
        ctx.beginPath();
        for (let i = 0; i <= 96; i += 1) {
          const t = i / 96;
          const x = t * w;
          const idx = t * (barCount - 1);
          const i0 = Math.floor(idx);
          const i1 = Math.min(barCount - 1, i0 + 1);
          const frac = idx - i0;
          const env = (smoothBars[i0] || 0) * (1 - frac) + (smoothBars[i1] || 0) * frac;
          const carrier = isPlaying
            ? Math.sin(t * Math.PI * 10 + phase * 2.4) * 0.7 + Math.sin(t * Math.PI * 19 - phase * 1.6) * 0.3
            : Math.sin(t * Math.PI * 4 + phase * 0.8) * 0.45;
          const y = midY + carrier * env * ampMax * 0.92;
          if (i === 0) ctx.moveTo(x, y);
          else ctx.lineTo(x, y);
        }
        ctx.strokeStyle = isPlaying ? strokeGrad : "rgba(148, 163, 184, 0.35)";
        ctx.lineWidth = isPlaying ? 2.1 : 1.3;
        ctx.shadowColor = isPlaying ? palette.glow : "transparent";
        ctx.shadowBlur = isPlaying ? 10 : 0;
        ctx.stroke();
        ctx.shadowBlur = 0;

        // Baseline
        ctx.fillStyle = "rgba(148, 163, 184, 0.14)";
        ctx.fillRect(0, midY, w, 1);
      } else {
        // Radial beat-reactive Orb halo mode
        const cx = w / 2;
        const cy = h / 2;
        const baseR = Math.min(w, h) * 0.23;
        const pulseR = baseR + (isPlaying ? avgEnergy * (Math.min(w, h) * 0.12) + kickPulse * 6 : 0);

        // Soft glowing core
        const coreGrad = ctx.createRadialGradient(cx, cy, 2, cx, cy, pulseR * 1.9);
        coreGrad.addColorStop(0, isPlaying ? palette.c + "66" : "rgba(148,163,184,0.16)");
        coreGrad.addColorStop(0.55, isPlaying ? palette.b + "28" : "rgba(148,163,184,0.06)");
        coreGrad.addColorStop(1, "rgba(0,0,0,0)");
        ctx.fillStyle = coreGrad;
        ctx.beginPath();
        ctx.arc(cx, cy, pulseR * 1.9, 0, Math.PI * 2);
        ctx.fill();

        // Radial frequency spokes
        const spokes = 44;
        for (let i = 0; i < spokes; i += 1) {
          const angle = (i / spokes) * Math.PI * 2 - Math.PI / 2 + (isPlaying && !reducedMotion ? phase * 0.08 : 0);
          const bin = Math.floor((Math.abs((i / spokes) * 2 - 1)) * (barCount - 1));
          const mag = smoothBars[bin] || 0;
          const r0 = pulseR + 3;
          const r1 = r0 + Math.max(2, mag * Math.min(w * 0.12, h * 0.34));
          ctx.beginPath();
          ctx.moveTo(cx + Math.cos(angle) * r0, cy + Math.sin(angle) * r0);
          ctx.lineTo(cx + Math.cos(angle) * r1, cy + Math.sin(angle) * r1);
          ctx.strokeStyle = isPlaying ? (i % 2 === 0 ? palette.c : palette.a) : "rgba(148, 163, 184, 0.25)";
          ctx.lineWidth = 2;
          ctx.lineCap = "round";
          ctx.stroke();
        }

        // Crisp inner ring
        ctx.beginPath();
        ctx.arc(cx, cy, pulseR, 0, Math.PI * 2);
        ctx.strokeStyle = isPlaying ? palette.c : "rgba(148, 163, 184, 0.32)";
        ctx.lineWidth = 1.6;
        ctx.stroke();

        // Side ambient meter wings so wide Activity cards feel balanced
        const sideW = Math.max(0, cx - pulseR - 46);
        if (sideW > 28) {
          const wingBars = 12;
          const wGap = 4;
          const wBarW = Math.max(2, Math.min(6, (sideW - wGap * (wingBars - 1)) / wingBars));
          for (let i = 0; i < wingBars; i += 1) {
            const val = smoothBars[i * 3] || 0;
            const wh = Math.max(2, val * (h * 0.56));
            const alpha = (1 - i / wingBars) * (isPlaying ? 0.55 : 0.2);
            ctx.fillStyle = palette.a;
            ctx.globalAlpha = alpha;
            const lx = cx - pulseR - 36 - i * (wBarW + wGap) - wBarW;
            const rx = cx + pulseR + 36 + i * (wBarW + wGap);
            drawRoundRect(lx, cy - wh / 2, wBarW, wh, 2);
            ctx.fill();
            drawRoundRect(rx, cy - wh / 2, wBarW, wh, 2);
            ctx.fill();
          }
          ctx.globalAlpha = 1;
        }
      }

      if (!reducedMotion) {
        rafId = window.requestAnimationFrame(drawFrame);
      }
    };

    rafId = window.requestAnimationFrame(drawFrame);
    return () => {
      if (rafId) {
        window.cancelAnimationFrame(rafId);
      }
      if (ro) {
        ro.disconnect();
      }
    };
  }, [playbackState, effectiveSpeed, bassBoost, streamSrc, vizMode, currentIsLive, activeFilterKey]);

  const hasActiveVoiceChannel = Boolean(playerState?.voiceChannel);

  const postAction = useCallback(
    async (
      subpath: string,
      body?: Record<string, unknown>,
      method: "POST" | "DELETE" = "POST",
    ) => {
      if (!selectedGuildId) {
        return;
      }
      setBusy(true);
      setNotice(null);
      try {
        const sep = subpath.includes("?") ? "&" : "?";
        const payloadBody =
          method !== "DELETE"
            ? {
                botIndex: selectedBotIndex,
                ...(selectedVoiceChannelId && !hasActiveVoiceChannel
                  ? { voiceChannelId: selectedVoiceChannelId }
                  : {}),
                ...(body || {}),
              }
            : undefined;
        const res = await apiRequest<{
          state?: PlayerStatePayload;
          message?: string;
          queuedCount?: number;
        }>(
          `${subpath}${sep}bot_index=${selectedBotIndex}`,
          {
            method,
            ...(payloadBody ? { body: JSON.stringify(payloadBody) } : {}),
          },
          apiOpts,
        );
        if (res.state) {
          applyPlayerState(res.state);
        } else if (typeof res.queuedCount === "number") {
          await fetchPlayerState();
        }
        if (res.message) {
          setNotice(res.message);
        } else if (typeof res.queuedCount === "number" && res.queuedCount > 0) {
          setNotice(`Queued ${res.queuedCount} track${res.queuedCount === 1 ? "" : "s"}.`);
        }
      } catch (err) {
        setNotice(err instanceof Error ? err.message : "Action failed.");
      } finally {
        setBusy(false);
      }
    },
    [
      selectedGuildId,
      selectedBotIndex,
      selectedVoiceChannelId,
      hasActiveVoiceChannel,
      apiOpts,
      applyPlayerState,
      fetchPlayerState,
    ],
  );

  // Global keyboard shortcuts (Space play/pause, ArrowLeft/ArrowRight ±10s, M mute)
  useEffect(() => {
    if (!boot || boot.mode === "unconfigured" || !selectedGuildId || !playerState?.permissions.canControl) {
      return;
    }
    const onKeyDown = (e: KeyboardEvent) => {
      const target = e.target as HTMLElement | null;
      if (
        target &&
        (target.tagName === "INPUT" ||
          target.tagName === "TEXTAREA" ||
          target.tagName === "SELECT" ||
          target.isContentEditable)
      ) {
        return;
      }
      if (e.metaKey || e.ctrlKey || e.altKey) {
        return;
      }
      if (e.code === "Space" && (playerState.state === "playing" || playerState.state === "paused")) {
        e.preventDefault();
        void postAction(
          `/guilds/${selectedGuildId}/player/${playerState.state === "playing" ? "pause" : "resume"}`,
        );
      } else if (
        e.code === "ArrowLeft" &&
        playerState.current &&
        !playerState.current.isLive &&
        playerState.current.duration
      ) {
        e.preventDefault();
        void postAction(`/guilds/${selectedGuildId}/player/seek`, {
          seconds: Math.max(0, Math.floor(displayPosition - 10)),
        });
      } else if (
        e.code === "ArrowRight" &&
        playerState.current &&
        !playerState.current.isLive &&
        playerState.current.duration
      ) {
        e.preventDefault();
        void postAction(`/guilds/${selectedGuildId}/player/seek`, {
          seconds: Math.min(playerState.current.duration, Math.floor(displayPosition + 10)),
        });
      } else if (e.key === "m" || e.key === "M") {
        e.preventDefault();
        const nextVol = playerState.volume === 0 ? lastNonZeroVolumeRef.current || 80 : 0;
        void postAction(`/guilds/${selectedGuildId}/player/volume`, { volume: nextVol });
      } else if (e.key === "f" || e.key === "F") {
        e.preventDefault();
        setActiveTab("lyrics");
        setKaraokeOpen((v) => !v);
      } else if ((e.key === "u" || e.key === "U") && playerState.canUndo) {
        e.preventDefault();
        void postAction(`/guilds/${selectedGuildId}/queue/undo`);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [boot, selectedGuildId, playerState, displayPosition, postAction]);

  const handleStartQuiz = async () => {
    if (!selectedGuildId) {
      return;
    }
    setBusy(true);
    setQuizFeedback(null);
    setSelectedOptionIdx(null);
    setAnsweredRound(null);
    try {
      const res = await apiRequest<{ ok: boolean; quiz: QuizStatePayload }>(
        `/guilds/${selectedGuildId}/quiz/start`,
        {
          method: "POST",
          body: JSON.stringify({ rounds: quizRounds }),
        },
        apiOpts,
      );
      if (res.quiz) {
        setQuiz(res.quiz);
      }
    } catch (err) {
      setNotice(err instanceof Error ? err.message : "Could not start Trivia.");
    } finally {
      setBusy(false);
    }
  };

  const handleAnswerQuiz = async (optionIndex: number) => {
    if (!selectedGuildId || !quiz.active || quiz.phase !== "question") {
      return;
    }
    setBusy(true);
    setSelectedOptionIdx(optionIndex);
    try {
      const res = await apiRequest<{
        ok: boolean;
        correct: boolean;
        pointsAwarded: number;
        totalPoints: number;
        correctAnswer: string;
        isFastest: boolean;
        quiz: QuizStatePayload;
      }>(
        `/guilds/${selectedGuildId}/quiz/answer`,
        {
          method: "POST",
          body: JSON.stringify({ optionIndex }),
        },
        apiOpts,
      );
      setAnsweredRound(quiz.round ?? 1);
      setQuizFeedback(
        res.correct
          ? `Correct! +${res.pointsAwarded} pts${res.isFastest ? " (Fastest!)" : ""}`
          : `Incorrect — Answer: ${res.correctAnswer}`,
      );
      if (res.quiz) {
        setQuiz(res.quiz);
      }
    } catch (err) {
      setQuizFeedback(err instanceof Error ? err.message : "Answer rejected.");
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
      const res = await apiRequest<{
        results: TrackItem[];
        playlist?: { title: string; url: string; count: number; truncated: boolean };
      }>(
        `/guilds/${selectedGuildId}/search?q=${encodeURIComponent(searchQuery.trim())}&source=${searchSource}`,
        { method: "GET" },
        apiOpts,
      );
      setSearchResults(res.results ?? []);
      setPlaylistInfo(res.playlist ?? null);
    } catch (err) {
      setSearchResults([]);
      setPlaylistInfo(null);
      setNotice(err instanceof Error ? err.message : "Search failed.");
    } finally {
      setSearching(false);
    }
  };

  const handlePlayQuery = async (queryOverride?: string, playNext = false) => {
    const query = (queryOverride ?? searchQuery).trim();
    if (!selectedGuildId || !query) {
      return;
    }
    await postAction(`/guilds/${selectedGuildId}/play`, { query, playNext });
  };

  const runSmartDj = async (rawPrompt: string) => {
    const prompt = rawPrompt.trim();
    if (!selectedGuildId || !prompt) {
      return;
    }
    setBusy(true);
    setNotice(null);
    try {
      const res = await apiRequest<SmartDjResponse>(
        `/guilds/${selectedGuildId}/dj?bot_index=${selectedBotIndex}`,
        {
          method: "POST",
          body: JSON.stringify({
            prompt,
            applyFilter: djApplyFilter,
            botIndex: selectedBotIndex,
            ...(selectedVoiceChannelId && !playerState?.voiceChannel
              ? { voiceChannelId: selectedVoiceChannelId }
              : {}),
          }),
        },
        apiOpts,
      );
      if (res.state) {
        applyPlayerState(res.state);
      } else {
        await fetchPlayerState();
      }
      setDjPrompt("");
      setNotice(
        `Smart DJ (${res.moodLabel}): queued ${res.queuedCount} track${res.queuedCount === 1 ? "" : "s"}.`,
      );
    } catch (err) {
      setNotice(err instanceof Error ? err.message : "Smart DJ failed.");
    } finally {
      setBusy(false);
    }
  };

  const handleSmartDj = async (e: React.FormEvent) => {
    e.preventDefault();
    await runSmartDj(djPrompt);
  };

  const handleQueueVote = async (position: number) => {
    if (!selectedGuildId) {
      return;
    }
    setBusy(true);
    setNotice(null);
    try {
      const res = await apiRequest<QueueVoteResponse>(
        `/guilds/${selectedGuildId}/queue/vote?bot_index=${selectedBotIndex}`,
        {
          method: "POST",
          body: JSON.stringify({ position, botIndex: selectedBotIndex }),
        },
        apiOpts,
      );
      if (res.state) {
        applyPlayerState(res.state);
      } else {
        await fetchPlayerState();
      }
      const movedNote = res.newPosition !== position ? ` (moved to #${res.newPosition})` : "";
      setNotice(
        res.upvoted
          ? `Upvoted '${res.title}'${movedNote}.`
          : `Removed upvote for '${res.title}'.`,
      );
    } catch (err) {
      setNotice(err instanceof Error ? err.message : "Could not vote on track.");
    } finally {
      setBusy(false);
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

  const handleToggleDislike = async () => {
    if (!selectedGuildId || !playerState?.current) {
      return;
    }
    const cur = playerState.current;
    const isCurrentlyDisliked = Boolean(dislikedUrls[cur.webpageUrl]);
    try {
      const res = await apiRequest<DislikeResponse>(
        `/guilds/${selectedGuildId}/player/dislike?bot_index=${selectedBotIndex}`,
        {
          method: "POST",
          body: JSON.stringify({
            undo: isCurrentlyDisliked,
            skip: false,
            botIndex: selectedBotIndex,
          }),
        },
        apiOpts,
      );
      setDislikedUrls((prev) => ({ ...prev, [cur.webpageUrl]: res.disliked }));
      if (res.state) {
        setPlayerState(res.state);
      }
      setNotice(
        res.disliked
          ? `Downweighted '${cur.title}' in autoplay`
          : `Removed dislike for '${cur.title}'`,
      );
    } catch (err) {
      setNotice(err instanceof Error ? err.message : "Dislike update failed.");
    }
  };

  const handleBulkQueueAction = async (action: "remove" | "move_top") => {
    if (!selectedGuildId || selectedPositions.length === 0) {
      return;
    }
    setBusy(true);
    try {
      const res = await apiRequest<QueueBulkResponse>(
        `/guilds/${selectedGuildId}/queue/bulk?bot_index=${selectedBotIndex}`,
        {
          method: "POST",
          body: JSON.stringify({
            action,
            positions: selectedPositions,
            botIndex: selectedBotIndex,
          }),
        },
        apiOpts,
      );
      setSelectedPositions([]);
      if (res.state) {
        setPlayerState(res.state);
      }
      setNotice(
        action === "remove"
          ? `Removed ${res.affected} selected track${res.affected === 1 ? "" : "s"}`
          : `Moved ${res.affected} track${res.affected === 1 ? "" : "s"} to top`,
      );
    } catch (err) {
      setNotice(err instanceof Error ? err.message : "Bulk queue action failed.");
    } finally {
      setBusy(false);
    }
  };

  const handleClonePlaylist = async (e: React.FormEvent) => {
    e.preventDefault();
    const code = cloneShareCode.trim().toUpperCase();
    if (!selectedGuildId || !code) {
      return;
    }
    setBusy(true);
    try {
      const res = await apiRequest<{ ok: boolean; playlist: PlaylistItem }>(
        `/guilds/${selectedGuildId}/playlists/clone`,
        { method: "POST", body: JSON.stringify({ shareCode: code }) },
        apiOpts,
      );
      setCloneShareCode("");
      setLibraryTick((n) => n + 1);
      setNotice(`Cloned playlist '${res.playlist.name}' to your library.`);
    } catch (err) {
      setNotice(err instanceof Error ? err.message : "Could not clone playlist.");
    } finally {
      setBusy(false);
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
  const shownPosition = seekDraft ?? displayPosition;
  const progressPct =
    duration > 0 && !current?.isLive
      ? Math.min(100, Math.max(0, (shownPosition / duration) * 100))
      : 0;
  const totalQueueSeconds = (playerState?.queue ?? []).reduce(
    (sum, item) => sum + (item.duration ?? 0),
    0,
  );
  const normalizedQueueFilter = queueFilter.trim().toLowerCase();
  const isQueueFiltered = Boolean(normalizedQueueFilter) || queueChip !== "all";
  const visibleQueue = (playerState?.queue ?? []).filter((item) => {
    if (queueChip === "mine" && item.requesterId !== boot?.userId) {
      return false;
    }
    if (queueChip === "autoplay" && !item.requesterName.toLowerCase().startsWith("autoplay")) {
      return false;
    }
    if (queueChip === "upvoted" && (item.upvotes ?? 0) <= 0) {
      return false;
    }
    if (!normalizedQueueFilter) {
      return true;
    }
    return (
      item.title.toLowerCase().includes(normalizedQueueFilter) ||
      item.artist.toLowerCase().includes(normalizedQueueFilter) ||
      item.requesterName.toLowerCase().includes(normalizedQueueFilter)
    );
  });
  const activeSelectedPositions = selectedPositions.filter(
    (p) => p >= 1 && p <= (playerState?.queue.length ?? 0),
  );
  const displayedVolume = volumeDraft ?? playerState?.volume ?? 80;
  const hasAnsweredCurrentRound =
    (quiz.round != null && answeredRound === quiz.round) ||
    Boolean(boot.userId && quiz.answeredUserIds?.includes(boot.userId));
  const quizSecondsLeft =
    quiz.active && quiz.phase === "question" && quiz.roundDeadlineMs
      ? Math.max(0, Math.ceil((quiz.roundDeadlineMs - quizNowMs) / 1000))
      : null;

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
              {playerState?.voiceChannel ? ` · #${playerState.voiceChannel.name}` : ""}
            </div>
          </div>
        </div>

        <div className="flex items-center gap-1.5 flex-wrap">
          {guilds.length > 1 && boot.mode !== "discord" && (
            <select
              aria-label="Server"
              value={selectedGuildId}
              onChange={(e) => {
                const nextGid = e.target.value;
                setSelectedGuildId(nextGid);
                setSelectedBotIndex(0);
                const g = guilds.find((item) => item.id === nextGid);
                setSelectedVoiceChannelId(g?.voiceChannels?.[0]?.id ?? "");
              }}
              className="h-8 max-w-[140px] rounded border border-white/10 bg-[#0D111A] px-2 text-[11px] text-slate-300 cursor-pointer"
            >
              {guilds.map((g) => (
                <option key={g.id} value={g.id}>
                  {g.name}
                </option>
              ))}
            </select>
          )}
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
            <ProxiedArtworkImage
              src={current?.thumbnailUrl}
              alt={current?.title || "Album art"}
              apiOpts={apiOpts}
              className="h-full w-full object-cover"
              fallback={<Disc3 className="h-9 w-9 text-slate-600" />}
            />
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
                <div className="flex items-center gap-1.5 shrink-0">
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
                  {canControl && (
                    <button
                      type="button"
                      onClick={() => void handleToggleDislike()}
                      aria-label={
                        dislikedUrls[current.webpageUrl]
                          ? "Undo autoplay dislike"
                          : "Less like this in autoplay"
                      }
                      title={
                        dislikedUrls[current.webpageUrl]
                          ? "Undo autoplay dislike"
                          : "Less like this in autoplay"
                      }
                      className={`inline-flex h-9 w-9 items-center justify-center rounded border border-white/10 bg-[#0D111A] hover:text-amber-300 cursor-pointer ${
                        dislikedUrls[current.webpageUrl]
                          ? "text-amber-300 border-amber-400/40 bg-amber-500/10"
                          : "text-slate-300"
                      }`}
                    >
                      <ThumbsDown className="h-4 w-4" />
                    </button>
                  )}
                </div>
              )}
            </div>

            {current && (
              <p className="font-mono text-[11px] text-slate-400 truncate">
                {current.provider.toUpperCase()} · {formatDuration(shownPosition)} /{" "}
                {current.isLive ? "LIVE" : formatDuration(duration)} · req. {current.requesterName}
              </p>
            )}
            {current?.chapters && current.chapters.length > 0 && !current.isLive && (
              <div
                className="flex items-center gap-1.5 overflow-x-auto pt-1"
                aria-label="Track chapters"
              >
                {current.chapters.map((ch, idx) => {
                  const activeCh =
                    shownPosition >= ch.startTime &&
                    (ch.endTime ? shownPosition < ch.endTime : idx === current.chapters!.length - 1);
                  return (
                    <button
                      key={`${ch.startTime}-${idx}`}
                      type="button"
                      disabled={!canControl}
                      onClick={() =>
                        selectedGuildId &&
                        canControl &&
                        void postAction(`/guilds/${selectedGuildId}/player/seek`, {
                          seconds: Math.floor(ch.startTime),
                        })
                      }
                      className={`shrink-0 rounded border px-2 py-0.5 text-[10px] whitespace-nowrap transition-colors ${
                        activeCh
                          ? "border-indigo-400/50 bg-indigo-500/20 text-indigo-100"
                          : "border-white/10 bg-[#0D111A] text-slate-400 hover:text-slate-200"
                      } ${canControl ? "cursor-pointer" : "cursor-default opacity-75"}`}
                    >
                      <span className="font-mono mr-1 opacity-75">
                        {formatDuration(ch.startTime)}
                      </span>
                      {ch.title}
                    </button>
                  );
                })}
              </div>
            )}
          </div>
        </div>

        {/* HiDPI Multi-Mode Audio Visualizer */}
        <div className="rounded-lg border border-white/10 bg-[#0A0D14] px-3 pt-2 pb-2.5 space-y-1.5">
          <div className="flex items-center justify-between gap-2">
            <span className="font-mono text-[10px] uppercase tracking-wider text-slate-400">
              {playbackState === "playing"
                ? streamSrc
                  ? "LIVE FFT"
                  : activeBackendName === "lavalink"
                    ? `LAVALINK${playerState?.lavalinkHealth?.pingMs != null ? ` · ${playerState.lavalinkHealth.pingMs}ms` : ""}`
                    : "PCM SIGNAL"
                : "STANDBY"}
            </span>
            <div className="flex items-center gap-1" role="tablist" aria-label="Visualizer mode">
              {(
                [
                  ["spectrum", "Bars"],
                  ["wave", "Wave"],
                  ["orb", "Orb"],
                ] as const
              ).map(([mode, label]) => (
                <button
                  key={mode}
                  type="button"
                  role="tab"
                  aria-selected={vizMode === mode}
                  onClick={() => handleVizModeChange(mode)}
                  className={`rounded px-2 py-0.5 font-mono text-[10px] transition-colors cursor-pointer ${
                    vizMode === mode
                      ? "bg-indigo-500/25 text-indigo-200 border border-indigo-400/40"
                      : "text-slate-400 hover:text-slate-200 border border-transparent"
                  }`}
                >
                  {label}
                </button>
              ))}
            </div>
          </div>
          <canvas
            ref={canvasRef}
            width={680}
            height={104}
            className="h-24 sm:h-28 w-full block"
            aria-label={`Live audio ${vizMode} visualizer`}
          />
        </div>

        {/* Progress / Interactive Seek Scrubber */}
        {current && duration > 0 && !current.isLive && (
          <div className="space-y-1">
            {canControl ? (
              <input
                type="range"
                aria-label="Seek track position"
                min={0}
                max={duration}
                step={1}
                disabled={busy}
                value={Math.min(duration, Math.floor(shownPosition))}
                onPointerDown={() => {
                  isSeekingRef.current = true;
                }}
                onChange={(e) => {
                  const val = Number(e.target.value);
                  setSeekDraft(val);
                  if (!isSeekingRef.current) {
                    void postAction(`/guilds/${selectedGuildId}/player/seek`, { seconds: val });
                    setSeekDraft(null);
                  }
                }}
                onPointerUp={(e) => {
                  const val = Number(e.currentTarget.value);
                  isSeekingRef.current = false;
                  setSeekDraft(null);
                  void postAction(`/guilds/${selectedGuildId}/player/seek`, { seconds: val });
                }}
                onPointerCancel={() => {
                  isSeekingRef.current = false;
                  setSeekDraft(null);
                }}
                className="w-full h-2 cursor-pointer"
              />
            ) : (
              <div className="h-1.5 w-full overflow-hidden rounded-full bg-white/10">
                <div
                  className="h-full bg-indigo-400 transition-[width] duration-200"
                  style={{ width: `${progressPct}%` }}
                />
              </div>
            )}
            <div className="flex justify-between font-mono text-[10px] text-slate-400 tabular-nums">
              <span>{formatDuration(shownPosition)}</span>
              <span>{formatDuration(duration)}</span>
            </div>
          </div>
        )}

        {/* Transport, Volume & Reactions Row */}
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
                  disabled={!isActive || busy}
                  onClick={() =>
                    void postAction(`/guilds/${selectedGuildId}/player/stop`, { disconnect: false })
                  }
                  title="Stop & clear"
                  aria-label="Stop playback"
                  className="inline-flex h-10 w-10 items-center justify-center rounded-md border border-white/10 bg-[#0D111A] text-slate-300 hover:text-rose-300 disabled:opacity-40 cursor-pointer"
                >
                  <Square className="h-3.5 w-3.5" />
                </button>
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
                  <span className="capitalize hidden sm:inline">
                    {playerState?.loopMode ?? "off"}
                  </span>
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
                <select
                  aria-label="Autoplay mode"
                  disabled={!canControl || busy}
                  value={playerState?.autoplayMode ?? "balanced"}
                  onChange={(e) =>
                    void postAction(`/guilds/${selectedGuildId}/player/autoplay`, {
                      mode: e.target.value,
                    })
                  }
                  className="h-10 rounded-md border border-white/10 bg-[#0D111A] px-2 text-xs text-slate-200 disabled:opacity-40 cursor-pointer"
                >
                  <option value="balanced">Balanced</option>
                  <option value="discovery">Discovery</option>
                  <option value="artist">Artist</option>
                  <option value="chill">Chill</option>
                </select>
                <button
                  type="button"
                  onClick={() => setDislikesModalOpen(true)}
                  title="Manage autoplay dislikes"
                  aria-label="Manage autoplay dislikes"
                  className="inline-flex h-10 w-10 items-center justify-center rounded-md border border-white/10 bg-[#0D111A] text-slate-300 hover:text-amber-300 cursor-pointer"
                >
                  <ThumbsDown className="h-3.5 w-3.5" />
                </button>
                <div className="flex items-center gap-1.5 rounded-md border border-white/10 bg-[#0D111A] px-2 h-10">
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => {
                      const nextVol =
                        displayedVolume === 0 ? lastNonZeroVolumeRef.current || 80 : 0;
                      setVolumeDraft(null);
                      void postAction(`/guilds/${selectedGuildId}/player/volume`, {
                        volume: nextVol,
                      });
                    }}
                    aria-label={displayedVolume === 0 ? "Unmute" : "Mute"}
                    title="Mute / Unmute"
                    className="inline-flex h-7 w-7 items-center justify-center rounded text-slate-300 hover:bg-white/10 cursor-pointer"
                  >
                    {displayedVolume === 0 ? (
                      <VolumeX className="h-3.5 w-3.5 text-rose-400 shrink-0" />
                    ) : (
                      <Volume2 className="h-3.5 w-3.5 text-slate-400 shrink-0" />
                    )}
                  </button>
                  <input
                    type="range"
                    aria-label={dict.activity.volumeLabel}
                    min={0}
                    max={200}
                    step={2}
                    disabled={busy}
                    value={displayedVolume}
                    onChange={(e) => setVolumeDraft(Number(e.target.value))}
                    onPointerUp={(e) => {
                      const val = Number(e.currentTarget.value);
                      setVolumeDraft(null);
                      void postAction(`/guilds/${selectedGuildId}/player/volume`, { volume: val });
                    }}
                    onPointerCancel={() => setVolumeDraft(null)}
                    onKeyUp={(e) => {
                      const val = Number(e.currentTarget.value);
                      setVolumeDraft(null);
                      void postAction(`/guilds/${selectedGuildId}/player/volume`, { volume: val });
                    }}
                    className="w-16 sm:w-20 cursor-pointer"
                  />
                  <span className="font-mono text-[10px] text-slate-300 w-8 text-right tabular-nums">
                    {displayedVolume}%
                  </span>
                </div>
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
                    crossOrigin="anonymous"
                    controls
                    onLoadedMetadata={(e) => {
                      if (!currentIsLive && Number.isFinite(syncAnchorRef.current.pos)) {
                        e.currentTarget.currentTime = syncAnchorRef.current.pos;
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
        <div className="flex border-b border-white/10 overflow-x-auto">
          {(
            [
              {
                id: "queue",
                label: `${dict.activity.tabs.queue} (${playerState?.queueLength ?? 0})`,
                icon: ListMusic,
              },
              { id: "lyrics", label: dict.activity.tabs.lyrics, icon: Mic2 },
              {
                id: "trivia",
                label: quiz.active
                  ? `${dict.activity.tabs.trivia} · R${quiz.round ?? 1}`
                  : dict.activity.tabs.trivia,
                icon: Trophy,
              },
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
                className={`flex flex-1 min-h-[42px] shrink-0 whitespace-nowrap items-center justify-center gap-1.5 border-b-2 px-3 py-2 text-xs font-medium cursor-pointer ${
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
              {/* Search & optional Voice Channel target when bot is idle */}
              <div className="space-y-2">
                {!playerState?.voiceChannel && (activeGuild?.voiceChannels?.length ?? 0) > 0 && (
                  <div className="flex items-center gap-2 text-xs">
                    <Radio className="h-3.5 w-3.5 text-indigo-400 shrink-0" />
                    <span className="text-slate-400 shrink-0">{dict.activity.voiceTarget}:</span>
                    <select
                      aria-label={dict.activity.voiceTarget}
                      value={selectedVoiceChannelId}
                      onChange={(e) => setSelectedVoiceChannelId(e.target.value)}
                      className="h-8 flex-1 rounded border border-white/10 bg-[#0D111A] px-2 text-xs text-slate-200 cursor-pointer"
                    >
                      {activeGuild?.voiceChannels.map((vc) => (
                        <option key={vc.id} value={vc.id}>
                          #{vc.name}
                        </option>
                      ))}
                    </select>
                  </div>
                )}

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
                  <button
                    type="button"
                    disabled={busy || !searchQuery.trim()}
                    onClick={() => void handlePlayQuery()}
                    className="inline-flex h-10 items-center gap-1.5 rounded-md border border-indigo-400/60 bg-indigo-500/15 px-3.5 text-xs font-semibold text-indigo-200 hover:bg-indigo-500/25 disabled:opacity-45 cursor-pointer"
                  >
                    <Play className="h-3.5 w-3.5" />
                    {dict.activity.playNow}
                  </button>
                </form>
                {/* Smart DJ Vibe Generator + Curated Radio Stations */}
                <div className="space-y-2 pt-1">
                  <form onSubmit={(e) => void handleSmartDj(e)} className="flex flex-wrap gap-2">
                    <div className="relative min-w-[160px] flex-1">
                      <Sparkles className="pointer-events-none absolute left-2.5 top-2.5 h-3.5 w-3.5 text-indigo-400" />
                      <input
                        type="text"
                        value={djPrompt}
                        onChange={(e) => setDjPrompt(e.target.value)}
                        placeholder={dict.activity.smartDjPlaceholder}
                        className="h-9 w-full rounded-md border border-white/10 bg-[#0D111A] pl-8 pr-3 text-xs text-slate-100 placeholder:text-slate-500 focus:border-indigo-400 focus:outline-none"
                      />
                    </div>
                    {canControl && (
                      <label className="inline-flex h-9 items-center gap-1.5 rounded-md border border-white/10 bg-[#0D111A] px-2.5 text-[11px] text-slate-300 cursor-pointer">
                        <input
                          type="checkbox"
                          checked={djApplyFilter}
                          onChange={(e) => setDjApplyFilter(e.target.checked)}
                        />
                        <span>+DSP</span>
                      </label>
                    )}
                    <button
                      type="submit"
                      disabled={busy || !djPrompt.trim()}
                      className="inline-flex h-9 items-center gap-1.5 rounded-md border border-indigo-400/50 bg-indigo-500/15 px-3 text-xs font-medium text-indigo-100 hover:bg-indigo-500/25 disabled:opacity-45 cursor-pointer"
                    >
                      <Sparkles className="h-3.5 w-3.5" />
                      {dict.activity.smartDjRun}
                    </button>
                    {radioStations.length > 0 && (
                      <button
                        type="button"
                        onClick={() => setShowRadioPicker((v) => !v)}
                        className={`inline-flex h-9 items-center gap-1.5 rounded-md border px-3 text-xs font-medium cursor-pointer ${
                          showRadioPicker
                            ? "border-emerald-400/60 bg-emerald-500/15 text-emerald-100"
                            : "border-white/10 bg-[#0D111A] text-slate-300 hover:bg-white/5"
                        }`}
                      >
                        <Radio className="h-3.5 w-3.5" />
                        {dict.activity.radioStations}
                      </button>
                    )}
                  </form>

                  <div className="flex flex-wrap gap-1.5">
                    {SMART_DJ_MOODS.map((mood) => (
                      <button
                        key={mood}
                        type="button"
                        disabled={busy}
                        onClick={() => void runSmartDj(mood)}
                        className="inline-flex h-7 items-center gap-1 rounded border border-white/10 bg-[#0D111A] px-2.5 text-[11px] text-slate-300 hover:border-indigo-400/50 hover:text-indigo-100 disabled:opacity-45 cursor-pointer"
                      >
                        <Sparkles className="h-3 w-3 text-indigo-400" />
                        <span>{mood}</span>
                      </button>
                    ))}
                  </div>

                  {showRadioPicker && radioStations.length > 0 && (
                    <div className="flex flex-wrap gap-1.5 rounded-md border border-white/10 bg-[#0D111A] p-2.5">
                      {radioStations.map((st) => (
                        <button
                          key={st.key}
                          type="button"
                          disabled={busy}
                          onClick={() => void handlePlayQuery(`radio:${st.key}`)}
                          title={`${st.genre} · ${st.bitrate}kbps`}
                          className="inline-flex h-7 items-center gap-1.5 rounded border border-white/10 bg-[#121722] px-2.5 text-[11px] text-slate-200 hover:border-emerald-400/50 hover:text-emerald-200 disabled:opacity-45 cursor-pointer"
                        >
                          <Radio className="h-3 w-3 text-emerald-400" />
                          <span>{st.name}</span>
                        </button>
                      ))}
                    </div>
                  )}
                </div>
              </div>

              {playlistInfo && (
                <div className="flex items-center justify-between gap-2 rounded border border-indigo-400/30 bg-indigo-500/10 px-3 py-2 text-xs">
                  <div className="min-w-0">
                    <div className="truncate font-medium text-indigo-100">
                      {playlistInfo.title}
                    </div>
                    <div className="font-mono text-[11px] text-indigo-300/80">
                      {playlistInfo.count} tracks
                      {playlistInfo.truncated ? " (shortened)" : ""}
                    </div>
                  </div>
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => void handlePlayQuery(playlistInfo.url)}
                    className="inline-flex h-8 shrink-0 items-center gap-1 rounded border border-indigo-400/50 bg-indigo-500/20 px-2.5 text-[11px] font-medium text-indigo-100 cursor-pointer"
                  >
                    <Play className="h-3 w-3" />
                    {dict.activity.queueAll}
                  </button>
                </div>
              )}

              {searchResults.length > 0 && (
                <ul className="space-y-1.5 max-h-60 overflow-y-auto">
                  {searchResults.map((track, idx) => {
                    const playableQuery = track.playQuery || track.webpageUrl;
                    return (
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
                        <div className="flex items-center gap-1.5 shrink-0">
                          <button
                            type="button"
                            disabled={busy}
                            onClick={() => void handlePlayQuery(playableQuery, true)}
                            className="inline-flex h-8 items-center gap-1 rounded border border-white/10 bg-white/5 px-2 text-[11px] font-medium text-slate-200 hover:bg-white/10 disabled:opacity-45 cursor-pointer"
                          >
                            {dict.activity.playNext}
                          </button>
                          <button
                            type="button"
                            disabled={busy}
                            onClick={() => void handlePlayQuery(playableQuery, false)}
                            className="inline-flex h-8 items-center gap-1 rounded border border-indigo-400/50 bg-indigo-500/15 px-2.5 text-[11px] font-medium text-indigo-200 hover:bg-indigo-500/25 disabled:opacity-45 cursor-pointer"
                          >
                            <Plus className="h-3 w-3" />
                            {dict.activity.add}
                          </button>
                        </div>
                      </li>
                    );
                  })}
                </ul>
              )}

              {/* Queue Header + Action Bar */}
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="text-xs font-medium text-slate-300">
                  {dict.activity.upcomingTracks}
                  {totalQueueSeconds > 0 && (
                    <span className="ml-1.5 font-mono text-[11px] text-slate-400 tabular-nums">
                      · {formatDuration(totalQueueSeconds)}
                    </span>
                  )}
                </span>
                {canControl && ((playerState?.queueLength ?? 0) > 0 || Boolean(playerState?.canUndo)) && (
                  <div className="flex flex-wrap items-center gap-1.5">
                    {playerState?.canUndo && (
                      <button
                        type="button"
                        disabled={busy}
                        title={
                          playerState.lastUndoLabel
                            ? `Undo ${playerState.lastUndoLabel}`
                            : "Undo last queue change"
                        }
                        aria-label={
                          playerState.lastUndoLabel
                            ? `Undo ${playerState.lastUndoLabel}`
                            : "Undo last queue change"
                        }
                        onClick={() =>
                          void postAction(`/guilds/${selectedGuildId}/queue/undo`)
                        }
                        className="inline-flex h-8 items-center gap-1 rounded border border-indigo-400/40 bg-indigo-500/15 px-2.5 text-[11px] font-medium text-indigo-200 hover:bg-indigo-500/25 disabled:opacity-45 cursor-pointer"
                      >
                        <Undo2 className="h-3 w-3" />
                        Undo
                      </button>
                    )}
                    {(playerState?.queueLength ?? 0) > 1 && (
                      <>
                        <button
                          type="button"
                          disabled={busy}
                          onClick={() =>
                            void postAction(`/guilds/${selectedGuildId}/queue/shuffle`, {
                              smart: true,
                            })
                          }
                          className="inline-flex h-8 items-center gap-1 rounded border border-white/10 bg-[#0D111A] px-2.5 text-[11px] text-slate-200 hover:bg-white/5 cursor-pointer"
                        >
                          <Sparkles className="h-3 w-3 text-indigo-300" />
                          {dict.activity.smartShuffle}
                        </button>
                        <button
                          type="button"
                          disabled={busy}
                          onClick={() =>
                            void postAction(`/guilds/${selectedGuildId}/queue/shuffle`, {
                              smart: false,
                            })
                          }
                          className="inline-flex h-8 items-center gap-1 rounded border border-white/10 bg-[#0D111A] px-2 text-[11px] text-slate-300 hover:bg-white/5 cursor-pointer"
                        >
                          <Shuffle className="h-3 w-3" />
                          {dict.activity.shuffleQueue}
                        </button>
                        <button
                          type="button"
                          disabled={busy}
                          onClick={() =>
                            void postAction(`/guilds/${selectedGuildId}/queue/reverse`)
                          }
                          className="inline-flex h-8 items-center gap-1 rounded border border-white/10 bg-[#0D111A] px-2 text-[11px] text-slate-300 hover:bg-white/5 cursor-pointer"
                        >
                          <ArrowUpDown className="h-3 w-3" />
                          {dict.activity.reverseQueue}
                        </button>
                        <button
                          type="button"
                          disabled={busy}
                          onClick={() =>
                            void postAction(`/guilds/${selectedGuildId}/queue/dedupe`)
                          }
                          className="inline-flex h-8 items-center gap-1 rounded border border-white/10 bg-[#0D111A] px-2 text-[11px] text-slate-300 hover:bg-white/5 cursor-pointer"
                        >
                          {dict.activity.dedupeQueue}
                        </button>
                      </>
                    )}
                    {(playerState?.queueLength ?? 0) > 0 && (confirmClear ? (
                      <div className="inline-flex items-center gap-1">
                        <button
                          type="button"
                          disabled={busy}
                          onClick={() => {
                            setConfirmClear(false);
                            void postAction(`/guilds/${selectedGuildId}/queue/clear`);
                          }}
                          className="inline-flex h-8 items-center gap-1 rounded border border-rose-500/50 bg-rose-500/20 px-2.5 text-[11px] font-semibold text-rose-100 hover:bg-rose-500/30 cursor-pointer"
                        >
                          <Trash2 className="h-3 w-3" />
                          {dict.activity.confirmClear}
                        </button>
                        <button
                          type="button"
                          onClick={() => setConfirmClear(false)}
                          className="inline-flex h-8 items-center rounded border border-white/10 bg-[#0D111A] px-2 text-[11px] text-slate-300 hover:bg-white/5 cursor-pointer"
                        >
                          <X className="h-3 w-3" />
                        </button>
                      </div>
                    ) : (
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() => setConfirmClear(true)}
                        className="inline-flex h-8 items-center gap-1 rounded border border-rose-500/30 bg-rose-500/10 px-2.5 text-[11px] text-rose-200 hover:bg-rose-500/20 cursor-pointer"
                      >
                        <Trash2 className="h-3 w-3" />
                        {dict.activity.clearQueue}
                      </button>
                    ))}
                  </div>
                )}
              </div>

              {Boolean(playerState?.queue.length) && (
                <div className="space-y-2">
                  <div className="relative">
                    <Search className="pointer-events-none absolute left-2.5 top-2.5 h-3.5 w-3.5 text-slate-500" />
                    <input
                      type="text"
                      value={queueFilter}
                      onChange={(e) => setQueueFilter(e.target.value)}
                      placeholder={dict.activity.filterQueuePlaceholder}
                      aria-label={dict.activity.filterQueuePlaceholder}
                      className="h-8 w-full rounded-md border border-white/10 bg-[#0D111A] pl-8 pr-8 text-xs text-slate-100 placeholder:text-slate-500 focus:border-indigo-400 focus:outline-none"
                    />
                    {queueFilter && (
                      <button
                        type="button"
                        onClick={() => setQueueFilter("")}
                        aria-label="Clear queue filter"
                        className="absolute right-1.5 top-1.5 inline-flex h-5 w-5 items-center justify-center rounded text-slate-400 hover:bg-white/10 hover:text-slate-200 cursor-pointer"
                      >
                        <X className="h-3 w-3" />
                      </button>
                    )}
                  </div>
                  <div className="flex flex-wrap items-center justify-between gap-1.5">
                    <div className="flex flex-wrap gap-1" role="group" aria-label="Smart queue filters">
                      {(
                        [
                          { id: "all", label: "All" },
                          { id: "mine", label: "Mine" },
                          { id: "autoplay", label: "Auto" },
                          { id: "upvoted", label: "Upvoted" },
                        ] as const
                      ).map((chip) => (
                        <button
                          key={chip.id}
                          type="button"
                          onClick={() => setQueueChip(chip.id)}
                          className={`rounded border px-2 py-0.5 text-[10px] font-medium cursor-pointer ${
                            queueChip === chip.id
                              ? "border-indigo-400/60 bg-indigo-500/20 text-indigo-100"
                              : "border-white/10 bg-[#0D111A] text-slate-400 hover:text-slate-200"
                          }`}
                        >
                          {chip.label}
                        </button>
                      ))}
                    </div>
                    {isQueueFiltered && (
                      <span className="font-mono text-[10px] text-slate-400">
                        {visibleQueue.length}/{playerState?.queue.length ?? 0}
                      </span>
                    )}
                  </div>
                  {activeSelectedPositions.length > 0 && (
                    <div className="flex flex-wrap items-center justify-between gap-2 rounded border border-indigo-400/35 bg-indigo-500/10 px-2.5 py-1.5 text-[11px]">
                      <span className="font-medium text-indigo-100">
                        {activeSelectedPositions.length} selected
                      </span>
                      <div className="flex items-center gap-1.5">
                        {canControl && (
                          <button
                            type="button"
                            disabled={busy}
                            onClick={() => void handleBulkQueueAction("move_top")}
                            className="rounded border border-indigo-400/40 bg-indigo-500/20 px-2 py-0.5 text-indigo-100 cursor-pointer"
                          >
                            Top
                          </button>
                        )}
                        <button
                          type="button"
                          disabled={busy}
                          onClick={() => void handleBulkQueueAction("remove")}
                          className="rounded border border-rose-400/40 bg-rose-500/15 px-2 py-0.5 text-rose-200 cursor-pointer"
                        >
                          Remove
                        </button>
                        <button
                          type="button"
                          onClick={() => setSelectedPositions([])}
                          className="rounded border border-white/10 px-1.5 py-0.5 text-slate-300 cursor-pointer"
                        >
                          Clear
                        </button>
                      </div>
                    </div>
                  )}
                </div>
              )}

              {!playerState?.queue.length ? (
                <p className="py-5 text-center text-xs text-slate-500">
                  {dict.activity.queueEmpty}
                </p>
              ) : visibleQueue.length === 0 ? (
                <p className="py-4 text-center text-xs text-slate-400">
                  No queued tracks match the active filter.
                </p>
              ) : (
                <ul className="space-y-1.5 max-h-64 overflow-y-auto">
                  {visibleQueue.map((item) => {
                    const isDragged = dragFromPos === item.position;
                    const isTarget = dragOverPos === item.position && dragFromPos !== item.position;
                    return (
                    <li
                      key={`${item.trackId}-${item.position}`}
                      draggable={canControl && !isQueueFiltered}
                      onDragStart={() => setDragFromPos(item.position)}
                      onDragOver={(e) => {
                        if (canControl && !isQueueFiltered) {
                          e.preventDefault();
                          setDragOverPos(item.position);
                        }
                      }}
                      onDragLeave={() => {
                        if (dragOverPos === item.position) {
                          setDragOverPos(null);
                        }
                      }}
                      onDrop={(e) => {
                        e.preventDefault();
                        const from = dragFromPos;
                        setDragFromPos(null);
                        setDragOverPos(null);
                        if (!isQueueFiltered && from != null && from !== item.position) {
                          void postAction(`/guilds/${selectedGuildId}/queue/reorder`, {
                            fromPos: from,
                            toPos: item.position,
                          });
                        }
                      }}
                      onDragEnd={() => {
                        setDragFromPos(null);
                        setDragOverPos(null);
                      }}
                      className={`flex items-center gap-2 rounded border px-3 py-2 text-xs transition-colors ${
                        isTarget
                          ? "border-indigo-400 bg-indigo-500/15"
                          : isDragged
                            ? "border-white/20 bg-white/5 opacity-60"
                            : "border-white/5 bg-[#0D111A]"
                      }`}
                    >
                      {(canControl || (Boolean(boot.userId) && item.requesterId === boot.userId)) && (
                        <input
                          type="checkbox"
                          checked={selectedPositions.includes(item.position)}
                          onChange={(e) =>
                            setSelectedPositions((prev) =>
                              e.target.checked
                                ? [...prev, item.position]
                                : prev.filter((p) => p !== item.position),
                            )
                          }
                          aria-label={`Select queue track ${item.title}`}
                          className="h-3.5 w-3.5 shrink-0 accent-indigo-500 cursor-pointer"
                        />
                      )}
                      {canControl && !isQueueFiltered && (
                        <GripVertical className="h-4 w-4 text-slate-500 shrink-0" />
                      )}
                      <span className="font-mono text-[11px] text-slate-500 w-5">
                        #{item.position}
                      </span>
                      <div className="min-w-0 flex-1">
                        <div className="truncate font-medium text-slate-200">{item.title}</div>
                        <div className="truncate font-mono text-[11px] text-slate-500">
                          {item.artist} · {formatDuration(item.duration)}
                        </div>
                      </div>
                      <button
                        type="button"
                        disabled={busy}
                        aria-label={
                          item.userUpvoted
                            ? `Remove upvote from ${item.title}`
                            : `Upvote ${item.title}`
                        }
                        aria-pressed={Boolean(item.userUpvoted)}
                        title="Upvote to push this track up the queue"
                        onClick={() => void handleQueueVote(item.position)}
                        className={`inline-flex h-7 items-center gap-1 rounded border px-1.5 font-mono text-[10px] tabular-nums disabled:opacity-45 cursor-pointer ${
                          item.userUpvoted
                            ? "border-emerald-400/60 bg-emerald-500/20 text-emerald-200"
                            : "border-white/10 bg-white/5 text-slate-300 hover:border-emerald-400/40 hover:text-emerald-200"
                        }`}
                      >
                        <ThumbsUp className="h-3 w-3" />
                        {(item.upvotes ?? 0) > 0 ? item.upvotes : ""}
                      </button>
                      {canControl && (
                        <div className="flex items-center gap-1">
                          <button
                            type="button"
                            disabled={busy}
                            aria-label={`Play ${item.title} now`}
                            title="Play now (jump)"
                            onClick={() =>
                              void postAction(`/guilds/${selectedGuildId}/queue/jump`, {
                                position: item.position,
                              })
                            }
                            className="inline-flex h-7 w-7 items-center justify-center rounded border border-indigo-400/30 bg-indigo-500/10 text-indigo-300 hover:bg-indigo-500/20 disabled:opacity-45 cursor-pointer"
                          >
                            <Play className="h-3 w-3" />
                          </button>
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
                    );
                  })}
                </ul>
              )}

              {/* Collapsible Playlists & Favorites Library */}
              <div className="rounded-md border border-white/10 bg-[#0D111A]">
                <button
                  type="button"
                  onClick={() => setShowLibrary((v) => !v)}
                  className="flex w-full items-center justify-between px-3 py-2.5 text-xs font-medium text-slate-200 cursor-pointer"
                >
                  <span className="inline-flex items-center gap-2">
                    <Heart className="h-3.5 w-3.5 text-rose-400" />
                    {dict.activity.libraryTitle}
                  </span>
                  {showLibrary ? (
                    <ChevronUp className="h-4 w-4 text-slate-400" />
                  ) : (
                    <ChevronDown className="h-4 w-4 text-slate-400" />
                  )}
                </button>
                {showLibrary && (
                  <div className="border-t border-white/10 p-3 space-y-3">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <span className="text-[11px] text-slate-400">
                        {favorites.length} saved favorites
                      </span>
                      <button
                        type="button"
                        disabled={busy || favorites.length === 0}
                        onClick={() => void postAction(`/guilds/${selectedGuildId}/favorites/play`)}
                        className="inline-flex h-8 items-center gap-1.5 rounded border border-rose-400/40 bg-rose-500/15 px-3 text-[11px] font-medium text-rose-100 disabled:opacity-40 cursor-pointer"
                      >
                        <Play className="h-3 w-3" />
                        Queue Favorites
                      </button>
                    </div>
                    {playlists.length === 0 ? (
                      <p className="text-[11px] text-slate-500">
                        No accessible playlists in this server yet. Create one with{" "}
                        <code className="font-mono text-indigo-300">/playlist create</code>.
                      </p>
                    ) : (
                      <ul className="space-y-1.5 max-h-40 overflow-y-auto">
                        {playlists.map((pl) => (
                          <li
                            key={pl.id}
                            className="flex items-center justify-between gap-2 rounded border border-white/5 bg-[#121722] px-2.5 py-2 text-xs"
                          >
                            <div className="min-w-0">
                              <div className="truncate font-medium text-slate-200">{pl.name}</div>
                              <div className="font-mono text-[10px] text-slate-500">
                                {pl.itemCount} tracks · {pl.visibility}
                              </div>
                            </div>
                            <div className="flex items-center gap-1 shrink-0">
                              <button
                                type="button"
                                onClick={() => setEditingPlaylistName(pl.name)}
                                aria-label={`Edit playlist ${pl.name}`}
                                className="inline-flex h-7 w-7 items-center justify-center rounded border border-white/10 text-slate-300 hover:bg-white/10 hover:text-indigo-200 cursor-pointer"
                              >
                                <Pencil className="h-3 w-3" />
                              </button>
                              <button
                                type="button"
                                disabled={busy || pl.itemCount === 0}
                                onClick={() =>
                                  void postAction(
                                    `/guilds/${selectedGuildId}/playlists/${encodeURIComponent(pl.name)}/play`,
                                  )
                                }
                                className="inline-flex h-7 items-center gap-1 rounded border border-indigo-400/40 bg-indigo-500/15 px-2.5 text-[11px] text-indigo-200 disabled:opacity-40 cursor-pointer"
                              >
                                <Play className="h-3 w-3" />
                                Play
                              </button>
                            </div>
                          </li>
                        ))}
                      </ul>
                    )}
                    <form
                      onSubmit={(e) => void handleClonePlaylist(e)}
                      className="flex items-center gap-2 border-t border-white/10 pt-2.5"
                    >
                      <input
                        type="text"
                        value={cloneShareCode}
                        onChange={(e) => setCloneShareCode(e.target.value)}
                        placeholder="Clone share code (e.g. A1B2C3)"
                        aria-label="Playlist share code to clone"
                        className="min-w-0 flex-1 rounded border border-white/10 bg-[#0D111A] px-2.5 py-1.5 font-mono text-[11px] uppercase text-slate-200 placeholder:normal-case placeholder:text-slate-500 focus:border-indigo-400 focus:outline-none"
                      />
                      <button
                        type="submit"
                        disabled={busy || !cloneShareCode.trim()}
                        className="inline-flex h-7 items-center rounded border border-indigo-400/40 bg-indigo-500/15 px-2.5 text-[11px] font-medium text-indigo-100 hover:bg-indigo-500/25 disabled:opacity-40 cursor-pointer"
                      >
                        Clone
                      </button>
                    </form>
                  </div>
                )}
              </div>
            </div>
          )}

          {activeTab === "lyrics" && (
            <div className="space-y-2">
              {current && (
                <div className="flex flex-wrap items-center justify-between gap-2">
                  {Boolean(lyrics?.syncedLines?.length) ? (
                    <div className="inline-flex items-center gap-1 rounded border border-white/10 bg-[#0D111A] p-0.5 text-[11px]">
                      <button
                        type="button"
                        onClick={() => adjustLyricOffset(-0.5)}
                        className="rounded px-2 py-1 font-mono text-slate-300 hover:bg-white/10 cursor-pointer"
                      >
                        −0.5s
                      </button>
                      <button
                        type="button"
                        onClick={resetLyricOffset}
                        title="Reset lyrics timing offset"
                        className="rounded px-1.5 py-1 font-mono text-indigo-200 tabular-nums hover:bg-white/10 cursor-pointer"
                      >
                        {lyricOffset > 0 ? `+${lyricOffset.toFixed(1)}s` : `${lyricOffset.toFixed(1)}s`}
                      </button>
                      <button
                        type="button"
                        onClick={() => adjustLyricOffset(0.5)}
                        className="rounded px-2 py-1 font-mono text-slate-300 hover:bg-white/10 cursor-pointer"
                      >
                        +0.5s
                      </button>
                    </div>
                  ) : (
                    <span />
                  )}
                  <button
                    type="button"
                    onClick={() => setKaraokeOpen(true)}
                    className="inline-flex min-h-[36px] items-center gap-1.5 rounded-md border border-indigo-400/35 bg-indigo-500/15 px-3 text-xs font-medium text-indigo-100 hover:bg-indigo-500/25 cursor-pointer"
                  >
                    <Maximize2 className="h-3.5 w-3.5" />
                    Full-Screen Stage
                  </button>
                </div>
              )}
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
                <pre className="whitespace-pre-wrap text-xs text-slate-300">
                  {lyrics.plainLyrics}
                </pre>
              )}
              </div>
            </div>
          )}

          {activeTab === "trivia" && (
            <div className="space-y-4">
              {!quiz.active ? (
                <div className="rounded-md border border-white/10 bg-[#0D111A] p-5 space-y-4">
                  <div className="text-center space-y-2">
                    <Trophy className="h-7 w-7 text-amber-400 mx-auto" />
                    <div className="text-sm font-semibold text-slate-100">
                      {dict.activity.triviaStage}
                    </div>
                    {quiz.lastWinner && (
                      <p className="text-xs text-emerald-300">
                        Last winner: <span className="font-semibold">{quiz.lastWinner}</span>
                      </p>
                    )}
                    <div className="flex flex-wrap items-center justify-center gap-2 pt-1">
                      <label className="inline-flex items-center gap-1.5 text-xs text-slate-300">
                        <span>{dict.activity.roundsLabel}:</span>
                        <select
                          aria-label={dict.activity.roundsLabel}
                          value={quizRounds}
                          onChange={(e) => setQuizRounds(Number(e.target.value))}
                          className="h-9 rounded border border-white/10 bg-[#121722] px-2.5 text-xs text-slate-200 cursor-pointer"
                        >
                          <option value={3}>3</option>
                          <option value={5}>5</option>
                          <option value={10}>10</option>
                        </select>
                      </label>
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() => void handleStartQuiz()}
                        className="inline-flex h-9 items-center gap-1.5 rounded-md bg-indigo-500 px-4 text-xs font-semibold text-white hover:bg-indigo-400 disabled:opacity-45 cursor-pointer"
                      >
                        <Play className="h-3.5 w-3.5" />
                        {dict.activity.startTrivia}
                      </button>
                    </div>
                  </div>

                  {normalizeQuizScores(quiz.scores).length > 0 && (
                    <div className="space-y-1.5">
                      <div className="text-[11px] font-medium uppercase tracking-wider text-slate-400">
                        Last Match Standings
                      </div>
                      <ul className="space-y-1 text-xs">
                        {normalizeQuizScores(quiz.scores)
                          .slice(0, 5)
                          .map((entry, idx) => (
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
                    </div>
                  )}

                  {quizLeaderboard.length > 0 && (
                    <div className="space-y-1.5 pt-2 border-t border-white/10">
                      <div className="text-[11px] font-medium uppercase tracking-wider text-slate-400">
                        Server All-Time Leaderboard
                      </div>
                      <ul className="space-y-1 text-xs">
                        {quizLeaderboard.slice(0, 5).map((row) => (
                          <li
                            key={row.userId}
                            className="flex items-center justify-between rounded border border-white/5 bg-[#121722] px-3 py-1.5"
                          >
                            <span className="text-slate-200">
                              #{row.rank} {row.name}
                            </span>
                            <span className="font-mono text-[11px] text-amber-300 tabular-nums">
                              {row.points} pts · {row.wins}W
                            </span>
                          </li>
                        ))}
                      </ul>
                    </div>
                  )}
                </div>
              ) : (
                <div className="space-y-3 rounded-md border border-white/10 bg-[#0D111A] p-4">
                  <div className="flex items-center justify-between gap-2 text-xs">
                    <span className="font-semibold text-indigo-300">
                      Round {quiz.round}/{quiz.totalRounds}
                    </span>
                    <div className="flex items-center gap-3">
                      {quiz.lastWinner && (
                        <span className="text-emerald-300">Leader: {quiz.lastWinner}</span>
                      )}
                      {quizSecondsLeft !== null && (
                        <span className="inline-flex items-center gap-1 rounded border border-amber-400/30 bg-amber-500/10 px-2 py-0.5 font-mono text-[11px] text-amber-200 tabular-nums">
                          <Timer className="h-3 w-3" />
                          {quizSecondsLeft}s
                        </span>
                      )}
                    </div>
                  </div>

                  {quiz.phase === "reveal" && quiz.lastReveal ? (
                    <div className="rounded border border-emerald-400/30 bg-emerald-500/10 p-3 text-xs space-y-1">
                      <div className="font-semibold text-emerald-200">
                        Answer: {quiz.lastReveal.correctAnswer}
                      </div>
                      <div className="text-slate-300">
                        {quiz.lastReveal.fastestUser
                          ? `Fastest correct: ${quiz.lastReveal.fastestUser} (+100 pts)`
                          : "No one answered correctly this round."}
                      </div>
                    </div>
                  ) : (
                    <>
                      <div className="text-sm font-medium text-slate-100">
                        {quiz.question || quiz.prompt}
                      </div>
                      {quiz.hint && <div className="text-xs text-slate-400">Hint: {quiz.hint}</div>}
                      {quiz.options && quiz.options.length > 0 && (
                        <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                          {quiz.options.map((opt, idx) => {
                            const isPicked = selectedOptionIdx === idx;
                            return (
                              <button
                                key={`${idx}-${opt}`}
                                type="button"
                                disabled={busy || hasAnsweredCurrentRound}
                                onClick={() => void handleAnswerQuiz(idx)}
                                className={`flex items-center gap-2 rounded border px-3 py-2.5 text-left text-xs transition cursor-pointer disabled:cursor-not-allowed ${
                                  isPicked
                                    ? "border-indigo-400 bg-indigo-500/25 text-indigo-100"
                                    : "border-white/10 bg-[#121722] text-slate-200 hover:border-indigo-400/50 hover:bg-white/5 disabled:opacity-65"
                                }`}
                              >
                                <span className="font-mono font-semibold text-indigo-400">
                                  {["A", "B", "C", "D"][idx] ?? idx + 1}.
                                </span>
                                <span className="truncate">{opt}</span>
                              </button>
                            );
                          })}
                        </div>
                      )}
                      {quizFeedback && (
                        <div className="rounded border border-indigo-400/30 bg-indigo-500/10 px-3 py-2 text-xs text-indigo-100">
                          {quizFeedback}
                        </div>
                      )}
                    </>
                  )}

                  {normalizeQuizScores(quiz.scores).length > 0 && (
                    <div className="flex flex-wrap gap-2 pt-1 text-[11px] text-slate-300">
                      {normalizeQuizScores(quiz.scores)
                        .slice(0, 6)
                        .map((entry) => (
                          <span
                            key={entry.name}
                            className="rounded border border-white/10 bg-[#121722] px-2 py-1"
                          >
                            {entry.name}:{" "}
                            <span className="font-mono text-indigo-300">{entry.score}</span>
                          </span>
                        ))}
                    </div>
                  )}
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
                      {m.avatarUrl && !brokenAvatars.has(m.id) ? (
                        // eslint-disable-next-line @next/next/no-img-element
                        <img
                          src={m.avatarUrl}
                          alt={m.name}
                          referrerPolicy="no-referrer"
                          onError={() =>
                            setBrokenAvatars((prev) => new Set(prev).add(m.id))
                          }
                          className="h-5 w-5 rounded object-cover"
                        />
                      ) : (
                        <span className="inline-flex h-5 w-5 items-center justify-center rounded bg-indigo-500/25 text-[10px] font-semibold text-indigo-200">
                          {m.name.slice(0, 1).toUpperCase()}
                        </span>
                      )}
                      <span>{m.name}</span>
                      {m.deaf && <span className="font-mono text-[10px] text-amber-400">DEAF</span>}
                    </div>
                  ))}
                </div>
              </div>

              {canControl && (
                <div className="space-y-4">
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

                  {/* Fine-tune Custom DSP Sliders & Toggles */}
                  <div className="rounded-md border border-white/10 bg-[#0D111A] p-3.5 space-y-3">
                    <div className="flex items-center justify-between">
                      <span className="inline-flex items-center gap-1.5 text-xs font-medium text-slate-200">
                        <SlidersHorizontal className="h-3.5 w-3.5 text-indigo-400" />
                        Custom DSP Tuning
                      </span>
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() =>
                          void postAction(`/guilds/${selectedGuildId}/player/filter`, {
                            key: "custom",
                            label: "Activity Custom",
                            ...dspDraft,
                          })
                        }
                        className="inline-flex h-8 items-center rounded bg-indigo-500 px-3 text-[11px] font-semibold text-white hover:bg-indigo-400 disabled:opacity-45 cursor-pointer"
                      >
                        Apply DSP
                      </button>
                    </div>
                    <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 text-xs">
                      <label className="space-y-1">
                        <div className="flex justify-between text-[11px] text-slate-400">
                          <span>Speed</span>
                          <span className="font-mono text-slate-200">
                            {dspDraft.speed.toFixed(2)}x
                          </span>
                        </div>
                        <input
                          type="range"
                          min={0.5}
                          max={2.0}
                          step={0.05}
                          value={dspDraft.speed}
                          onChange={(e) =>
                            setDspDraft((d) => ({ ...d, speed: Number(e.target.value) }))
                          }
                          className="w-full cursor-pointer"
                        />
                      </label>
                      <label className="space-y-1">
                        <div className="flex justify-between text-[11px] text-slate-400">
                          <span>Pitch</span>
                          <span className="font-mono text-slate-200">
                            {dspDraft.pitch.toFixed(2)}x
                          </span>
                        </div>
                        <input
                          type="range"
                          min={0.5}
                          max={2.0}
                          step={0.05}
                          value={dspDraft.pitch}
                          onChange={(e) =>
                            setDspDraft((d) => ({ ...d, pitch: Number(e.target.value) }))
                          }
                          className="w-full cursor-pointer"
                        />
                      </label>
                      <label className="space-y-1">
                        <div className="flex justify-between text-[11px] text-slate-400">
                          <span>Bass Boost</span>
                          <span className="font-mono text-slate-200">
                            {dspDraft.bass > 0 ? `+${dspDraft.bass}` : dspDraft.bass} dB
                          </span>
                        </div>
                        <input
                          type="range"
                          min={-12}
                          max={12}
                          step={1}
                          value={dspDraft.bass}
                          onChange={(e) =>
                            setDspDraft((d) => ({ ...d, bass: Number(e.target.value) }))
                          }
                          className="w-full cursor-pointer"
                        />
                      </label>
                      <label className="space-y-1">
                        <div className="flex justify-between text-[11px] text-slate-400">
                          <span>Treble</span>
                          <span className="font-mono text-slate-200">
                            {dspDraft.treble > 0 ? `+${dspDraft.treble}` : dspDraft.treble} dB
                          </span>
                        </div>
                        <input
                          type="range"
                          min={-12}
                          max={12}
                          step={1}
                          value={dspDraft.treble}
                          onChange={(e) =>
                            setDspDraft((d) => ({ ...d, treble: Number(e.target.value) }))
                          }
                          className="w-full cursor-pointer"
                        />
                      </label>
                      <label className="space-y-1 sm:col-span-2">
                        <div className="flex justify-between text-[11px] text-slate-400">
                          <span>Stereo Width</span>
                          <span className="font-mono text-slate-200">
                            {dspDraft.stereoWidth.toFixed(2)}x
                          </span>
                        </div>
                        <input
                          type="range"
                          min={0.0}
                          max={2.0}
                          step={0.1}
                          value={dspDraft.stereoWidth}
                          onChange={(e) =>
                            setDspDraft((d) => ({ ...d, stereoWidth: Number(e.target.value) }))
                          }
                          className="w-full cursor-pointer"
                        />
                      </label>
                    </div>
                    <div className="flex flex-wrap gap-2 pt-1">
                      {(
                        [
                          ["loudnorm", "Loudnorm"],
                          ["vocalBoost", "Vocal Boost"],
                          ["compressor", "Compressor"],
                          ["echo", "Echo"],
                        ] as const
                      ).map(([field, label]) => (
                        <button
                          key={field}
                          type="button"
                          onClick={() =>
                            setDspDraft((d) => ({ ...d, [field]: !d[field] }))
                          }
                          className={`h-7 rounded border px-2.5 text-[11px] cursor-pointer ${
                            dspDraft[field]
                              ? "border-indigo-400 bg-indigo-500/20 text-indigo-100"
                              : "border-white/10 bg-[#121722] text-slate-400"
                          }`}
                        >
                          {label}
                        </button>
                      ))}
                    </div>
                  </div>
                </div>
              )}
            </div>
          )}
        </div>
      </div>

      <KaraokeStageModal
        open={karaokeOpen}
        onClose={() => setKaraokeOpen(false)}
        title={lyrics?.title || current?.title || "Now Playing"}
        artist={lyrics?.artist || current?.artist}
        artworkUrl={current?.thumbnailUrl ?? null}
        lyrics={lyrics}
        activeLyricIndex={activeLyricIndex}
        currentTime={displayPosition}
        duration={current?.duration ?? null}
        isLive={Boolean(current?.isLive)}
        isPlaying={playerState?.state === "playing"}
        canControl={canControl}
        onSeek={(seconds) =>
          selectedGuildId &&
          void postAction(`/guilds/${selectedGuildId}/player/seek`, { seconds })
        }
        onTogglePlay={() =>
          selectedGuildId &&
          void postAction(
            `/guilds/${selectedGuildId}/player/${playerState?.state === "playing" ? "pause" : "resume"}`,
          )
        }
        offsetSeconds={lyricOffset}
        onAdjustOffset={adjustLyricOffset}
        onResetOffset={resetLyricOffset}
      />

      {selectedGuildId && (
        <>
          <PlaylistEditorModal
            open={Boolean(editingPlaylistName)}
            onClose={() => setEditingPlaylistName(null)}
            guildId={selectedGuildId}
            playlistName={editingPlaylistName}
            botIndex={selectedBotIndex}
            hasCurrentTrack={Boolean(current)}
            apiOpts={apiOpts}
            onChanged={() => setLibraryTick((n) => n + 1)}
            onPlay={(name) =>
              void postAction(`/guilds/${selectedGuildId}/playlists/${encodeURIComponent(name)}/play`)
            }
          />
          <DislikesManagerModal
            open={dislikesModalOpen}
            onClose={() => setDislikesModalOpen(false)}
            guildId={selectedGuildId}
            isDj={Boolean(playerState?.permissions.isDj)}
            apiOpts={apiOpts}
          />
        </>
      )}
    </div>
  );
}
