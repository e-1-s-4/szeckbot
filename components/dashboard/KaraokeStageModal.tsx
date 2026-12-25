"use client";

import React, { useEffect, useRef, useState } from "react";
import { AnimatePresence, motion, useReducedMotion } from "motion/react";
import { useModalFocus } from "@/hooks/use-modal-focus";
import { isInteractiveShortcutTarget } from "@/lib/a11y";
import { Minimize2, Pause, Play, RefreshCw, X } from "lucide-react";
import { LyricsPayload, formatDuration } from "@/lib/bot-api";

interface KaraokeStageModalProps {
  open: boolean;
  onClose: () => void;
  title: string;
  artist?: string;
  artworkUrl?: string | null;
  lyrics: LyricsPayload | null;
  loading?: boolean;
  activeLyricIndex: number;
  currentTime: number;
  duration?: number | null;
  isLive?: boolean;
  isPlaying?: boolean;
  canControl?: boolean;
  onSeek?: (seconds: number) => void;
  onTogglePlay?: () => void;
  onRefresh?: () => void;
  offsetSeconds?: number;
  onAdjustOffset?: (delta: number) => void;
  onResetOffset?: () => void;
}

type FontScale = "sm" | "md" | "lg";

const FONT_CLASS: Record<FontScale, { active: string; idle: string }> = {
  sm: { active: "text-xl sm:text-2xl", idle: "text-base sm:text-lg" },
  md: { active: "text-2xl sm:text-4xl", idle: "text-lg sm:text-xl" },
  lg: { active: "text-3xl sm:text-5xl", idle: "text-xl sm:text-2xl" },
};

