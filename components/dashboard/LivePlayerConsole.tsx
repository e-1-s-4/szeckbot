"use client";

import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import Image from "next/image";
import { motion, useReducedMotion } from "motion/react";
import { ShortcutsDialog } from "@/components/dashboard/ShortcutsDialog";
import { GuildSettingsPanel } from "@/components/dashboard/GuildSettingsPanel";
import { isAnyModalOpen, isEditableShortcutTarget, isGlobalShortcutBlocked } from "@/lib/a11y";
import {
  ArrowDown,
  ArrowUp,
  ArrowUpDown,
  Bot,
  Check,
  Copy,
  CopyMinus,
  Disc3,
  GripVertical,
  Heart,
  Keyboard,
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
  Settings,
  Shuffle,
  SkipBack,
  SkipForward,
  Sliders,
  Sparkles,
  Square,
  ThumbsDown,
  ThumbsUp,
  Trash2,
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
  AuthMePayload,
  DislikeResponse,
  FavoriteItem,
  GuildSettingsPayload,
  GuildSummary,
  LyricsPayload,
  PlayerStatePayload,
  PlaylistItem,
  QueueBulkResponse,
  QueueVoteResponse,
  RadioStationItem,
  SmartDjResponse,
  TrackItem,
  apiRequest,
  clampLyricOffset,
  findActiveLyricIndex,
  formatDuration,
  readStoredLyricOffset,
  writeStoredLyricOffset,
} from "@/lib/bot-api";
import { BUILTIN_PRESETS } from "@/lib/filter-engine";

interface LivePlayerConsoleProps {
  auth: AuthMePayload | null;
  authLoading: boolean;
  guilds: GuildSummary[];
  selectedGuildId: string | null;
  onSelectGuild: (guildId: string) => void;
  selectedBotIndex: number;
  onSelectBotIndex: (idx: number) => void;
  playerState: PlayerStatePayload | null;
  displayPosition: number;
  wsConnected: boolean;
  apiOpts: ApiClientOptions;
  onStateUpdated: (state: PlayerStatePayload) => void;
  onRequestRefresh: () => void;
  onLogin: () => void;
  onOpenFilterStudio: () => void;
  onOpenCommands?: () => void;
  onOpenDeployGuide?: () => void;
}

type SideTab = "search" | "lyrics" | "library" | "settings";

const SMART_DJ_MOODS = [
  "Chill Lo-Fi",
  "Late-Night Synthwave",
  "High-Energy Workout",
  "Focus Instrumental",
  "Indie Sunset",
  "Party Hits",
] as const;

