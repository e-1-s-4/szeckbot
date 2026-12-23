"use client";

import React, { useEffect, useMemo, useRef, useState } from "react";
import { Check, Copy, Search, Shield, User, Wrench, X } from "lucide-react";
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
  const inputRef = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (
        e.key === "/" &&
        document.activeElement?.tagName !== "INPUT" &&
        document.activeElement?.tagName !== "TEXTAREA" &&
        document.activeElement?.tagName !== "SELECT"
      ) {
        e.preventDefault();
        inputRef.current?.focus();
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, []);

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
      <div className="flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
        <div className="space-y-1">
          <h2 className="text-lg font-semibold tracking-tight text-slate-100">
            Command &amp; Permission Reference
          </h2>
          <p className="text-sm text-slate-400 tabular-nums">
            Showing {filtered.length} of {COMMAND_CATALOG.length} Discord commands · Press / to search
          </p>
        </div>

        <div className="relative w-full sm:w-72">
          <Search className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-slate-500" />
          <input
            ref={inputRef}
            type="text"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Filter commands..."
            aria-label="Filter slash commands"
            className="w-full rounded-md border border-white/10 bg-[#121722] py-2 pl-9 pr-8 text-sm text-slate-100 placeholder:text-slate-500 focus:border-indigo-400 focus:outline-none"
          />
          {query && (
            <button
              type="button"
              onClick={() => setQuery("")}
              aria-label="Clear command search"
              className="absolute right-2 top-2 inline-flex h-5 w-5 items-center justify-center rounded text-slate-400 hover:bg-white/10 hover:text-slate-100 cursor-pointer"
            >
              <X className="h-3.5 w-3.5" />
            </button>
          )}
        </div>
      </div>

      <div className="flex flex-wrap items-center gap-1.5 border-b border-white/10 pb-3">
        {CATEGORIES.map((cat) => (
          <button
            key={cat}
            type="button"
            onClick={() => setCategory(cat)}
            className={`rounded-md px-3 py-1.5 text-xs font-medium whitespace-nowrap shrink-0 transition-colors cursor-pointer ${
              category === cat
                ? "bg-indigo-500/20 text-indigo-200"
                : "text-slate-400 hover:text-slate-100 hover:bg-white/5"
            }`}
          >
            {cat}
          </button>
        ))}
      </div>

      {filtered.length === 0 ? (
        <div className="rounded-lg border border-dashed border-white/10 bg-[#121722] p-8 text-center space-y-2">
          <p className="text-sm font-medium text-slate-200">No commands match your filter</p>
          <p className="text-xs text-slate-400">
            Try clearing your search or switching back to all categories.
          </p>
          <button
            type="button"
            onClick={() => {
              setQuery("");
              setCategory("All");
            }}
            className="mt-2 inline-flex h-9 items-center rounded-md border border-white/10 px-4 text-xs font-medium text-slate-200 hover:bg-white/5 cursor-pointer"
          >
            Reset Filters
          </button>
        </div>
      ) : (
        <div className="grid gap-3 md:grid-cols-2">
          {filtered.map((item) => {
            const PermIcon =
              item.permission === "Everyone"
                ? User
                : item.permission === "Manage Server"
                  ? Wrench
                  : Shield;
            const permColor =
              item.permission === "Everyone"
                ? "text-emerald-400"
                : item.permission === "Manage Server"
                  ? "text-amber-400"
                  : "text-indigo-300";
            return (
              <div
                key={item.command}
                className="flex flex-col justify-between rounded-lg border border-white/10 bg-[#121722] p-4"
              >
                <div className="space-y-2">
                  <div className="flex items-start justify-between gap-3">
                    <code className="font-mono text-xs font-semibold text-indigo-300 break-all">
                      {item.command}
                    </code>
                    <span className={`inline-flex items-center gap-1 shrink-0 text-[11px] font-medium whitespace-nowrap ${permColor}`}>
                      <PermIcon className="h-3 w-3" />
                      {item.permission}
                    </span>
                  </div>
                  <p className="text-xs leading-relaxed text-slate-400">{item.description}</p>
                </div>
                <div className="mt-3 flex items-center justify-between border-t border-white/5 pt-2.5 text-[11px] text-slate-500">
                  <span>{item.category}</span>
                  <button
                    type="button"
                    onClick={() => handleCopy(item.command)}
                    className="inline-flex items-center gap-1 text-slate-400 hover:text-slate-100 whitespace-nowrap cursor-pointer"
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
            );
          })}
        </div>
      )}
    </div>
  );
}
