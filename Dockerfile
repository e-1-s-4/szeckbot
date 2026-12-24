FROM denoland/deno:bin-2.3.6 AS deno_bin

FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    SZECKBOT_DB_PATH=/data/szeckbot.db \
    SZECKBOT_LOG_DIR=/data/logs \
    SZECKBOT_HEALTH_FILE=/tmp/szeckbot.health

RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg libopus0 ca-certificates \
    && rm -rf /var/lib/apt/lists/*

COPY --from=deno_bin /deno /usr/local/bin/deno

RUN groupadd --gid 10001 szeckbot \
    && useradd --uid 10001 --gid szeckbot --create-home --shell /usr/sbin/nologin szeckbot \
    && mkdir -p /app /data/logs \
    && chown -R szeckbot:szeckbot /app /data

WORKDIR /app

COPY pyproject.toml README.md LICENSE ./
COPY src ./src
COPY assets ./assets

RUN pip install --no-cache-dir . \
    && chown -R szeckbot:szeckbot /app

USER szeckbot

VOLUME ["/data"]

HEALTHCHECK --interval=30s --timeout=5s --start-period=25s --retries=3 \
    CMD python -c "import os, sys, time; p = os.getenv('SZECKBOT_HEALTH_FILE', '/tmp/szeckbot.health'); sys.exit(0 if os.path.exists(p) and (time.time() - os.path.getmtime(p)) < 60 else 1)"

ENTRYPOINT ["szeckbot"]
