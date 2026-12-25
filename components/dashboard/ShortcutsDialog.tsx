"use client";

import { Keyboard, X } from "lucide-react";
import { useModalFocus } from "@/hooks/use-modal-focus";

const SHORTCUTS: Array<[string, string]> = [
  ["Space", "Play / Pause"],
  ["← / →", "Seek -10s / +10s"],
  ["M", "Mute / Unmute"],
  ["L", "Open Lyrics tab"],
  ["F", "Toggle Full-screen Karaoke Stage"],
  ["U", "Undo last queue action"],
  ["?", "Show this guide"],
];

export function ShortcutsDialog({
  open,
  onClose,
}: {
  open: boolean;
  onClose: () => void;
}) {
  const dialogRef = useModalFocus<HTMLDivElement>(open, onClose);
  if (!open) {
    return null;
  }
  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4 backdrop-blur-sm"
      onClick={onClose}
    >
      <div
        ref={dialogRef}
        tabIndex={-1}
        role="dialog"
        aria-modal="true"
        aria-label="Keyboard shortcuts"
        onClick={(e) => e.stopPropagation()}
        className="w-full max-w-sm rounded-lg border border-white/10 bg-[#121722] p-5 space-y-4 focus:outline-none"
      >
        <div className="flex items-center justify-between">
          <h3 className="text-sm font-semibold text-slate-100 flex items-center gap-2">
            <Keyboard className="h-4 w-4 text-indigo-400" />
            DJ Keyboard Shortcuts
          </h3>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close shortcuts dialog"
            className="inline-flex h-10 w-10 items-center justify-center rounded border border-white/10 text-slate-300 hover:text-slate-100 hover:bg-white/10 cursor-pointer"
          >
            <X className="h-4 w-4" />
          </button>
        </div>
        <ul className="space-y-2 text-xs text-slate-300">
          {SHORTCUTS.map(([key, desc]) => (
            <li
              key={key}
              className="flex items-center justify-between border-b border-white/5 pb-1.5 last:border-b-0"
            >
              <span>{desc}</span>
              <kbd className="rounded border border-white/15 bg-[#0D111A] px-2 py-0.5 font-mono text-[11px] text-indigo-200">
                {key}
              </kbd>
            </li>
          ))}
        </ul>
        <p className="text-[11px] text-slate-400">
          Shortcuts are disabled while typing in a field or when another dialog is open.
        </p>
      </div>
    </div>
  );
}
