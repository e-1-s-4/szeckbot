import { AuthMePayload, apiRequest } from "@/lib/bot-api";
import type { ActivityPresencePayload } from "@/lib/discord-activity-presence";

export interface ActivityPresenceController {
  setPresence: (payload: ActivityPresencePayload) => Promise<void>;
  clearPresence: () => Promise<void>;
}

export interface ActivityBootstrapResult {
  mode: "discord" | "web" | "unconfigured";
  apiBase: string;
  bearerToken: string | null;
  csrfToken: string | null;
  guildId: string | null;
  wsUrl: string;
  discordClientId: string | null;
  userId: string | null;
  username: string | null;
  avatarUrl: string | null;
  presence?: ActivityPresenceController;
  error?: string;
}

function isDiscordProxyHost(): boolean {
  if (typeof window === "undefined") {
    return false;
  }
  const host = window.location.hostname;
  return host.endsWith(".discordsays.com") || host.endsWith(".discord.com");
}

export function resolveActivityApiBase(): string {
  return isDiscordProxyHost() ? "/.proxy/api/bot" : "/api/bot";
}

export async function bootstrapDiscordActivity(): Promise<ActivityBootstrapResult> {
  const apiBase = resolveActivityApiBase();
  let me: AuthMePayload | null = null;

  try {
    me = await apiRequest<AuthMePayload>("/auth/me", { method: "GET" }, { apiBase });
  } catch {
    return {
      mode: "unconfigured",
      apiBase,
      bearerToken: null,
      csrfToken: null,
      guildId: null,
      wsUrl: "",
      discordClientId: null,
      userId: null,
      username: null,
      avatarUrl: null,
      error: "Szeckbot API is offline. Start the bot with SZECKBOT_API_ENABLED=true.",
    };
  }

  const params =
    typeof window !== "undefined" ? new URLSearchParams(window.location.search) : null;
  const hasDiscordFrameParams = Boolean(
    params?.get("frame_id") || params?.get("instance_id") || isDiscordProxyHost(),
  );
  const clientId = me.discordClientId || params?.get("client_id") || null;

  if (hasDiscordFrameParams && clientId) {
    try {
      const { DiscordSDK } = await import("@discord/embedded-app-sdk");
      const discordSdk = new DiscordSDK(clientId);
      await discordSdk.ready();

      let rpcPresenceGranted = true;
      let code: string;
      try {
        const authRes = await discordSdk.commands.authorize({
          client_id: clientId,
          response_type: "code",
          state: "",
          scope: ["identify", "guilds", "rpc.activities.write"],
        });
        code = authRes.code;
      } catch {
        rpcPresenceGranted = false;
        const authRes = await discordSdk.commands.authorize({
          client_id: clientId,
          response_type: "code",
          state: "",
          scope: ["identify", "guilds"],
        });
        code = authRes.code;
      }

      const exchanged = await apiRequest<{
        authenticated: boolean;
        token: string;
        csrfToken: string;
        user: { id: string; username: string; avatarUrl: string | null };
      }>(
        "/auth/activity",
        {
          method: "POST",
          body: JSON.stringify({
            code,
            guildId: discordSdk.guildId ?? null,
          }),
        },
        { apiBase },
      );

      const presence: ActivityPresenceController | undefined = rpcPresenceGranted
        ? {
            setPresence: async (payload: ActivityPresencePayload) => {
              await discordSdk.commands.setActivity({ activity: payload });
            },
            clearPresence: async () => {
              await discordSdk.commands.setActivity({ activity: null });
            },
          }
        : undefined;

      return {
        mode: "discord",
        apiBase,
        bearerToken: exchanged.token,
        csrfToken: exchanged.csrfToken,
        guildId: discordSdk.guildId ?? null,
        wsUrl: me.wsUrl,
        discordClientId: clientId,
        userId: exchanged.user.id ?? null,
        username: exchanged.user.username,
        avatarUrl: exchanged.user.avatarUrl,
        presence,
      };
    } catch (err) {
      return {
        mode: "unconfigured",
        apiBase,
        bearerToken: null,
        csrfToken: null,
        guildId: null,
        wsUrl: me.wsUrl,
        discordClientId: clientId,
        userId: null,
        username: null,
        avatarUrl: null,
        error:
          err instanceof Error
            ? `Discord Activity handshake failed: ${err.message}`
            : "Discord Activity handshake failed.",
      };
    }
  }

  // Browser preview fallback if opened directly with an active OAuth session
  if (me.authenticated && me.user) {
    return {
      mode: "web",
      apiBase,
      bearerToken: null,
      csrfToken: me.csrfToken ?? null,
      guildId: params?.get("guild_id") ?? null,
      wsUrl: me.wsUrl,
      discordClientId: me.discordClientId,
      userId: me.user.id ?? null,
      username: me.user.username,
      avatarUrl: me.user.avatarUrl,
    };
  }

  return {
    mode: "unconfigured",
    apiBase,
    bearerToken: null,
    csrfToken: null,
    guildId: null,
    wsUrl: me.wsUrl,
    discordClientId: clientId,
    userId: null,
    username: null,
    avatarUrl: null,
    error: clientId
      ? "Open this page inside a Discord Voice Channel Activity, or sign in via the Companion Console first."
      : "Set DISCORD_CLIENT_ID and DISCORD_CLIENT_SECRET in .env to launch Szeckbot as a Discord Activity.",
  };
}
