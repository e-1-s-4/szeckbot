"use client";

import React from "react";
import { RefreshCw } from "lucide-react";

export default function RootError({
  error,
  reset,
}: {
  error: Error & { digest?: string };
  reset: () => void;
}) {
  return (
    <div className="min-h-screen bg-[#0B0E14] text-[#F1F5F9] flex items-center justify-center p-6">
      <div className="w-full max-w-md rounded-lg border border-white/10 bg-[#121722] p-6 space-y-4">
        <div className="space-y-1.5">
          <h1 className="text-lg font-semibold tracking-tight text-slate-100">
            Something went wrong
          </h1>
          <p className="text-sm text-slate-400 leading-relaxed">
            {error.message || "An unexpected error occurred while rendering the Companion Console."}
          </p>
        </div>
        <button
          type="button"
          onClick={reset}
          className="inline-flex h-10 items-center gap-2 rounded-md bg-indigo-500 px-4 text-xs font-semibold text-white hover:bg-indigo-400 transition-colors cursor-pointer"
        >
          <RefreshCw className="h-3.5 w-3.5" />
          Try again
        </button>
      </div>
    </div>
  );
}