export function LivePlayerConsole({
  auth,
  authLoading,
  guilds,
  selectedGuildId,
  onSelectGuild,
  selectedBotIndex,
  onSelectBotIndex,
  playerState,
  displayPosition,
  wsConnected,
  apiOpts,
  onStateUpdated,
  onRequestRefresh,
  onLogin,
  onOpenFilterStudio,
  onOpenCommands,
  onOpenDeployGuide,
}: LivePlayerConsoleProps) {
  const [sideTab, setSideTab] = useState<SideTab>("search");
  const [targetVcId, setTargetVcId] = useState<string>("");
  const [actionBusy, setActionBusy] = useState(false);
  const [notice, setNotice] = useState<{ kind: "ok" | "err"; text: string } | null>(null);

  // Seek & volume drag previews
  const [scrubPos, setScrubPos] = useState<number | null>(null);
  const [draftVolume, setDraftVolume] = useState<number | null>(null);

  // Queue Drag-and-Drop + filter
  const [dragFromPos, setDragFromPos] = useState<number | null>(null);
  const [dragOverPos, setDragOverPos] = useState<number | null>(null);
  const [queueFilter, setQueueFilter] = useState("");
  const [confirmClear, setConfirmClear] = useState(false);
  const lastNonZeroVolumeRef = useRef<number>(80);

  // Search state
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
  const [lastSearchQuery, setLastSearchQuery] = useState("");
  const [directQuery, setDirectQuery] = useState("");
  const [radioStations, setRadioStations] = useState<RadioStationItem[]>([]);
  const [djPrompt, setDjPrompt] = useState("");
  const [djApplyFilter, setDjApplyFilter] = useState(false);

  // Lyrics state
  const [lyrics, setLyrics] = useState<LyricsPayload | null>(null);
  const [lyricsLoading, setLyricsLoading] = useState(false);
  const [lyricsError, setLyricsError] = useState<string | null>(null);
  const [lyricsTrackKey, setLyricsTrackKey] = useState<string>("");
  const [karaokeOpen, setKaraokeOpen] = useState(false);
  const [lyricOffsetMap, setLyricOffsetMap] = useState<Record<string, number>>({});
  const [dislikedUrls, setDislikedUrls] = useState<Record<string, boolean>>({});
  const [dislikesModalOpen, setDislikesModalOpen] = useState(false);
  const [editingPlaylistName, setEditingPlaylistName] = useState<string | null>(null);
  const [cloneShareCode, setCloneShareCode] = useState("");
  const [queueChip, setQueueChip] = useState<"all" | "mine" | "autoplay" | "upvoted">("all");
  const [selectedPositions, setSelectedPositions] = useState<number[]>([]);
  const [copiedShareCode, setCopiedShareCode] = useState<string | null>(null);
  const [shortcutsOpen, setShortcutsOpen] = useState(false);
  const activeLyricRef = useRef<HTMLButtonElement | null>(null);

  // Library state (Playlists + Favorites)
  const [playlists, setPlaylists] = useState<PlaylistItem[]>([]);
  const [favorites, setFavorites] = useState<FavoriteItem[]>([]);
  const [libraryLoading, setLibraryLoading] = useState(false);
  const [libraryError, setLibraryError] = useState<string | null>(null);
  const [newPlaylistName, setNewPlaylistName] = useState("");
  const [newPlaylistVis, setNewPlaylistVis] = useState<"private" | "shared">("private");
  const [saveCurrentQueue, setSaveCurrentQueue] = useState(true);

  // Settings state
  const [guildSettings, setGuildSettings] = useState<GuildSettingsPayload | null>(null);
  const [canEditSettings, setCanEditSettings] = useState(false);
  const [settingsLoading, setSettingsLoading] = useState(false);
  const [settingsError, setSettingsError] = useState<string | null>(null);
  const prefersReducedMotion = useReducedMotion();

  const selectedGuild = useMemo(
    () => guilds.find((g) => g.id === selectedGuildId) ?? null,
    [guilds, selectedGuildId],
  );

  const favoriteUrls = useMemo(() => new Set(favorites.map((f) => f.url)), [favorites]);
  const isCurrentFavorited = Boolean(
    playerState?.current && favoriteUrls.has(playerState.current.webpageUrl),
  );

  const showNotice = useCallback((kind: "ok" | "err", text: string) => {
    setNotice({ kind, text });
  }, []);

  const postAction = useCallback(
    async (subpath: string, body?: Record<string, unknown>, method: "POST" | "DELETE" = "POST") => {
      if (!selectedGuildId) {
        return;
      }
      setActionBusy(true);
      setNotice(null);
      try {
        const sep = subpath.includes("?") ? "&" : "?";
        const url = `${subpath}${sep}bot_index=${selectedBotIndex}`;
        const res = await apiRequest<{ ok?: boolean; state?: PlayerStatePayload; message?: string }>(
          url,
          {
            method,
            ...(method !== "DELETE"
              ? { body: JSON.stringify({ botIndex: selectedBotIndex, ...(body || {}) }) }
              : {}),
          },
          apiOpts,
        );
        if (res.state) {
          onStateUpdated(res.state);
        } else {
          onRequestRefresh();
        }
        if (res.message) {
          showNotice("ok", res.message);
        }
      } catch (err) {
        showNotice("err", err instanceof Error ? err.message : "Action failed.");
      } finally {
        setActionBusy(false);
      }
    },
    [selectedGuildId, selectedBotIndex, apiOpts, onStateUpdated, onRequestRefresh, showNotice],
  );

  useEffect(() => {
    const vol = playerState?.volume;
    if (typeof vol === "number" && vol > 0) {
      lastNonZeroVolumeRef.current = vol;
    }
  }, [playerState?.volume]);

  // Dialog shortcuts work for all authenticated views; playback shortcuts require control.
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.metaKey || e.ctrlKey || e.altKey) {
        return;
      }
      if (e.key === "Escape" && shortcutsOpen) {
        e.preventDefault();
        setShortcutsOpen(false);
        return;
      }
      if (e.key === "?" && !isEditableShortcutTarget(e.target as HTMLElement | null)) {
        if (isAnyModalOpen()) {
          return;
        }
        e.preventDefault();
        setShortcutsOpen(true);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [shortcutsOpen]);

  // Global keyboard shortcuts (Space play/pause, ArrowLeft/ArrowRight ±10s, M mute)
  useEffect(() => {
    if (!auth?.authenticated || !selectedGuildId || !playerState?.permissions.canControl) {
      return;
    }
    const onKeyDown = (e: KeyboardEvent) => {
      const target = e.target as HTMLElement | null;
      if (isGlobalShortcutBlocked(target) || e.metaKey || e.ctrlKey || e.altKey) {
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
      } else if (e.key === "l" || e.key === "L") {
        e.preventDefault();
        setSideTab("lyrics");
      } else if (e.key === "f" || e.key === "F") {
        e.preventDefault();
        setSideTab("lyrics");
        setKaraokeOpen((v) => !v);
      } else if ((e.key === "u" || e.key === "U") && playerState.canUndo) {
        e.preventDefault();
        void postAction(`/guilds/${selectedGuildId}/queue/undo`);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [auth?.authenticated, selectedGuildId, playerState, displayPosition, postAction]);

  // Load favorites and playlists on sign-in / guild switch
  const loadLibrary = useCallback(async () => {
    if (!auth?.authenticated || !selectedGuildId) {
      return;
    }
    setLibraryLoading(true);
    setLibraryError(null);
    try {
      const [plRes, favRes] = await Promise.all([
        apiRequest<{ playlists: PlaylistItem[] }>(
          `/guilds/${selectedGuildId}/playlists`,
          { method: "GET" },
          apiOpts,
        ),
        apiRequest<{ favorites: FavoriteItem[] }>("/favorites", { method: "GET" }, apiOpts),
      ]);
      setPlaylists(plRes.playlists ?? []);
      setFavorites(favRes.favorites ?? []);
    } catch {
      setLibraryError("Could not load playlists and favorites.");
    } finally {
      setLibraryLoading(false);
    }
  }, [auth?.authenticated, selectedGuildId, apiOpts]);

  const loadSettings = useCallback(async () => {
    if (!auth?.authenticated || !selectedGuildId) {
      return;
    }
    setSettingsLoading(true);
    setSettingsError(null);
    try {
      const res = await apiRequest<{
        canEdit: boolean;
        settings: GuildSettingsPayload;
      }>(`/guilds/${selectedGuildId}/settings`, { method: "GET" }, apiOpts);
      setGuildSettings(res.settings);
      setCanEditSettings(Boolean(res.canEdit));
    } catch {
      setSettingsError("Could not load server settings.");
    } finally {
      setSettingsLoading(false);
    }
  }, [auth?.authenticated, selectedGuildId, apiOpts]);

  useEffect(() => {
    if (!auth?.authenticated || !selectedGuildId) {
      return;
    }
    let active = true;
    Promise.resolve()
      .then(() => {
        if (!active) {
          return null;
        }
        setLibraryLoading(true);
        setSettingsLoading(true);
        setLibraryError(null);
        setSettingsError(null);
        return Promise.allSettled([
          apiRequest<{ playlists: PlaylistItem[] }>(
            `/guilds/${selectedGuildId}/playlists`,
            { method: "GET" },
            apiOpts,
          ),
          apiRequest<{ favorites: FavoriteItem[] }>("/favorites", { method: "GET" }, apiOpts),
          apiRequest<{ canEdit: boolean; settings: GuildSettingsPayload }>(
            `/guilds/${selectedGuildId}/settings`,
            { method: "GET" },
            apiOpts,
          ),
          apiRequest<{ stations: RadioStationItem[] }>("/radio/stations", {
            method: "GET",
          }, apiOpts),
        ]);
      })
      .then((results) => {
        if (!active || !results) {
          return;
        }
        const [plRes, favRes, stRes, radioRes] = results;
        if (plRes.status === "fulfilled" && favRes.status === "fulfilled") {
          setPlaylists(plRes.value.playlists ?? []);
          setFavorites(favRes.value.favorites ?? []);
        } else {
          setLibraryError("Could not load playlists and favorites.");
        }
        if (stRes.status === "fulfilled") {
          setGuildSettings(stRes.value.settings);
          setCanEditSettings(Boolean(stRes.value.canEdit));
        } else {
          setSettingsError("Could not load server settings.");
        }
        if (radioRes.status === "fulfilled") {
          setRadioStations(radioRes.value.stations ?? []);
        }
        setLibraryLoading(false);
        setSettingsLoading(false);
      });
    return () => {
      active = false;
    };
  }, [auth?.authenticated, selectedGuildId, apiOpts]);

  const currentTrackUrl = playerState?.current?.webpageUrl ?? "";
  const fetchLyricsForCurrent = useCallback(async () => {
    if (!selectedGuildId || !currentTrackUrl) {
      setLyrics(null);
      setLyricsError(null);
      return;
    }
    setLyricsLoading(true);
    setLyricsError(null);
    try {
      const res = await apiRequest<{ lyrics: LyricsPayload | null }>(
        `/guilds/${selectedGuildId}/lyrics?bot_index=${selectedBotIndex}`,
        { method: "GET" },
        apiOpts,
      );
      setLyrics(res.lyrics);
      setLyricsTrackKey(currentTrackUrl);
    } catch {
      setLyrics(null);
      setLyricsError("Could not load lyrics from LRCLIB. Check your connection and retry.");
    } finally {
      setLyricsLoading(false);
    }
  }, [selectedGuildId, selectedBotIndex, currentTrackUrl, apiOpts]);

  useEffect(() => {
    if (sideTab !== "lyrics" || !selectedGuildId || !currentTrackUrl || currentTrackUrl === lyricsTrackKey) {
      return;
    }
    let active = true;
    Promise.resolve()
      .then(() => {
        if (!active) {
          return null;
        }
        setLyricsLoading(true);
        setLyricsError(null);
        return apiRequest<{ lyrics: LyricsPayload | null }>(
          `/guilds/${selectedGuildId}/lyrics?bot_index=${selectedBotIndex}`,
          { method: "GET" },
          apiOpts,
        );
      })
      .then((res) => {
        if (active && res) {
          setLyrics(res.lyrics);
          setLyricsTrackKey(currentTrackUrl);
        }
      })
      .catch(() => {
        if (active) {
          setLyrics(null);
          setLyricsError("Could not load lyrics from LRCLIB. Check your connection and retry.");
        }
      })
      .finally(() => {
        if (active) {
          setLyricsLoading(false);
        }
      });
    return () => {
      active = false;
    };
  }, [sideTab, selectedGuildId, selectedBotIndex, currentTrackUrl, lyricsTrackKey, apiOpts]);

  // Active lyric index calculation (persisted per-track offset via localStorage)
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
    if (sideTab === "lyrics" && activeLyricRef.current) {
      activeLyricRef.current.scrollIntoView({
        behavior: prefersReducedMotion ? "auto" : "smooth",
        block: "center",
      });
    }
  }, [activeLyricIndex, sideTab, prefersReducedMotion]);

  // Search handler
  const handleSearch = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedGuildId || !searchQuery.trim()) {
      return;
    }
    const submittedQuery = searchQuery.trim();
    setSearching(true);
    setNotice(null);
    try {
      const res = await apiRequest<{
        results: TrackItem[];
        playlist?: { title: string; url: string; count: number; truncated: boolean };
      }>(
        `/guilds/${selectedGuildId}/search?q=${encodeURIComponent(submittedQuery)}&source=${searchSource}`,
        { method: "GET" },
        apiOpts,
      );
      setSearchResults(res.results ?? []);
      setPlaylistInfo(res.playlist ?? null);
      setLastSearchQuery(submittedQuery);
    } catch (err) {
      setSearchResults([]);
      setPlaylistInfo(null);
      showNotice("err", err instanceof Error ? err.message : "Search failed.");
    } finally {
      setSearching(false);
    }
  };

  const handlePlayQuery = async (queryText: string, playNext = false) => {
    if (!selectedGuildId || !queryText.trim()) {
      return;
    }
    await postAction(`/guilds/${selectedGuildId}/play`, {
      query: queryText.trim(),
      playNext,
      ...(targetVcId ? { voiceChannelId: targetVcId } : {}),
    });
    setDirectQuery("");
  };

  const runSmartDj = async (rawPrompt: string) => {
    const prompt = rawPrompt.trim();
    if (!selectedGuildId || !prompt) {
      return;
    }
    setActionBusy(true);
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
            ...(targetVcId ? { voiceChannelId: targetVcId } : {}),
          }),
        },
        apiOpts,
      );
      if (res.state) {
        onStateUpdated(res.state);
      } else {
        onRequestRefresh();
      }
      setDjPrompt("");
      const filterNote =
        djApplyFilter && res.filterApplied === false
          ? " (filter unchanged: DJ or track-control permission required)"
          : "";
      showNotice(
        "ok",
        `Smart DJ (${res.moodLabel}): queued ${res.queuedCount} track${res.queuedCount === 1 ? "" : "s"}${filterNote}.`,
      );
    } catch (err) {
      showNotice("err", err instanceof Error ? err.message : "Smart DJ failed.");
    } finally {
      setActionBusy(false);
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
    setActionBusy(true);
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
        onStateUpdated(res.state);
      } else {
        onRequestRefresh();
      }
      const movedNote = res.newPosition !== position ? ` (moved to #${res.newPosition})` : "";
      showNotice(
        "ok",
        res.upvoted
          ? `Upvoted '${res.title}'${movedNote}.`
          : `Removed upvote for '${res.title}'.`,
      );
    } catch (err) {
      showNotice("err", err instanceof Error ? err.message : "Could not vote on track.");
    } finally {
      setActionBusy(false);
    }
  };

  const handleDropReorder = async (targetPos: number) => {
    if (!selectedGuildId || dragFromPos == null || dragFromPos === targetPos) {
      setDragFromPos(null);
      setDragOverPos(null);
      return;
    }
    const from = dragFromPos;
    setDragFromPos(null);
    setDragOverPos(null);
    await postAction(`/guilds/${selectedGuildId}/queue/reorder`, {
      fromPos: from,
      toPos: targetPos,
    });
  };

  const handleToggleFavorite = async () => {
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
      await loadLibrary();
      showNotice(
        "ok",
        res.favorited ? `Saved '${cur.title}' to favorites.` : `Removed '${cur.title}' from favorites.`,
      );
    } catch (err) {
      showNotice("err", err instanceof Error ? err.message : "Could not toggle favorite.");
    }
  };

  const handleToggleDislike = async (skipAfter = false) => {
    if (!selectedGuildId || !playerState?.current) {
      return;
    }
    const cur = playerState.current;
    const isCurrentlyDisliked = Boolean(dislikedUrls[cur.webpageUrl]) && !skipAfter;
    try {
      const res = await apiRequest<DislikeResponse>(
        `/guilds/${selectedGuildId}/player/dislike?bot_index=${selectedBotIndex}`,
        {
          method: "POST",
          body: JSON.stringify({
            undo: isCurrentlyDisliked,
            skip: skipAfter,
            botIndex: selectedBotIndex,
          }),
        },
        apiOpts,
      );
      setDislikedUrls((prev) => ({ ...prev, [cur.webpageUrl]: res.disliked }));
      if (res.state) {
        onStateUpdated(res.state);
      }
      showNotice(
        "ok",
        skipAfter
          ? `Skipped and downweighted '${cur.title}'.`
          : res.disliked
            ? `Downweighted '${cur.title}' in autoplay.`
            : `Removed dislike for '${cur.title}'.`,
      );
    } catch (err) {
      showNotice("err", err instanceof Error ? err.message : "Could not update dislike.");
    }
  };

  const handleBulkQueueAction = async (action: "remove" | "move_top") => {
    if (!selectedGuildId || selectedPositions.length === 0) {
      return;
    }
    setActionBusy(true);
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
        onStateUpdated(res.state);
      }
      showNotice(
        "ok",
        action === "remove"
          ? `Removed ${res.affected} selected track${res.affected === 1 ? "" : "s"}.`
          : `Moved ${res.affected} selected track${res.affected === 1 ? "" : "s"} to top.`,
      );
    } catch (err) {
      showNotice("err", err instanceof Error ? err.message : "Bulk queue action failed.");
    } finally {
      setActionBusy(false);
    }
  };

  const handleClonePlaylist = async (e: React.FormEvent) => {
    e.preventDefault();
    const code = cloneShareCode.trim().toUpperCase();
    if (!selectedGuildId || !code) {
      return;
    }
    setActionBusy(true);
    try {
      const res = await apiRequest<{ ok: boolean; playlist: PlaylistItem }>(
        `/guilds/${selectedGuildId}/playlists/clone`,
        { method: "POST", body: JSON.stringify({ shareCode: code }) },
        apiOpts,
      );
      setCloneShareCode("");
      await loadLibrary();
      showNotice("ok", `Cloned playlist '${res.playlist.name}' to your library.`);
    } catch (err) {
      showNotice("err", err instanceof Error ? err.message : "Could not clone playlist.");
    } finally {
      setActionBusy(false);
    }
  };

  const handleCreatePlaylist = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedGuildId || !newPlaylistName.trim()) {
      return;
    }
    setActionBusy(true);
    try {
      await apiRequest(
        `/guilds/${selectedGuildId}/playlists`,
        {
          method: "POST",
          body: JSON.stringify({
            name: newPlaylistName.trim(),
            visibility: newPlaylistVis,
            fromQueue: saveCurrentQueue,
            botIndex: selectedBotIndex,
          }),
        },
        apiOpts,
      );
      setNewPlaylistName("");
      await loadLibrary();
      showNotice("ok", "Playlist created.");
    } catch (err) {
      showNotice("err", err instanceof Error ? err.message : "Could not create playlist.");
    } finally {
      setActionBusy(false);
    }
  };

  const handleDeletePlaylist = async (playlistName: string) => {
    if (!selectedGuildId) {
      return;
    }
    setActionBusy(true);
    try {
      await apiRequest(
        `/guilds/${selectedGuildId}/playlists/${encodeURIComponent(playlistName)}`,
        { method: "DELETE" },
        apiOpts,
      );
      await loadLibrary();
      showNotice("ok", `Deleted playlist '${playlistName}'.`);
    } catch (err) {
      showNotice("err", err instanceof Error ? err.message : "Could not delete playlist.");
    } finally {
      setActionBusy(false);
    }
  };

  const handleSaveSettings = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedGuildId || !guildSettings) {
      return;
    }
    setActionBusy(true);
    setNotice(null);
    try {
      const res = await apiRequest<{ settings: GuildSettingsPayload }>(
        `/guilds/${selectedGuildId}/settings`,
        {
          method: "PATCH",
          body: JSON.stringify(guildSettings),
        },
        apiOpts,
      );
      setGuildSettings(res.settings);
      showNotice("ok", "Server settings updated.");
    } catch (err) {
      showNotice("err", err instanceof Error ? err.message : "Could not save settings.");
    } finally {
      setActionBusy(false);
    }
  };

  // Unauthenticated gate
  if (authLoading) {
    return (
      <div className="rounded-lg border border-white/10 bg-[#121722] p-8 text-center text-sm text-slate-400">
        Checking Discord session...
      </div>
    );
  }

  if (!auth?.authenticated) {
    return (
      <div className="space-y-8">
        <section className="overflow-hidden rounded-xl border border-white/10 bg-[#111620] grid lg:grid-cols-12 items-stretch">
          <div className="lg:col-span-7 flex flex-col justify-between gap-6 p-6 sm:p-8 lg:p-10">
            <div className="space-y-4">
              <div className="space-y-2">
                <p className="text-xs font-medium text-indigo-300">
                  Companion Console
                </p>
                <h2 className="text-2xl sm:text-3xl font-semibold tracking-tight text-slate-50 leading-tight">
                  Precision audio control for your Discord voice channels
                </h2>
              </div>
              <p className="text-sm text-slate-300 leading-relaxed max-w-xl">
                Connect your Discord account to manage live playback, reorder queues with
                drag-and-drop, shape 10-band FFmpeg DSP filters, organize server playlists, and
                follow synced LRCLIB lyrics.
              </p>

              {!auth?.oauthConfigured ? (
                <div className="border-t border-white/10 pt-4 space-y-2.5">
                  <p className="text-xs font-medium text-amber-300">
                    Bot API not connected. Finish setup to enable live voice control (no demo playback):
                  </p>
                  <ol className="space-y-1.5 text-xs text-slate-300 list-decimal list-inside leading-relaxed">
                    <li>
                      Copy <code className="font-mono text-slate-100">.env.example</code> to{" "}
                      <code className="font-mono text-slate-100">.env</code> and set{" "}
                      <code className="font-mono text-slate-100">DISCORD_TOKEN</code>,{" "}
                      <code className="font-mono text-slate-100">SZECKBOT_API_ENABLED=true</code>,{" "}
                      <code className="font-mono text-slate-100">DISCORD_CLIENT_ID</code>, and{" "}
                      <code className="font-mono text-slate-100">DISCORD_CLIENT_SECRET</code>.
                    </li>
                    <li>
                      Run <code className="font-mono text-slate-100">python -m szeckbot --check</code>{" "}
                      and start the bot process.
                    </li>
                    <li>Reload this console and sign in with Discord.</li>
                  </ol>
                </div>
              ) : (
                <p className="border-t border-white/10 pt-4 text-xs text-emerald-300">
                  Bot API reachable. Sign in with Discord to control your shared servers.
                </p>
              )}
            </div>

            <div className="flex flex-wrap items-center gap-4 pt-1">
              <button
                type="button"
                disabled={!auth?.oauthConfigured}
                onClick={onLogin}
                className="inline-flex min-h-[42px] items-center justify-center rounded-md bg-indigo-500 px-5 py-2.5 text-sm font-semibold text-white hover:bg-indigo-400 disabled:opacity-45 disabled:cursor-not-allowed transition-colors cursor-pointer"
              >
                Sign in with Discord
              </button>

              <div className="flex flex-wrap items-center gap-4 text-xs text-slate-300">
                <button
                  type="button"
                  onClick={onOpenFilterStudio}
                  className="inline-flex items-center gap-1.5 hover:text-white transition-colors cursor-pointer"
                >
                  <Sliders className="h-3.5 w-3.5 text-indigo-400" />
                  Filter Studio
                </button>
                {onOpenCommands && (
                  <button
                    type="button"
                    onClick={onOpenCommands}
                    className="inline-flex items-center gap-1.5 hover:text-white transition-colors cursor-pointer"
                  >
                    <ListMusic className="h-3.5 w-3.5 text-slate-400" />
                    Commands
                  </button>
                )}
                {onOpenDeployGuide && (
                  <button
                    type="button"
                    onClick={onOpenDeployGuide}
                    className="inline-flex items-center gap-1.5 hover:text-white transition-colors cursor-pointer"
                  >
                    <Settings className="h-3.5 w-3.5 text-slate-400" />
                    Setup Guide
                  </button>
                )}
              </div>
            </div>
          </div>

          <div className="lg:col-span-5 relative min-h-[240px] lg:min-h-full border-t lg:border-t-0 lg:border-l border-white/10 bg-gradient-to-br from-[#161C2B] via-[#0F131D] to-[#0B0E14]">
            <Image
              src="/images/szeckbot-studio-hero.jpg"
              alt="Szeckbot obsidian audio mastering console"
              fill
              priority
              sizes="(max-width: 1024px) 100vw, 42vw"
              referrerPolicy="no-referrer"
              className="object-cover"
            />
            <div className="absolute inset-0 bg-gradient-to-t from-[#0B0E14]/85 via-[#0B0E14]/25 to-transparent" />
            <div className="absolute bottom-4 left-4 right-4 flex items-center justify-between text-xs text-slate-300">
              <span className="font-medium text-slate-100">Multi-bot voice engine</span>
              <span className="font-mono text-[11px] text-slate-400">FFmpeg · Lavalink</span>
            </div>
          </div>
        </section>

        <section className="grid gap-6 border-t border-white/10 pt-6 md:grid-cols-3">
          <div className="space-y-1.5">
            <h3 className="text-sm font-medium text-slate-100">Multi-bot orchestra</h3>
            <p className="text-xs text-slate-400 leading-relaxed">
              Route primary and worker bots to separate voice channels within the same Discord
              server without queue collisions.
            </p>
          </div>
          <div className="space-y-1.5 md:border-l md:border-white/10 md:pl-6">
            <h3 className="text-sm font-medium text-slate-100">Discord permission parity</h3>
            <p className="text-xs text-slate-400 leading-relaxed">
              Access rules mirror Discord roles directly: listeners queue and vote-skip, requesters
              manage their tracks, and DJs or admins control transport and settings.
            </p>
          </div>
          <div className="space-y-1.5 md:border-l md:border-white/10 md:pl-6">
            <h3 className="text-sm font-medium text-slate-100">Direct self-hosted architecture</h3>
            <p className="text-xs text-slate-400 leading-relaxed">
              Live WebSocket state synced straight from the Python{" "}
              <code className="font-mono text-slate-300">aiohttp</code> server and SQLite WAL
              storage with no third-party paywalls.
            </p>
          </div>
        </section>
      </div>
    );
  }

  if (guilds.length === 0) {
    return (
      <div className="rounded-lg border border-white/10 bg-[#121722] p-8 text-center space-y-3">
        <p className="text-sm font-semibold text-slate-100">No shared Discord servers found</p>
        <p className="text-xs text-slate-400 max-w-md mx-auto">
          Make sure Szeckbot is invited to at least one server where you are a member, then refresh.
        </p>
        <div className="flex flex-wrap items-center justify-center gap-2">
          <button
            type="button"
            onClick={onRequestRefresh}
            className="inline-flex h-10 items-center rounded-md bg-indigo-500 px-4 text-xs font-semibold text-white hover:bg-indigo-400 cursor-pointer"
          >
            Refresh servers
          </button>
          <button
            type="button"
            onClick={onOpenDeployGuide}
            className="inline-flex h-10 items-center rounded-md border border-white/10 px-4 text-xs font-medium text-slate-200 hover:bg-white/10 cursor-pointer"
          >
            Invite guide
          </button>
        </div>
      </div>
    );
  }

  const current = playerState?.current ?? null;
  const duration = current?.duration ?? 0;
  const effectivePos = scrubPos ?? displayPosition;
  const canControl = Boolean(playerState?.permissions.canControl);
  const isPlaying = playerState?.state === "playing";
  const isPaused = playerState?.state === "paused";
  const isActive = isPlaying || isPaused;
  const activeBackend = (playerState?.activeBackend ?? playerState?.audioBackend ?? "ffmpeg").toUpperCase();
  const totalQueueSeconds = (playerState?.queue ?? []).reduce(
    (sum, item) => sum + (item.duration ?? 0),
    0,
  );
  const normalizedQueueFilter = queueFilter.trim().toLowerCase();
  const isQueueFiltered = Boolean(normalizedQueueFilter) || queueChip !== "all";
  const visibleQueue = (playerState?.queue ?? []).filter((item) => {
    if (queueChip === "mine" && item.requesterId !== auth.user?.id) {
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

  return (
    <div className="space-y-5">
      {/* Server, Voice Target & Orchestra Switcher */}
      <div className="rounded-lg border border-white/10 bg-[#121722] p-4 flex flex-col gap-4 lg:flex-row lg:items-center lg:justify-between">
        <div className="flex flex-wrap items-center gap-3">
          <div className="space-y-1">
            <label
              htmlFor="guild-select"
              className="block text-[11px] font-medium uppercase tracking-wider text-slate-400"
            >
              Server
            </label>
            <select
              id="guild-select"
              value={selectedGuildId ?? ""}
              onChange={(e) => onSelectGuild(e.target.value)}
              className="h-10 rounded-md border border-white/10 bg-[#0D111A] px-3 text-xs font-medium text-slate-100 focus:border-indigo-400 focus:outline-none"
            >
              {guilds.map((g) => (
                <option key={g.id} value={g.id}>
                  {g.name} ({g.role.toUpperCase()}
                  {g.activePlayers > 0 ? ` · ${g.activePlayers} active` : ""})
                </option>
              ))}
            </select>
          </div>

          {selectedGuild && selectedGuild.voiceChannels.length > 0 && (
            <div className="space-y-1">
              <label
                htmlFor="vc-select"
                className="block text-[11px] font-medium uppercase tracking-wider text-slate-400"
              >
                Target Voice Channel
              </label>
              <select
                id="vc-select"
                value={targetVcId}
                onChange={(e) => setTargetVcId(e.target.value)}
                className="h-10 rounded-md border border-white/10 bg-[#0D111A] px-3 text-xs text-slate-200 focus:border-indigo-400 focus:outline-none"
              >
                <option value="">Auto (Follow your current VC)</option>
                {selectedGuild.voiceChannels.map((vc) => (
                  <option key={vc.id} value={vc.id}>
                    {vc.name}
                  </option>
                ))}
              </select>
            </div>
          )}
        </div>

        {/* Orchestra Instance Switcher */}
        <div className="space-y-1">
          <div className="flex items-center justify-between gap-3 text-[11px] font-medium uppercase tracking-wider text-slate-400">
            <span>Orchestra Instance</span>
            <span className="font-mono text-[11px] text-slate-400">
              {wsConnected ? "LIVE WS" : "POLLING"} · {activeBackend}
              {playerState?.opusPassthrough && activeBackend === "FFMPEG" ? " (OPUS DIRECT)" : ""} ·{" "}
              {playerState?.permissions.role.toUpperCase() ?? "LISTENER"}
            </span>
          </div>
          <div className="flex flex-wrap gap-1.5">
            {(playerState?.orchestra ?? [{ botIndex: 0, role: "primary", name: "Primary Bot", status: "ready", ready: true, voiceChannelId: null, activePlayers: 0 }]).map(
              (bot) => {
                const selected = selectedBotIndex === bot.botIndex;
                return (
                  <button
                    key={bot.botIndex}
                    type="button"
                    onClick={() => onSelectBotIndex(bot.botIndex)}
                    className={`inline-flex h-10 items-center gap-2 rounded-md border px-3 text-xs font-medium transition-colors cursor-pointer ${
                      selected
                        ? "border-indigo-400/70 bg-indigo-500/20 text-indigo-100"
                        : "border-white/10 bg-[#0D111A] text-slate-300 hover:bg-white/10"
                    }`}
                  >
                    <Bot className="h-3.5 w-3.5 text-indigo-400" />
                    <span>{bot.botIndex === 0 ? "Primary" : `Bot #${bot.botIndex + 1}`}</span>
                    {bot.voiceChannelId && (
                      <span className="font-mono text-[10px] text-emerald-400">IN VC</span>
                    )}
                  </button>
                );
              },
            )}
          </div>
        </div>
      </div>

      {notice && (
        <div
          role={notice.kind === "err" ? "alert" : "status"}
          aria-live={notice.kind === "err" ? "assertive" : "polite"}
          className={`flex items-center justify-between gap-2 rounded-md border px-3.5 py-2.5 text-xs ${
            notice.kind === "ok"
              ? "border-emerald-500/30 bg-emerald-500/10 text-emerald-300"
              : "border-rose-500/30 bg-rose-500/10 text-rose-200"
          }`}
        >
          <span>{notice.text}</span>
          <button
            type="button"
            onClick={() => setNotice(null)}
            aria-label="Dismiss notification"
            className="inline-flex h-10 w-10 shrink-0 items-center justify-center rounded opacity-80 hover:opacity-100 hover:bg-white/10 cursor-pointer"
          >
            <X className="h-4 w-4" />
          </button>
        </div>
      )}

      {/* Main Split: Left (Player + Queue) / Right (Studio Tabs) */}
      <div className="grid gap-5 lg:grid-cols-12">
        <div className="space-y-5 lg:col-span-7">
          {/* Now Playing Console */}
          <div className="rounded-lg border border-white/10 bg-[#121722] p-5 space-y-5">
            <div className="flex flex-col gap-4 sm:flex-row sm:items-center">
              <div className="relative h-24 w-24 shrink-0 overflow-hidden rounded-md border border-white/10 bg-[#0D111A] flex items-center justify-center">
                {current?.thumbnailUrl ? (
                  // eslint-disable-next-line @next/next/no-img-element
                  <img
                    src={current.thumbnailUrl}
                    alt={current.title}
                    referrerPolicy="no-referrer"
                    className="h-full w-full object-cover"
                  />
                ) : (
                  <Disc3
                    className={`h-10 w-10 text-slate-600 ${isPlaying ? "animate-spin" : ""}`}
                    style={isPlaying ? { animationDuration: "6s" } : undefined}
                  />
                )}
              </div>

              <div className="min-w-0 flex-1 space-y-1.5">
                <div className="flex items-start justify-between gap-2">
                  <div className="min-w-0">
                    <h3 className="truncate text-base font-semibold text-slate-100">
                      {current ? current.title : "Nothing Playing"}
                    </h3>
                    <p className="truncate text-sm text-slate-400">
                      {current
                        ? current.artist
                        : "Queue a track from Search, URL, or Favorites to begin."}
                    </p>
                  </div>
                  {current && (
                    <div className="flex items-center gap-1.5 shrink-0">
                      <button
                        type="button"
                        onClick={() => void handleToggleFavorite()}
                        aria-label="Toggle favorite"
                        title={isCurrentFavorited ? "Remove from favorites" : "Save to favorites"}
                        className={`inline-flex h-10 w-10 items-center justify-center rounded-md border border-white/10 bg-[#0D111A] hover:bg-white/10 cursor-pointer ${
                          isCurrentFavorited ? "text-rose-400" : "text-slate-400"
                        }`}
                      >
                        <Heart
                          className={`h-4 w-4 ${isCurrentFavorited ? "fill-rose-400" : ""}`}
                        />
                      </button>
                      {canControl && (
                        <>
                          <button
                            type="button"
                            onClick={() => void handleToggleDislike(false)}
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
                            className={`inline-flex h-10 w-10 items-center justify-center rounded-md border border-white/10 bg-[#0D111A] hover:bg-white/10 cursor-pointer ${
                              dislikedUrls[current.webpageUrl]
                                ? "text-amber-300 border-amber-400/40 bg-amber-500/10"
                                : "text-slate-400"
                            }`}
                          >
                            <ThumbsDown className="h-4 w-4" />
                          </button>
                          <button
                            type="button"
                            onClick={() => void handleToggleDislike(true)}
                            aria-label="Skip and downweight in autoplay"
                            title="Skip and play less like this"
                            className="inline-flex h-10 items-center gap-1 rounded-md border border-white/10 bg-[#0D111A] px-2 text-[11px] font-medium text-slate-300 hover:border-amber-400/40 hover:text-amber-200 hover:bg-amber-500/10 cursor-pointer"
                          >
                            <SkipForward className="h-3.5 w-3.5" />
                            <span className="hidden sm:inline">Skip &amp; Less</span>
                          </button>
                        </>
                      )}
                    </div>
                  )}
                </div>

                {current && (
                  <p className="font-mono text-[11px] text-slate-400 truncate">
                    {current.provider.toUpperCase()} ·{" "}
                    {current.isLive ? "LIVE STREAM" : formatDuration(current.duration)} · req.{" "}
                    {current.requesterName || "Unknown"}
                  </p>
                )}

                {playerState?.voiceChannel && (
                  <p className="font-mono text-[11px] text-emerald-400 flex items-center gap-1.5">
                    <Users className="h-3.5 w-3.5" />
                    {playerState.voiceChannel.name} ({playerState.voiceChannel.members.length}{" "}
                    listeners)
                  </p>
                )}

                {isPlaying && (playerState?.audioLevel || playerState?.bufferHealth || playerState?.lavalinkHealth) && (
                  <div className="flex flex-wrap items-center gap-3 pt-1 font-mono text-[10px] text-slate-400">
                    {activeBackend === "LAVALINK" && playerState?.lavalinkHealth ? (
                      <>
                        <span className="tabular-nums text-emerald-400/90" title="Active Lavalink Audio Node">
                          {playerState.lavalinkHealth.nodeName}
                          {playerState.lavalinkHealth.pingMs != null
                            ? ` · ${playerState.lavalinkHealth.pingMs} ms`
                            : ""}
                        </span>
                        <span
                          className={`tabular-nums ${
                            playerState.lavalinkHealth.framesDeficit > 0 ||
                            playerState.lavalinkHealth.framesNulled > 0
                              ? "text-amber-300"
                              : "text-slate-300"
                          }`}
                          title="Lavalink Audio Frame Deficit / Nulled Frames"
                        >
                          {playerState.lavalinkHealth.sourceMode === "http-bridge"
                            ? "HTTP BRIDGE"
                            : "NATIVE"}{" "}
                          · {playerState.lavalinkHealth.framesDeficit}/
                          {playerState.lavalinkHealth.framesNulled} drops
                        </span>
                      </>
                    ) : (
                      <>
                        {playerState?.audioLevel && (
                          <div className="flex items-center gap-1.5" title="Live Voice PCM Signal">
                            <span>DSP</span>
                            <div className="h-1.5 w-20 overflow-hidden rounded-full bg-white/10">
                              <div
                                className="h-full bg-indigo-400 transition-[width] duration-100"
                                style={{
                                  width: `${Math.min(100, Math.round(playerState.audioLevel.rms * 240))}%`,
                                }}
                              />
                            </div>
                            <span className="tabular-nums text-slate-300">
                              {Math.round(playerState.audioLevel.peak * 100)}% pk
                            </span>
                          </div>
                        )}
                        {playerState?.bufferHealth && activeBackend === "FFMPEG" && (
                          <span
                            className={`tabular-nums ${
                              playerState.bufferHealth.underruns > 0
                                ? "text-amber-300"
                                : "text-emerald-400/90"
                            }`}
                            title="PCM Ring Buffer Depth & Underrun Count"
                          >
                            BUF {(playerState.bufferHealth.bufferFrames * 0.02).toFixed(2)}s ·{" "}
                            {playerState.bufferHealth.underruns} drops
                          </span>
                        )}
                      </>
                    )}
                  </div>
                )}
              </div>
            </div>

            {/* Seek Timeline */}
            <div className="space-y-1.5">
              <input
                type="range"
                min={0}
                max={Math.max(1, duration)}
                step={1}
                disabled={!current || !duration || current.isLive || !canControl}
                value={duration ? Math.min(duration, Math.floor(effectivePos)) : 0}
                onChange={(e) => setScrubPos(Number(e.target.value))}
                onPointerUp={() => {
                  if (scrubPos != null && selectedGuildId) {
                    const target = scrubPos;
                    setScrubPos(null);
                    void postAction(`/guilds/${selectedGuildId}/player/seek`, {
                      seconds: target,
                    });
                  }
                }}
                onPointerCancel={() => setScrubPos(null)}
                onKeyUp={() => {
                  if (scrubPos != null && selectedGuildId) {
                    const target = scrubPos;
                    setScrubPos(null);
                    void postAction(`/guilds/${selectedGuildId}/player/seek`, {
                      seconds: target,
                    });
                  }
                }}
                aria-label="Track seek bar"
                className="w-full cursor-pointer disabled:opacity-45"
              />
              <div className="flex justify-between font-mono text-[11px] text-slate-400 tabular-nums">
                <span>{formatDuration(effectivePos)}</span>
                <span>{current?.isLive ? "LIVE" : formatDuration(duration)}</span>
              </div>
              {current?.chapters && current.chapters.length > 0 && !current.isLive && (
                <div
                  className="flex items-center gap-1.5 overflow-x-auto pt-1 pb-0.5"
                  aria-label="Track chapters"
                >
                  {current.chapters.map((ch, idx) => {
                    const activeCh =
                      effectivePos >= ch.startTime &&
                      (ch.endTime ? effectivePos < ch.endTime : idx === current.chapters!.length - 1);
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
                        className={`shrink-0 rounded border px-2 py-1 text-[11px] transition-colors whitespace-nowrap ${
                          activeCh
                            ? "border-indigo-400/50 bg-indigo-500/20 text-indigo-100"
                            : "border-white/10 bg-[#0D111A] text-slate-400 hover:text-slate-200 hover:bg-white/5"
                        } ${canControl ? "cursor-pointer" : "cursor-default opacity-75"}`}
                      >
                        <span className="font-mono text-[10px] mr-1 opacity-75">
                          {formatDuration(ch.startTime)}
                        </span>
                        <span>{ch.title}</span>
                      </button>
                    );
                  })}
                </div>
              )}
            </div>

            {/* Transport + Volume Row */}
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div className="flex flex-wrap items-center gap-1.5">
                <button
                  type="button"
                  disabled={!canControl || actionBusy}
                  onClick={() =>
                    selectedGuildId &&
                    void postAction(`/guilds/${selectedGuildId}/player/previous`)
                  }
                  aria-label="Previous track"
                  className="inline-flex h-10 w-10 items-center justify-center rounded-md border border-white/10 bg-[#0D111A] text-slate-200 hover:bg-white/10 disabled:opacity-40 cursor-pointer"
                >
                  <SkipBack className="h-4 w-4" />
                </button>

                <button
                  type="button"
                  disabled={!isActive || !canControl || actionBusy}
                  onClick={() =>
                    selectedGuildId &&
                    void postAction(
                      `/guilds/${selectedGuildId}/player/${isPlaying ? "pause" : "resume"}`,
                    )
                  }
                  aria-label={isPlaying ? "Pause" : "Resume"}
                  className="inline-flex h-10 w-11 items-center justify-center rounded-md bg-indigo-500 text-white hover:bg-indigo-400 disabled:opacity-40 cursor-pointer"
                >
                  {isPlaying ? <Pause className="h-4 w-4" /> : <Play className="h-4 w-4" />}
                </button>

                <button
                  type="button"
                  disabled={!current || actionBusy}
                  onClick={() =>
                    selectedGuildId &&
                    void postAction(`/guilds/${selectedGuildId}/player/skip`)
                  }
                  className="inline-flex h-10 items-center gap-1.5 rounded-md border border-white/10 bg-[#0D111A] px-3 text-xs font-medium text-slate-200 hover:bg-white/10 disabled:opacity-40 cursor-pointer"
                >
                  <SkipForward className="h-4 w-4" />
                  <span>
                    {canControl
                      ? "Skip"
                      : `Vote (${playerState?.voteSkips.count ?? 0}/${playerState?.voteSkips.threshold ?? 1})`}
                  </span>
                </button>

                <button
                  type="button"
                  disabled={!isActive || !canControl || actionBusy}
                  onClick={() =>
                    selectedGuildId &&
                    void postAction(`/guilds/${selectedGuildId}/player/stop`)
                  }
                  aria-label="Stop playback"
                  className="inline-flex h-10 w-10 items-center justify-center rounded-md border border-white/10 bg-[#0D111A] text-slate-300 hover:text-rose-300 hover:bg-white/10 disabled:opacity-40 cursor-pointer"
                >
                  <Square className="h-3.5 w-3.5" />
                </button>

                <button
                  type="button"
                  disabled={!canControl || actionBusy}
                  onClick={() => {
                    if (!selectedGuildId || !playerState) {
                      return;
                    }
                    const nextLoop =
                      playerState.loopMode === "off"
                        ? "track"
                        : playerState.loopMode === "track"
                          ? "queue"
                          : "off";
                    void postAction(`/guilds/${selectedGuildId}/player/loop`, {
                      mode: nextLoop,
                    });
                  }}
                  title={`Loop mode: ${playerState?.loopMode ?? "off"}`}
                  className={`inline-flex h-10 items-center gap-1.5 rounded-md border px-2.5 text-xs font-medium disabled:opacity-40 cursor-pointer ${
                    playerState?.loopMode !== "off"
                      ? "border-indigo-400/60 bg-indigo-500/20 text-indigo-200"
                      : "border-white/10 bg-[#0D111A] text-slate-300 hover:bg-white/10"
                  }`}
                >
                  {playerState?.loopMode === "track" ? (
                    <Repeat1 className="h-3.5 w-3.5" />
                  ) : (
                    <Repeat className="h-3.5 w-3.5" />
                  )}
                  <span className="capitalize">{playerState?.loopMode ?? "off"}</span>
                </button>

                <button
                  type="button"
                  disabled={!canControl || actionBusy}
                  onClick={() =>
                    selectedGuildId &&
                    playerState &&
                    void postAction(`/guilds/${selectedGuildId}/player/autoplay`, {
                      enabled: !playerState.autoplay,
                    })
                  }
                  className={`inline-flex h-10 items-center gap-1.5 rounded-md border px-2.5 text-xs font-medium disabled:opacity-40 cursor-pointer ${
                    playerState?.autoplay
                      ? "border-emerald-500/50 bg-emerald-500/15 text-emerald-200"
                      : "border-white/10 bg-[#0D111A] text-slate-300 hover:bg-white/10"
                  }`}
                >
                  <Sparkles className="h-3.5 w-3.5" />
                  Autoplay
                </button>
                <select
                  aria-label="Autoplay mode"
                  disabled={!canControl || actionBusy}
                  value={playerState?.autoplayMode ?? guildSettings?.autoplayMode ?? "balanced"}
                  onChange={(e) =>
                    selectedGuildId &&
                    void postAction(`/guilds/${selectedGuildId}/player/autoplay`, {
                      mode: e.target.value,
                    })
                  }
                  className="h-10 rounded-md border border-white/10 bg-[#0D111A] px-2 text-xs text-slate-200 disabled:opacity-40 cursor-pointer focus:border-indigo-400 focus:outline-none"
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
                  className="inline-flex h-10 items-center gap-1 rounded-md border border-white/10 bg-[#0D111A] px-2.5 text-xs text-slate-300 hover:bg-white/10 hover:text-amber-200 cursor-pointer"
                >
                  <ThumbsDown className="h-3.5 w-3.5" />
                  <span className="hidden sm:inline">Taste</span>
                </button>
              </div>

              {/* Volume */}
              <div className="flex items-center gap-2 min-w-[165px]">
                <button
                  type="button"
                  disabled={!canControl || actionBusy}
                  onClick={() => {
                    if (!selectedGuildId || !playerState) {
                      return;
                    }
                    const nextVol =
                      (draftVolume ?? playerState.volume) === 0
                        ? lastNonZeroVolumeRef.current || 80
                        : 0;
                    setDraftVolume(null);
                    void postAction(`/guilds/${selectedGuildId}/player/volume`, {
                      volume: nextVol,
                    });
                  }}
                  aria-label={(draftVolume ?? playerState?.volume ?? 80) === 0 ? "Unmute" : "Mute"}
                  title="Mute / Unmute (M)"
                  className="inline-flex h-8 w-8 items-center justify-center rounded border border-white/10 bg-[#0D111A] text-slate-300 hover:bg-white/10 disabled:opacity-45 cursor-pointer"
                >
                  {(draftVolume ?? playerState?.volume ?? 80) === 0 ? (
                    <VolumeX className="h-4 w-4 text-rose-400" />
                  ) : (
                    <Volume2 className="h-4 w-4 text-slate-300" />
                  )}
                </button>
                <input
                  type="range"
                  min={0}
                  max={200}
                  step={5}
                  disabled={!canControl || actionBusy}
                  value={draftVolume ?? playerState?.volume ?? 80}
                  onChange={(e) => setDraftVolume(Number(e.target.value))}
                  onPointerUp={() => {
                    if (draftVolume != null && selectedGuildId) {
                      const target = draftVolume;
                      setDraftVolume(null);
                      void postAction(`/guilds/${selectedGuildId}/player/volume`, {
                        volume: target,
                      });
                    }
                  }}
                  onPointerCancel={() => setDraftVolume(null)}
                  onKeyUp={() => {
                    if (draftVolume != null && selectedGuildId) {
                      const target = draftVolume;
                      setDraftVolume(null);
                      void postAction(`/guilds/${selectedGuildId}/player/volume`, {
                        volume: target,
                      });
                    }
                  }}
                  aria-label="Voice volume"
                  className="w-24 cursor-pointer disabled:opacity-45"
                />
                <span className="font-mono text-xs text-slate-300 tabular-nums w-10 text-right">
                  {draftVolume ?? playerState?.volume ?? 80}%
                </span>
              </div>
            </div>

            {/* Quick Filter Bar */}
            <div className="flex flex-wrap items-center justify-between gap-2 border-t border-white/10 pt-3.5">
              <div className="flex items-center gap-2 text-xs text-slate-400">
                <Sliders className="h-3.5 w-3.5 text-indigo-400" />
                <span>Active Filter:</span>
                <span className="font-mono text-slate-200">
                  {playerState?.filterProfile.label ?? "Off (Flat)"}
                </span>
              </div>
              <div className="flex items-center gap-2">
                <select
                  aria-label="Quick audio filter"
                  disabled={!canControl || actionBusy}
                  value={
                    BUILTIN_PRESETS.some((p) => p.key === playerState?.filterProfile.key)
                      ? playerState?.filterProfile.key
                      : ""
                  }
                  onChange={(e) => {
                    if (e.target.value && selectedGuildId) {
                      void postAction(`/guilds/${selectedGuildId}/player/filter`, {
                        preset: e.target.value,
                      });
                    }
                  }}
                  className="h-9 rounded-md border border-white/10 bg-[#0D111A] px-2.5 text-xs text-slate-200 disabled:opacity-45"
                >
                  <option value="" disabled>
                    Quick Preset...
                  </option>
                  {BUILTIN_PRESETS.map((p) => (
                    <option key={p.key} value={p.key}>
                      {p.label}
                    </option>
                  ))}
                </select>
                <button
                  type="button"
                  onClick={onOpenFilterStudio}
                  className="h-9 rounded-md border border-white/10 bg-white/5 px-3 text-xs font-medium text-indigo-300 hover:bg-white/10 cursor-pointer"
                >
                  Open 10-Band EQ
                </button>
              </div>
            </div>
          </div>

          {/* Queue with Drag-and-Drop Reorder */}
          <div className="rounded-lg border border-white/10 bg-[#121722] p-5 space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <ListMusic className="h-4 w-4 text-indigo-400" />
                <h3 className="text-sm font-semibold text-slate-100">
                  Up Next ({playerState?.queueLength ?? 0})
                </h3>
                {totalQueueSeconds > 0 && (
                  <span className="font-mono text-[11px] text-slate-400 tabular-nums">
                    · {formatDuration(totalQueueSeconds)}
                  </span>
                )}
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <button
                  type="button"
                  disabled={!canControl || !(playerState?.queueLength ?? 0) || actionBusy}
                  onClick={() =>
                    selectedGuildId &&
                    void postAction(`/guilds/${selectedGuildId}/queue/shuffle`, { smart: false })
                  }
                  className="inline-flex h-9 items-center gap-1.5 rounded-md border border-white/10 bg-[#0D111A] px-2.5 text-xs text-slate-200 hover:bg-white/10 disabled:opacity-40 cursor-pointer"
                >
                  <Shuffle className="h-3.5 w-3.5" />
                  Shuffle
                </button>
                <button
                  type="button"
                  disabled={!canControl || !(playerState?.queueLength ?? 0) || actionBusy}
                  onClick={() =>
                    selectedGuildId &&
                    void postAction(`/guilds/${selectedGuildId}/queue/shuffle`, { smart: true })
                  }
                  className="inline-flex h-9 items-center gap-1.5 rounded-md border border-white/10 bg-[#0D111A] px-2.5 text-xs text-slate-200 hover:bg-white/10 disabled:opacity-40 cursor-pointer"
                >
                  <Sparkles className="h-3.5 w-3.5 text-indigo-400" />
                  Smart
                </button>
                <button
                  type="button"
                  disabled={!canControl || (playerState?.queueLength ?? 0) < 2 || actionBusy}
                  onClick={() =>
                    selectedGuildId &&
                    void postAction(`/guilds/${selectedGuildId}/queue/reverse`)
                  }
                  className="inline-flex h-9 items-center gap-1.5 rounded-md border border-white/10 bg-[#0D111A] px-2.5 text-xs text-slate-200 hover:bg-white/10 disabled:opacity-40 cursor-pointer"
                >
                  <ArrowUpDown className="h-3.5 w-3.5" />
                  Reverse
                </button>
                <button
                  type="button"
                  disabled={!canControl || (playerState?.queueLength ?? 0) < 2 || actionBusy}
                  onClick={() =>
                    selectedGuildId &&
                    void postAction(`/guilds/${selectedGuildId}/queue/dedupe`)
                  }
                  className="inline-flex h-9 items-center gap-1.5 rounded-md border border-white/10 bg-[#0D111A] px-2.5 text-xs text-slate-200 hover:bg-white/10 disabled:opacity-40 cursor-pointer"
                >
                  <CopyMinus className="h-3.5 w-3.5" />
                  Dedupe
                </button>
                {canControl && playerState?.canUndo && (
                  <button
                    type="button"
                    disabled={actionBusy}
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
                      selectedGuildId &&
                      void postAction(`/guilds/${selectedGuildId}/queue/undo`)
                    }
                    className="inline-flex h-9 items-center gap-1.5 rounded-md border border-indigo-400/40 bg-indigo-500/15 px-2.5 text-xs font-medium text-indigo-200 hover:bg-indigo-500/25 disabled:opacity-40 cursor-pointer"
                  >
                    <Undo2 className="h-3.5 w-3.5" />
                    Undo
                  </button>
                )}
                {confirmClear && (playerState?.queueLength ?? 0) > 0 ? (
                  <div className="inline-flex items-center gap-1.5">
                    <button
                      type="button"
                      disabled={!canControl || actionBusy}
                      onClick={() => {
                        setConfirmClear(false);
                        if (selectedGuildId) {
                          void postAction(`/guilds/${selectedGuildId}/queue/clear`);
                        }
                      }}
                      className="inline-flex h-9 items-center gap-1.5 rounded-md border border-rose-500/50 bg-rose-500/20 px-2.5 text-xs font-semibold text-rose-100 hover:bg-rose-500/30 disabled:opacity-40 cursor-pointer"
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                      Confirm Clear
                    </button>
                    <button
                      type="button"
                      onClick={() => setConfirmClear(false)}
                      className="inline-flex h-9 items-center rounded-md border border-white/10 bg-[#0D111A] px-2.5 text-xs text-slate-300 hover:bg-white/10 cursor-pointer"
                    >
                      Cancel
                    </button>
                  </div>
                ) : (
                  <button
                    type="button"
                    disabled={!canControl || !(playerState?.queueLength ?? 0) || actionBusy}
                    onClick={() => setConfirmClear(true)}
                    className="inline-flex h-9 items-center gap-1.5 rounded-md border border-white/10 bg-[#0D111A] px-2.5 text-xs text-slate-300 hover:text-rose-300 hover:bg-white/10 disabled:opacity-40 cursor-pointer"
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                    Clear
                  </button>
                )}
              </div>
            </div>

            {Boolean(playerState?.queue.length) && (
              <div className="space-y-2">
                <div className="relative">
                  <Search className="pointer-events-none absolute left-3 top-2.5 h-3.5 w-3.5 text-slate-400" />
                  <input
                    type="text"
                    value={queueFilter}
                    onChange={(e) => setQueueFilter(e.target.value)}
                    placeholder="Filter queue by title, artist, or requester..."
                    aria-label="Filter queue"
                    className="h-9 w-full rounded-md border border-white/10 bg-[#0D111A] pl-8 pr-8 text-xs text-slate-100 placeholder:text-slate-400 focus:border-indigo-400 focus:outline-none"
                  />
                  {queueFilter && (
                    <button
                      type="button"
                      onClick={() => setQueueFilter("")}
                      aria-label="Clear queue filter"
                      className="absolute right-2 top-2 inline-flex h-5 w-5 items-center justify-center rounded text-slate-400 hover:bg-white/10 hover:text-slate-200 cursor-pointer"
                    >
                      <X className="h-3 w-3" />
                    </button>
                  )}
                </div>
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex flex-wrap items-center gap-1.5" role="group" aria-label="Smart queue filters">
                    {(
                      [
                        { id: "all", label: "All" },
                        { id: "mine", label: "My tracks" },
                        { id: "autoplay", label: "Autoplay" },
                        { id: "upvoted", label: "Upvoted" },
                      ] as const
                    ).map((chip) => (
                      <button
                        key={chip.id}
                        type="button"
                        aria-pressed={queueChip === chip.id}
                        onClick={() => setQueueChip(chip.id)}
                        className={`rounded-md border px-2 py-1 text-[11px] font-medium transition-colors cursor-pointer ${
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
                    <span className="font-mono text-[11px] text-slate-400">
                      {visibleQueue.length} of {playerState?.queue.length ?? 0}
                    </span>
                  )}
                </div>
                {activeSelectedPositions.length > 0 && (
                  <div className="flex flex-wrap items-center justify-between gap-2 rounded-md border border-indigo-400/35 bg-indigo-500/10 px-3 py-2 text-xs">
                    <span className="font-medium text-indigo-100">
                      {activeSelectedPositions.length} selected
                    </span>
                    <div className="flex flex-wrap items-center gap-1.5">
                      {canControl && (
                        <button
                          type="button"
                          disabled={actionBusy}
                          onClick={() => void handleBulkQueueAction("move_top")}
                          className="rounded border border-indigo-400/40 bg-indigo-500/20 px-2 py-1 text-[11px] font-medium text-indigo-100 hover:bg-indigo-500/30 disabled:opacity-45 cursor-pointer"
                        >
                          Move to top
                        </button>
                      )}
                      <button
                        type="button"
                        disabled={actionBusy}
                        onClick={() => void handleBulkQueueAction("remove")}
                        className="rounded border border-rose-400/40 bg-rose-500/15 px-2 py-1 text-[11px] font-medium text-rose-200 hover:bg-rose-500/25 disabled:opacity-45 cursor-pointer"
                      >
                        Remove selected
                      </button>
                      <button
                        type="button"
                        onClick={() => setSelectedPositions([])}
                        className="rounded border border-white/10 px-2 py-1 text-[11px] text-slate-300 hover:bg-white/10 cursor-pointer"
                      >
                        Clear
                      </button>
                    </div>
                  </div>
                )}
              </div>
            )}

            {!playerState?.queue.length ? (
              <div className="rounded-md border border-dashed border-white/10 bg-[#0D111A] p-6 text-center text-xs text-slate-400">
                Queue is empty. Search or paste a track URL on the right to queue music.
              </div>
            ) : visibleQueue.length === 0 ? (
              <div className="rounded-md border border-dashed border-white/10 bg-[#0D111A] p-5 text-center text-xs text-slate-400">
                No queued tracks match the active filter.
              </div>
            ) : (
              <ul className="space-y-2 max-h-[380px] overflow-y-auto pr-1">
                {visibleQueue.map((item) => {
                  const isDragged = dragFromPos === item.position;
                  const isTarget = dragOverPos === item.position && dragFromPos !== item.position;
                  const canRemove =
                    Boolean(playerState.permissions.isDj) ||
                    item.requesterId === auth.user?.id;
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
                        if (!isQueueFiltered) {
                          void handleDropReorder(item.position);
                        } else {
                          setDragFromPos(null);
                          setDragOverPos(null);
                        }
                      }}
                      onDragEnd={() => {
                        setDragFromPos(null);
                        setDragOverPos(null);
                      }}
                      className={`flex items-center gap-2.5 rounded-md border px-3 py-2 text-xs transition-colors ${
                        isTarget
                          ? "border-indigo-400 bg-indigo-500/15"
                          : isDragged
                            ? "border-white/20 bg-white/5 opacity-60"
                            : "border-white/5 bg-[#0D111A]"
                      }`}
                    >
                      {(canControl || canRemove) && (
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
                        <span
                          className="cursor-grab text-slate-400 hover:text-slate-300"
                          title="Drag to reorder"
                        >
                          <GripVertical className="h-4 w-4" />
                        </span>
                      )}
                      <span className="font-mono text-[11px] text-slate-400 tabular-nums w-6">
                        #{item.position}
                      </span>
                      <div className="min-w-0 flex-1">
                        <div className="truncate font-medium text-slate-200">{item.title}</div>
                        <div className="truncate font-mono text-[11px] text-slate-400">
                          {item.artist} · {formatDuration(item.duration)} · {item.requesterName}
                        </div>
                      </div>
                      <div className="flex items-center gap-1 shrink-0">
                        <motion.button
                          type="button"
                          whileTap={{ scale: 0.88 }}
                          transition={{ duration: 0.12 }}
                          disabled={actionBusy}
                          aria-label={
                            item.userUpvoted
                              ? `Remove upvote from ${item.title}`
                              : `Upvote ${item.title}`
                          }
                          aria-pressed={Boolean(item.userUpvoted)}
                          title="Upvote to push this track up the queue"
                          onClick={() => void handleQueueVote(item.position)}
                          className={`inline-flex h-8 items-center gap-1 rounded border px-2 font-mono text-[11px] tabular-nums disabled:opacity-45 cursor-pointer transition-colors ${
                            item.userUpvoted
                              ? "border-emerald-400/60 bg-emerald-500/20 text-emerald-200"
                              : "border-white/10 bg-white/5 text-slate-300 hover:border-emerald-400/40 hover:text-emerald-200"
                          }`}
                        >
                          <ThumbsUp className="h-3 w-3" />
                          {(item.upvotes ?? 0) > 0 ? item.upvotes : ""}
                        </motion.button>
                        {canControl && (
                          <button
                            type="button"
                            disabled={actionBusy}
                            aria-label={`Play ${item.title} now`}
                            title="Play now (jump to track)"
                            onClick={() =>
                              selectedGuildId &&
                              void postAction(`/guilds/${selectedGuildId}/queue/jump`, {
                                position: item.position,
                              })
                            }
                            className="inline-flex h-8 w-8 items-center justify-center rounded border border-indigo-400/30 bg-indigo-500/10 text-indigo-300 hover:bg-indigo-500/20 disabled:opacity-45 cursor-pointer"
                          >
                            <Play className="h-3.5 w-3.5" />
                          </button>
                        )}
                        {canControl && item.position > 1 && (
                          <button
                            type="button"
                            aria-label="Move up"
                            onClick={() =>
                              selectedGuildId &&
                              void postAction(`/guilds/${selectedGuildId}/queue/reorder`, {
                                fromPos: item.position,
                                toPos: item.position - 1,
                              })
                            }
                            className="inline-flex h-8 w-8 items-center justify-center rounded border border-white/10 text-slate-400 hover:text-slate-100 hover:bg-white/10 cursor-pointer"
                          >
                            <ArrowUp className="h-3.5 w-3.5" />
                          </button>
                        )}
                        {canControl && item.position < playerState.queue.length && (
                          <button
                            type="button"
                            aria-label="Move down"
                            onClick={() =>
                              selectedGuildId &&
                              void postAction(`/guilds/${selectedGuildId}/queue/reorder`, {
                                fromPos: item.position,
                                toPos: item.position + 1,
                              })
                            }
                            className="inline-flex h-8 w-8 items-center justify-center rounded border border-white/10 text-slate-400 hover:text-slate-100 hover:bg-white/10 cursor-pointer"
                          >
                            <ArrowDown className="h-3.5 w-3.5" />
                          </button>
                        )}
                        {canRemove && (
                          <button
                            type="button"
                            aria-label={`Remove ${item.title}`}
                            onClick={() =>
                              selectedGuildId &&
                              void postAction(
                                `/guilds/${selectedGuildId}/queue/${item.position}`,
                                undefined,
                                "DELETE",
                              )
                            }
                            className="inline-flex h-8 w-8 items-center justify-center rounded border border-white/10 text-slate-400 hover:text-rose-400 hover:bg-white/10 cursor-pointer"
                          >
                            <Trash2 className="h-3.5 w-3.5" />
                          </button>
                        )}
                      </div>
                    </li>
                  );
                })}
              </ul>
            )}
          </div>
        </div>

        {/* Right Side Panel: Search, Lyrics, Library, Settings */}
        <div className="lg:col-span-5">
          <div className="rounded-lg border border-white/10 bg-[#121722] overflow-hidden">
            <div
              role="tablist"
              aria-label="Studio panels"
              className="flex border-b border-white/10 overflow-x-auto"
            >
              {(
                [
                  { id: "search", label: "Search & Add", icon: Search },
                  { id: "lyrics", label: "Lyrics", icon: Mic2 },
                  { id: "library", label: "Playlists", icon: ListMusic },
                  { id: "settings", label: "Settings", icon: Settings },
                ] as const
              ).map((tab) => {
                const Icon = tab.icon;
                const active = sideTab === tab.id;
                return (
                  <button
                    key={tab.id}
                    id={`studio-tab-${tab.id}`}
                    type="button"
                    role="tab"
                    aria-selected={active}
                    aria-controls={`studio-panel-${tab.id}`}
                    onClick={() => setSideTab(tab.id)}
                    className={`flex flex-1 min-h-[44px] items-center justify-center gap-1.5 border-b-2 px-3 py-2.5 text-xs font-medium whitespace-nowrap cursor-pointer ${
                      active
                        ? "border-indigo-400 bg-white/[0.03] text-indigo-200"
                        : "border-transparent text-slate-400 hover:text-slate-200"
                    }`}
                  >
                    <Icon className="h-3.5 w-3.5" />
                    {tab.label}
                  </button>
                );
              })}
            </div>

            <div
              id={`studio-panel-${sideTab}`}
              role="tabpanel"
              aria-labelledby={`studio-tab-${sideTab}`}
              className="p-4 space-y-4"
            >
              {/* TAB: SEARCH & ADD */}
              {sideTab === "search" && (
                <div className="space-y-4">
                  <form
                    onSubmit={(e) => {
                      e.preventDefault();
                      void handlePlayQuery(directQuery, false);
                    }}
                    className="space-y-2"
                  >
                    <label
                      htmlFor="direct-play-input"
                      className="block text-[11px] font-medium uppercase tracking-wider text-slate-400"
                    >
                      Quick Play (Song Title, YouTube, Spotify, SoundCloud, Radio URL)
                    </label>
                    <div className="flex gap-2">
                      <input
                        id="direct-play-input"
                        type="text"
                        value={directQuery}
                        onChange={(e) => setDirectQuery(e.target.value)}
                        placeholder="Paste link or song query..."
                        className="h-10 flex-1 rounded-md border border-white/10 bg-[#0D111A] px-3 text-xs text-slate-100 placeholder:text-slate-400 focus:border-indigo-400 focus:outline-none"
                      />
                      <button
                        type="submit"
                        disabled={actionBusy || !directQuery.trim()}
                        className="inline-flex h-10 items-center gap-1.5 rounded-md bg-indigo-500 px-3.5 text-xs font-semibold text-white hover:bg-indigo-400 disabled:opacity-45 cursor-pointer"
                      >
                        <Plus className="h-3.5 w-3.5" />
                        Queue
                      </button>
                    </div>
                  </form>

                  <div className="border-t border-white/10 pt-4 space-y-3">
                    <form
                      role="search"
                      aria-label="Search catalog"
                      aria-busy={searching}
                      onSubmit={(e) => void handleSearch(e)}
                      className="space-y-2"
                    >
                      <div className="flex items-center justify-between">
                        <span className="text-[11px] font-medium uppercase tracking-wider text-slate-400">
                          Search Catalog
                        </span>
                        <select
                          aria-label="Search source"
                          value={searchSource}
                          onChange={(e) =>
                            setSearchSource(
                              e.target.value as "youtube" | "soundcloud" | "bandcamp" | "radio",
                            )
                          }
                          className="h-7 rounded border border-white/10 bg-[#0D111A] px-2 text-[11px] text-slate-300"
                        >
                          <option value="youtube">YouTube</option>
                          <option value="soundcloud">SoundCloud</option>
                          <option value="bandcamp">Bandcamp</option>
                          <option value="radio">Radio</option>
                        </select>
                      </div>
                      <div className="flex gap-2">
                        <input
                          type="text"
                          aria-label="Search catalog tracks"
                          value={searchQuery}
                          onChange={(e) => setSearchQuery(e.target.value)}
                          placeholder="Search tracks..."
                          className="h-10 flex-1 rounded-md border border-white/10 bg-[#0D111A] px-3 text-xs text-slate-100 placeholder:text-slate-400 focus:border-indigo-400 focus:outline-none"
                        />
                        <button
                          type="submit"
                          disabled={searching || !searchQuery.trim()}
                          aria-label={searching ? "Searching" : "Find tracks"}
                          className="inline-flex h-10 items-center gap-1.5 rounded-md border border-white/10 bg-white/5 px-3.5 text-xs font-medium text-slate-200 hover:bg-white/10 disabled:opacity-45 cursor-pointer"
                        >
                          <Search className="h-3.5 w-3.5" />
                          {searching ? "..." : "Find"}
                        </button>
                      </div>
                      <span role="status" aria-live="polite" className="sr-only">
                        {searching
                          ? "Searching catalog..."
                          : lastSearchQuery && searchResults.length > 0
                            ? `${searchResults.length} results found for ${lastSearchQuery}`
                            : ""}
                      </span>
                    </form>

                    {!searching &&
                      lastSearchQuery &&
                      searchResults.length === 0 &&
                      !playlistInfo && (
                        <p role="status" className="text-xs text-slate-400">
                          No results found for &lsquo;{lastSearchQuery}&rsquo;. Try a different
                          spelling or source.
                        </p>
                      )}

                    {playlistInfo && (
                      <div className="flex items-center justify-between gap-2 rounded-md border border-indigo-400/30 bg-indigo-500/10 px-3 py-2 text-xs">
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
                          disabled={actionBusy}
                          onClick={() => void handlePlayQuery(playlistInfo.url, false)}
                          className="inline-flex h-8 shrink-0 items-center gap-1 rounded border border-indigo-400/50 bg-indigo-500/20 px-2.5 text-[11px] font-medium text-indigo-100 hover:bg-indigo-500/30 cursor-pointer"
                        >
                          <Plus className="h-3 w-3" />
                          Queue All
                        </button>
                      </div>
                    )}

                    {searchResults.length > 0 && (
                      <ul className="space-y-2 max-h-[340px] overflow-y-auto pr-1">
                        {searchResults.map((track, idx) => {
                          const playableQuery = track.playQuery || track.webpageUrl;
                          return (
                            <li
                              key={`${track.trackId}-${idx}`}
                              className="flex items-center justify-between gap-2 rounded-md border border-white/5 bg-[#0D111A] p-2.5 text-xs"
                            >
                              <div className="min-w-0 flex-1">
                                <div className="truncate font-medium text-slate-200">
                                  {track.title}
                                </div>
                                <div className="truncate font-mono text-[11px] text-slate-400">
                                  {track.artist} · {formatDuration(track.duration)}
                                </div>
                              </div>
                              <div className="flex items-center gap-1.5 shrink-0">
                                <button
                                  type="button"
                                  disabled={actionBusy}
                                  onClick={() => void handlePlayQuery(playableQuery, true)}
                                  className="inline-flex h-8 items-center rounded border border-white/10 bg-white/5 px-2 text-[11px] font-medium text-slate-200 hover:bg-white/10 cursor-pointer"
                                >
                                  Next
                                </button>
                                <button
                                  type="button"
                                  disabled={actionBusy}
                                  onClick={() => void handlePlayQuery(playableQuery, false)}
                                  className="inline-flex h-8 items-center gap-1 rounded border border-indigo-400/40 bg-indigo-500/15 px-2.5 text-[11px] font-medium text-indigo-200 hover:bg-indigo-500/25 cursor-pointer"
                                >
                                  <Plus className="h-3 w-3" />
                                  Add
                                </button>
                              </div>
                            </li>
                          );
                        })}
                      </ul>
                    )}
                  </div>

                  {/* Smart DJ Vibe Generator */}
                  <div className="border-t border-white/10 pt-4 space-y-2">
                    <form onSubmit={(e) => void handleSmartDj(e)} className="space-y-2">
                      <div className="flex items-center justify-between">
                        <span className="text-[11px] font-medium uppercase tracking-wider text-slate-400">
                          Smart DJ Session
                        </span>
                        {canControl && (
                          <label className="inline-flex items-center gap-1.5 text-[11px] text-slate-300 cursor-pointer">
                            <input
                              type="checkbox"
                              checked={djApplyFilter}
                              onChange={(e) => setDjApplyFilter(e.target.checked)}
                            />
                            Apply mood filter
                          </label>
                        )}
                      </div>
                      <div className="flex gap-2">
                        <input
                          type="text"
                          aria-label="Smart DJ vibe prompt"
                          value={djPrompt}
                          onChange={(e) => setDjPrompt(e.target.value)}
                          placeholder="Describe a vibe (e.g. chill rainy lo-fi)..."
                          className="h-10 flex-1 rounded-md border border-white/10 bg-[#0D111A] px-3 text-xs text-slate-100 placeholder:text-slate-400 focus:border-indigo-400 focus:outline-none"
                        />
                        <button
                          type="submit"
                          disabled={actionBusy || !djPrompt.trim()}
                          className="inline-flex h-10 items-center gap-1.5 rounded-md border border-indigo-400/50 bg-indigo-500/15 px-3 text-xs font-medium text-indigo-100 hover:bg-indigo-500/25 disabled:opacity-45 cursor-pointer"
                        >
                          <Sparkles className="h-3.5 w-3.5" />
                          Smart DJ
                        </button>
                      </div>
                      <div className="flex flex-wrap gap-1.5 pt-1">
                        {SMART_DJ_MOODS.map((mood) => (
                          <button
                            key={mood}
                            type="button"
                            disabled={actionBusy}
                            onClick={() => void runSmartDj(mood)}
                            className="inline-flex h-7 items-center gap-1 rounded border border-white/10 bg-[#0D111A] px-2.5 text-[11px] text-slate-300 hover:border-indigo-400/50 hover:text-indigo-100 disabled:opacity-45 cursor-pointer"
                          >
                            <Sparkles className="h-3 w-3 text-indigo-400" />
                            <span>{mood}</span>
                          </button>
                        ))}
                      </div>
                    </form>
                  </div>

                  {/* Curated Radio Stations */}
                  {radioStations.length > 0 && (
                    <div className="border-t border-white/10 pt-4 space-y-2">
                      <div className="text-[11px] font-medium uppercase tracking-wider text-slate-400">
                        Curated Radio Stations
                      </div>
                      <div className="flex flex-wrap gap-1.5">
                        {radioStations.map((st) => (
                          <button
                            key={st.key}
                            type="button"
                            disabled={actionBusy}
                            onClick={() => void handlePlayQuery(`radio:${st.key}`, false)}
                            title={`${st.genre} · ${st.bitrate}kbps`}
                            className="inline-flex h-8 items-center gap-1.5 rounded-md border border-white/10 bg-[#0D111A] px-2.5 text-[11px] text-slate-200 hover:border-emerald-400/50 hover:text-emerald-200 disabled:opacity-45 cursor-pointer"
                          >
                            <Radio className="h-3 w-3 text-emerald-400" />
                            <span>{st.name}</span>
                          </button>
                        ))}
                      </div>
                    </div>
                  )}
                </div>
              )}

              {/* TAB: SYNCED LYRICS */}
              {sideTab === "lyrics" && (
                <div className="space-y-3">
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-xs font-semibold text-slate-200 truncate">
                      {lyrics
                        ? `${lyrics.title} — ${lyrics.artist}`
                        : current
                          ? current.title
                          : "No Track Active"}
                    </span>
                    <div className="flex items-center gap-2 shrink-0">
                      <button
                        type="button"
                        onClick={() => setShortcutsOpen(true)}
                        aria-label="Keyboard shortcuts"
                        title="Keyboard shortcuts (?)"
                        className="inline-flex h-7 w-7 items-center justify-center rounded border border-white/10 text-slate-400 hover:text-slate-100 hover:bg-white/10 cursor-pointer"
                      >
                        <Keyboard className="h-3.5 w-3.5" />
                      </button>
                      {current && (
                        <>
                          <button
                            type="button"
                            onClick={() => setKaraokeOpen(true)}
                            className="inline-flex items-center gap-1 rounded border border-indigo-400/30 bg-indigo-500/10 px-2 py-1 text-[11px] font-medium text-indigo-200 hover:bg-indigo-500/20 cursor-pointer whitespace-nowrap"
                          >
                            <Maximize2 className="h-3 w-3" />
                            Stage
                          </button>
                          <button
                            type="button"
                            onClick={() => void fetchLyricsForCurrent()}
                            className="text-xs text-indigo-300 hover:text-indigo-200 cursor-pointer"
                          >
                            Refresh
                          </button>
                        </>
                      )}
                    </div>
                  </div>

                  {Boolean(lyrics?.syncedLines?.length) && (
                    <div className="flex items-center justify-between gap-2 text-[11px] text-slate-400">
                      <span>Sync offset</span>
                      <div className="inline-flex items-center gap-1 rounded border border-white/10 bg-[#0D111A] p-0.5">
                        <button
                          type="button"
                          onClick={() => adjustLyricOffset(-0.5)}
                          className="rounded px-2 py-0.5 font-mono text-slate-300 hover:bg-white/10 cursor-pointer"
                        >
                          −0.5s
                        </button>
                        <button
                          type="button"
                          onClick={resetLyricOffset}
                          title="Reset timing offset"
                          className="rounded px-1.5 py-0.5 font-mono text-indigo-200 tabular-nums hover:bg-white/10 cursor-pointer"
                        >
                          {lyricOffset > 0 ? `+${lyricOffset.toFixed(1)}s` : `${lyricOffset.toFixed(1)}s`}
                        </button>
                        <button
                          type="button"
                          onClick={() => adjustLyricOffset(0.5)}
                          className="rounded px-2 py-0.5 font-mono text-slate-300 hover:bg-white/10 cursor-pointer"
                        >
                          +0.5s
                        </button>
                      </div>
                    </div>
                  )}

                  {lyricsLoading ? (
                    <p role="status" aria-live="polite" className="py-8 text-center text-xs text-slate-400">
                      Fetching lyrics from LRCLIB...
                    </p>
                  ) : lyricsError ? (
                    <div
                      role="alert"
                      className="rounded-md border border-rose-500/30 bg-rose-500/10 p-3 text-center text-xs text-rose-200 space-y-2"
                    >
                      <p>{lyricsError}</p>
                      <button
                        type="button"
                        onClick={() => void fetchLyricsForCurrent()}
                        className="inline-flex h-9 items-center rounded-md border border-rose-300/40 px-3 font-medium text-rose-50 hover:bg-rose-500/20 cursor-pointer"
                      >
                        Retry lyrics
                      </button>
                    </div>
                  ) : !lyrics ? (
                    <p className="py-8 text-center text-xs text-slate-400">
                      {current
                        ? "No lyrics found for this track."
                        : "Start playing a track to follow synced lyrics."}
                    </p>
                  ) : lyrics.syncedLines.length > 0 ? (
                    <div className="max-h-[420px] overflow-y-auto space-y-1 rounded-md border border-white/5 bg-[#0D111A] p-3">
                      {lyrics.syncedLines.map((line, idx) => {
                        const isCurrent = idx === activeLyricIndex;
                        return (
                          <button
                            key={`${line.time}-${idx}`}
                            ref={isCurrent ? activeLyricRef : null}
                            type="button"
                            disabled={!canControl}
                            onClick={() =>
                              selectedGuildId &&
                              canControl &&
                              void postAction(`/guilds/${selectedGuildId}/player/seek`, {
                                seconds: Math.floor(line.time),
                              })
                            }
                            className={`w-full text-left rounded px-2.5 py-1.5 text-xs transition-colors flex items-start gap-2.5 ${
                              isCurrent
                                ? "bg-indigo-500/20 text-indigo-100 font-semibold"
                                : idx < activeLyricIndex
                                  ? "text-slate-400"
                                  : "text-slate-300 hover:bg-white/5"
                            } ${canControl ? "cursor-pointer" : "cursor-default"}`}
                          >
                            <span className="font-mono text-[10px] text-slate-400 tabular-nums pt-0.5 shrink-0">
                              {formatDuration(line.time)}
                            </span>
                            <span>{line.text || "♪"}</span>
                          </button>
                        );
                      })}
                    </div>
                  ) : (
                    <pre className="max-h-[420px] overflow-y-auto whitespace-pre-wrap rounded-md border border-white/5 bg-[#0D111A] p-3 text-xs leading-relaxed text-slate-300">
                      {lyrics.plainLyrics}
                    </pre>
                  )}
                </div>
              )}

              {/* TAB: PLAYLISTS & FAVORITES */}
              {sideTab === "library" && (
                <div className="space-y-4">
                  {libraryError && (
                    <div
                      role="alert"
                      className="flex flex-wrap items-center justify-between gap-2 rounded-md border border-rose-500/30 bg-rose-500/10 px-3 py-2 text-xs text-rose-200"
                    >
                      <span>{libraryError}</span>
                      <button
                        type="button"
                        onClick={() => void loadLibrary()}
                        className="inline-flex h-9 items-center rounded-md border border-rose-300/40 px-3 font-medium text-rose-50 hover:bg-rose-500/20 cursor-pointer"
                      >
                        Retry
                      </button>
                    </div>
                  )}
                  <form onSubmit={(e) => void handleCreatePlaylist(e)} className="space-y-2">
                    <div className="text-[11px] font-medium uppercase tracking-wider text-slate-400">
                      Save Playlist
                    </div>
                    <div className="flex gap-2">
                      <input
                        type="text"
                        aria-label="New playlist name"
                        value={newPlaylistName}
                        onChange={(e) => setNewPlaylistName(e.target.value)}
                        maxLength={60}
                        placeholder="Playlist name..."
                        className="h-9 flex-1 rounded-md border border-white/10 bg-[#0D111A] px-2.5 text-xs text-slate-100 placeholder:text-slate-400 focus:border-indigo-400 focus:outline-none"
                      />
                      <select
                        aria-label="Playlist visibility"
                        value={newPlaylistVis}
                        onChange={(e) =>
                          setNewPlaylistVis(e.target.value === "shared" ? "shared" : "private")
                        }
                        className="h-9 rounded-md border border-white/10 bg-[#0D111A] px-2 text-xs text-slate-200"
                      >
                        <option value="private">Private</option>
                        <option value="shared">Shared</option>
                      </select>
                      <button
                        type="submit"
                        disabled={actionBusy || !newPlaylistName.trim()}
                        className="h-9 rounded-md bg-indigo-500 px-3 text-xs font-semibold text-white hover:bg-indigo-400 disabled:opacity-45 cursor-pointer"
                      >
                        Save
                      </button>
                    </div>
                    <label className="flex items-center gap-2 text-xs text-slate-400 cursor-pointer">
                      <input
                        type="checkbox"
                        checked={saveCurrentQueue}
                        onChange={(e) => setSaveCurrentQueue(e.target.checked)}
                      />
                      Include current track &amp; queue
                    </label>
                  </form>

                  <form onSubmit={(e) => void handleClonePlaylist(e)} className="border-t border-white/10 pt-3 flex gap-2">
                    <input
                      type="text"
                      value={cloneShareCode}
                      onChange={(e) => setCloneShareCode(e.target.value.toUpperCase())}
                      maxLength={24}
                      placeholder="Clone share code (SZK-XXXXXX)"
                      aria-label="Playlist share code"
                      className="h-8 flex-1 rounded-md border border-white/10 bg-[#0D111A] px-2.5 font-mono text-[11px] text-slate-100 placeholder:text-slate-400 focus:border-indigo-400 focus:outline-none"
                    />
                    <button
                      type="submit"
                      disabled={actionBusy || !cloneShareCode.trim()}
                      className="h-8 rounded-md border border-indigo-400/40 bg-indigo-500/15 px-3 text-[11px] font-medium text-indigo-100 hover:bg-indigo-500/25 disabled:opacity-40 cursor-pointer"
                    >
                      Clone
                    </button>
                  </form>

                  <div className="border-t border-white/10 pt-3 space-y-2">
                    <div className="text-[11px] font-medium uppercase tracking-wider text-slate-400">
                      Server Playlists ({playlists.length})
                    </div>
                    {playlists.length === 0 ? (
                      <p className="text-xs text-slate-400">
                        {libraryLoading
                          ? "Loading playlists..."
                          : libraryError
                            ? "Playlists could not be loaded."
                            : "No playlists yet."}
                      </p>
                    ) : (
                      <ul className="space-y-1.5 max-h-44 overflow-y-auto">
                        {playlists.map((pl) => (
                          <li
                            key={pl.id}
                            className="flex items-center justify-between gap-2 rounded-md border border-white/5 bg-[#0D111A] px-3 py-2 text-xs"
                          >
                            <div className="min-w-0">
                              <div className="truncate font-medium text-slate-200">{pl.name}</div>
                              <div className="font-mono text-[11px] text-slate-400 flex flex-wrap items-center gap-1.5">
                                <span>
                                  {pl.itemCount} tracks · {pl.visibility}
                                </span>
                                {pl.shareCode && (
                                  <button
                                    type="button"
                                    onClick={() => {
                                      if (!pl.shareCode) return;
                                      navigator.clipboard
                                        ?.writeText(pl.shareCode)
                                        .then(() => {
                                          setCopiedShareCode(pl.shareCode ?? null);
                                          window.setTimeout(() => setCopiedShareCode(null), 1800);
                                        })
                                        .catch(() => undefined);
                                    }}
                                    title="Copy playlist share code"
                                    className="inline-flex items-center gap-1 rounded border border-white/10 bg-white/5 px-1.5 py-0.5 text-[10px] text-indigo-200 hover:bg-white/10 cursor-pointer"
                                  >
                                    {copiedShareCode === pl.shareCode ? (
                                      <Check className="h-2.5 w-2.5 text-emerald-400" />
                                    ) : (
                                      <Copy className="h-2.5 w-2.5" />
                                    )}
                                    {pl.shareCode}
                                  </button>
                                )}
                              </div>
                            </div>
                            <div className="flex items-center gap-1.5 shrink-0">
                              <button
                                type="button"
                                disabled={actionBusy || pl.itemCount === 0}
                                onClick={() =>
                                  selectedGuildId &&
                                  void postAction(
                                    `/guilds/${selectedGuildId}/playlists/${encodeURIComponent(pl.name)}/play`,
                                    targetVcId ? { voiceChannelId: targetVcId } : undefined,
                                  )
                                }
                                className="h-8 rounded border border-indigo-400/40 bg-indigo-500/15 px-2.5 text-[11px] font-medium text-indigo-200 hover:bg-indigo-500/25 disabled:opacity-40 cursor-pointer"
                              >
                                Play
                              </button>
                              <button
                                type="button"
                                onClick={() => setEditingPlaylistName(pl.name)}
                                aria-label={`Edit playlist ${pl.name}`}
                                title="View or edit playlist"
                                className="inline-flex h-8 w-8 items-center justify-center rounded border border-white/10 text-slate-300 hover:bg-white/10 hover:text-indigo-200 cursor-pointer"
                              >
                                <Pencil className="h-3.5 w-3.5" />
                              </button>
                              {pl.isOwner && (
                                <button
                                  type="button"
                                  disabled={actionBusy}
                                  aria-label={`Delete playlist ${pl.name}`}
                                  onClick={() => void handleDeletePlaylist(pl.name)}
                                  className="inline-flex h-8 w-8 items-center justify-center rounded border border-white/10 text-slate-400 hover:text-rose-400 cursor-pointer"
                                >
                                  <Trash2 className="h-3.5 w-3.5" />
                                </button>
                              )}
                            </div>
                          </li>
                        ))}
                      </ul>
                    )}
                  </div>

                  <div className="border-t border-white/10 pt-3 space-y-2">
                    <div className="flex items-center justify-between">
                      <span className="text-[11px] font-medium uppercase tracking-wider text-slate-400">
                        Your Favorites ({favorites.length})
                      </span>
                      {favorites.length > 0 && selectedGuildId && (
                        <button
                          type="button"
                          disabled={actionBusy}
                          onClick={() =>
                            void postAction(
                              `/guilds/${selectedGuildId}/favorites/play`,
                              targetVcId ? { voiceChannelId: targetVcId } : undefined,
                            )
                          }
                          className="text-xs text-indigo-300 hover:text-indigo-200 cursor-pointer"
                        >
                          Queue All
                        </button>
                      )}
                    </div>
                    {favorites.length === 0 ? (
                      <p className="text-xs text-slate-400">
                        {libraryLoading
                          ? "Loading favorites..."
                          : libraryError
                            ? "Favorites could not be loaded."
                            : "Click the heart icon on any track to save favorites."}
                      </p>
                    ) : (
                      <ul className="space-y-1.5 max-h-44 overflow-y-auto">
                        {favorites.map((fav) => (
                          <li
                            key={fav.url}
                            className="flex items-center justify-between gap-2 rounded-md border border-white/5 bg-[#0D111A] px-3 py-2 text-xs"
                          >
                            <div className="min-w-0">
                              <div className="truncate font-medium text-slate-200">{fav.title}</div>
                              <div className="truncate font-mono text-[11px] text-slate-400">
                                {fav.artist} · {formatDuration(fav.duration)}
                              </div>
                            </div>
                            <button
                              type="button"
                              disabled={actionBusy}
                              onClick={() => void handlePlayQuery(fav.url, false)}
                              className="h-8 shrink-0 rounded border border-white/10 bg-white/5 px-2.5 text-[11px] text-slate-200 hover:bg-white/10 cursor-pointer"
                            >
                              Queue
                            </button>
                          </li>
                        ))}
                      </ul>
                    )}
                  </div>
                </div>
              )}

              {/* TAB: GUILD SETTINGS */}
              {sideTab === "settings" && (
                <GuildSettingsPanel
                  guildSettings={guildSettings}
                  setGuildSettings={setGuildSettings}
                  canEditSettings={canEditSettings}
                  settingsError={settingsError}
                  settingsLoading={settingsLoading}
                  actionBusy={actionBusy}
                  onRetry={() => void loadSettings()}
                  onSave={handleSaveSettings}
                />
              )}
            </div>
          </div>
        </div>
      </div>

      <KaraokeStageModal
        open={karaokeOpen}
        onClose={() => setKaraokeOpen(false)}
        title={lyrics?.title || current?.title || "Now Playing"}
        artist={lyrics?.artist || current?.artist}
        artworkUrl={current?.thumbnailUrl ?? null}
        lyrics={lyrics}
        loading={lyricsLoading}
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
        onRefresh={() => void fetchLyricsForCurrent()}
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
            onChanged={() => void loadLibrary()}
            onPlay={(name) =>
              void postAction(
                `/guilds/${selectedGuildId}/playlists/${encodeURIComponent(name)}/play`,
                targetVcId ? { voiceChannelId: targetVcId } : undefined,
              )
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

      <ShortcutsDialog open={shortcutsOpen} onClose={() => setShortcutsOpen(false)} />

    </div>
  );
}
