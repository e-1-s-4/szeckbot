# Player & Queue Persistence + Auto-Rejoin

Szeckbot snapshots active per-guild playback state into SQLite (WAL mode) so bots can rejoin voice channels and resume playback cleanly across restarts or deployments.

---

## Configuration

| Variable | Default | Description |
| --- | --- | --- |
| `SZECKBOT_RESTORE_PLAYERS` | `true` | Automatically evaluate and restore saved sessions on bot startup |

---

## What Gets Persisted

Stored in the `guild_sessions` table, keyed by `(guild_id, bot_index)` so Orchestra multi-bot deployments never collide:

- Voice channel ID & last text channel ID
- Current track metadata + saved playback position (`position_seconds`)
- Full queue (source URLs, metadata, requester ID/name)
- Volume, loop mode (`off` / `track` / `queue`), autoplay state, `stay_24_7`
- Active FFmpeg filter preset, speed/pitch/EQ/reverb/stereo settings
- Termination flags: `was_kicked`, `destroyed`

Because snapshots live inside the main SQLite database, `szeckbot --backup` and `szeckbot --restore` include them atomically with zero extra steps.

---

## Write Triggers

- Track transitions
- Queue mutations (debounced via `DebouncedSessionPersister`, default 2s)
- Periodic background timer (every 30 seconds)
- Graceful shutdown (`SIGTERM` / `SIGINT`)

Snapshots are cleared immediately on `/destroy`, empty-queue idle leave, or bot kick.

---

## Auto-Rejoin Safeguards

On startup (when `SZECKBOT_RESTORE_PLAYERS=true`), each saved snapshot must pass every check before rejoining:

1. Not marked `destroyed` (from `/destroy` or `/leave`).
2. Not marked `was_kicked` (bot disconnected from voice involuntarily).
3. Target voice/stage channel still exists.
4. Bot still holds **Connect** and **Speak** (or **Request to Speak** for Stage channels).
5. At least one non-bot human listener is present in the channel, **unless `stay_24_7` is enabled**.

### Resume Behavior

- Stream URLs are re-resolved lazily (`needs_stream_refresh=True`), so expired YouTube/SoundCloud links never block startup.
- Non-live tracks seek back to their saved `position_seconds` using FFmpeg `-ss`.
- Unplayable/dead tracks are skipped with a notice instead of aborting the queue.
- Reconnect failures use bounded exponential backoff (`2s`, `4s`, `8s`, ... capped at `60s`).

---

## Verification Status

- Offline unit tests verify snapshot serialization, WAL-safe save/load/delete, kick/destroy/permission/empty-channel guards, debouncing, and exponential backoff.
- **Live Discord voice auto-rejoin and Stage resume are pending human verification.**
