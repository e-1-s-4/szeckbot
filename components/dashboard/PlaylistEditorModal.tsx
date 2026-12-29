"use client";

import React, { useCallback, useEffect, useState } from "react";
import { AnimatePresence, motion } from "motion/react";
import { useModalFocus } from "@/hooks/use-modal-focus";
import {
  ArrowDown,
  ArrowUp,
  Check,
  Copy,
  Download,
  Globe,
  Lock,
  Play,
  Plus,
  Share2,
  Trash2,
  X,
} from "lucide-react";
import {
  ApiClientOptions,
  PlaylistDetailResponse,
  PlaylistItem,
  PlaylistTrackItem,
  apiRequest,
  formatDuration,
} from "@/lib/bot-api";

interface PlaylistEditorModalProps {
  open: boolean;
  onClose: () => void;
  guildId: string;
  playlistName: string | null;
  botIndex?: number;
  hasCurrentTrack?: boolean;
  apiOpts: ApiClientOptions;
  onChanged: () => void;
  onPlay?: (name: string) => void;
}

export function PlaylistEditorModal({
  open,
  onClose,
  guildId,
  playlistName,
  botIndex = 0,
  hasCurrentTrack = false,
  apiOpts,
  onChanged,
  onPlay,
}: PlaylistEditorModalProps) {
  const [playlist, setPlaylist] = useState<PlaylistItem | null>(null);
  const [items, setItems] = useState<PlaylistTrackItem[]>([]);
  const [renameDraft, setRenameDraft] = useState("");
  const [loading, setLoading] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);
  const dialogRef = useModalFocus<HTMLDivElement>(open, onClose);

  const loadDetail = useCallback(
    async (targetName: string) => {
      setLoading(true);
      setError(null);
      try {
        const res = await apiRequest<PlaylistDetailResponse>(
          `/guilds/${guildId}/playlists/${encodeURIComponent(targetName)}`,
          { method: "GET" },
          apiOpts,
        );
        setPlaylist(res.playlist);
        setItems(res.items ?? []);
        setRenameDraft(res.playlist.name);
      } catch (err) {
        setError(err instanceof Error ? err.message : "Could not load playlist.");
      } finally {
        setLoading(false);
      }
    },
    [guildId, apiOpts],
  );

  useEffect(() => {
    if (!open || !playlistName) {
      return;
    }
    const timer = window.setTimeout(() => {
      void loadDetail(playlistName);
    }, 0);
    return () => window.clearTimeout(timer);
  }, [open, playlistName, loadDetail]);

  const activeName = playlist?.name ?? playlistName ?? "";
  const isOwner = Boolean(playlist?.isOwner);

  const handleRename = async (e: React.FormEvent) => {
    e.preventDefault();
    const trimmed = renameDraft.trim();
    if (!activeName || !trimmed || trimmed === activeName) {
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const res = await apiRequest<{ ok: boolean; playlist: PlaylistItem }>(
        `/guilds/${guildId}/playlists/${encodeURIComponent(activeName)}`,
        { method: "PATCH", body: JSON.stringify({ newName: trimmed }) },
        apiOpts,
      );
      setPlaylist(res.playlist);
      setRenameDraft(res.playlist.name);
      onChanged();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not rename playlist.");
    } finally {
      setBusy(false);
    }
  };

  const handleToggleVisibility = async () => {
    if (!playlist || !isOwner) {
      return;
    }
    const nextVis = playlist.visibility === "shared" ? "private" : "shared";
    setBusy(true);
    setError(null);
    try {
      const res = await apiRequest<{ ok: boolean; playlist: PlaylistItem }>(
        `/guilds/${guildId}/playlists/${encodeURIComponent(activeName)}`,
        { method: "PATCH", body: JSON.stringify({ visibility: nextVis }) },
        apiOpts,
      );
      setPlaylist(res.playlist);
      onChanged();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not update visibility.");
    } finally {
      setBusy(false);
    }
  };

  const handleGenerateShareCode = async () => {
    if (!playlist || !isOwner) {
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const res = await apiRequest<{ ok: boolean; shareCode: string }>(
        `/guilds/${guildId}/playlists/${encodeURIComponent(activeName)}/share`,
        { method: "POST" },
        apiOpts,
      );
      setPlaylist((prev) => (prev ? { ...prev, shareCode: res.shareCode } : prev));
      onChanged();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not create share code.");
    } finally {
      setBusy(false);
    }
  };

  const handleAddCurrent = async () => {
    if (!activeName || !isOwner) {
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const res = await apiRequest<{ ok: boolean; items: PlaylistTrackItem[] }>(
        `/guilds/${guildId}/playlists/${encodeURIComponent(activeName)}/items`,
        { method: "POST", body: JSON.stringify({ fromCurrent: true, botIndex }) },
        apiOpts,
      );
      setItems(res.items ?? []);
      onChanged();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not add current track.");
    } finally {
      setBusy(false);
    }
  };

  const handleRemoveItem = async (pos: number) => {
    if (!activeName || !isOwner) {
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const res = await apiRequest<{ ok: boolean; items: PlaylistTrackItem[] }>(
        `/guilds/${guildId}/playlists/${encodeURIComponent(activeName)}/items/${pos}`,
        { method: "DELETE" },
        apiOpts,
      );
      setItems(res.items ?? []);
      onChanged();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not remove track.");
    } finally {
      setBusy(false);
    }
  };

  const handleMoveItem = async (fromPos: number, toPos: number) => {
    if (!activeName || !isOwner || toPos < 1 || toPos > items.length) {
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const res = await apiRequest<{ ok: boolean; items: PlaylistTrackItem[] }>(
        `/guilds/${guildId}/playlists/${encodeURIComponent(activeName)}/items/reorder`,
        { method: "POST", body: JSON.stringify({ fromPos, toPos }) },
        apiOpts,
      );
      setItems(res.items ?? []);
      onChanged();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not reorder track.");
    } finally {
      setBusy(false);
    }
  };

  const handleCopyCode = () => {
    if (!playlist?.shareCode) {
      return;
    }
    navigator.clipboard
      ?.writeText(playlist.shareCode)
      .then(() => {
        setCopied(true);
        window.setTimeout(() => setCopied(false), 1800);
      })
      .catch(() => undefined);
  };

  const handleExport = (fmt: "json" | "txt") => {
    if (!activeName || items.length === 0) {
      return;
    }
    const slug = activeName.replace(/[^a-zA-Z0-9_-]+/g, "_").replace(/^_+|_+$/g, "") || "playlist";
    const content =
      fmt === "txt"
        ? items.map((it) => it.url).filter(Boolean).join("\n") + "\n"
        : JSON.stringify(
            {
              name: activeName,
              visibility: playlist?.visibility ?? "private",
              item_count: items.length,
              items: items.map((it) => ({
                position: it.position,
                title: it.title,
                artist: it.artist,
                url: it.url,
                duration: it.duration,
                provider: it.provider,
              })),
            },
            null,
            2,
          );
    const blob = new Blob([content], {
      type: fmt === "txt" ? "text/plain;charset=utf-8" : "application/json;charset=utf-8",
    });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = `szeckbot-playlist-${slug}.${fmt}`;
    document.body.appendChild(link);
    link.click();
    link.remove();
    URL.revokeObjectURL(url);
  };

  return (
    <AnimatePresence>
      {open && (
        <motion.div
          role="dialog"
          aria-modal="true"
          aria-label="Edit playlist"
          initial={{ opacity: 0 }}
          animate={{ opacity: 1 }}
          exit={{ opacity: 0 }}
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4 backdrop-blur-sm"
          onClick={onClose}
        >
          <motion.div
            ref={dialogRef}
            tabIndex={-1}
            initial={{ scale: 0.96, opacity: 0 }}
            animate={{ scale: 1, opacity: 1 }}
            exit={{ scale: 0.96, opacity: 0 }}
            transition={{ duration: 0.16 }}
            onClick={(e) => e.stopPropagation()}
            className="w-full max-w-lg rounded-xl border border-white/10 bg-[#121722] p-5 text-slate-100 shadow-2xl space-y-4 max-h-[85vh] flex flex-col focus:outline-none"
          >
            <div className="flex items-start justify-between gap-3">
              <div className="min-w-0">
                <h2 className="truncate text-base font-semibold">{activeName || "Playlist"}</h2>
                <p className="text-xs text-slate-400">
                  {items.length} {items.length === 1 ? "track" : "tracks"} ·{" "}
                  {playlist?.visibility === "shared" ? "Shared with server" : "Private"}
                </p>
              </div>
              <button
                type="button"
                onClick={onClose}
                aria-label="Close playlist editor"
                className="inline-flex h-8 w-8 items-center justify-center rounded-md border border-white/10 text-slate-300 hover:bg-white/10 cursor-pointer"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            {error && (
              <div className="rounded-md border border-rose-500/30 bg-rose-500/10 px-3 py-2 text-xs text-rose-200">
                {error}
              </div>
            )}

            {isOwner && playlist && (
              <div className="space-y-2.5 border-b border-white/10 pb-3">
                <form onSubmit={(e) => void handleRename(e)} className="flex gap-2">
                  <input
                    type="text"
                    value={renameDraft}
                    onChange={(e) => setRenameDraft(e.target.value)}
                    maxLength={60}
                    aria-label="Rename playlist"
                    className="h-9 flex-1 rounded-md border border-white/10 bg-[#0D111A] px-2.5 text-xs text-slate-100 focus:border-indigo-400 focus:outline-none"
                  />
                  <button
                    type="submit"
                    disabled={busy || !renameDraft.trim() || renameDraft.trim() === activeName}
                    className="h-9 rounded-md border border-indigo-400/40 bg-indigo-500/15 px-3 text-xs font-medium text-indigo-100 hover:bg-indigo-500/25 disabled:opacity-40 cursor-pointer"
                  >
                    Rename
                  </button>
                </form>

                <div className="flex flex-wrap items-center gap-2">
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => void handleToggleVisibility()}
                    className="inline-flex h-8 items-center gap-1.5 rounded-md border border-white/10 bg-[#0D111A] px-2.5 text-xs text-slate-200 hover:bg-white/10 disabled:opacity-45 cursor-pointer"
                  >
                    {playlist.visibility === "shared" ? (
                      <>
                        <Globe className="h-3.5 w-3.5 text-emerald-400" />
                        Shared
                      </>
                    ) : (
                      <>
                        <Lock className="h-3.5 w-3.5 text-slate-400" />
                        Private
                      </>
                    )}
                  </button>

                  {playlist.shareCode ? (
                    <button
                      type="button"
                      onClick={handleCopyCode}
                      className="inline-flex h-8 items-center gap-1.5 rounded-md border border-indigo-400/35 bg-indigo-500/15 px-2.5 font-mono text-xs text-indigo-100 hover:bg-indigo-500/25 cursor-pointer"
                    >
                      {copied ? (
                        <Check className="h-3.5 w-3.5 text-emerald-400" />
                      ) : (
                        <Copy className="h-3.5 w-3.5" />
                      )}
                      {playlist.shareCode}
                    </button>
                  ) : (
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => void handleGenerateShareCode()}
                      className="inline-flex h-8 items-center gap-1.5 rounded-md border border-white/10 bg-[#0D111A] px-2.5 text-xs text-slate-200 hover:bg-white/10 disabled:opacity-45 cursor-pointer"
                    >
                      <Share2 className="h-3.5 w-3.5" />
                      Create share code
                    </button>
                  )}

                  {hasCurrentTrack && (
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => void handleAddCurrent()}
                      className="inline-flex h-8 items-center gap-1.5 rounded-md border border-emerald-400/35 bg-emerald-500/15 px-2.5 text-xs text-emerald-100 hover:bg-emerald-500/25 disabled:opacity-45 cursor-pointer"
                    >
                      <Plus className="h-3.5 w-3.5" />
                      Add playing track
                    </button>
                  )}
                </div>
              </div>
            )}

            <div className="flex-1 overflow-y-auto space-y-1.5 pr-1">
              {loading ? (
                <p className="py-10 text-center text-xs text-slate-400">Loading tracks...</p>
              ) : items.length === 0 ? (
                <p className="py-10 text-center text-xs text-slate-500">
                  This playlist has no tracks yet.
                </p>
              ) : (
                items.map((item) => (
                  <div
                    key={`${item.position}-${item.url}`}
                    className="flex items-center justify-between gap-2 rounded-md border border-white/5 bg-[#0D111A] px-2.5 py-2 text-xs"
                  >
                    <div className="flex items-center gap-2 min-w-0">
                      <span className="w-5 shrink-0 font-mono text-[11px] text-slate-500 tabular-nums">
                        {item.position}
                      </span>
                      <div className="min-w-0">
                        <div className="truncate font-medium text-slate-100">{item.title}</div>
                        <div className="truncate text-[11px] text-slate-400">
                          {item.artist}
                          {item.duration ? ` · ${formatDuration(item.duration)}` : ""}
                        </div>
                      </div>
                    </div>
                    {isOwner && (
                      <div className="flex items-center gap-1 shrink-0">
                        <button
                          type="button"
                          disabled={busy || item.position <= 1}
                          onClick={() => void handleMoveItem(item.position, item.position - 1)}
                          aria-label={`Move ${item.title} up`}
                          className="inline-flex h-7 w-7 items-center justify-center rounded border border-white/10 text-slate-400 hover:text-slate-100 disabled:opacity-30 cursor-pointer"
                        >
                          <ArrowUp className="h-3.5 w-3.5" />
                        </button>
                        <button
                          type="button"
                          disabled={busy || item.position >= items.length}
                          onClick={() => void handleMoveItem(item.position, item.position + 1)}
                          aria-label={`Move ${item.title} down`}
                          className="inline-flex h-7 w-7 items-center justify-center rounded border border-white/10 text-slate-400 hover:text-slate-100 disabled:opacity-30 cursor-pointer"
                        >
                          <ArrowDown className="h-3.5 w-3.5" />
                        </button>
                        <button
                          type="button"
                          disabled={busy}
                          onClick={() => void handleRemoveItem(item.position)}
                          aria-label={`Remove ${item.title}`}
                          className="inline-flex h-7 w-7 items-center justify-center rounded border border-white/10 text-slate-400 hover:text-rose-400 disabled:opacity-30 cursor-pointer"
                        >
                          <Trash2 className="h-3.5 w-3.5" />
                        </button>
                      </div>
                    )}
                  </div>
                ))
              )}
            </div>

            <div className="flex flex-wrap items-center justify-between gap-2 border-t border-white/10 pt-3">
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={onClose}
                  className="h-9 rounded-md border border-white/10 bg-[#0D111A] px-3 text-xs text-slate-200 hover:bg-white/10 cursor-pointer"
                >
                  Close
                </button>
                <button
                  type="button"
                  disabled={items.length === 0}
                  onClick={() => handleExport("json")}
                  className="inline-flex h-9 items-center gap-1 rounded-md border border-white/10 bg-[#0D111A] px-2.5 text-xs text-slate-200 hover:bg-white/10 disabled:opacity-40 cursor-pointer"
                >
                  <Download className="h-3.5 w-3.5" />
                  JSON
                </button>
                <button
                  type="button"
                  disabled={items.length === 0}
                  onClick={() => handleExport("txt")}
                  className="inline-flex h-9 items-center gap-1 rounded-md border border-white/10 bg-[#0D111A] px-2.5 text-xs text-slate-200 hover:bg-white/10 disabled:opacity-40 cursor-pointer"
                >
                  <Download className="h-3.5 w-3.5" />
                  TXT
                </button>
              </div>
              {onPlay && activeName && (
                <button
                  type="button"
                  disabled={items.length === 0}
                  onClick={() => {
                    onPlay(activeName);
                    onClose();
                  }}
                  className="inline-flex h-9 items-center gap-1.5 rounded-md bg-indigo-500 px-3.5 text-xs font-semibold text-white hover:bg-indigo-400 disabled:opacity-40 cursor-pointer"
                >
                  <Play className="h-3.5 w-3.5" />
                  Play playlist
                </button>
              )}
            </div>
          </motion.div>
        </motion.div>
      )}
    </AnimatePresence>
  );
}
