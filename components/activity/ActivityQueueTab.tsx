"use client";

import type { Dispatch, FormEvent, SetStateAction } from "react";
import {
  ArrowDown,
  ArrowUp,
  ArrowUpDown,
  ChevronDown,
  ChevronUp,
  GripVertical,
  Heart,
  Pencil,
  Play,
  Plus,
  Radio,
  Search,
  Shuffle,
  Sparkles,
  ThumbsUp,
  Trash2,
  Undo2,
  X,
} from "lucide-react";
import type {
  FavoriteItem,
  GuildSummary,
  PlaylistItem,
  PlayerStatePayload,
  QueueItem,
  RadioStationItem,
  TrackItem,
} from "@/lib/bot-api";
import { formatDuration, formatTrackDuration } from "@/lib/bot-api";
import type { ActivityBootstrapResult } from "@/lib/discord-activity";
import type { UiDictionary } from "@/lib/i18n";
import { SMART_DJ_MOODS } from "./activityShared";

export interface ActivityQueueTabProps {
  activeGuild: GuildSummary | null;
  playerState: PlayerStatePayload | null;
  dict: UiDictionary;
  selectedVoiceChannelId: string;
  setSelectedVoiceChannelId: Dispatch<SetStateAction<string>>;
  searchSource: "youtube" | "soundcloud" | "bandcamp" | "radio";
  setSearchSource: Dispatch<
    SetStateAction<"youtube" | "soundcloud" | "bandcamp" | "radio">
  >;
  searchQuery: string;
  setSearchQuery: Dispatch<SetStateAction<string>>;
  searching: boolean;
  handleSearch: (e: FormEvent) => Promise<void>;
  busy: boolean;
  handlePlayQuery: (queryOverride?: string, playNext?: boolean) => Promise<void>;
  djPrompt: string;
  setDjPrompt: Dispatch<SetStateAction<string>>;
  canControl: boolean;
  djApplyFilter: boolean;
  setDjApplyFilter: Dispatch<SetStateAction<boolean>>;
  handleSmartDj: (e: FormEvent) => Promise<void>;
  radioStations: RadioStationItem[];
  showRadioPicker: boolean;
  setShowRadioPicker: Dispatch<SetStateAction<boolean>>;
  runSmartDj: (rawPrompt: string) => Promise<void>;
  playlistInfo: {
    title: string;
    count: number;
    url: string;
    truncated: boolean;
  } | null;
  searchResults: TrackItem[];
  lastSearchQuery: string;
  totalQueueSeconds: number;
  selectedGuildId: string;
  postAction: (
    subpath: string,
    body?: Record<string, unknown>,
    method?: "POST" | "DELETE",
  ) => Promise<void>;
  confirmClear: boolean;
  setConfirmClear: Dispatch<SetStateAction<boolean>>;
  queueFilter: string;
  setQueueFilter: Dispatch<SetStateAction<string>>;
  queueChip: "all" | "mine" | "autoplay" | "upvoted";
  setQueueChip: Dispatch<SetStateAction<"all" | "mine" | "autoplay" | "upvoted">>;
  isQueueFiltered: boolean;
  visibleQueue: QueueItem[];
  activeSelectedPositions: number[];
  handleBulkQueueAction: (action: "remove" | "move_top") => Promise<void>;
  dragFromPos: number | null;
  dragOverPos: number | null;
  setDragFromPos: Dispatch<SetStateAction<number | null>>;
  setDragOverPos: Dispatch<SetStateAction<number | null>>;
  selectedPositions: number[];
  setSelectedPositions: Dispatch<SetStateAction<number[]>>;
  boot: ActivityBootstrapResult;
  handleQueueVote: (position: number) => Promise<void>;
  showLibrary: boolean;
  setShowLibrary: Dispatch<SetStateAction<boolean>>;
  favorites: FavoriteItem[];
  playlists: PlaylistItem[];
  setEditingPlaylistName: Dispatch<SetStateAction<string | null>>;
  handleClonePlaylist: (e: FormEvent) => Promise<void>;
  cloneShareCode: string;
  setCloneShareCode: Dispatch<SetStateAction<string>>;
}

