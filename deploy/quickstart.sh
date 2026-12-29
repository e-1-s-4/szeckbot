#!/usr/bin/env bash
set -euo pipefail

# Szeckbot 5-minute Docker quick-start launcher (Linux/macOS)
# Usage: ./quickstart.sh [--lavalink]
RAW_BASE="https://raw.githubusercontent.com/e-1-s-4/szeckbot/main"
USE_LAVALINK=false
if [ "${1:-}" = "--lavalink" ]; then
  USE_LAVALINK=true
fi

if [ ! -f docker-compose.yml ]; then
  echo "[INFO] Downloading docker-compose.yml..."
  curl -fsSLO "${RAW_BASE}/docker-compose.yml"
fi

if [ "$USE_LAVALINK" = true ]; then
  mkdir -p lavalink
  if [ ! -f lavalink/application.docker.yml ]; then
    echo "[INFO] Downloading lavalink/application.docker.yml..."
    curl -fsSL "${RAW_BASE}/lavalink/application.docker.yml" -o lavalink/application.docker.yml
  fi
  if [ ! -f lavalink/entrypoint.sh ]; then
    echo "[INFO] Downloading lavalink/entrypoint.sh..."
    curl -fsSL "${RAW_BASE}/lavalink/entrypoint.sh" -o lavalink/entrypoint.sh
    chmod +x lavalink/entrypoint.sh
  fi
fi

if [ ! -f .env ]; then
  if [ ! -f .env.example ]; then
    echo "[INFO] Downloading .env.example..."
    curl -fsSLO "${RAW_BASE}/.env.example"
  fi
  cp .env.example .env
  echo "[INFO] Created .env from .env.example — set DISCORD_TOKEN (and SZECKBOT_SESSION_SECRET) then re-run."
  exit 0
fi

if ! grep -q '^DISCORD_TOKEN=.\+' .env; then
  echo "[FAIL] DISCORD_TOKEN is empty in .env. Edit .env and set your bot token first."
  exit 1
fi

PROFILE_ARGS=()
if [ "$USE_LAVALINK" = true ]; then
  PROFILE_ARGS=(--profile lavalink)
fi

echo "[INFO] Pulling latest multi-arch image from GHCR..."
docker compose "${PROFILE_ARGS[@]}" pull
echo "[INFO] Starting Szeckbot..."
docker compose "${PROFILE_ARGS[@]}" up -d
echo "[OK] Szeckbot is starting."
echo "[INFO] Web Console: http://127.0.0.1:3000  |  API Health: http://127.0.0.1:8765/api/health"
echo "[INFO] Logs:        docker compose logs -f szeckbot"
echo "[INFO] Diagnostics: docker compose exec szeckbot szeckbot check-config"
