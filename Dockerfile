# Multi-stage multi-arch Dockerfile for Szeckbot (linux/amd64, linux/arm64).
# Builds the Next.js console/Activity assets, bundles Deno 2.3.6 JS solver runtime,
# and produces a hardened non-root Python 3.12 runtime image with FFmpeg + libopus.

FROM node:22-slim AS web_builder
WORKDIR /web
COPY package*.json next.config.ts tsconfig.json postcss.config.mjs ./
RUN if [ -f package-lock.json ]; then npm ci --no-audit --no-fund; else npm install --no-audit --no-fund; fi
COPY app ./app
COPY components ./components
COPY hooks ./hooks
COPY lib ./lib
COPY public ./public
RUN NODE_ENV=production npm run build

FROM denoland/deno:bin-2.3.6 AS deno_bin

FROM python:3.12-slim

ARG TARGETARCH

LABEL org.opencontainers.image.source="https://github.com/e-1-s-4/szeckbot" \
      org.opencontainers.image.description="Self-hosted Discord music bot with DAVE E2EE, FFmpeg/Lavalink audio, web console, and Activity" \
      org.opencontainers.image.licenses="MIT"

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    SZECKBOT_DB_PATH=/data/szeckbot.db \
    SZECKBOT_LOG_DIR=/data/logs \
    SZECKBOT_HEALTH_FILE=/tmp/szeckbot.health \
    SZECKBOT_YTDLP_SEED_BIN=/opt/szeckbot/yt-dlp \
    SZECKBOT_WEB_DIST=/opt/szeckbot/web \
    SZECKBOT_WEB_HOST=0.0.0.0 \
    SZECKBOT_WEB_PORT=3000 \
    SZECKBOT_API_HOST=0.0.0.0 \
    SZECKBOT_API_PORT=8765

RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg libopus0 libstdc++6 ca-certificates \
    && rm -rf /var/lib/apt/lists/*

COPY --from=deno_bin /deno /usr/local/bin/deno
COPY --from=web_builder /usr/local/bin/node /usr/local/bin/node

RUN groupadd --gid 10001 szeckbot \
    && useradd --uid 10001 --gid szeckbot --create-home --shell /usr/sbin/nologin szeckbot \
    && mkdir -p /app /data/logs /data/bin /opt/szeckbot/web \
    && chown -R szeckbot:szeckbot /app /data /opt/szeckbot

WORKDIR /app

COPY pyproject.toml README.md LICENSE ./
COPY src ./src
COPY assets ./assets
COPY --from=web_builder /web/.next/standalone /opt/szeckbot/web/
COPY --from=web_builder /web/.next/static /opt/szeckbot/web/.next/static
COPY --from=web_builder /web/public /opt/szeckbot/web/public

# Install Szeckbot and seed a managed yt-dlp launcher/binary path for first-run updates.
RUN pip install --no-cache-dir . \
    && if command -v yt-dlp >/dev/null 2>&1; then ln -sf "$(command -v yt-dlp)" /opt/szeckbot/yt-dlp; fi \
    && chown -R szeckbot:szeckbot /app /opt/szeckbot /data

USER szeckbot

VOLUME ["/data"]

EXPOSE 3000 8765

HEALTHCHECK --interval=30s --timeout=5s --start-period=25s --retries=3 \
    CMD python -c "import os, sys, time, urllib.request; port = os.getenv('SZECKBOT_API_PORT', '8765'); api_on = os.getenv('SZECKBOT_API_ENABLED', 'true').lower() in ('1', 'true', 'yes', 'on'); p = os.getenv('SZECKBOT_HEALTH_FILE', '/tmp/szeckbot.health'); file_ok = os.path.exists(p) and (time.time() - os.path.getmtime(p)) < 60; ok = file_ok or (api_on and urllib.request.urlopen(f'http://127.0.0.1:{port}/api/health', timeout=3).status == 200); sys.exit(0 if ok else 1)"

ENTRYPOINT ["szeckbot"]
