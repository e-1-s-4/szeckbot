# Native Saved Playlists

Szeckbot includes built-in persistent playlists stored in SQLite WAL with full parity across Discord slash commands, the web console, and Discord Activity.

## Configurable Limits

| Environment Variable | Default | Description |
| --- | --- | --- |
| `SZECKBOT_MAX_PLAYLISTS_PER_USER` | `10` | Maximum playlists per user per guild (1–200) |
| `SZECKBOT_MAX_TRACKS_PER_PLAYLIST` | `100` | Maximum tracks per playlist (1–1000) |

## Slash Commands (`/playlist`)

- **Manage**: `create`, `list`, `view`, `add`, `addqueue`, `remove`, `move`, `rename`, `delete`, `visibility`
- **Playback**: `play` (with optional `first`/`last` slice), `shuffle`
- **Queue snapshot**: `save-queue` (new playlist) or `addqueue` (append to existing owned playlist)
- **Community**: `vote`, `share`, `join` (short `SZK-XXXXXX` clone codes)
- **Import / Export**:
  - `/playlist export name:<playlist> format:<json|text>` — lossless JSON or plain-text URL list
  - `/playlist import name:<playlist> [url:<url>] [file:<attachment>]` — imports from supported URLs or uploaded JSON/TXT files

## Security & Policy Enforcement

All imported URLs pass through:
1. `ssrf.validate_http_url_async` (blocks loopback, RFC1918, link-local, metadata IPs, non-HTTP(S) schemes)
2. Server **source policy** (`enabled_sources` / `disabled_sources`)
3. Server **content moderation filter** (`check_blocked_content`)
4. **RBAC**: only playlist owners can rename, reorder, delete, change visibility, or add/remove items.

## Web Console & Real-Time Updates

- Open any playlist in the dashboard to play, rename, toggle visibility, reorder/remove tracks (owner-only), create share codes, or export lossless `.json` / `.txt` URL lists.
- REST endpoints:
  - `GET /api/guilds/{guild_id}/playlists/{name}/export?format=json|txt`
  - `POST /api/guilds/{guild_id}/playlists/import`
- Every mutation broadcasts a `playlist_updated` WebSocket event to connected guild clients.

## Verification Status

- **Offline-verified**: Import/export parser, repository caps, REST handlers, and `PlaylistEditorModal.tsx` build checks.
- **Not yet verified live**: Live Discord attachment upload/download and multi-user WS sync test pending.
