# Szeckbot 5-minute Docker quick-start launcher (Windows PowerShell)
$ErrorActionPreference = "Stop"

if (-not (Test-Path ".env")) {
    if (Test-Path ".env.example") {
        Copy-Item ".env.example" ".env"
        Write-Host "[INFO] Created .env from .env.example — set DISCORD_TOKEN (and SZECKBOT_SESSION_SECRET) then re-run."
        exit 0
    }
    Write-Error "[FAIL] .env.example not found in current directory."
    exit 1
}

$tokenLine = Get-Content ".env" | Where-Object { $_ -match '^DISCORD_TOKEN=.+$' }
if (-not $tokenLine) {
    Write-Error "[FAIL] DISCORD_TOKEN is empty in .env. Edit .env and set your bot token first."
    exit 1
}

Write-Host "[INFO] Pulling latest multi-arch image from GHCR..."
docker compose pull
Write-Host "[INFO] Starting Szeckbot..."
docker compose up -d
Write-Host "[OK] Szeckbot is starting. View logs with: docker compose logs -f szeckbot"
Write-Host "[INFO] Run diagnostics with: docker compose exec szeckbot szeckbot check-config"
