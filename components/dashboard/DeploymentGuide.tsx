"use client";

import React, { useState } from "react";
import { Check, Copy } from "lucide-react";

const QUICKSTART_BLOCKS = [
  {
    id: "env",
    title: "Configure environment",
    code: `git clone https://github.com/e-1-s-4/szeckbot.git
cd szeckbot
cp .env.example .env
# Set DISCORD_TOKEN in .env`,
  },
  {
    id: "python",
    title: "Run the Python voice engine",
    code: `pip install -e ".[dev]"
python -m szeckbot --check
python -m szeckbot`,
  },
  {
    id: "docker",
    title: "Run with Docker Compose",
    code: `# Default bot (FFmpeg + Deno)
docker compose up -d --build

# Optional Lavalink v4.3 + yt-cipher profile
docker compose --profile lavalink up -d --build`,
  },
] as const;

export function DeploymentGuide() {
  const [copiedId, setCopiedId] = useState<string | null>(null);

  const handleCopy = async (id: string, code: string) => {
    try {
      await navigator.clipboard.writeText(code);
      setCopiedId(id);
      window.setTimeout(() => setCopiedId((prev) => (prev === id ? null : prev)), 1600);
    } catch {
      // ignore clipboard errors in restricted browsers
    }
  };

  return (
    <div className="space-y-6">
      <div className="space-y-1">
        <h2 className="text-lg font-semibold tracking-tight text-slate-100">
          Architecture &amp; Deployment
        </h2>
        <p className="text-sm text-slate-400">
          Run the Python 3.12+ DAVE E2EE voice engine alongside this Next.js companion console.
        </p>
      </div>

      <div className="grid gap-6 md:grid-cols-3 border-t border-white/10 pt-5">
        <div className="space-y-1.5">
          <h3 className="text-sm font-semibold text-slate-100">DAVE E2EE voice stack</h3>
          <p className="text-xs leading-relaxed text-slate-400">
            Built on <code className="font-mono text-slate-200">discord.py &gt;= 2.7.1</code> with{" "}
            <code className="font-mono text-slate-200">davey</code> and{" "}
            <code className="font-mono text-slate-200">PyNaCl</code> for mandatory encrypted voice
            plus serialized per-guild <code className="font-mono text-slate-200">asyncio.Lock</code>{" "}
            state transitions.
          </p>
        </div>

        <div className="space-y-1.5">
          <h3 className="text-sm font-semibold text-slate-100">FFmpeg &amp; optional Lavalink</h3>
          <p className="text-xs leading-relaxed text-slate-400">
            <code className="font-mono text-slate-200">yt-dlp[default]</code> + Deno drive the
            default FFmpeg pipeline with equal-power dual-deck crossfades, with an opt-in Lavalink
            v4.3+ pool supporting draining and session recovery.
          </p>
        </div>

        <div className="space-y-1.5">
          <h3 className="text-sm font-semibold text-slate-100">SQLite WAL persistence</h3>
          <p className="text-xs leading-relaxed text-slate-400">
            WAL-mode <code className="font-mono text-slate-200">aiosqlite</code> automatically
            initializes guild policies, shared playlists, queue snapshots, playback positions, and
            user preferences on first launch.
          </p>
        </div>
      </div>

      <div className="space-y-4 border-t border-white/10 pt-5">
        <h3 className="text-sm font-semibold text-slate-100">Quick start</h3>
        <div className="grid gap-4">
          {QUICKSTART_BLOCKS.map((block) => (
            <div
              key={block.id}
              className="rounded-lg border border-white/10 bg-[#121722] overflow-hidden"
            >
              <div className="flex items-center justify-between border-b border-white/10 px-4 py-2.5">
                <span className="text-xs font-medium text-slate-300">{block.title}</span>
                <button
                  type="button"
                  onClick={() => void handleCopy(block.id, block.code)}
                  className="inline-flex items-center gap-1.5 text-xs text-slate-400 hover:text-slate-100 whitespace-nowrap cursor-pointer"
                >
                  {copiedId === block.id ? (
                    <Check className="h-3.5 w-3.5 text-emerald-400" />
                  ) : (
                    <Copy className="h-3.5 w-3.5" />
                  )}
                  {copiedId === block.id ? "Copied" : "Copy"}
                </button>
              </div>
              <pre className="overflow-x-auto p-4 font-mono text-xs leading-relaxed text-slate-300">
                {block.code}
              </pre>
            </div>
          ))}
        </div>
        <p className="text-xs text-slate-500">
          Compose mounts <code className="font-mono text-slate-400">lavalink/application.docker.yml</code>{" "}
          (remoteCipher enabled). Use <code className="font-mono text-slate-400">lavalink/application.yml</code>{" "}
          for standalone host Lavalink without <code className="font-mono text-slate-400">yt-cipher</code>.
        </p>
      </div>
    </div>
  );
}
