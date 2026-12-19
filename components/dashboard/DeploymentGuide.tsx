"use client";

import React from "react";
import { Cpu, Lock, TerminalSquare } from "lucide-react";

export function DeploymentGuide() {
  return (
    <div className="space-y-5">
      <div>
        <h2 className="text-lg font-semibold text-zinc-100 flex items-center gap-2">
          <Lock className="h-4 w-4 text-emerald-400" />
          Architecture &amp; Deployment Guide
        </h2>
        <p className="text-sm text-zinc-400">
          Run the Python 3.12+ DAVE E2EE voice engine alongside this Next.js companion app.
        </p>
      </div>

      <div className="grid gap-4 md:grid-cols-3">
        <div className="rounded-lg border border-white/10 bg-[#10131a] p-4 space-y-2">
          <div className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-indigo-300">
            <Lock className="h-3.5 w-3.5" />
            DAVE E2EE Voice Stack
          </div>
          <p className="text-xs leading-relaxed text-zinc-400">
            Built on <code className="font-mono text-zinc-200">discord.py[voice] &gt;= 2.7.1</code>{" "}
            with <code className="font-mono text-zinc-200">davey</code> and{" "}
            <code className="font-mono text-zinc-200">PyNaCl</code> for Discord&apos;s mandatory
            Audio &amp; Video End-to-End Encryption, plus serialized per-guild{" "}
            <code className="font-mono text-zinc-200">asyncio.Lock</code> transitions.
          </p>
        </div>

        <div className="rounded-lg border border-white/10 bg-[#10131a] p-4 space-y-2">
          <div className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-emerald-300">
            <Cpu className="h-3.5 w-3.5" />
            Extraction &amp; FFmpeg
          </div>
          <p className="text-xs leading-relaxed text-zinc-400">
            <code className="font-mono text-zinc-200">yt-dlp[default]</code> + Deno JS runtime
            resolve streams without blocking the event loop, while managed FFmpeg subprocesses
            enforce SSRF header sanitization and capture bounded stderr diagnostics.
          </p>
        </div>

        <div className="rounded-lg border border-white/10 bg-[#10131a] p-4 space-y-2">
          <div className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-amber-300">
            <TerminalSquare className="h-3.5 w-3.5" />
            SQLite v5 Persistence
          </div>
          <p className="text-xs leading-relaxed text-zinc-400">
            WAL-mode <code className="font-mono text-zinc-200">aiosqlite</code> stores guild
            policies, shared playlists with voting, queue snapshots, user sync offsets, and
            play analytics across restarts (forward migrations v1–v5).
          </p>
        </div>
      </div>

      <div className="rounded-lg border border-white/10 bg-[#0b0d12] p-4 space-y-3">
        <div className="text-xs font-medium uppercase tracking-wider text-zinc-400">
          Quick Start Commands
        </div>
        <pre className="overflow-x-auto font-mono text-xs leading-relaxed text-zinc-300">
{`# 1. Clone and configure secrets in .env (never commit .env)
git clone https://github.com/e-1-s-4/szeckbot.git
cd szeckbot
cp .env.example .env
# Set DISCORD_TOKEN=<your-bot-token>

# 2. Run the Python music bot (Python 3.12+, FFmpeg, Deno)
pip install -e ".[dev]"
python -m szeckbot --check   # Preflight voice, FFmpeg, Deno & SQLite check
python -m szeckbot           # Start Discord gateway & voice engine

# Or deploy via Docker Compose (includes Deno, FFmpeg, SQLite volume)
docker compose up -d --build`}
        </pre>
      </div>
    </div>
  );
}
