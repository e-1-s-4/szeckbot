"use client";

import React, { useEffect, useState } from "react";
import type { ApiClientOptions } from "@/lib/bot-api";
import type { UiLocale } from "@/lib/i18n";

export type ActivityTab = "queue" | "lyrics" | "trivia" | "room";
export type VisualizerMode = "spectrum" | "wave" | "orb";

export const getServerLocale = (): UiLocale => "en";

export const SMART_DJ_MOODS = [
  "Chill Lo-Fi",
  "Late-Night Synthwave",
  "High-Energy Workout",
  "Focus Instrumental",
  "Indie Sunset",
  "Party Hits",
] as const;

export interface FloatingBurst {
  id: number;
  emoji: string;
  user: string;
  leftPct: number;
}

export interface CustomDspDraft {
  speed: number;
  pitch: number;
  bass: number;
  treble: number;
  stereoWidth: number;
  loudnorm: boolean;
  vocalBoost: boolean;
  compressor: boolean;
  echo: boolean;
}

export function normalizeQuizScores(
  raw?: Record<string, number> | Array<{ name: string; score: number }>,
): Array<{ name: string; score: number }> {
  if (!raw) {
    return [];
  }
  if (Array.isArray(raw)) {
    return raw;
  }
  return Object.entries(raw)
    .map(([name, score]) => ({ name, score: Number(score) || 0 }))
    .sort((a, b) => b.score - a.score);
}

export function ProxiedArtworkImage({
  src,
  alt,
  apiOpts,
  className,
  fallback,
}: {
  src: string | null | undefined;
  alt: string;
  apiOpts: ApiClientOptions;
  className: string;
  fallback: React.ReactNode;
}) {
  const [state, setState] = useState<{
    key: string;
    url: string | null;
    failed: boolean;
  }>({ key: "", url: null, failed: false });

  const isLocalOrBlob =
    typeof src === "string" &&
    ((src.startsWith("/") && !src.startsWith("//")) || src.startsWith("blob:"));
  const isSafeExternalHttp =
    typeof src === "string" &&
    (src.startsWith("https://") || src.startsWith("http://"));
  const base = (apiOpts.apiBase || "/api/bot").replace(/\/$/, "");
  const requestKey = `${base}|${apiOpts.bearerToken || ""}|${src || ""}`;

  useEffect(() => {
    if (!src || isLocalOrBlob || !isSafeExternalHttp) {
      return;
    }

    let cancelled = false;
    let objectUrl: string | null = null;
    const controller = new AbortController();
    const headers: Record<string, string> = {};
    if (apiOpts.bearerToken) {
      headers.Authorization = `Bearer ${apiOpts.bearerToken}`;
    }

    void fetch(`${base}/artwork?url=${encodeURIComponent(src)}`, {
      method: "GET",
      headers,
      credentials: "include",
      signal: controller.signal,
    })
      .then(async (res) => {
        if (!res.ok) {
          throw new Error(`HTTP ${res.status}`);
        }
        const blob = await res.blob();
        const mime = blob.type.toLowerCase();
        if (!mime.startsWith("image/") || mime.includes("svg")) {
          throw new Error("Unsupported image type");
        }
        if (cancelled) {
          return;
        }
        objectUrl = URL.createObjectURL(blob);
        setState({ key: requestKey, url: objectUrl, failed: false });
      })
      .catch(() => {
        if (!cancelled) {
          setState({ key: requestKey, url: null, failed: true });
        }
      });

    return () => {
      cancelled = true;
      controller.abort();
      if (objectUrl) {
        URL.revokeObjectURL(objectUrl);
      }
    };
  }, [src, isLocalOrBlob, isSafeExternalHttp, base, requestKey, apiOpts.bearerToken]);

  const activeSrc = !src
    ? null
    : isLocalOrBlob
      ? src
      : isSafeExternalHttp && state.key === requestKey && !state.failed
        ? state.url
        : null;

  if (!activeSrc || (state.key === requestKey && state.failed)) {
    return <>{fallback}</>;
  }

  return (
    // eslint-disable-next-line @next/next/no-img-element
    <img
      src={activeSrc}
      alt={alt}
      referrerPolicy="no-referrer"
      onError={() => setState({ key: requestKey, url: null, failed: true })}
      className={className}
    />
  );
}

export const REACTION_EMOJIS = ["🔥", "🎵", "👏", "💜"] as const;
