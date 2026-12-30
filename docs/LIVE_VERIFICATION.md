# Live Verification Checklist (`docs/LIVE_VERIFICATION.md`)

> **Status (2026-12-30):** Live Discord verification confirmed by the maintainer. Re-run this checklist before future releases when changing voice, OAuth, or Activity behavior.

Use this 2-minute checklist on a staging host with a real `DISCORD_TOKEN` to produce verifiable, secret-free release proof before tagging a stable release.

## 1. Automated Probe Script

```bash
cp .env.example .env  # set DISCORD_TOKEN and SZECKBOT_SESSION_SECRET
docker compose up -d
python3 scripts/verify-live.py
```

This generates `live-verification-report.json` (contains zero tokens, cookies, or secrets) verifying:
- `szeckbot check-config` exit code `0`
- `/live`, `/health`, `/ready`, `/api/now-playing`, and `/api/top-songs` loopback probes
- Required system binaries (`ffmpeg`, `deno`, `yt-dlp`)

## 2. Real Discord Voice & Compliance Sign-Off

Record pass/fail for each check in your release notes:

- [ ] **DAVE E2EE Voice Join:** Bot joins a voice channel with `davey` `0.1.x` and transmits clear audio (zero silence, zero `4017` close code).
- [ ] **Stage Channel:** Bot joins a Stage channel, auto-unsuppresses (or requests to speak), and plays cleanly.
- [ ] **Diagnostic Test Tone:** Run `/diagnostics` and verify `tone:440:2000` (if enabled) or live audio playback is audible.
- [ ] **Multi-Source Playback:** Verify YouTube, SoundCloud, Radio (SomaFM), Internet Archive/Audius, and a Spotify/Apple metadata link.
- [ ] **Audio Pipeline:** Verify volume `100%` + preset `off` reports Opus passthrough; switch to `nightcore` and `bassboost` mid-track without clicks/crashes; confirm `-14 LUFS` loudness normalization.
- [ ] **Equal-Power Crossfade:** Enable `/settings crossfade seconds:2` and confirm smooth transition between two tracks.
- [ ] **Nov-16 Channel Obfuscation:** Remove `VIEW_CHANNEL` from a voice/text channel and confirm graceful user-facing error with zero tracebacks or hangs.
- [ ] **24/7 Persistence & Restart:** Start playback with 24/7 enabled, run `docker compose restart szeckbot`, confirm rejoin and resumed queue/position.
- [ ] **Web Console & Activity:** Verify live WebSocket updates, queue drag-and-drop reorder, Filter Studio sync, and theme/locale switching.
- [ ] **Optional Integrations (if configured):** Last.fm scrobbling, Spotify OAuth code linking, Lavalink v4.3 / NodeLink v3 node failover, and `bgutil-ytdlp-pot-provider`.

## 3. Publish & Verify Multi-Arch GHCR Release

```bash
git tag -a v2.8.0 -m "Release v2.8.0"
git push origin v2.8.0
```

Verify in GitHub Actions that **Docker Publish** publishes:
- `ghcr.io/e-1-s-4/szeckbot:latest`
- `ghcr.io/e-1-s-4/szeckbot:yt-dlp-latest`
- `ghcr.io/e-1-s-4/szeckbot:v2.8.0`
- `ghcr.io/e-1-s-4/szeckbot:2.8`
- `ghcr.io/e-1-s-4/szeckbot:v2.8.0-yt-dlp-<version>`
