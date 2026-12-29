# Deployment Guide (Docker & GHCR)

Szeckbot ships a prebuilt, multi-architecture Docker image on GitHub Container Registry:

```text
ghcr.io/e-1-s-4/szeckbot
```

Supported platforms:
- `linux/amd64` (standard x86_64 VPS / home servers)
- `linux/arm64` (Raspberry Pi 4/5, Oracle Cloud Ampere, Apple Silicon VMs)

## Quick Start (Pull & Run)

```bash
curl -fsSL https://raw.githubusercontent.com/e-1-s-4/szeckbot/main/docker-compose.yml -o docker-compose.yml
curl -fsSL https://raw.githubusercontent.com/e-1-s-4/szeckbot/main/.env.example -o .env
# Edit .env with your DISCORD_TOKEN and optional settings
docker compose pull
docker compose up -d
docker compose logs -f szeckbot
```

## Image Tags

| Tag | Meaning |
| --- | --- |
| `latest` | Latest build from the default branch (`main`) |
| `vX.Y.Z` | Immutable release tag (recommended for production) |
| `X.Y` | Floating minor release stream (e.g. `2.7`) |
| `sha-<short>` | Commit-pinned image for exact reproducibility |

Pin a specific release in `.env`:

```env
SZECKBOT_IMAGE_TAG=v2.7.0
```

## Building From Source (Optional)

If you modify code locally or run a fork:

```bash
docker compose --profile build up -d --build
```

## Data Persistence & Secrets

- `/data` stores the SQLite WAL database (`szeckbot.db`), logs (`/data/logs`), and the managed `yt-dlp` binary (`/data/bin/yt-dlp`).
- Never bake `.env`, cookies, or PO tokens into an image layer.
- To pass YouTube cookies safely, keep permissions at `0600` on the host and uncomment the read-only bind mount in `docker-compose.yml`:

```yaml
volumes:
  - szeckbot_data:/data
  - ./cookies.txt:/secrets/cookies.txt:ro
```

Then set `SZECKBOT_COOKIES_FILE=/secrets/cookies.txt` in `.env`. See [`docs/youtube.md`](youtube.md) for throwaway-account and ban-risk warnings.

## Multi-Stage Image Contents

1. **Node 22 (`web_builder`)**: builds the Next.js console and Activity standalone bundle.
2. **Deno 2.3.6 (`deno_bin`)**: provides the JavaScript solver runtime for `yt-dlp`.
3. **Python 3.12 runtime**: installs FFmpeg, `libopus0`, `ca-certificates`, Szeckbot, and runs as non-root user `szeckbot` (UID `10001`).

## Health Checks

The container `HEALTHCHECK` probes `http://127.0.0.1:${SZECKBOT_API_PORT:-8765}/api/health` when the HTTP API is enabled and falls back to the bot heartbeat file (`/tmp/szeckbot.health`).

## Security & Supply Chain

The GHCR workflow (`.github/workflows/docker-publish.yml`) builds with `docker/build-push-action` and attaches **SLSA provenance** and an **SBOM** (`provenance: true`, `sbom: true`). No secrets are copied into the image (`.dockerignore` blocks `.env*`, cookies, tokens, and `data/`).

## Verification Status

- **Offline-verified**: `Dockerfile`, `.dockerignore`, `docker-compose.yml`, and `.github/workflows/docker-publish.yml` syntax and structure reviewed.
- **Not yet verified live**: Multi-arch `buildx` build/push to GHCR and runtime pull/start verification pending GitHub Actions execution.
