# Szeckbot Live Smoke Test Checklist

Because automated tests run offline without live Discord Gateway credentials, run these manual checks after setting `DISCORD_TOKEN` in `.env` (or Docker Compose):

## 1. Boot & Preflight Verification
1. Run `szeckbot --check` and confirm:
   - `[OK] python` (3.12 or 3.13)
   - `[OK] ffmpeg`
   - `[OK] libopus`
   - `[OK] dave_e2ee` (`davey` + `PyNaCl`)
   - `[OK] deno` (`>= 2.3.0`)
   - `[OK] sqlite_storage`
2. Start Szeckbot (`szeckbot` or `docker compose up -d`).
3. Confirm logs show slash commands synced and presence set to `Listening to Szeckbot | /play`.

## 2. Live Discord DAVE Voice & Playback Verification
1. Join a Discord voice channel and run `/play <song title>`.
   - Confirm Szeckbot joins self-deafened, establishes a **DAVE E2EE** voice session without `4006` / `davey` errors, and plays clean stereo audio.
2. Run `/nowplaying` and test every button on the persistent panel:
   - `Pause/Resume`, `Previous`, `Skip`, `Loop`, `Shuffle`, `Vol -`, `Vol +`, `Queue`, `Favorite ♥`, `Lyrics 📄`, and the quick filter dropdown.
3. Restart the bot container/process while the Now-Playing panel message remains in chat, then click `Pause/Resume` or `Loop` on the **old** message — verify the persistent view still responds cleanly.
4. Test `/play` with:
   - Direct YouTube URL + YouTube playlist URL
   - SoundCloud or Bandcamp URL
   - Uploaded `.mp3` / `.flac` attachment
   - Spotify / Apple Music public link (verifying metadata-only resolution to playable source)
5. Test `/filter preset nightcore`, `/seek +15`, `/pause`, `/resume` — confirm playback position and filter audio stay accurate.
6. Test `/lyrics` during active playback — verify Live Synced Lyrics advance with the track.
7. Test kicking the bot from voice — verify Szeckbot cleans up state and does **not** blindly rejoin another voice channel.
8. Test `/settings request-channel #music-requests` — verify pinned panel creation and direct message-to-queue behavior.
9. Test `/diagnostics` and `/stats server`.
