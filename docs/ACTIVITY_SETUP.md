# Discord Activity & Companion Console Setup (`docs/ACTIVITY_SETUP.md`)

Follow these steps to run Szeckbot's Discord OAuth2 Web Console (`/`) and Embedded App SDK Discord Activity (`/activity`) on a public HTTPS domain.

## 1. Discord Developer Portal Configuration
1. Open your application in the [Discord Developer Portal](https://discord.com/developers/applications).
2. Copy **Application ID** → `DISCORD_CLIENT_ID` and **Client Secret** → `DISCORD_CLIENT_SECRET`.
3. Under **OAuth2 → Redirects**, add:
   - `https://<your-domain>/api/bot/auth/callback`
   - For local testing: `http://localhost:3000/api/bot/auth/callback`
4. Under **Activities → Settings**:
   - Enable **Activities**.
   - Set **URL Mappings**:
     - Root `/` → `https://<your-domain>/activity` (or configure `/.proxy` forwarding to your Next.js server).
     - Path `/api/bot` → `https://<your-domain>/api/bot`
     - Path `/ws` → `wss://<your-domain>/ws` (or `https://<your-domain>/ws` depending on proxy upgrade support).

## 2. Environment Variables (`.env`)
```env
DISCORD_TOKEN=your_primary_bot_token
DISCORD_CLIENT_ID=your_discord_application_id
DISCORD_CLIENT_SECRET=your_discord_client_secret
SZECKBOT_API_ENABLED=true
SZECKBOT_API_HOST=127.0.0.1
SZECKBOT_API_PORT=8765
SZECKBOT_SESSION_SECRET=replace_with_32plus_random_bytes
SZECKBOT_PUBLIC_URL=https://music.example.com
SZECKBOT_PUBLIC_WS_URL=wss://music.example.com/ws
SZECKBOT_API_INTERNAL_URL=http://127.0.0.1:8765
```

## 3. Reverse Proxy Routing (Caddy / Nginx)
Route incoming HTTPS traffic on `<your-domain>` as follows:
- `/ws` → WebSocket upgrade to `127.0.0.1:8765` (Python `aiohttp.web` WebSocket hub)
- `/*` → `127.0.0.1:3000` (Next.js server, which proxies `/api/bot/*` to `127.0.0.1:8765`)

## 4. Compliance Note on Browser Audio
- In Discord Voice channels, all tracks play end-to-end encrypted (**DAVE E2EE**) in voice.
- Inside the `/activity` iframe, **Listen in Browser** is automatically enabled only for open playable sources (`radio`, `direct`, `attachment`) and disabled for third-party/`yt-dlp` sources (`403 source_restricted`).
