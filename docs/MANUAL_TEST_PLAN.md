# 15-Minute Live Launch Verification Script (`docs/MANUAL_TEST_PLAN.md`)

Automated offline checks (`scripts/verify_audio_harness.py`, `scripts/check_sync.py`, `npm test`, `pytest`) verify DSP filtergraphs, clipping safety, `-protocol_whitelist` blocking, HTTP fault handling, zero orphan FFmpeg processes, command/filter/env parity, state machines, and RBAC guards. Use this timed staging checklist once `DISCORD_TOKEN` and `SZECKBOT_DEV_GUILD_ID` are set.

## Minutes 0–2: Preflight & Slash Registration
- [ ] Run `.venv/bin/szeckbot --check` and confirm `ffmpeg`, `libopus`, `dave_e2ee` (`davey` + `PyNaCl`), `deno`, and SQLite DB directory report `ok`.
- [ ] Start `szeckbot` and confirm slash commands plus `"Add to Queue"` context menu register cleanly on `SZECKBOT_DEV_GUILD_ID`.
- [ ] Run `/ping`, `/diagnostics`, `/start`, and `/help`; confirm every category renders cleanly and `/start` reports text/voice permissions + starter stations.
- [ ] *(Docker)* `docker compose up -d --build` starts with only `DISCORD_TOKEN` in `.env` (no Lavalink secrets), and the container healthcheck becomes healthy.
- [ ] *(Docker)* `.venv/bin/szeckbot --check` (or `docker run --rm <image> --check`) reports `emoji_pack: 83 bundled Application Emojis verified`.

## Minutes 2–6: Every Source Type
- [ ] **YouTube search:** `/play <song query>` — audio starts cleanly, DAVE E2EE handshake succeeds.
- [ ] **YouTube playlist:** `/play <playlist url>` — tracks enqueue within server limits.
- [ ] **SoundCloud:** `/search <query> source:soundcloud` — select and play a result.
- [ ] **Bandcamp / Direct URL:** `/play <bandcamp or https://.../file.mp3 url>` — confirm playback.
- [ ] **Radio:** `/radio groovesalad` — continuous live stream playback, `Radio` indicator shown.
- [ ] **Upload:** `/play` with an attached `.mp3`/`.wav` file — plays cleanly.
- [ ] **Metadata link:** `/play <Spotify/Apple/Deezer/Tidal/Amazon/Qobuz/JioSaavn track URL>` — resolves & plays best match (Spotify metadata-only, no DRM bypass).
- [ ] **Smart DJ:** `/dj chill synthwave night drive` — queues tailored mix.
- [ ] *(Optional credentials)* Last.fm: `/lastfm link`, authorize in browser, `/lastfm status` shows linked account; start/stop an eligible track and verify Now Playing/scrobble on Last.fm. Then `/lastfm unlink` and confirm token deletion.
- [ ] *(Optional credentials)* Spotify: configure `SPOTIFY_CLIENT_ID/SECRET/REDIRECT_URI`, `/spotify link`, verify callback returns "Spotify Linked" and `/spotify status` shows the account; `/spotify playlists` lists playlists and `/spotify play playlist:<name>` queues metadata-matched open tracks; `/spotify unlink` removes encrypted tokens. Confirm restricted playlists return actionable errors rather than playing the wrong song.

## Minutes 6–9: Every Panel Button, Dropdown, Modal & Filter
- [ ] Click **Pause / Resume** — position resumes without restart or drift.
- [ ] Click **Previous / Skip** and **Loop** (off → track → queue) — verify state updates.
- [ ] Test **Volume**, **Shuffle**, **Autoplay**, **Lyrics**, **Favorite**, **Queue**, and **Stop**.
- [ ] Open the **Filter** dropdown (25 quick-select presets), apply `party` (verify no clipping/distortion) and `nightcore`, then run `/filter preset compressor`, `/filter preset mono`, and `/filter eq b31:6`.
- [ ] Verify `/settings request-channel` (with `SZECKBOT_MESSAGE_CONTENT_INTENT=true` + portal intent; without it, confirm the command refuses with instructions) and `/settings player_style` (modern vs classic).
- [ ] Run `/setup botprofile nickname:<name> bio:<text>` with an uploaded PNG avatar/banner; verify Discord updates the per-server profile, audit log records it, `/setup botprofile reset:True` clears it, and invalid images/oversized files are rejected with clear errors.
- [ ] Run `/setup idlefallback mode:radio value:lofi` and confirm radio starts when the queue empties; `/setup tts enabled:True` + `/tts hello` should play once and reuse the cached WAV on a second identical request (check logs/timing).

## Minutes 9–11: Mid-Song Restart & Recovery
- [ ] Start a 3+ minute track, let it reach ~0:45 with 2 tracks queued.
- [ ] Send `SIGTERM` (clean restart) to the bot process, wait for restart.
- [ ] Verify queue and active track position restore cleanly and resume without skipping (24/7 persistence: confirm 24/7 mode stays connected with an empty voice channel; with 24/7 off, verify idle disconnect + auto-pause/resume when listeners leave/return).
- [ ] Move the bot between two voice channels mid-track; verify playback resumes at the same position.

## Minutes 11–13: Two Voice Channels at Once (Multi-Bot Orchestra)
- [ ] Configure `SZECKBOT_WORKER_TOKENS` with at least 1 worker bot invited to the staging server.
- [ ] Run `/instances` — confirm Primary + Worker #2 show ready.
- [ ] Have User A join VC #1 and run `/play`, and User B join VC #2 and run `/play`.
- [ ] Verify independent playback, controls, and queues with zero cross-channel interference.

## Minutes 13–15: Web Console (`/`), Activity (`/activity`) & Optional Lavalink
- [ ] Sign in on `/` via Discord OAuth2; verify live WebSocket updates, queue drag-and-drop reorder, 10-band EQ (`party` limiter note), and `/api/bot` settings sync.
- [ ] Launch `/activity` inside a Discord VC; confirm `discordSdk.ready()`, reactions, **Listen in Browser** (plays `/radio` & direct URLs; shows voice-only notice / `403 source_restricted` for YouTube/SoundCloud), and live `/quiz` sync.
- [ ] **Accessibility & UX smoke test:** Tab to buttons and press Space — focused buttons should activate (play/pause shortcut must not hijack them); open the lyrics/Karaoke/Dislikes/Playlist modals and confirm focus enters/traps inside, Tab cycles within, Escape closes, and focus returns to the trigger. Test on a narrow viewport: footer language selector remains reachable above the mini-player, settings fields stack to one column, and error/retry states appear when the bot API is stopped (simulate by stopping Python while loading playlists/lyrics/settings).
- [ ] Run `/privacy optout` / `/privacy export` and verify `/settings blocklist`, `command_channels`, and `audit_channel` enforce ephemerally and log actions.
- [ ] *(Optional)* Start Lavalink (`docker compose --profile lavalink up -d --build`, `SZECKBOT_AUDIO_BACKEND=lavalink`): apply `nightcore` (stays on Lavalink) and `loudnorm` / `lofi` / `echo` / `wide` (routes to FFmpeg with zero silent drops), then stop Lavalink mid-track to confirm graceful handling.