export function KaraokeStageModal({
  open,
  onClose,
  title,
  artist,
  artworkUrl,
  lyrics,
  loading = false,
  activeLyricIndex,
  currentTime,
  duration = null,
  isLive = false,
  isPlaying = false,
  canControl = false,
  onSeek,
  onTogglePlay,
  onRefresh,
  offsetSeconds = 0,
  onAdjustOffset,
  onResetOffset,
}: KaraokeStageModalProps) {
  const [fontScale, setFontScale] = useState<FontScale>("md");
  const [autoScroll, setAutoScroll] = useState(true);
  const activeRef = useRef<HTMLButtonElement | null>(null);
  const prefersReducedMotion = useReducedMotion();
  const dialogRef = useModalFocus<HTMLDivElement>(open, onClose);

  useEffect(() => {
    if (!open) {
      return;
    }
    const onKeyDown = (e: KeyboardEvent) => {
      const target = e.target as HTMLElement | null;
      if (isInteractiveShortcutTarget(target)) {
        return;
      }
      if (!canControl) {
        return;
      }
      if (e.code === "Space" && onTogglePlay) {
        e.preventDefault();
        onTogglePlay();
      } else if (e.key === "ArrowLeft" && onSeek && !isLive) {
        e.preventDefault();
        onSeek(Math.max(0, Math.floor(currentTime - 5)));
      } else if (e.key === "ArrowRight" && onSeek && !isLive) {
        e.preventDefault();
        const maxDur = duration && duration > 0 ? duration : currentTime + 5;
        onSeek(Math.min(Math.floor(maxDur), Math.floor(currentTime + 5)));
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [open, canControl, onTogglePlay, onSeek, isLive, currentTime, duration]);

  useEffect(() => {
    if (open && autoScroll && activeRef.current) {
      activeRef.current.scrollIntoView({
        behavior: prefersReducedMotion ? "auto" : "smooth",
        block: "center",
      });
    }
  }, [open, autoScroll, activeLyricIndex, prefersReducedMotion]);

  const progressPct =
    duration && duration > 0 && !isLive
      ? Math.max(0, Math.min(100, (currentTime / duration) * 100))
      : 0;

  return (
    <AnimatePresence>
      {open && (
        <motion.div
          ref={dialogRef}
          tabIndex={-1}
          role="dialog"
          aria-modal="true"
          aria-label="Full-screen synced lyrics stage"
          initial={{ opacity: 0 }}
          animate={{ opacity: 1 }}
          exit={{ opacity: 0 }}
          transition={{ duration: 0.18 }}
          className="fixed inset-0 z-50 flex flex-col bg-[#080B12]/98 backdrop-blur-md text-slate-100"
        >
          {/* Ambient scrim backdrop */}
          {artworkUrl && (
            <div
              aria-hidden="true"
              className="pointer-events-none absolute inset-0 overflow-hidden opacity-20"
            >
              {/* eslint-disable-next-line @next/next/no-img-element -- dynamic remote artwork hosts vary per track */}
              <img
                src={artworkUrl}
                alt=""
                referrerPolicy="no-referrer"
                className="h-full w-full scale-110 object-cover blur-3xl"
              />
              <div className="absolute inset-0 bg-gradient-to-b from-[#080B12]/80 via-[#080B12]/70 to-[#080B12]" />
            </div>
          )}

          {/* Header bar */}
          <div className="relative z-10 flex items-center justify-between gap-4 border-b border-white/10 px-4 py-3 sm:px-6">
            <div className="flex items-center gap-3 min-w-0">
              {artworkUrl && (
                <>
                  {/* eslint-disable-next-line @next/next/no-img-element -- dynamic remote artwork hosts vary per track */}
                  <img
                    src={artworkUrl}
                    alt={title}
                    referrerPolicy="no-referrer"
                    className="h-10 w-10 shrink-0 rounded-md object-cover border border-white/10"
                  />
                </>
              )}
              <div className="min-w-0">
                <h2 className="truncate text-sm sm:text-base font-semibold text-slate-100">
                  {title || "Now Playing"}
                </h2>
                <p className="truncate text-xs text-slate-400">
                  {artist || "Synced Karaoke Stage"}
                  {lyrics?.source ? ` · ${lyrics.source}` : ""}
                </p>
              </div>
            </div>

            <div className="flex flex-wrap items-center justify-end gap-1.5 sm:gap-2 shrink-0">
              <div
                className="flex items-center rounded-md border border-white/10 bg-white/5 p-0.5"
                role="group"
                aria-label="Lyrics text size"
              >
                {(["sm", "md", "lg"] as FontScale[]).map((size) => (
                  <button
                    key={size}
                    type="button"
                    onClick={() => setFontScale(size)}
                    className={`min-h-[30px] px-2 text-[11px] sm:text-xs font-medium rounded transition-colors cursor-pointer ${
                      fontScale === size
                        ? "bg-indigo-500/30 text-indigo-100"
                        : "text-slate-400 hover:text-slate-100"
                    }`}
                  >
                    {size.toUpperCase()}
                  </button>
                ))}
              </div>
              {onAdjustOffset && lyrics?.syncedLines?.length ? (
                <div
                  className="flex items-center rounded-md border border-white/10 bg-white/5 p-0.5"
                  role="group"
                  aria-label="Lyrics timing offset"
                >
                  <button
                    type="button"
                    onClick={() => onAdjustOffset(-0.5)}
                    title="Delay lyrics by 0.5 seconds"
                    className="min-h-[30px] px-2 text-[11px] font-mono text-slate-300 hover:text-white cursor-pointer"
                  >
                    −0.5s
                  </button>
                  <button
                    type="button"
                    onClick={() => onResetOffset?.()}
                    title="Reset lyrics timing offset"
                    className="min-h-[30px] px-1.5 text-[11px] font-mono text-indigo-200 tabular-nums cursor-pointer"
                  >
                    {offsetSeconds > 0 ? `+${offsetSeconds.toFixed(1)}s` : `${offsetSeconds.toFixed(1)}s`}
                  </button>
                  <button
                    type="button"
                    onClick={() => onAdjustOffset(0.5)}
                    title="Advance lyrics by 0.5 seconds"
                    className="min-h-[30px] px-2 text-[11px] font-mono text-slate-300 hover:text-white cursor-pointer"
                  >
                    +0.5s
                  </button>
                </div>
              ) : null}
              <button
                type="button"
                onClick={() => setAutoScroll((v) => !v)}
                className={`min-h-[36px] rounded-md border px-2.5 text-xs font-medium whitespace-nowrap shrink-0 cursor-pointer transition-colors ${
                  autoScroll
                    ? "border-indigo-400/50 bg-indigo-500/15 text-indigo-200"
                    : "border-white/10 bg-white/5 text-slate-400 hover:text-slate-100"
                }`}
              >
                {autoScroll ? "Auto-scroll" : "Scroll paused"}
              </button>
              {!autoScroll && activeLyricIndex >= 0 && (
                <button
                  type="button"
                  onClick={() => {
                    setAutoScroll(true);
                    activeRef.current?.scrollIntoView({
                      behavior: prefersReducedMotion ? "auto" : "smooth",
                      block: "center",
                    });
                  }}
                  className="min-h-[36px] rounded-md border border-indigo-400/40 bg-indigo-500/20 px-2.5 text-xs font-medium text-indigo-100 hover:bg-indigo-500/30 whitespace-nowrap cursor-pointer"
                >
                  Sync
                </button>
              )}
              {onRefresh && (
                <button
                  type="button"
                  onClick={onRefresh}
                  aria-label="Refresh lyrics"
                  className="inline-flex h-9 w-9 items-center justify-center rounded-md border border-white/10 bg-white/5 text-slate-300 hover:bg-white/10 cursor-pointer"
                >
                  <RefreshCw className={`h-4 w-4 ${loading ? "animate-spin" : ""}`} />
                </button>
              )}
              <button
                type="button"
                onClick={onClose}
                aria-label="Exit full-screen lyrics"
                className="inline-flex min-h-[36px] items-center gap-1.5 rounded-md border border-white/15 bg-white/10 px-3 text-xs font-medium text-slate-100 hover:bg-white/20 cursor-pointer"
              >
                <Minimize2 className="h-3.5 w-3.5 hidden sm:inline" />
                <X className="h-4 w-4 sm:hidden" />
                <span className="hidden sm:inline">Exit</span>
              </button>
            </div>
          </div>

          {/* Lyrics Stage */}
          <div className="relative z-10 flex-1 overflow-y-auto px-5 py-12 sm:px-10">
            <div className="mx-auto max-w-3xl space-y-5 text-center">
              {loading ? (
                <p className="py-24 text-sm text-slate-400">Fetching synced lyrics...</p>
              ) : !lyrics ? (
                <p className="py-24 text-sm text-slate-400">No lyrics available for this track.</p>
              ) : lyrics.syncedLines.length > 0 ? (
                lyrics.syncedLines.map((line, idx) => {
                  const isCurrent = idx === activeLyricIndex;
                  const isPast = idx < activeLyricIndex;
                  const seekable = Boolean(canControl && onSeek && !isLive);
                  return (
                    <motion.button
                      key={`${line.time}-${idx}`}
                      ref={isCurrent ? activeRef : null}
                      type="button"
                      disabled={!seekable}
                      animate={{
                        opacity: isCurrent ? 1 : isPast ? 0.35 : 0.62,
                        scale: isCurrent ? 1.03 : 1,
                      }}
                      transition={{ duration: 0.18, ease: [0.16, 1, 0.3, 1] }}
                      onClick={() => seekable && onSeek?.(Math.floor(line.time))}
                      className={`block w-full rounded-lg px-4 py-2 text-center font-semibold tracking-tight transition-colors ${
                        isCurrent
                          ? `${FONT_CLASS[fontScale].active} text-white`
                          : `${FONT_CLASS[fontScale].idle} text-slate-300 hover:text-white`
                      } ${seekable ? "cursor-pointer" : "cursor-default"}`}
                    >
                      <span>{line.text || "♪"}</span>
                      {seekable && isCurrent && (
                        <span className="ml-3 align-middle font-mono text-xs font-normal text-indigo-300 tabular-nums">
                          {formatDuration(line.time)}
                        </span>
                      )}
                    </motion.button>
                  );
                })
              ) : (
                <pre className="whitespace-pre-wrap text-center text-base sm:text-lg leading-relaxed text-slate-200 font-sans">
                  {lyrics.plainLyrics}
                </pre>
              )}
            </div>
          </div>

          {/* Minimal transport footer */}
          <div className="relative z-10 border-t border-white/10 bg-[#080B12]/90 px-4 py-3 sm:px-6">
            <div className="mx-auto flex max-w-3xl items-center gap-4">
              {onTogglePlay && (
                <button
                  type="button"
                  disabled={!canControl}
                  onClick={onTogglePlay}
                  aria-label={isPlaying ? "Pause playback" : "Resume playback"}
                  className="inline-flex h-10 w-10 shrink-0 items-center justify-center rounded-full bg-indigo-500 text-white hover:bg-indigo-400 disabled:opacity-45 cursor-pointer"
                >
                  {isPlaying ? <Pause className="h-4 w-4" /> : <Play className="h-4 w-4 ml-0.5" />}
                </button>
              )}
              <span className="font-mono text-xs text-slate-400 tabular-nums shrink-0">
                {formatDuration(currentTime)}
              </span>
              <div className="relative h-1.5 flex-1 overflow-hidden rounded-full bg-white/10">
                <div
                  className={`h-full rounded-full ${isLive ? "w-full bg-rose-500/80" : "bg-indigo-400"}`}
                  style={!isLive ? { width: `${progressPct}%` } : undefined}
                />
              </div>
              <span className="font-mono text-xs text-slate-400 tabular-nums shrink-0">
                {isLive ? "LIVE" : formatDuration(duration)}
              </span>
            </div>
          </div>
        </motion.div>
      )}
    </AnimatePresence>
  );
}
