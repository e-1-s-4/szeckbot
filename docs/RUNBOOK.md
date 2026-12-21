# Operations Runbook (`docs/RUNBOOK.md`)

**Repository:** https://github.com/e-1-s-4/szeckbot

## 1. YouTube Extraction Blocked or Degraded
1. Check `/diagnostics` for `yt-dlp`, `deno`, and provider circuit-breaker status.
2. Verify Deno `>= 2.3.0` is on `PATH` and reachable inside the container.
3. Update `yt-dlp[default]` in a staging environment first, pin the working version in `pyproject.toml`, run `pytest` and a live `/play` smoke test, then roll out. Keep the previous wheel version recorded for instant rollback.

## 2. Optional Lavalink v4.3+ Audio Node Ops & Maintenance
1. **Docker config separation:** Compose mounts `lavalink/application.docker.yml` (with `remoteCipher` pointing at `http://yt-cipher:8001`, `nonAllocatingFrameBuffer: false`, and `bufferDurationMs: 800`). Use `lavalink/application.yml` only for standalone host Lavalink without `yt-cipher`.
2. **Verify credentials & health:** Check `docker compose --profile lavalink ps` and confirm `LAVALINK_SERVER_PASSWORD` matches `SZECKBOT_LAVALINK_NODES` and `YT_CIPHER_PASSWORD` is set identically for both `lavalink` and `yt-cipher`.
3. **Production image pinning:** `ghcr.io/kikkia/yt-cipher:deno` publishes runtime tags rather than semver tags. Pin its digest in `docker-compose.yml` for strict immutability:
   `docker pull ghcr.io/kikkia/yt-cipher:deno && docker inspect --format='{{index .RepoDigests 0}}' ghcr.io/kikkia/yt-cipher:deno`
4. **Zero-downtime node maintenance (bot owner only):**
   - **Drain:** Toggle **Drain** in the Telemetry panel or run `/lavalink drain node:<name> draining:true migrate:true`.
   - **Migrate manually (if needed):** Click **Migrate** or run `/lavalink migrate node:<name>` to move pinned guilds onto healthy non-draining peers.
   - **Restart / upgrade** the node container, then wait until it reports `READY`.
   - **Reconnect / clear cooldowns:** Use **Reconnect** (`/lavalink reconnect node:<name>`) to reset backoff immediately, and **Clear Cooldown** (`/lavalink clearcooldown [provider]`) after fixing YouTube cipher/cookie issues.
   - **Resume:** Click **Resume** or run `/lavalink drain node:<name> draining:false`.
5. **Emergency fallback:** To fail back immediately to the default in-process FFmpeg engine, set `SZECKBOT_AUDIO_BACKEND=ffmpeg` in `.env` and restart `szeckbot`.

## 3. Token & Secret Rotation
- **Discord Bot Token / Worker Tokens:** Rotate in Discord Developer Portal → update `DISCORD_TOKEN` / `SZECKBOT_WORKER_TOKENS` in `.env` → restart `szeckbot`.
- **OAuth Client Secret:** Rotate in Developer Portal → update `DISCORD_CLIENT_SECRET` → restart `szeckbot`.
- **Session Signing Secret:** Generate a new 32+ byte secret for `SZECKBOT_SESSION_SECRET` → restart `szeckbot` (invalidates all existing web/Activity sessions cleanly).

## 4. SQLite Backup & Restore (WAL Mode)
Never copy only `szeckbot.db` while the bot is running without checkpointing WAL files.
- **Online backup (safe):** `sqlite3 /data/szeckbot.db ".backup '/backups/szeckbot-$(date +%F).db'"`
- **Restore:** Stop `szeckbot`, remove stale `szeckbot.db-wal` / `szeckbot.db-shm`, copy the backup to `/data/szeckbot.db`, start `szeckbot`, and verify `szeckbot --check`.

## 5. Alerting & Health Checks
- Docker `HEALTHCHECK` reads `SZECKBOT_HEALTH_FILE` heartbeat updates.
- Configure optional `SZECKBOT_ALERT_WEBHOOK_URL` to receive Discord webhook notifications when circuit breakers open or audio nodes fail over.

## 6. Release Process
1. Update `version` in `pyproject.toml`, `src/szeckbot/__init__.py`, and `CHANGELOG.md`.
2. Ensure GitHub Actions CI (`quality-and-tests` + `frontend`) is green on `main`.
3. Tag release (`git tag vX.Y.Z && git push origin vX.Y.Z`) and publish release notes linking to `https://github.com/e-1-s-4/szeckbot/blob/main/CHANGELOG.md`.
