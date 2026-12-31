"""Environment-driven configuration for Szeckbot."""

from __future__ import annotations

import os
import re
import tempfile
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

from szeckbot import __version__

DEFAULT_USER_AGENT = f"Szeckbot/{__version__} (https://github.com/e-1-s-4/szeckbot)"
DEFAULT_REPO_URL = "https://github.com/e-1-s-4/szeckbot"


def _parse_bool(value: str | None, default: bool) -> bool:
    if value is None or value == "":
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _parse_optional_int(value: str | None, name: str) -> int | None:
    if value is None or not value.strip():
        return None
    try:
        parsed = int(value.strip())
    except ValueError as exc:
        raise ValueError(f"{name} must be an integer, got {value!r}") from exc
    if parsed <= 0:
        raise ValueError(f"{name} must be a positive integer, got {parsed}")
    return parsed


def _parse_clamped_int(value: str | None, default: int, *, minimum: int, maximum: int) -> int:
    if value is None or not value.strip():
        return default
    try:
        parsed = int(value.strip())
    except ValueError:
        return default
    return max(minimum, min(maximum, parsed))


def _parse_worker_tokens(
    raw: str | None, primary_token: str, max_orchestra_bots: int
) -> tuple[str, ...]:
    if not raw or not raw.strip():
        return ()
    parts = [p.strip() for p in re.split(r"[\s,;]+", raw.strip()) if p.strip()]
    max_workers = max(0, max_orchestra_bots - 1)
    seen: set[str] = {primary_token} if primary_token else set()
    unique: list[str] = []
    for tok in parts:
        if tok in seen:
            continue
        seen.add(tok)
        unique.append(tok)
        if len(unique) >= max_workers:
            break
    return tuple(unique)


def _parse_allowlisted_hosts(raw: str | None) -> tuple[str, ...]:
    if not raw or not raw.strip():
        return ()
    seen: set[str] = set()
    hosts: list[str] = []
    for part in re.split(r"[\s,;]+", raw.strip()):
        cleaned = part.strip().lower().strip("[]").rstrip(".")
        if cleaned and cleaned not in seen:
            seen.add(cleaned)
            hosts.append(cleaned)
    return tuple(hosts)


