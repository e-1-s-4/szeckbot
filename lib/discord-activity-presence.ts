import type { PlayerStatePayload } from "./bot-api.ts";

export interface ActivityPresencePayload {
  type: number;
  details?: string;
  state?: string;
  timestamps?: {
    start?: number;
    end?: number;
  };
  assets?: {
    large_image?: string;
    large_text?: string;
  };
  party?: {
    id?: string;
    size?: [number, number];
  };
  instance?: boolean;
}

const MAX_RPC_TEXT = 128;
const MAX_IMAGE_URL = 256;

function clampRpcText(raw: string, fallback: string): string {
  const clean = raw.replace(/\s+/g, " ").trim();
  const text = clean.length >= 2 ? clean : fallback;
  return text.length > MAX_RPC_TEXT ? `${text.slice(0, MAX_RPC_TEXT - 1).trimEnd()}…` : text;
}

function safeHttpsImageUrl(url: string | null | undefined): string | undefined {
  if (!url) {
    return undefined;
  }
  const trimmed = url.trim();
  if (!trimmed.startsWith("https://") || trimmed.length > MAX_IMAGE_URL) {
    return undefined;
  }
  try {
    const parsed = new URL(trimmed);
    return parsed.protocol === "https:" ? trimmed : undefined;
  } catch {
    return undefined;
  }
}

export function buildActivityPresencePayload(
  playerState: PlayerStatePayload | null,
  options: { guildId?: string | null; nowMs?: number; positionOverrideSeconds?: number } = {},
): ActivityPresencePayload {
  const nowMs = Number.isFinite(options.nowMs) ? Number(options.nowMs) : Date.now();
  const current = playerState?.current ?? null;
  if (!current) {
    return {
      type: 2, // Listening
      details: "Szeckbot · Idle",
      state: "Queue a track with /play",
      assets: {
        large_text: "Szeckbot Hi-Fi Music",
      },
      instance: true,
    };
  }

  const artistRaw = current.artist?.trim() || "";
  const hasArtist = artistRaw.length > 0 && artistRaw.toLowerCase() !== "unknown" && artistRaw.toLowerCase() !== "unknown artist";
  const prefix =
    playerState?.state === "paused"
      ? "Paused · "
      : current.isLive
        ? "LIVE · "
        : hasArtist
          ? "by "
          : "Listening via ";

  const stateLine = clampRpcText(
    hasArtist ? `${prefix}${artistRaw}` : `${prefix}${current.provider || "Szeckbot"}`,
    "Szeckbot",
  );
  const detailsLine = clampRpcText(current.title || "Szeckbot", "Szeckbot Track");
  const filterKey = playerState?.filterProfile?.key;
  const largeText =
    filterKey && filterKey !== "off"
      ? clampRpcText(`Szeckbot · ${filterKey.replace(/_/g, " ")}`, "Szeckbot Hi-Fi Music")
      : clampRpcText(`Szeckbot · ${current.provider || "hi-fi"}`, "Szeckbot Hi-Fi Music");
  const largeImage = safeHttpsImageUrl(current.thumbnailUrl);

  const payload: ActivityPresencePayload = {
    type: 2, // Listening
    details: detailsLine,
    state: stateLine,
    assets: {
      ...(largeImage ? { large_image: largeImage } : {}),
      large_text: largeText,
    },
    instance: true,
  };

  if (playerState?.state === "playing") {
    const rawPos =
      typeof options.positionOverrideSeconds === "number" &&
      Number.isFinite(options.positionOverrideSeconds)
        ? options.positionOverrideSeconds
        : Number.isFinite(playerState.positionSeconds)
          ? playerState.positionSeconds
          : 0;
    const posSec = Math.max(0, rawPos);
    const startMs = Math.floor(nowMs - posSec * 1000);
    const durationSec =
      !current.isLive && typeof current.duration === "number" && Number.isFinite(current.duration) && current.duration > 0
        ? current.duration
        : 0;
    payload.timestamps =
      durationSec > 0
        ? {
            start: startMs,
            end: Math.floor(startMs + durationSec * 1000),
          }
        : {
            start: startMs,
          };
  }

  const memberCount = playerState?.voiceChannel?.members?.length ?? 0;
  const vcObfuscated = Boolean(
    playerState?.voiceChannel && "obfuscated" in playerState.voiceChannel && playerState.voiceChannel.obfuscated,
  );
  if (memberCount > 0 && !vcObfuscated && options.guildId) {
    payload.party = {
      id: `sz:${options.guildId}`,
      size: [memberCount, Math.max(memberCount, 25)],
    };
  }

  return payload;
}

export function activityPresenceKey(payload: ActivityPresencePayload): string {
  const startBucket =
    typeof payload.timestamps?.start === "number"
      ? Math.round(payload.timestamps.start / 5000)
      : "none";
  const endBucket =
    typeof payload.timestamps?.end === "number"
      ? Math.round(payload.timestamps.end / 5000)
      : "none";
  return JSON.stringify([
    payload.type,
    payload.details ?? "",
    payload.state ?? "",
    payload.assets?.large_image ?? "",
    payload.assets?.large_text ?? "",
    payload.party?.size ?? null,
    startBucket,
    endBucket,
  ]);
}