export function ActivityQueueTab({
  activeGuild,
  playerState,
  dict,
  selectedVoiceChannelId,
  setSelectedVoiceChannelId,
  searchSource,
  setSearchSource,
  searchQuery,
  setSearchQuery,
  searching,
  handleSearch,
  busy,
  handlePlayQuery,
  djPrompt,
  setDjPrompt,
  canControl,
  djApplyFilter,
  setDjApplyFilter,
  handleSmartDj,
  radioStations,
  showRadioPicker,
  setShowRadioPicker,
  runSmartDj,
  playlistInfo,
  searchResults,
  totalQueueSeconds,
  selectedGuildId,
  postAction,
  confirmClear,
  setConfirmClear,
  queueFilter,
  setQueueFilter,
  queueChip,
  setQueueChip,
  isQueueFiltered,
  visibleQueue,
  activeSelectedPositions,
  handleBulkQueueAction,
  dragFromPos,
  dragOverPos,
  setDragFromPos,
  setDragOverPos,
  selectedPositions,
  setSelectedPositions,
  lastSearchQuery,
  boot,
  handleQueueVote,
  showLibrary,
  setShowLibrary,
  favorites,
  playlists,
  setEditingPlaylistName,
  handleClonePlaylist,
  cloneShareCode,
  setCloneShareCode,
}: ActivityQueueTabProps) {
  return (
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

        <form
          role="search"
          aria-label="Search catalog"
          aria-busy={searching}
          onSubmit={(e) => void handleSearch(e)}
          className="flex flex-wrap gap-2"
        >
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
            aria-label={dict.activity.searchPlaceholder}
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            placeholder={dict.activity.searchPlaceholder}
            className="h-10 min-w-[160px] flex-1 rounded-md border border-white/10 bg-[#0D111A] px-3 text-xs text-slate-100 placeholder:text-slate-400 focus:border-indigo-400 focus:outline-none"
          />
          <button
            type="submit"
            disabled={searching || !searchQuery.trim()}
            aria-label={searching ? "Searching catalog" : dict.activity.find}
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
              No results found for &lsquo;{lastSearchQuery}&rsquo;. Try a different spelling or
              source.
            </p>
          )}
        {/* Smart DJ Vibe Generator + Curated Radio Stations */}
        <div className="space-y-2 pt-1">
          <form onSubmit={(e) => void handleSmartDj(e)} className="flex flex-wrap gap-2">
            <div className="relative min-w-[160px] flex-1">
              <Sparkles className="pointer-events-none absolute left-2.5 top-2.5 h-3.5 w-3.5 text-indigo-400" />
              <input
                type="text"
                aria-label={dict.activity.smartDjPlaceholder}
                value={djPrompt}
                onChange={(e) => setDjPrompt(e.target.value)}
                placeholder={dict.activity.smartDjPlaceholder}
                className="h-9 w-full rounded-md border border-white/10 bg-[#0D111A] pl-8 pr-3 text-xs text-slate-100 placeholder:text-slate-400 focus:border-indigo-400 focus:outline-none"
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
                aria-expanded={showRadioPicker}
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
                  <div className="font-mono text-[11px] text-slate-400">
                    {track.artist} · {formatTrackDuration(track.duration, track.isLive)}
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
            <Search className="pointer-events-none absolute left-2.5 top-2.5 h-3.5 w-3.5 text-slate-400" />
            <input
              type="text"
              value={queueFilter}
              onChange={(e) => setQueueFilter(e.target.value)}
              placeholder={dict.activity.filterQueuePlaceholder}
              aria-label={dict.activity.filterQueuePlaceholder}
              className="h-8 w-full rounded-md border border-white/10 bg-[#0D111A] pl-8 pr-8 text-xs text-slate-100 placeholder:text-slate-400 focus:border-indigo-400 focus:outline-none"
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
                  aria-pressed={queueChip === chip.id}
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
        <p className="py-5 text-center text-xs text-slate-400">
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
                  className="h-4 w-4 shrink-0 accent-indigo-500 cursor-pointer"
                />
              )}
              {canControl && !isQueueFiltered && (
                <GripVertical className="h-4 w-4 text-slate-400 shrink-0" />
              )}
              <span className="font-mono text-[11px] text-slate-400 w-5">
                #{item.position}
              </span>
              <div className="min-w-0 flex-1">
                <div className="truncate font-medium text-slate-200">{item.title}</div>
                <div className="truncate font-mono text-[11px] text-slate-400">
                  {item.artist} · {formatTrackDuration(item.duration, item.provider === "radio")}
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
                className={`inline-flex h-9 items-center gap-1 rounded border px-2 font-mono text-[10px] tabular-nums disabled:opacity-45 cursor-pointer ${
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
                    className="inline-flex h-9 w-9 items-center justify-center rounded border border-indigo-400/30 bg-indigo-500/10 text-indigo-300 hover:bg-indigo-500/20 disabled:opacity-45 cursor-pointer"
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
                      className="inline-flex h-9 w-9 items-center justify-center rounded border border-white/10 text-slate-400 cursor-pointer"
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
                      className="inline-flex h-9 w-9 items-center justify-center rounded border border-white/10 text-slate-400 cursor-pointer"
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
                    className="inline-flex h-9 w-9 items-center justify-center rounded border border-white/10 text-slate-400 hover:text-rose-400 cursor-pointer"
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
              <p className="text-[11px] text-slate-400">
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
                      <div className="font-mono text-[10px] text-slate-400">
                        {pl.itemCount} tracks · {pl.visibility}
                      </div>
                    </div>
                    <div className="flex items-center gap-1 shrink-0">
                      <button
                        type="button"
                        onClick={() => setEditingPlaylistName(pl.name)}
                        aria-label={`Edit playlist ${pl.name}`}
                        className="inline-flex h-9 w-9 items-center justify-center rounded border border-white/10 text-slate-300 hover:bg-white/10 hover:text-indigo-200 cursor-pointer"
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
                className="min-w-0 flex-1 rounded border border-white/10 bg-[#0D111A] px-2.5 py-1.5 font-mono text-[11px] uppercase text-slate-200 placeholder:normal-case placeholder:text-slate-400 focus:border-indigo-400 focus:outline-none"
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
  );
}
