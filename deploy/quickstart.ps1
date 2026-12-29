# Szeckbot 5-minute Docker quick-start launcher (Windows PowerShell)
param([switch]$Lavalink)
$ErrorActionPreference = "Stop"
$RawBase = "https://raw.githubusercontent.com/e-1-s-4/szeckbot/main"

if (-not (Test-Path "docker-compose.yml")) {
    Write-Host "[INFO] Downloading docker-compose.yml..."
    Invoke-WebRequest -Uri "$RawBase/docker-compose.yml" -OutFile "docker-compose.yml"
}

if ($Lavalink) {
    New-Item -ItemType Directory -Force -Path "lavalink" | Out-Null
    if (-not (Test-Path "lavalink/application.docker.yml")) {
        Invoke-WebRequest -Uri "$RawBase/lavalink/application.docker.yml" -OutFile "lavalink/application.docker.yml"
    }
    if (-not (Test-Path "lavalink/entrypoint.sh")) {
        Invoke-WebRequest -Uri "$RawBase/lavalink/entrypoint.sh" -OutFile "lavalink/entrypoint.sh"
    }
}

if (-not (Test-Path ".env")) {
    if (-not (Test-Path ".env.example")) {
        Invoke-WebRequest -Uri "$RawBase/.env.example" -OutFile ".env.example"
    }
    Copy-Item ".env.example" ".env"
    Write-Host "[INFO] Created .env from .env.example — set DISCORD_TOKEN (and SZECKBOT_SESSION_SECRET) then re-run."
    exit 0
}

$tokenLine = Get-Content ".env" | Where-Object { $_ -match '^DISCORD_TOKEN=.+$' }
if (-not $tokenLine) {
    Write-Error "[FAIL] DISCORD_TOKEN is empty in .env. Edit .env and set your bot token first."
    exit 1
}

$composeArgs = @()
if ($Lavalink) { $composeArgs = @("--profile", "lavalink") }

Write-Host "[INFO] Pulling latest multi-arch image from GHCR..."
docker compose @composeArgs pull
Write-Host "[INFO] Starting Szeckbot..."
docker compose @composeArgs up -d
Write-Host "[OK] Szeckbot is starting."
Write-Host "[INFO] Web Console: http://127.0.0.1:3000  |  API Health: http://127.0.0.1:8765/api/health"
Write-Host "[INFO] Logs:        docker compose logs -f szeckbot"
Write-Host "[INFO] Diagnostics: docker compose exec szeckbot szeckbot check-config"
