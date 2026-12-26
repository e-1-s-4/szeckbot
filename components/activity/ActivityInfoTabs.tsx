"use client";

import { Maximize2, Play, SlidersHorizontal, Timer, Trophy } from "lucide-react";
import type { Dispatch, RefObject, SetStateAction } from "react";
import { BUILTIN_PRESETS } from "@/lib/filter-engine";
import type {
  LyricsPayload,
  PlayerStatePayload,
  QuizLeaderboardEntry,
  QuizStatePayload,
  TrackItem,
} from "@/lib/bot-api";
import { formatDuration } from "@/lib/bot-api";
import type { UiDictionary } from "@/lib/i18n";
import { normalizeQuizScores } from "./activityShared";
import type { CustomDspDraft } from "./activityShared";

export interface ActivityLyricsTabProps {
  current: TrackItem | null;
  lyrics: LyricsPayload | null;
  lyricOffset: number;
  adjustLyricOffset: (delta: number) => void;
  resetLyricOffset: () => void;
  setKaraokeOpen: Dispatch<SetStateAction<boolean>>;
  activeLyricRef: RefObject<HTMLButtonElement | null>;
  activeLyricIndex: number;
  canControl: boolean;
  selectedGuildId: string;
  postAction: (
    subpath: string,
    body?: Record<string, unknown>,
    method?: "POST" | "DELETE",
  ) => Promise<void>;
  dict: UiDictionary;
  loading?: boolean;
  error?: string | null;
  onRetry?: () => void;
}

export function ActivityLyricsTab({
  current,
  lyrics,
  lyricOffset,
  adjustLyricOffset,
  resetLyricOffset,
  setKaraokeOpen,
  activeLyricRef,
  activeLyricIndex,
  canControl,
  selectedGuildId,
  postAction,
  dict,
  loading = false,
  error = null,
  onRetry,
}: ActivityLyricsTabProps) {
  return (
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
      {loading ? (
        <p role="status" aria-live="polite" className="py-8 text-center text-xs text-slate-400">
          Loading lyrics from LRCLIB...
        </p>
      ) : error ? (
        <div
          role="alert"
          className="rounded border border-rose-500/30 bg-rose-500/10 p-3 text-center text-xs text-rose-200 space-y-2"
        >
          <p>{error}</p>
          {onRetry && (
            <button
              type="button"
              onClick={onRetry}
              className="inline-flex h-9 items-center rounded-md border border-rose-300/40 px-3 font-medium text-rose-50 hover:bg-rose-500/20 cursor-pointer"
            >
              Retry lyrics
            </button>
          )}
        </div>
      ) : !lyrics ? (
        <p className="py-8 text-center text-xs text-slate-400">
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
              <span className="font-mono text-[10px] text-slate-400 tabular-nums shrink-0">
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
  );
}

export interface ActivityTriviaTabProps {
  dict: UiDictionary;
  quiz: QuizStatePayload;
  quizRounds: number;
  setQuizRounds: Dispatch<SetStateAction<number>>;
  busy: boolean;
  handleStartQuiz: () => Promise<void>;
  quizLeaderboard: QuizLeaderboardEntry[];
  quizSecondsLeft: number | null;
  selectedOptionIdx: number | null;
  hasAnsweredCurrentRound: boolean;
  handleAnswerQuiz: (optionIndex: number) => Promise<void>;
  quizFeedback: string | null;
}

export function ActivityTriviaTab({
  dict,
  quiz,
  quizRounds,
  setQuizRounds,
  busy,
  handleStartQuiz,
  quizLeaderboard,
  quizSecondsLeft,
  selectedOptionIdx,
  hasAnsweredCurrentRound,
  handleAnswerQuiz,
  quizFeedback,
}: ActivityTriviaTabProps) {
  return (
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
  );
}

export interface ActivityRoomTabProps {
  dict: UiDictionary;
  playerState: PlayerStatePayload | null;
  brokenAvatars: Set<string>;
  setBrokenAvatars: Dispatch<SetStateAction<Set<string>>>;
  canControl: boolean;
  busy: boolean;
  selectedGuildId: string;
  postAction: (
    subpath: string,
    body?: Record<string, unknown>,
    method?: "POST" | "DELETE",
  ) => Promise<void>;
  dspDraft: CustomDspDraft;
  setDspDraft: Dispatch<SetStateAction<CustomDspDraft>>;
}

export function ActivityRoomTab({
  dict,
  playerState,
  brokenAvatars,
  setBrokenAvatars,
  canControl,
  busy,
  selectedGuildId,
  postAction,
  dspDraft,
  setDspDraft,
}: ActivityRoomTabProps) {
  return (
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
                  aria-pressed={playerState?.filterProfile.key === p.key}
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
                  aria-pressed={dspDraft[field]}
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
  );
}
