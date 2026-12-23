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
            FFmpeg &amp; Optional Lavalink
          </div>
          <p className="text-xs leading-relaxed text-zinc-400">
            <code className="font-mono text-zinc-200">yt-dlp[default]</code> + Deno power the
            default FFmpeg pipeline (equal-power dual-deck crossfade &amp; proactive refresh),
            with an opt-in Lavalink v4.3+ pool supporting draining, guild migration, and session
            recovery.
          </p>
        </div>

        <div className="rounded-lg border border-white/10 bg-[#10131a] p-4 space-y-2">
          <div className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-amber-300">
            <TerminalSquare className="h-3.5 w-3.5" />
            SQLite v1 Clean Schema
          </div>
          <p className="text-xs leading-relaxed text-zinc-400">
            WAL-mode <code className="font-mono text-zinc-200">aiosqlite</code> stores guild
            policies, shared playlists with voting, queue snapshots, playback position &amp; filter
            sessions, player style, sync offsets, and play analytics in one clean schema.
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

# 3. Docker Compose (default bot only)
docker compose up -d --build

# 4. Docker Compose with optional Lavalink v4.3 + yt-cipher
# Set LAVALINK_SERVER_PASSWORD, YT_CIPHER_PASSWORD, SZECKBOT_AUDIO_BACKEND=lavalink
# (or auto), and SZECKBOT_LAVALINK_NODES=http://lavalink:2333:<password>
docker compose --profile lavalink up -d --build
# Note: Compose mounts lavalink/application.docker.yml (remoteCipher enabled).
# Use lavalink/application.yml for standalone host Lavalink without yt-cipher.`}
        </pre>
      </div>
    </div>
  );
}
