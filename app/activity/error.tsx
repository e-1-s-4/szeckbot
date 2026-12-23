"use client";

import React from "react";
import Link from "next/link";
import { RefreshCw } from "lucide-react";

export default function ActivityError({
  error,
  reset,
}: {
  error: Error & { digest?: string };
  reset: () => void;
}) {
  return (
    <div className="min-h-screen bg-[#0B0E14] text-[#F1F5F9] flex items-center justify-center p-5">
      <div className="w-full max-w-md rounded-lg border border-white/10 bg-[#121722] p-6 space-y-4">
        <div className="space-y-1.5">
          <h1 className="text-base font-semibold tracking-tight text-slate-100">
            Activity unavailable
          </h1>
          <p className="text-sm text-slate-400 leading-relaxed">
            {error.message || "Could not load the Discord Activity interface."}
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-3">
          <button
            type="button"
            onClick={reset}
            className="inline-flex h-10 items-center gap-2 rounded-md bg-indigo-500 px-4 text-xs font-semibold text-white hover:bg-indigo-400 transition-colors cursor-pointer"
          >
            <RefreshCw className="h-3.5 w-3.5" />
            Reload Activity
          </button>
          <Link
            href="/"
            className="inline-flex h-10 items-center rounded-md border border-white/10 px-4 text-xs font-medium text-slate-200 hover:bg-white/5 transition-colors"
          >
            Open Console
          </Link>
        </div>
      </div>
    </div>
  );
}