@dataclass(frozen=True, slots=True)
class BotConfig:
    """Immutable runtime configuration loaded from environment variables."""

    discord_token: str
    dev_guild_id: int | None
    db_path: Path
    log_level: str
    log_dir: Path | None
    health_file: Path
    user_agent: str
    sponsorblock_enabled: bool
    sharded: bool = False
    shard_count: int | None = None
    max_concurrent_extractions: int = 4
    max_concurrent_ffmpeg: int = 32
    ytdlp_health_probe: bool = False
    max_orchestra_bots: int = 4
    worker_tokens: tuple[str, ...] = ()
    api_enabled: bool = True
    api_host: str = "127.0.0.1"
    api_port: int = 8765
    web_enabled: bool = True
    web_dist: Path | None = None
    web_host: str = "127.0.0.1"
    web_port: int = 3000
    discord_client_id: str = ""
    discord_client_secret: str = ""
    session_secret: str = ""
    public_url: str = "http://localhost:3000"
    public_ws_url: str = ""
    cors_origins: tuple[str, ...] = ()
    dj_llm_endpoint: str = ""
    dj_llm_api_key: str = ""
    dj_llm_model: str = ""
    audio_backend: str = "ffmpeg"
    lavalink_nodes: tuple[str, ...] = ()
    lavalink_client_name: str = ""
    lavalink_resume_timeout: int = 60
    lavalink_retry_amount: int = 3
    lavalink_search_prefix: str = "ytsearch:"
    alert_webhook_url: str = ""
    ytdlp_cookies_file: str = ""
    ytdlp_cookies_from_browser: str = ""
    pot_provider_url: str = ""
    youtube_po_token: str = ""
    proxy_urls: tuple[str, ...] = ()
    yt_fallback: bool = True
    ytdlp_autoupdate: bool = True
    ytdlp_update_interval_hours: int = 24
    restore_players: bool = True
    max_playlists_per_user: int = 10
    max_tracks_per_playlist: int = 100
    default_search_source: str = "youtube"
    disk_cache_dir: Path | None = None
    disk_cache_max_mb: int = 256
    lastfm_api_key: str = ""
    lastfm_api_secret: str = ""
    spotify_client_id: str = ""
    spotify_client_secret: str = ""
    spotify_redirect_uri: str = ""
    auto_sync_emojis: bool = True
    disable_youtube: bool = False
    message_content_intent: bool = False
    allowlisted_lan_hosts: tuple[str, ...] = ()
    version: str = __version__
    repo_url: str = DEFAULT_REPO_URL

    @classmethod
    def from_env(cls, *, load_dotenv_file: bool = True) -> BotConfig:
        """Load configuration from environment variables and optional .env file."""
        if load_dotenv_file:
            load_dotenv(override=False)

        token = os.getenv("DISCORD_TOKEN", "").strip()
        dev_guild_id = _parse_optional_int(
            os.getenv("SZECKBOT_DEV_GUILD_ID"),
            "SZECKBOT_DEV_GUILD_ID",
        )
        raw_db_path = os.getenv("SZECKBOT_DB_PATH", "").strip()
        db_path = Path(raw_db_path or "./data/szeckbot.db").expanduser()
        log_level = os.getenv("SZECKBOT_LOG_LEVEL", "INFO").strip().upper() or "INFO"
        raw_log_dir = os.getenv("SZECKBOT_LOG_DIR", "./logs").strip()
        log_dir = Path(raw_log_dir).expanduser() if raw_log_dir else None
        default_health = str(Path(tempfile.gettempdir()) / "szeckbot.health")
        raw_health_file = os.getenv("SZECKBOT_HEALTH_FILE", "").strip()
        health_file = Path(raw_health_file or default_health).expanduser()
        user_agent = os.getenv("SZECKBOT_USER_AGENT", DEFAULT_USER_AGENT).strip()
        if not user_agent:
            user_agent = DEFAULT_USER_AGENT
        sponsorblock_enabled = _parse_bool(os.getenv("SZECKBOT_SPONSORBLOCK_ENABLED"), True)
        shard_count = _parse_optional_int(os.getenv("SZECKBOT_SHARD_COUNT"), "SZECKBOT_SHARD_COUNT")
        sharded = _parse_bool(os.getenv("SZECKBOT_SHARDED"), shard_count is not None)
        max_concurrent_extractions = _parse_clamped_int(
            os.getenv("SZECKBOT_MAX_CONCURRENT_EXTRACTIONS"),
            4,
            minimum=1,
            maximum=16,
        )
        max_concurrent_ffmpeg = _parse_clamped_int(
            os.getenv("SZECKBOT_MAX_CONCURRENT_FFMPEG"),
            32,
            minimum=1,
            maximum=256,
        )
        ytdlp_health_probe = _parse_bool(os.getenv("SZECKBOT_YTDLP_HEALTH_PROBE"), False)
        max_orchestra_bots = _parse_clamped_int(
            os.getenv("SZECKBOT_MAX_ORCHESTRA_BOTS"),
            4,
            minimum=1,
            maximum=10,
        )
        worker_tokens = _parse_worker_tokens(
            os.getenv("SZECKBOT_WORKER_TOKENS"),
            token,
            max_orchestra_bots,
        )
        api_enabled = _parse_bool(os.getenv("SZECKBOT_API_ENABLED"), True)
        api_host = os.getenv("SZECKBOT_API_HOST", "127.0.0.1").strip() or "127.0.0.1"
        api_port = _parse_clamped_int(
            os.getenv("SZECKBOT_API_PORT"), 8765, minimum=0, maximum=65535
        )
        web_enabled = _parse_bool(os.getenv("SZECKBOT_WEB_ENABLED"), True)
        raw_web_dist = os.getenv("SZECKBOT_WEB_DIST", "").strip()
        web_dist = Path(raw_web_dist).expanduser() if raw_web_dist else None
        web_host = os.getenv("SZECKBOT_WEB_HOST", "127.0.0.1").strip() or "127.0.0.1"
        web_port = _parse_clamped_int(
            os.getenv("SZECKBOT_WEB_PORT"), 3000, minimum=1, maximum=65535
        )
        discord_client_id = os.getenv("DISCORD_CLIENT_ID", "").strip()
        discord_client_secret = os.getenv("DISCORD_CLIENT_SECRET", "").strip()
        session_secret = os.getenv("SZECKBOT_SESSION_SECRET", "").strip()
        public_url = os.getenv("SZECKBOT_PUBLIC_URL", "http://localhost:3000").strip().rstrip("/")
        if not public_url:
            public_url = "http://localhost:3000"
        public_ws_url = os.getenv("SZECKBOT_PUBLIC_WS_URL", "").strip()
        raw_cors = os.getenv("SZECKBOT_CORS_ORIGINS", "").strip()
        cors_origins = tuple(
            o.strip().rstrip("/") for o in re.split(r"[\s,]+", raw_cors) if o.strip()
        )
        dj_llm_endpoint = os.getenv("SZECKBOT_DJ_LLM_ENDPOINT", "").strip()
        dj_llm_api_key = os.getenv("SZECKBOT_DJ_LLM_API_KEY", "").strip()
        dj_llm_model = os.getenv("SZECKBOT_DJ_LLM_MODEL", "").strip()
        audio_backend_raw = os.getenv("SZECKBOT_AUDIO_BACKEND", "ffmpeg").strip().lower()
        audio_backend = (
            audio_backend_raw if audio_backend_raw in {"ffmpeg", "lavalink", "auto"} else "ffmpeg"
        )
        raw_nodes = os.getenv("SZECKBOT_LAVALINK_NODES", "").strip()
        lavalink_nodes: tuple[str, ...]
        if raw_nodes.startswith("["):
            lavalink_nodes = (raw_nodes,)
        else:
            lavalink_nodes = tuple(n.strip() for n in raw_nodes.split(",") if n.strip())
        lavalink_client_name = os.getenv("SZECKBOT_LAVALINK_CLIENT_NAME", "").strip()
        lavalink_resume_timeout = _parse_clamped_int(
            os.getenv("SZECKBOT_LAVALINK_RESUME_TIMEOUT"),
            60,
            minimum=0,
            maximum=3600,
        )
        lavalink_retry_amount = _parse_clamped_int(
            os.getenv("SZECKBOT_LAVALINK_RETRY_AMOUNT"),
            3,
            minimum=1,
            maximum=10,
        )
        lavalink_search_prefix = (
            os.getenv("SZECKBOT_LAVALINK_SEARCH_PREFIX", "ytsearch:").strip() or "ytsearch:"
        )
        if not lavalink_search_prefix.endswith(":"):
            lavalink_search_prefix += ":"
        alert_webhook_url = os.getenv("SZECKBOT_ALERT_WEBHOOK_URL", "").strip()
        ytdlp_cookies_file = (
            os.getenv("SZECKBOT_COOKIES_FILE", "").strip()
            or os.getenv("SZECKBOT_YTDLP_COOKIES_FILE", "").strip()
        )
        ytdlp_cookies_from_browser = (
            os.getenv("SZECKBOT_YTDLP_COOKIES_FROM_BROWSER", "").strip().lower()
        )
        pot_provider_url = os.getenv("SZECKBOT_POT_PROVIDER_URL", "").strip().rstrip("/")
        youtube_po_token = os.getenv("SZECKBOT_YOUTUBE_PO_TOKEN", "").strip()
        raw_proxies = os.getenv("SZECKBOT_PROXY_URL", "").strip()
        proxy_urls = tuple(p.strip() for p in raw_proxies.split(",") if p.strip())
        yt_fallback = _parse_bool(os.getenv("SZECKBOT_YT_FALLBACK"), True)
        ytdlp_autoupdate = _parse_bool(os.getenv("SZECKBOT_YTDLP_AUTOUPDATE"), True)
        ytdlp_update_interval_hours = _parse_clamped_int(
            os.getenv("SZECKBOT_YTDLP_UPDATE_INTERVAL_HOURS"),
            24,
            minimum=1,
            maximum=168,
        )
        restore_players = _parse_bool(os.getenv("SZECKBOT_RESTORE_PLAYERS"), True)
        max_playlists_per_user = _parse_clamped_int(
            os.getenv("SZECKBOT_MAX_PLAYLISTS_PER_USER"),
            10,
            minimum=1,
            maximum=200,
        )
        max_tracks_per_playlist = _parse_clamped_int(
            os.getenv("SZECKBOT_MAX_TRACKS_PER_PLAYLIST"),
            100,
            minimum=1,
            maximum=1000,
        )
        default_search_raw = os.getenv("SZECKBOT_DEFAULT_SEARCH_SOURCE", "youtube").strip().lower()
        default_search_source = (
            default_search_raw if default_search_raw in {"youtube", "soundcloud"} else "youtube"
        )
        raw_disk_cache = os.getenv("SZECKBOT_DISK_CACHE_DIR", "").strip()
        disk_cache_dir = Path(raw_disk_cache).expanduser() if raw_disk_cache else None
        disk_cache_max_mb = _parse_clamped_int(
            os.getenv("SZECKBOT_DISK_CACHE_MAX_MB"),
            256,
            minimum=16,
            maximum=16384,
        )
        lastfm_api_key = os.getenv("SZECKBOT_LASTFM_API_KEY", "").strip()
        lastfm_api_secret = os.getenv("SZECKBOT_LASTFM_API_SECRET", "").strip()
        spotify_client_id = os.getenv("SPOTIFY_CLIENT_ID", "").strip()
        spotify_client_secret = os.getenv("SPOTIFY_CLIENT_SECRET", "").strip()
        spotify_redirect_uri = os.getenv("SPOTIFY_REDIRECT_URI", "").strip()
        if not spotify_redirect_uri and public_url:
            base = public_url.rstrip("/")
            # Spotify rejects `localhost` redirect URIs; use the loopback IP for local deployments.
            if base.startswith(("http://localhost:", "https://localhost:")):
                base = base.replace("://localhost:", "://127.0.0.1:", 1)
            spotify_redirect_uri = f"{base}/api/bot/auth/spotify/callback"
        auto_sync_emojis = _parse_bool(os.getenv("SZECKBOT_AUTO_SYNC_EMOJIS"), True)
        disable_youtube = _parse_bool(os.getenv("SZECKBOT_DISABLE_YOUTUBE"), False)
        message_content_intent = _parse_bool(os.getenv("SZECKBOT_MESSAGE_CONTENT_INTENT"), False)
        allowlisted_lan_hosts = _parse_allowlisted_hosts(
            os.getenv("SZECKBOT_ALLOWLISTED_LAN_HOSTS")
        )
        if disable_youtube:
            default_search_source = "soundcloud"
            if lavalink_search_prefix.lower().startswith(("ytsearch:", "ytmsearch:")):
                lavalink_search_prefix = "scsearch:"

        return cls(
            discord_token=token,
            dev_guild_id=dev_guild_id,
            db_path=db_path,
            log_level=log_level,
            log_dir=log_dir,
            health_file=health_file,
            user_agent=user_agent,
            sponsorblock_enabled=sponsorblock_enabled,
            sharded=sharded,
            shard_count=shard_count,
            max_concurrent_extractions=max_concurrent_extractions,
            max_concurrent_ffmpeg=max_concurrent_ffmpeg,
            ytdlp_health_probe=ytdlp_health_probe,
            max_orchestra_bots=max_orchestra_bots,
            worker_tokens=worker_tokens,
            api_enabled=api_enabled,
            api_host=api_host,
            api_port=api_port,
            web_enabled=web_enabled,
            web_dist=web_dist,
            web_host=web_host,
            web_port=web_port,
            discord_client_id=discord_client_id,
            discord_client_secret=discord_client_secret,
            session_secret=session_secret,
            public_url=public_url,
            public_ws_url=public_ws_url,
            cors_origins=cors_origins,
            dj_llm_endpoint=dj_llm_endpoint,
            dj_llm_api_key=dj_llm_api_key,
            dj_llm_model=dj_llm_model,
            audio_backend=audio_backend,
            lavalink_nodes=lavalink_nodes,
            lavalink_client_name=lavalink_client_name,
            lavalink_resume_timeout=lavalink_resume_timeout,
            lavalink_retry_amount=lavalink_retry_amount,
            lavalink_search_prefix=lavalink_search_prefix,
            alert_webhook_url=alert_webhook_url,
            ytdlp_cookies_file=ytdlp_cookies_file,
            ytdlp_cookies_from_browser=ytdlp_cookies_from_browser,
            pot_provider_url=pot_provider_url,
            youtube_po_token=youtube_po_token,
            proxy_urls=proxy_urls,
            yt_fallback=yt_fallback,
            ytdlp_autoupdate=ytdlp_autoupdate,
            ytdlp_update_interval_hours=ytdlp_update_interval_hours,
            restore_players=restore_players,
            max_playlists_per_user=max_playlists_per_user,
            max_tracks_per_playlist=max_tracks_per_playlist,
            default_search_source=default_search_source,
            disk_cache_dir=disk_cache_dir,
            disk_cache_max_mb=disk_cache_max_mb,
            lastfm_api_key=lastfm_api_key,
            lastfm_api_secret=lastfm_api_secret,
            spotify_client_id=spotify_client_id,
            spotify_client_secret=spotify_client_secret,
            spotify_redirect_uri=spotify_redirect_uri,
            auto_sync_emojis=auto_sync_emojis,
            disable_youtube=disable_youtube,
            message_content_intent=message_content_intent,
            allowlisted_lan_hosts=allowlisted_lan_hosts,
        )
