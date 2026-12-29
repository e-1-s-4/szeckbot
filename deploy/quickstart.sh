#!/usr/bin/env bash
set -euo pipefail

# Szeckbot 5-minute Docker quick-start launcher (Linux/macOS)
if [ ! -f .env ]; then
  if [ -f .env.example ]; then
    cp .env.example .env
    echo "[INFO] Created .env from .env.example — set DISCORD_TOKEN (and SZECKBOT_SESSION_SECRET) then re-run."
    exit 0
  else
    echo "[FAIL] .env.example not found in current directory."
    exit 1
  fi
fi

if ! grep -q '^DISCORD_TOKEN=.\+' .env; then
  echo "[FAIL] DISCORD_TOKEN is empty in .env. Edit .env and set your bot token first."
  exit 1
fi

echo "[INFO] Pulling latest multi-arch image from GHCR..."
docker compose pull
echo "[INFO] Starting Szeckbot..."
docker compose up -d
echo "[OK] Szeckbot is starting. View logs with: docker compose logs -f szeckbot"
echo "[INFO] Run diagnostics with: docker compose exec szeckbot szeckbot check-config"
