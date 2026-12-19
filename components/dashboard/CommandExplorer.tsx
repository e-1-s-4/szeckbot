"use client";

import React, { useMemo, useState } from "react";
import { Check, Copy, Search, Terminal, X } from "lucide-react";
import { COMMAND_CATALOG, CommandEntry } from "@/lib/commands-catalog";

const CATEGORIES: Array<"All" | CommandEntry["category"]> = [
  "All",
  "Playback",
  "Queue",
  "Playlists & Library",
  "Discovery & Radio",
  "Filters & Lyrics",
  "Settings & Diagnostics",
];

export function CommandExplorer() {
  const [query, setQuery] = useState("");
  const [category, setCategory] = useState<"All" | CommandEntry["category"]>("All");
  const [copiedCmd, setCopiedCmd] = useState<string | null>(null);

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    return COMMAND_CATALOG.filter((item) => {
      if (category !== "All" && item.category !== category) return false;
      if (!q) return true;
      return (
        item.command.toLowerCase().includes(q) ||
        item.description.toLowerCase().includes(q) ||
        item.category.toLowerCase().includes(q)
      );
    });
  }, [query, category]);

  const handleCopy = async (command: string) => {
    const base = command.split(" ")[0];
    try {
      await navigator.clipboard.writeText(base);
      setCopiedCmd(command);
      setTimeout(() => setCopiedCmd(null), 1500);
    } catch {
      // ignore clipboard errors
    }
  };

  return (
    <div className="space-y-5">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h2 className="text-lg font-semibold text-zinc-100 flex items-center gap-2">
            <Terminal className="h-4 w-4 text-indigo-400" />
            Slash Command &amp; Permission Matrix
          </h2>
          <p className="text-sm text-zinc-400">
            Browse all Discord commands, role requirements, and queue/audio controls.
          </p>
        </div>

        <div className="relative w-full sm:w-72">
          <Search className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-zinc-500" />
          <input
            type="text"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Filter commands..."
            aria-label="Filter slash commands"
            className="w-full rounded-md border border-white/10 bg-[#10131a] py-2 pl-9 pr-8 text-sm text-zinc-100 placeholder:text-zinc-500 focus:border-indigo-500/60 focus:outline-none"
          />
          {query && (
            <button
              type="button"
              onClick={() => setQuery("")}
              aria-label="Clear command search"
              className="absolute right-2 top-2 inline-flex h-5 w-5 items-center justify-center rounded text-zinc-400 hover:bg-white/10 hover:text-zinc-200 cursor-pointer"
            >
              <X className="h-3.5 w-3.5" />
            </button>
          )}
        </div>
      </div>

      <div className="flex flex-wrap gap-2">
        {CATEGORIES.map((cat) => (
          <button
            key={cat}
            type="button"
            onClick={() => setCategory(cat)}
            className={`rounded-md border px-2.5 py-1 text-xs font-medium transition-colors cursor-pointer ${
              category === cat
                ? "border-indigo-400/60 bg-indigo-500/20 text-indigo-200"
                : "border-white/10 bg-[#10131a] text-zinc-400 hover:text-zinc-200"
            }`}
          >
            {cat}
          </button>
        ))}
      </div>

      {filtered.length === 0 ? (
        <div className="rounded-lg border border-dashed border-white/10 bg-[#10131a] p-8 text-center space-y-2">
          <p className="text-sm font-medium text-zinc-200">No commands match your filter</p>
          <p className="text-xs text-zinc-400">
            Try clearing your search or switching back to all categories.
          </p>
          <button
            type="button"
            onClick={() => {
              setQuery("");
              setCategory("All");
            }}
            className="mt-2 inline-flex h-8 items-center rounded-md border border-white/10 bg-white/5 px-3 text-xs font-medium text-zinc-200 hover:bg-white/10 cursor-pointer"
          >
            Reset Filters
          </button>
        </div>
      ) : (
      <div className="grid gap-3 md:grid-cols-2">
        {filtered.map((item) => (
          <div
            key={item.command}
            className="flex flex-col justify-between rounded-lg border border-white/10 bg-[#10131a] p-4"
          >
            <div className="space-y-2">
              <div className="flex items-start justify-between gap-2">
                <code className="font-mono text-xs font-semibold text-indigo-300">
                  {item.command}
                </code>
                <span
                  className={`shrink-0 rounded px-2 py-0.5 text-[11px] font-medium ${
                    item.permission === "Everyone"
                      ? "bg-emerald-500/10 text-emerald-300 border border-emerald-500/20"
                      : item.permission === "Manage Server"
                      ? "bg-amber-500/10 text-amber-300 border border-amber-500/20"
                      : "bg-indigo-500/10 text-indigo-300 border border-indigo-500/20"
                  }`}
                >
                  {item.permission}
                </span>
              </div>
              <p className="text-xs leading-relaxed text-zinc-400">{item.description}</p>
            </div>
            <div className="mt-3 flex items-center justify-between border-t border-white/5 pt-2.5 text-[11px] text-zinc-500">
              <span>{item.category}</span>
              <button
                type="button"
                onClick={() => handleCopy(item.command)}
                className="inline-flex items-center gap-1 text-zinc-400 hover:text-zinc-200 cursor-pointer"
              >
                {copiedCmd === item.command ? (
                  <Check className="h-3 w-3 text-emerald-400" />
                ) : (
                  <Copy className="h-3 w-3" />
                )}
                {copiedCmd === item.command ? "Copied" : "Copy"}
              </button>
            </div>
          </div>
        ))}
      </div>
      )}
    </div>
  );
}
