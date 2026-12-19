# Live Manual Test Plan (`docs/MANUAL_TEST_PLAN.md`)

Offline unit tests (`pytest` + `node:test`) verify state machines, SQLite migrations, SSRF/moderation guards, FFmpeg command building, REST/WS auth & RBAC parity, and pure UI logic using fakes/mocks. Live Discord Gateway, DAVE E2EE voice transmission, live third-party extractors, and Discord's Embedded App iframe require real credentials and outbound network access. Run this checklist in a staging server before tagging a release.

## 1. Preflight & Runtime Boot
1. Run `.venv/bin/szeckbot --check` and verify `ffmpeg`, `libopus`, `dave_e2ee` (`davey` + `PyNaCl`), `deno`, and DB directory report `ok`.
2. Start `szeckbot` and confirm slash commands + `"Add to Queue"` context menu register cleanly on `SZECKBOT_DEV_GUILD_ID`.

## 2. Live DAVE E2EE Voice & Audio Reliability
1. Join a Discord Voice Channel and run `/play <youtube query>`. Confirm audio begins within ~2 seconds without stutter, DAVE E2EE handshake succeeds, and `NowPlayingView` updates live.
2. Test `/pause`, `/resume`, `/seek +30`, `/filter preset nightcore`, and `/filter eq b31:6` mid-track. Confirm smooth transition, no zombie FFmpeg processes, and accurate elapsed clock.
3. Run `/radio groovesalad` and verify continuous live stream playback + accurate `Radio` status in `/nowplaying`.
4. Leave the voice channel empty and verify `inactivity_timeout` disconnects cleanly (or stays connected when `/settings stay_24_7 enabled:True` is set).

## 3. Multi-Bot Orchestra
1. Configure `SZECKBOT_WORKER_TOKENS` with 1 worker token invited to the same test server.
2. Run `/instances` and verify Primary + Worker #2 appear ready.
3. User A joins VC #1 and runs `/play`; User B joins VC #2 and runs `/play`. Confirm Primary handles VC #1 and Worker #2 handles VC #2 independently without interference.

## 4. Companion Console (`/`) & Discord Activity (`/activity`)
1. Sign in via Discord OAuth2 on `/` and verify guild list, live WebSocket `state_update`, drag-and-drop queue reorder, 10-band EQ changes, and Settings updates (including language & blocklist).
2. Run `/activity` inside a Discord Voice Channel to launch the Embedded App Activity iframe:
   - Verify `discordSdk.ready()` + `/api/bot/auth/activity` exchange succeeds.
   - Verify emoji reactions animate across all connected clients.
   - Verify **Listen in Browser** plays audio for `/radio` / direct audio URLs and shows voice-only notice (returning `403 source_restricted` on `/stream`) for YouTube/SoundCloud tracks.
   - Verify `/quiz` pushes live trivia rounds into the Activity Trivia tab.

## 5. Social, Smart DJ & Moderation
1. Run `/dj chill synthwave night drive` and verify tracks queue cleanly.
2. Run `/wrapped` and confirm PNG card renders crisply.
3. Set `/settings blocklist add_word:testword`, `/settings command_channels`, and `/settings audit_channel`, then verify blocked terms/wrong channels reject ephemerally and `/forceskip` / `/queue clear` post audit logs.
4. Set `/settings language locale:es` and verify bot responses localize cleanly.

## 6. Optional Lavalink v4.2+ Backend & Benchmarks
1. Start the opt-in node: `docker compose --profile lavalink up -d --build` with `LAVALINK_SERVER_PASSWORD` set and `SZECKBOT_AUDIO_BACKEND=lavalink`.
2. Verify DAVE E2EE voice handshake succeeds using the `channelId` field in Lavalink v4.2.0+ voice state updates.
3. Apply `nightcore` (stays on Lavalink) and `loudnorm` / `lofi` / `slowed_reverb` (routes cleanly to FFmpeg per `docs/FILTER_MATRIX.md`) and confirm zero silent drops.
4. Stop the Lavalink container mid-track to confirm graceful failover/error handling, then run N = 5 / 25 / 50 guild benchmarks and record results in `docs/BENCHMARKS.md`.

