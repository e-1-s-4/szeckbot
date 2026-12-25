#!/bin/sh
# Refuse to start Lavalink with a missing or insecure password.
# Docker Compose interpolation cannot conditionally validate the optional
# `lavalink` profile without breaking `docker compose up` when it is disabled,
# so validation happens here at container startup instead.
set -eu

if [ -z "${LAVALINK_SERVER_PASSWORD:-}" ]; then
    echo "[szeckbot] LAVALINK_SERVER_PASSWORD is missing. Set it in .env before enabling the lavalink profile." >&2
    exit 1
fi
if [ "${LAVALINK_SERVER_PASSWORD}" = "youshallnotpass" ]; then
    echo "[szeckbot] LAVALINK_SERVER_PASSWORD must not use the insecure default 'youshallnotpass'." >&2
    exit 1
fi
if [ -z "${YT_CIPHER_PASSWORD:-}" ]; then
    echo "[szeckbot] YT_CIPHER_PASSWORD is missing. Set it in .env before enabling the lavalink profile." >&2
    exit 1
fi
if [ "${YT_CIPHER_PASSWORD}" = "youshallnotpass" ]; then
    echo "[szeckbot] YT_CIPHER_PASSWORD must not use the insecure default 'youshallnotpass'." >&2
    exit 1
fi

exec java -jar Lavalink.jar
