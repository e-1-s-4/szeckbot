"use client";

import React, { useCallback, useEffect, useState } from "react";
import { AnimatePresence, motion } from "motion/react";
import { ThumbsDown, Trash2, X } from "lucide-react";
import {
  ApiClientOptions,
  DislikedSignalItem,
  DislikesListResponse,
  apiRequest,
} from "@/lib/bot-api";

interface DislikesManagerModalProps {
  open: boolean;
  onClose: () => void;
  guildId: string;
  isDj: boolean;
  apiOpts: ApiClientOptions;
}

export function DislikesManagerModal({
  open,
  onClose,
  guildId,
  isDj,
  apiOpts,
}: DislikesManagerModalProps) {
  const [dislikes, setDislikes] = useState<DislikedSignalItem[]>([]);
  const [loading, setLoading] = useState(false);
  const [busy, setBusy] = useState(false);
  const [confirmClear, setConfirmClear] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const loadDislikes = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await apiRequest<DislikesListResponse>(
        `/guilds/${guildId}/autoplay/dislikes`,
        { method: "GET" },
        apiOpts,
      );
      setDislikes(res.dislikes ?? []);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not load dislikes.");
    } finally {
      setLoading(false);
    }
  }, [guildId, apiOpts]);

  useEffect(() => {
    if (!open) {
      return;
    }
    const timer = window.setTimeout(() => {
      setConfirmClear(false);
      void loadDislikes();
    }, 0);
    return () => window.clearTimeout(timer);
  }, [open, loadDislikes]);

  useEffect(() => {
    if (!open) {
      return;
    }
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        onClose();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);

  const handleRemove = async (trackKey: string) => {
    setBusy(true);
    setError(null);
    try {
      const res = await apiRequest<{ ok: boolean; dislikes: DislikedSignalItem[] }>(
        `/guilds/${guildId}/autoplay/dislikes`,
        { method: "DELETE", body: JSON.stringify({ trackKey }) },
        apiOpts,
      );
      setDislikes(res.dislikes ?? []);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not remove dislike.");
    } finally {
      setBusy(false);
    }
  };

  const handleClearAll = async () => {
    setBusy(true);
    setError(null);
    try {
      await apiRequest(
        `/guilds/${guildId}/autoplay/dislikes`,
        { method: "DELETE", body: JSON.stringify({ clearAll: true }) },
        apiOpts,
      );
      setDislikes([]);
      setConfirmClear(false);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not clear dislikes.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <AnimatePresence>
      {open && (
        <motion.div
          role="dialog"
          aria-modal="true"
          aria-label="Autoplay taste and dislikes"
          initial={{ opacity: 0 }}
          animate={{ opacity: 1 }}
          exit={{ opacity: 0 }}
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4 backdrop-blur-sm"
          onClick={onClose}
        >
          <motion.div
            initial={{ scale: 0.96, opacity: 0 }}
            animate={{ scale: 1, opacity: 1 }}
            exit={{ scale: 0.96, opacity: 0 }}
            transition={{ duration: 0.16 }}
            onClick={(e) => e.stopPropagation()}
            className="w-full max-w-md rounded-xl border border-white/10 bg-[#121722] p-5 text-slate-100 shadow-2xl space-y-4 max-h-[80vh] flex flex-col"
          >
            <div className="flex items-start justify-between gap-3">
              <div>
                <h2 className="flex items-center gap-2 text-base font-semibold">
                  <ThumbsDown className="h-4 w-4 text-amber-300" />
                  Autoplay Dislikes
                </h2>
                <p className="text-xs text-slate-400">
                  Tracks and artists downweighted for future autoplay picks.
                </p>
              </div>
              <button
                type="button"
                onClick={onClose}
                aria-label="Close dislikes manager"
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

            <div className="flex-1 overflow-y-auto space-y-1.5 pr-1">
              {loading ? (
                <p className="py-8 text-center text-xs text-slate-400">Loading dislikes...</p>
              ) : dislikes.length === 0 ? (
                <p className="py-8 text-center text-xs text-slate-500">
                  No disliked tracks recorded for this server yet.
                </p>
              ) : (
                dislikes.map((entry) => (
                  <div
                    key={entry.trackKey}
                    className="flex items-center justify-between gap-2 rounded-md border border-white/5 bg-[#0D111A] px-3 py-2 text-xs"
                  >
                    <div className="min-w-0">
                      <div className="truncate font-medium text-slate-100">
                        {entry.artist || "Unknown artist"}
                      </div>
                      <div className="truncate font-mono text-[10px] text-slate-500">
                        {entry.trackKey}
                      </div>
                    </div>
                    {isDj && (
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() => void handleRemove(entry.trackKey)}
                        aria-label={`Remove dislike for ${entry.artist || entry.trackKey}`}
                        className="inline-flex h-7 w-7 shrink-0 items-center justify-center rounded border border-white/10 text-slate-400 hover:text-emerald-300 disabled:opacity-35 cursor-pointer"
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </button>
                    )}
                  </div>
                ))
              )}
            </div>

            <div className="flex items-center justify-between gap-2 border-t border-white/10 pt-3">
              {isDj && dislikes.length > 0 ? (
                confirmClear ? (
                  <div className="flex items-center gap-1.5">
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => void handleClearAll()}
                      className="h-9 rounded-md border border-rose-500/50 bg-rose-500/20 px-3 text-xs font-semibold text-rose-100 hover:bg-rose-500/30 disabled:opacity-45 cursor-pointer"
                    >
                      Confirm clear
                    </button>
                    <button
                      type="button"
                      onClick={() => setConfirmClear(false)}
                      className="h-9 rounded-md border border-white/10 bg-[#0D111A] px-2.5 text-xs text-slate-300 hover:bg-white/10 cursor-pointer"
                    >
                      Cancel
                    </button>
                  </div>
                ) : (
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => setConfirmClear(true)}
                    className="h-9 rounded-md border border-white/10 bg-[#0D111A] px-3 text-xs text-slate-300 hover:text-rose-300 hover:bg-white/10 disabled:opacity-45 cursor-pointer"
                  >
                    Clear all
                  </button>
                )
              ) : (
                <span className="text-[11px] text-slate-500">
                  {isDj ? "" : "DJ permission required to clear dislikes."}
                </span>
              )}
              <button
                type="button"
                onClick={onClose}
                className="h-9 rounded-md border border-white/10 bg-[#0D111A] px-3 text-xs text-slate-200 hover:bg-white/10 cursor-pointer"
              >
                Close
              </button>
            </div>
          </motion.div>
        </motion.div>
      )}
    </AnimatePresence>
  );
}
