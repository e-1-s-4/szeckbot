"""Isolated yt-dlp audio provider with concurrency limits, caching, match scoring, and radio."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import re
import shutil
import stat
import subprocess
import tempfile
import time
from collections import OrderedDict
from difflib import SequenceMatcher
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import parse_qs, urlparse

import yt_dlp

from szeckbot.providers.models import (
    AgeRestrictedError,
    BotCheckError,
    Chapter,
    PlaylistResolution,
    ProviderRateLimitError,
    ProviderTemporaryError,
    TrackMetadata,
    TrackNotFoundError,
    TrackUnavailableError,
)
from szeckbot.providers.resilience import BreakerRegistry, CircuitOpenError
from szeckbot.security.ssrf import (
    SSRFError,
    sanitize_input_text,
    validate_http_url,
    validate_http_url_async,
    validate_thumbnail_url,
)

if TYPE_CHECKING:
    from szeckbot.diagnostics import OperationalMetrics
    from szeckbot.executors import ExecutorPool

logger = logging.getLogger(__name__)

# Conservative cache window before refreshing extracted stream URLs
STREAM_URL_TTL_SECONDS = 3600.0
SEARCH_CACHE_TTL_SECONDS = 300.0


def detect_ytdlp_js_runtime() -> dict[str, dict[str, str]] | None:
    """Detect an external JavaScript runtime for ``yt-dlp`` EJS YouTube challenge solving.

    Prefers Deno (>= 2.3.0, yt-dlp's default) and explicitly enables Node (>= 22) as a
    fallback because yt-dlp ignores Node unless ``js_runtimes`` is passed explicitly.
    """
    deno_path = shutil.which("deno")
    if deno_path:
        return {"deno": {"path": deno_path}}
    node_path = shutil.which("node")
    if node_path:
        try:
            proc = subprocess.run(  # noqa: S603
                [node_path, "--version"],
                capture_output=True,
                text=True,
                timeout=3,
                check=False,
            )
            match = re.search(r"v?(\d+)\.(\d+)\.(\d+)", (proc.stdout or "").strip())
            if match and int(match.group(1)) >= 22:
                return {"node": {"path": node_path}}
        except (OSError, subprocess.SubprocessError):
            pass
    return None


_NOISY_VARIANTS = (
    "nightcore",
    "slowed",
    "reverb",
    "sped up",
    "bass boosted",
    "remix",
    "8d",
    "karaoke",
    "instrumental",
    "cover",
    "live",
)


def normalize_artist_name(artist: str) -> str:
    cleaned = re.sub(r"\s*-\s*topic$", "", artist.strip(), flags=re.IGNORECASE)
    cleaned = re.sub(r"(?i)vevo$", "", cleaned).strip()
    return cleaned or "Unknown"


def normalize_match_text(text: str) -> str:
    lowered = text.lower()
    lowered = re.sub(r"[\(\[\{].*?[\)\]\}]", " ", lowered)
    lowered = re.sub(r"[^a-z0-9\s]+", " ", lowered)
    return re.sub(r"\s+", " ", lowered).strip()


def score_candidate_match(
    query_title: str,
    query_artist: str,
    candidate: TrackMetadata,
    *,
    target_duration: int | None = None,
) -> float:
    """Score how closely a search candidate matches a desired track title/artist/duration."""
    norm_q_title = normalize_match_text(query_title)
    norm_c_title = normalize_match_text(candidate.title)
    norm_q_artist = normalize_match_text(normalize_artist_name(query_artist))
    norm_c_artist = normalize_match_text(normalize_artist_name(candidate.artist))

    score = SequenceMatcher(None, norm_q_title, norm_c_title).ratio() * 60.0

    if norm_q_title and norm_q_title in norm_c_title:
        score += 18.0

    if norm_q_artist and norm_q_artist != "unknown":
        if norm_q_artist in norm_c_artist or norm_q_artist in norm_c_title:
            score += 24.0
        else:
            score += SequenceMatcher(None, norm_q_artist, norm_c_artist).ratio() * 16.0

    raw_q_full = f"{query_title} {query_artist}".lower()
    raw_c_title = candidate.title.lower()
    for variant in _NOISY_VARIANTS:
        if variant in raw_c_title and variant not in raw_q_full:
            score -= 22.0

    if target_duration and candidate.duration:
        diff = abs(candidate.duration - target_duration)
        if diff <= 3:
            score += 15.0
        elif diff <= 10:
            score += 8.0
        elif diff > 45:
            score -= min(25.0, (diff - 45) * 0.25)

    if candidate.is_live and "live" not in raw_q_full:
        score -= 20.0

    return score


def _classify_ytdlp_error(exc: Exception) -> Exception:
    msg = str(exc)
    lower = msg.lower()
    if "429" in lower or "too many requests" in lower or "rate limit" in lower:
        return ProviderRateLimitError(
            "Provider rate-limited the request. Please try again shortly."
        )
    if "not a bot" in lower or "bot check" in lower:
        return BotCheckError(
            "YouTube blocked this server IP with a bot check. Falling back to SoundCloud when allowed, or set SZECKBOT_YTDLP_COOKIES_FILE."
        )
    if "po token" in lower or "gvs po token" in lower:
        return ProviderTemporaryError(
            "YouTube requires a valid PO token for this stream. Falling back to SoundCloud when allowed, or update yt-dlp + yt-dlp-ejs and cookies."
        )
    if (
        "sabr" in lower
        or "only images are available" in lower
        or "requested format is not available" in lower
    ):
        return TrackUnavailableError(
            "YouTube returned SABR-only or no playable audio formats for this video. "
            "Ensure yt-dlp, yt-dlp-ejs, and Deno >= 2.3.0 are up to date (or retry via SoundCloud)."
        )
    if (
        "no supported javascript runtime" in lower
        or "challenge solver script" in lower
        or "yt-dlp-ejs" in lower
    ):
        return ProviderTemporaryError(
            "YouTube JS challenge solver is unavailable. Install Deno >= 2.3.0 and yt-dlp-ejs (pip install -U 'yt-dlp[default]' yt-dlp-ejs)."
        )
    if (
        "not available in your country" in lower
        or "geo-restricted" in lower
        or "geo restricted" in lower
    ):
        return TrackUnavailableError(
            "This track is blocked in the bot server's region. Try searching an alternate upload or SoundCloud."
        )
    if re.search(
        r"\bsign in\b|\bage[- ]restricted\b|\bconfirm your age\b|\bage verification\b",
        lower,
    ):
        return AgeRestrictedError("This track is age-restricted or requires sign-in.")
    if any(
        token in lower
        for token in (
            "private video",
            "unavailable",
            "copyright",
            "blocked",
            "removed",
            "not available",
            "unsupported url",
        )
    ):
        return TrackUnavailableError(f"Track unavailable: {msg[:200]}")
    if "no video results" in lower or "not found" in lower or "404" in lower:
        return TrackNotFoundError("No matching playable tracks were found.")
    return ProviderTemporaryError(f"Media extraction failed: {msg[:200]}")


def _detect_provider(url: str, extractor_key: str | None = None) -> str:
    if extractor_key:
        key = extractor_key.lower()
        if "youtube" in key:
            return "youtube"
        if "soundcloud" in key:
            return "soundcloud"
        if "bandcamp" in key:
            return "bandcamp"
        if "mixcloud" in key:
            return "mixcloud"
        if "vimeo" in key:
            return "vimeo"
        if "twitch" in key:
            return "twitch"
    host = (urlparse(url).hostname or "").lower()
    if "youtube" in host or "youtu.be" in host:
        return "youtube"
    if "soundcloud" in host:
        return "soundcloud"
    if "bandcamp" in host:
        return "bandcamp"
    if "mixcloud" in host:
        return "mixcloud"
    if "vimeo" in host:
        return "vimeo"
    if "twitch.tv" in host:
        return "twitch"
    return "ytdlp"


def _is_playlist_url(url: str) -> bool:
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    path = parsed.path.lower()
    qs = parse_qs(parsed.query)
    if "youtube" in host or "youtu.be" in host:
        return "list" in qs or "/playlist" in path
    if "soundcloud" in host:
        return "/sets/" in path
    if "bandcamp" in host:
        return "/album/" in path
    if "mixcloud" in host:
        return "/playlists/" in path
    return False


def _select_audio_stream(info: dict[str, Any]) -> tuple[str | None, dict[str, str]]:
    headers: dict[str, str] = {}
    raw_headers = info.get("http_headers")
    if isinstance(raw_headers, dict):
        headers = {str(k): str(v) for k, v in raw_headers.items()}

    def _stream_sort_key(fmt: dict[str, Any]) -> tuple[int, int, float, int]:
        proto = str(fmt.get("protocol") or "").lower()
        url = str(fmt.get("url") or "").lower()
        is_segmented = (
            "m3u8" in proto or "hls" in proto or "dash" in proto or ".m3u8" in url or ".mpd" in url
        )
        is_direct_http = proto in {"http", "https"} or (
            not proto and url.startswith(("http://", "https://")) and not is_segmented
        )
        acodec = str(fmt.get("acodec") or "").lower()
        abr = float(fmt.get("abr") or fmt.get("tbr") or 0.0)
        is_preferred_opus = acodec.startswith("opus") and (abr >= 96.0 or abr == 0.0)
        asr = int(fmt.get("asr") or 0)
        return (
            1 if is_direct_http else 0,
            1 if is_preferred_opus else 0,
            abr,
            1 if asr == 48000 else 0,
        )

    formats = info.get("formats") or []
    audio_only = [
        f
        for f in formats
        if f.get("url")
        and f.get("acodec") not in (None, "none")
        and f.get("vcodec") in (None, "none")
    ]
    if audio_only:
        best = max(audio_only, key=_stream_sort_key)
        f_headers = best.get("http_headers")
        if isinstance(f_headers, dict):
            headers = {str(k): str(v) for k, v in f_headers.items()}
        return str(best["url"]), headers

    if info.get("url"):
        return str(info["url"]), headers

    for fmt in reversed(formats):
        if fmt.get("url"):
            return str(fmt["url"]), headers
    return None, headers


def _parse_chapters(info: dict[str, Any]) -> list[Chapter]:
    raw_chapters = info.get("chapters")
    if not isinstance(raw_chapters, list):
        return []
    chapters: list[Chapter] = []
    for item in raw_chapters:
        if not isinstance(item, dict):
            continue
        title = sanitize_input_text(str(item.get("title") or "Chapter"), max_length=120)
        start = float(item.get("start_time") or 0.0)
        end = float(item.get("end_time") or start)
        if end >= start:
            chapters.append(Chapter(title=title or "Chapter", start_time=start, end_time=end))
    return chapters


def _info_to_track(info: dict[str, Any], *, include_stream: bool) -> TrackMetadata:
    webpage_url = str(info.get("webpage_url") or info.get("original_url") or info.get("url") or "")
    if (
        webpage_url
        and not webpage_url.startswith(("http://", "https://"))
        and (info.get("ie_key", "").lower().startswith("youtube") or info.get("id"))
    ):
        webpage_url = f"https://www.youtube.com/watch?v={info['id']}"

    raw_duration = info.get("duration")
    duration = (
        int(raw_duration) if isinstance(raw_duration, (int, float)) and raw_duration > 0 else None
    )
    is_live = bool(info.get("is_live"))

    stream_url: str | None = None
    headers: dict[str, str] = {}
    expires_at: float | None = None
    if include_stream:
        stream_url, headers = _select_audio_stream(info)
        if stream_url:
            expires_at = time.monotonic() + STREAM_URL_TTL_SECONDS

    from szeckbot.providers.lastfm import clean_track_title, resolve_scrobble_metadata

    raw_title_val = sanitize_input_text(str(info.get("title") or "Unknown Title"), max_length=250)
    raw_track_field = info.get("track")
    track_field = (
        sanitize_input_text(str(raw_track_field), max_length=250)
        if isinstance(raw_track_field, str) and raw_track_field.strip()
        else None
    )
    raw_artists_list = info.get("artists")
    structured_artist_raw = info.get("artist") or info.get("creator")
    if not structured_artist_raw and isinstance(raw_artists_list, list) and raw_artists_list:
        first_artist = raw_artists_list[0]
        if isinstance(first_artist, str) and first_artist.strip():
            structured_artist_raw = first_artist
    structured_artist = (
        normalize_artist_name(sanitize_input_text(str(structured_artist_raw), max_length=160))
        if structured_artist_raw
        else None
    )
    fallback_artist_raw = info.get("uploader") or info.get("channel") or "Unknown"
    artist_is_fallback = structured_artist is None
    raw_artist = structured_artist if structured_artist is not None else str(fallback_artist_raw)
    artist = normalize_artist_name(sanitize_input_text(raw_artist, max_length=160))
    title = raw_title_val or "Unknown Title"
    scrobble_eligible: bool | None = None

    if is_live:
        scrobble_eligible = False
    else:
        resolved = resolve_scrobble_metadata(
            title=title,
            artist=artist,
            track_field=track_field,
            structured_artist=structured_artist,
            artist_is_fallback=artist_is_fallback,
        )
        if resolved is not None:
            resolved_artist, resolved_title = resolved
            if track_field and structured_artist:
                title = resolved_title
                artist = normalize_artist_name(resolved_artist)
            elif artist_is_fallback:
                artist = normalize_artist_name(resolved_artist)
                title = clean_track_title(resolved_title) or title
            scrobble_eligible = True
        else:
            scrobble_eligible = False

    album = info.get("album")
    album_clean = sanitize_input_text(str(album), max_length=160) if album else None
    thumb = info.get("thumbnail")
    if not thumb and isinstance(info.get("thumbnails"), list) and info["thumbnails"]:
        last_thumb = info["thumbnails"][-1]
        if isinstance(last_thumb, dict):
            thumb = last_thumb.get("url")
    safe_thumb = validate_thumbnail_url(str(thumb)) if thumb else None

    track_id = str(info.get("id") or webpage_url)
    provider = _detect_provider(
        webpage_url, str(info.get("extractor_key") or info.get("ie_key") or "")
    )

    return TrackMetadata(
        track_id=track_id,
        title=title or "Unknown Title",
        artist=artist or "Unknown",
        webpage_url=webpage_url,
        provider=provider,
        duration=duration,
        album=album_clean,
        thumbnail_url=safe_thumb,
        stream_url=stream_url,
        stream_expires_at=expires_at,
        is_live=is_live,
        chapters=_parse_chapters(info),
        needs_stream_refresh=not bool(stream_url),
        http_headers=headers,
        scrobble_eligible=scrobble_eligible,
    )


class YtDlpProvider:
    """Thread-isolated yt-dlp provider with bounded concurrency, TTL caching, and TLS verification."""

    def __init__(
        self,
        *,
        max_concurrent: int = 4,
        cache_size: int = 256,
        executor: ExecutorPool | None = None,
        metrics: OperationalMetrics | None = None,
        breakers: BreakerRegistry | None = None,
        cookies_file: str = "",
        cookies_from_browser: str = "",
        pot_provider_url: str = "",
        youtube_po_token: str = "",
        proxy_urls: tuple[str, ...] = (),
        yt_fallback: bool = True,
        default_search_source: str = "youtube",
        youtube_disabled: bool = False,
    ) -> None:
        self._semaphore = asyncio.Semaphore(max(1, max_concurrent))
        self._cache_size = cache_size
        self._executor = executor
        self._metrics = metrics
        self._breakers = breakers or BreakerRegistry()
        self._cookies_file = cookies_file.strip()
        self._cookies_from_browser = cookies_from_browser.strip().lower()
        self._pot_provider_url = pot_provider_url.strip().rstrip("/")
        self._youtube_po_token = youtube_po_token.strip()
        self._raw_proxy_urls = tuple(p.strip() for p in proxy_urls if p.strip())
        self._validated_proxies: list[str] = []
        self._proxies_validated = False
        self._proxy_cursor = 0
        self._yt_fallback = bool(yt_fallback)
        self._cookie_last_sig: tuple[int, int] | None = None
        self._cookie_warned_sig: tuple[int, int] | None = None
        self._js_runtimes_checked = False
        self._js_runtimes: dict[str, dict[str, str]] | None = None
        self._youtube_disabled = bool(youtube_disabled)
        self._default_search_source = (
            "soundcloud"
            if self._youtube_disabled
            else (
                default_search_source.strip().lower()
                if default_search_source.strip().lower() in {"youtube", "soundcloud"}
                else "youtube"
            )
        )
        self._search_cache: OrderedDict[str, tuple[float, list[TrackMetadata]]] = OrderedDict()
        self._stream_cache: OrderedDict[str, tuple[float, TrackMetadata]] = OrderedDict()
        self._inflight_searches: dict[str, asyncio.Task[list[TrackMetadata]]] = {}
        self._inflight_urls: dict[str, asyncio.Task[TrackMetadata | PlaylistResolution]] = {}
        self._inflight_streams: dict[str, asyncio.Task[TrackMetadata]] = {}

    @property
    def default_search_source(self) -> str:
        return self._default_search_source

    @property
    def yt_fallback_enabled(self) -> bool:
        return self._yt_fallback

    def _get_validated_proxies(self) -> list[str]:
        """Validate configured proxy URLs through ssrf.py before use (cached per provider)."""
        if self._proxies_validated:
            return list(self._validated_proxies)
        self._proxies_validated = True
        accepted: list[str] = []
        for raw_proxy in self._raw_proxy_urls:
            try:
                safe_proxy = validate_http_url(raw_proxy)
                accepted.append(safe_proxy)
            except SSRFError as exc:
                logger.warning("Rejected SZECKBOT_PROXY_URL entry via SSRF guard: %s", exc)
        self._validated_proxies = accepted
        return list(accepted)

    def _next_proxy_order(self, *, guild_id: int | None = None) -> list[str | None]:
        """Return proxies ordered for retry-next-on-failure.

        When ``guild_id`` is provided, hashes the guild deterministically to a sticky
        primary proxy so YouTube's IP-bound stream URLs stay consistent per server.
        Falls back to round-robin rotation when ``guild_id`` is omitted.
        """
        proxies = self._get_validated_proxies()
        if not proxies:
            return [None]
        if guild_id is not None and guild_id > 0:
            start = guild_id % len(proxies)
        else:
            start = self._proxy_cursor % len(proxies)
            self._proxy_cursor = (self._proxy_cursor + 1) % len(proxies)
        return [proxies[(start + i) % len(proxies)] for i in range(len(proxies))]

    def _check_and_resolve_cookie_file(self) -> str | None:
        """Hot-reload cookie jar metadata on file change and warn if mode is looser than 0600."""
        if not self._cookies_file:
            return None
        path = Path(self._cookies_file).expanduser()
        if not path.is_file():
            return None
        try:
            st = path.stat()
        except OSError:
            return None
        sig = (int(st.st_mtime_ns), int(st.st_size))
        if sig != self._cookie_last_sig:
            if self._cookie_last_sig is not None:
                logger.info("Detected cookies file change; hot-reloading %s.", path.name)
            self._cookie_last_sig = sig
        if os.name == "posix" and sig != self._cookie_warned_sig:
            mode = stat.S_IMODE(st.st_mode)
            if mode & 0o077:
                self._cookie_warned_sig = sig
                logger.warning(
                    "Cookies file %s has permissions %o (looser than 0600). "
                    "Restrict with `chmod 600` to protect session cookies.",
                    path.name,
                    mode,
                )
        return str(path)

    def _build_extractor_args(self, youtube_client: str | None) -> dict[str, dict[str, list[str]]]:
        """Build merged yt-dlp extractor_args for client selection and PO tokens."""
        args: dict[str, dict[str, list[str]]] = {}
        yt_args: dict[str, list[str]] = {}
        if youtube_client:
            yt_args["player_client"] = [youtube_client]
        if self._youtube_po_token:
            tok = self._youtube_po_token
            formatted = tok if "+" in tok else f"web+{tok}"
            yt_args["po_token"] = [formatted]
        if yt_args:
            args["youtube"] = yt_args
        if self._pot_provider_url:
            args["youtubepot-bgutilhttp"] = {"base_url": [self._pot_provider_url]}
        return args

    def _base_options(
        self,
        *,
        flat: bool = False,
        playlist_end: int | None = None,
        youtube_client: str | None = None,
        proxy_url: str | None = None,
    ) -> dict[str, Any]:
        opts: dict[str, Any] = {
            "format": (
                "bestaudio[acodec=opus][protocol=https]/"
                "bestaudio[acodec=opus][protocol=http]/"
                "bestaudio[protocol=https]/"
                "bestaudio[protocol=http]/"
                "bestaudio/best"
            ),
            "quiet": True,
            "no_warnings": True,
            "ignoreerrors": False,
            "logtostderr": False,
            "restrictfilenames": True,
            "nocheckcertificate": False,  # TLS verification strictly enabled
            "extract_flat": "in_playlist" if flat else False,
            "noplaylist": playlist_end is None and not flat,
            "socket_timeout": 10,
            "retries": 2,
            "fragment_retries": 2,
        }
        if playlist_end is not None:
            opts["playlistend"] = playlist_end
        if proxy_url:
            opts["proxy"] = proxy_url
        extractor_args = self._build_extractor_args(youtube_client)
        if extractor_args:
            opts["extractor_args"] = extractor_args
        cookie_path = self._check_and_resolve_cookie_file()
        if cookie_path is not None:
            opts["cookiefile"] = cookie_path
        elif self._cookies_from_browser:
            opts["cookiesfrombrowser"] = (self._cookies_from_browser,)
        if not self._js_runtimes_checked:
            self._js_runtimes_checked = True
            self._js_runtimes = detect_ytdlp_js_runtime()
            if self._js_runtimes is None:
                logger.warning(
                    "No supported yt-dlp EJS JS runtime found (Deno >= 2.3.0 or Node >= 22). "
                    "YouTube extraction may fail on JS challenge formats."
                )
        if self._js_runtimes:
            opts["js_runtimes"] = self._js_runtimes
        return opts

    def _prepare_cookie_copy(self, source_path: str) -> str | None:
        """Copy a cookie jar to a private 0600 temp file so concurrent/RO mounts stay safe."""
        src = Path(source_path).expanduser()
        if not src.is_file():
            return None
        fd, tmp_name = tempfile.mkstemp(prefix="szeckbot-cookies-", suffix=".txt")
        os.close(fd)
        with contextlib.suppress(OSError):
            os.chmod(tmp_name, 0o600)
        try:
            shutil.copyfile(src, tmp_name)
        except Exception:
            with contextlib.suppress(OSError):
                os.unlink(tmp_name)
            return None
        return tmp_name

    def _extract_sync(self, target: str, opts: dict[str, Any]) -> dict[str, Any]:
        run_opts = dict(opts)
        tmp_cookie: str | None = None
        raw_cookie = run_opts.get("cookiefile")
        if isinstance(raw_cookie, str) and raw_cookie.strip():
            tmp_cookie = self._prepare_cookie_copy(raw_cookie)
            if tmp_cookie is not None:
                run_opts["cookiefile"] = tmp_cookie
        try:
            with yt_dlp.YoutubeDL(run_opts) as ydl:
                info = ydl.extract_info(target, download=False)
        finally:
            if tmp_cookie is not None:
                with contextlib.suppress(OSError):
                    os.unlink(tmp_cookie)
        if not isinstance(info, dict):
            raise TrackNotFoundError("Extractor returned no metadata.")
        return info

    async def _run_extract(
        self, target: str, opts: dict[str, Any], *, provider_key: str = "ytdlp"
    ) -> dict[str, Any]:
        breaker = self._breakers.get(provider_key)
        breaker.ensure_closed()
        async with self._semaphore:
            try:
                if self._executor is not None:
                    res = await self._executor.run_extract(self._extract_sync, target, opts)
                else:
                    res = await asyncio.to_thread(self._extract_sync, target, opts)
                breaker.record_success()
                return res
            except Exception as exc:
                classified = _classify_ytdlp_error(exc)
                if isinstance(classified, (ProviderRateLimitError, ProviderTemporaryError)):
                    breaker.record_failure(classified)
                raise

    def _get_cached_search(self, key: str) -> list[TrackMetadata] | None:
        entry = self._search_cache.get(key)
        if entry is None:
            return None
        expires_at, items = entry
        if time.monotonic() > expires_at:
            self._search_cache.pop(key, None)
            return None
        self._search_cache.move_to_end(key)
        return list(items)

    def _set_cached_search(self, key: str, items: list[TrackMetadata]) -> None:
        self._search_cache[key] = (time.monotonic() + SEARCH_CACHE_TTL_SECONDS, list(items))
        self._search_cache.move_to_end(key)
        while len(self._search_cache) > self._cache_size:
            self._search_cache.popitem(last=False)

    def _get_cached_stream(self, key: str) -> TrackMetadata | None:
        entry = self._stream_cache.get(key)
        if entry is None:
            return None
        expires_at, meta = entry
        if time.monotonic() + 60.0 >= expires_at:
            self._stream_cache.pop(key, None)
            return None
        self._stream_cache.move_to_end(key)
        return meta

    def _set_cached_stream(self, key: str, meta: TrackMetadata) -> None:
        ttl = min(1800.0, STREAM_URL_TTL_SECONDS)
        if meta.stream_expires_at is not None:
            ttl = max(60.0, min(ttl, meta.stream_expires_at - time.monotonic()))
        self._stream_cache[key] = (time.monotonic() + ttl, meta)
        self._stream_cache.move_to_end(key)
        while len(self._stream_cache) > self._cache_size:
            self._stream_cache.popitem(last=False)

    def invalidate_cached_stream(self, webpage_url: str) -> None:
        """Evict a rejected or expired stream URL from the local extraction cache."""
        key = (webpage_url or "").strip()
        if key:
            self._stream_cache.pop(key, None)

    async def search(
        self, query: str, *, limit: int = 5, source: str = "youtube"
    ) -> list[TrackMetadata]:
        clean = sanitize_input_text(query, max_length=300)
        if not clean:
            raise TrackNotFoundError("Search query cannot be empty.")
        bounded_limit = max(1, min(limit, 10))
        norm_source = source.lower()
        cache_key = f"{norm_source}:{bounded_limit}:{clean.lower()}"
        cached = self._get_cached_search(cache_key)
        if cached is not None:
            if self._metrics is not None:
                self._metrics.cache_hits += 1
            return cached
        if self._metrics is not None:
            self._metrics.cache_misses += 1

        existing = self._inflight_searches.get(cache_key)
        if existing is not None and not existing.done():
            return list(await asyncio.shield(existing))

        async def _execute() -> list[TrackMetadata]:
            if norm_source == "bandcamp":
                raise TrackUnavailableError(
                    "Bandcamp does not support keyword search here; paste a direct Bandcamp track or album URL instead."
                )
            prefix = "scsearch" if norm_source == "soundcloud" else "ytsearch"
            search_expr = f"{prefix}{bounded_limit}:{clean}"
            opts = self._base_options(flat=True, playlist_end=bounded_limit)
            breaker_key = "soundcloud" if norm_source == "soundcloud" else "youtube"

            try:
                info = await self._run_extract(search_expr, opts, provider_key=breaker_key)
            except Exception as exc:
                if isinstance(exc, (ProviderRateLimitError, ProviderTemporaryError)):
                    raise
                raise _classify_ytdlp_error(exc) from exc

            entries = info.get("entries")
            if not entries:
                raise TrackNotFoundError(f"No results found for '{clean}'.")

            results: list[TrackMetadata] = []
            for entry in entries:
                if not isinstance(entry, dict):
                    continue
                track = _info_to_track(entry, include_stream=False)
                if track.webpage_url:
                    results.append(track)

            if not results:
                raise TrackNotFoundError(f"No playable results found for '{clean}'.")
            final = results[:bounded_limit]
            self._set_cached_search(cache_key, final)
            return final

        task = asyncio.create_task(_execute())
        self._inflight_searches[cache_key] = task
        try:
            return list(await asyncio.shield(task))
        finally:
            if self._inflight_searches.get(cache_key) is task and task.done():
                self._inflight_searches.pop(cache_key, None)

    async def search_best_match(
        self,
        *,
        title: str,
        artist: str = "",
        target_duration: int | None = None,
        fallback_to_soundcloud: bool = True,
        allowed_sources: tuple[str, ...] | None = None,
    ) -> TrackMetadata:
        """Search and score candidates across YouTube (and optional SoundCloud fallback)."""
        query = f"{artist} - {title}".strip(" -") if artist else title
        candidates: list[TrackMetadata] = []
        last_exc: Exception | None = None
        if self._youtube_disabled:
            search_order: tuple[str, ...] = ("soundcloud",) if fallback_to_soundcloud else ()
        elif self._default_search_source == "soundcloud" and fallback_to_soundcloud:
            search_order = ("soundcloud", "youtube")
        elif fallback_to_soundcloud:
            search_order = ("youtube", "soundcloud")
        else:
            search_order = ("youtube",)

        if allowed_sources is not None:
            allowed_set = {s.strip().lower() for s in allowed_sources}
            search_order = tuple(s for s in search_order if s in allowed_set)
        if not search_order:
            raise TrackNotFoundError("No allowed playable sources are enabled to match this track.")

        for source in search_order:
            try:
                candidates = await self.search(query, limit=5, source=source)
                if candidates:
                    break
            except Exception as exc:
                last_exc = exc
                continue

        if not candidates:
            if last_exc is not None:
                raise last_exc
            raise TrackNotFoundError(f"No playable match found for '{query}'.")

        scored = [
            (
                score_candidate_match(title, artist, c, target_duration=target_duration),
                c,
            )
            for c in candidates
        ]
        best_score, best_track = max(scored, key=lambda pair: pair[0])
        logger.debug(
            "Matched query '%s' -> '%s' (provider=%s score=%.1f)",
            query,
            best_track.title,
            best_track.provider,
            best_score,
        )
        return best_track

    async def resolve_url(
        self, url: str, *, max_playlist_items: int = 100
    ) -> TrackMetadata | PlaylistResolution:
        validated_url = await validate_http_url_async(url)
        dedupe_key = f"{max_playlist_items}:{validated_url.strip()}"
        existing = self._inflight_urls.get(dedupe_key)
        if existing is not None and not existing.done():
            return await asyncio.shield(existing)

        async def _execute() -> TrackMetadata | PlaylistResolution:
            is_playlist = _is_playlist_url(validated_url)
            opts = self._base_options(
                flat=is_playlist,
                playlist_end=max_playlist_items if is_playlist else None,
            )

            try:
                info = await self._run_extract(
                    validated_url, opts, provider_key=_detect_provider(validated_url)
                )
            except Exception as exc:
                if isinstance(exc, (ProviderRateLimitError, ProviderTemporaryError)):
                    raise
                raise _classify_ytdlp_error(exc) from exc

            entries = info.get("entries")
            if isinstance(entries, list) or info.get("_type") == "playlist":
                raw_entries = list(entries or [])
                tracks: list[TrackMetadata] = []
                for entry in raw_entries[:max_playlist_items]:
                    if isinstance(entry, dict):
                        track = _info_to_track(entry, include_stream=False)
                        if track.webpage_url:
                            tracks.append(track)
                if not tracks:
                    raise TrackNotFoundError("Playlist contained no playable tracks.")
                playlist_title = sanitize_input_text(
                    str(info.get("title") or "Playlist"), max_length=200
                )
                return PlaylistResolution(
                    title=playlist_title or "Playlist",
                    webpage_url=validated_url,
                    tracks=tracks,
                    truncated=len(raw_entries) > max_playlist_items,
                )

            return _info_to_track(info, include_stream=True)

        task = asyncio.create_task(_execute())
        self._inflight_urls[dedupe_key] = task

        def _cleanup_url_task(done_task: asyncio.Task[TrackMetadata | PlaylistResolution]) -> None:
            if self._inflight_urls.get(dedupe_key) is done_task:
                self._inflight_urls.pop(dedupe_key, None)

        task.add_done_callback(_cleanup_url_task)
        try:
            return await asyncio.shield(task)
        finally:
            if self._inflight_urls.get(dedupe_key) is task and task.done():
                self._inflight_urls.pop(dedupe_key, None)

    async def resolve_stream(self, track: TrackMetadata) -> TrackMetadata:
        now = time.monotonic()
        if not track.needs_stream_refresh and track.stream_url:
            if track.stream_expires_at is None or track.stream_expires_at > now + 60.0:
                return track
            logger.debug("Refreshing expired stream URL for '%s'", track.title)

        validated_url = await validate_http_url_async(track.webpage_url)
        cache_key = validated_url.strip()
        cached_stream = self._get_cached_stream(cache_key)
        if cached_stream is not None and cached_stream.stream_url and not cached_stream.is_live:
            if self._metrics is not None:
                self._metrics.cache_hits += 1
            return cached_stream

        existing = self._inflight_streams.get(cache_key)
        if existing is not None and not existing.done():
            return await asyncio.shield(existing)

        async def _execute() -> TrackMetadata:
            client_ladder: tuple[str | None, ...] = (
                (None, "android_vr", "web_safari", "tv_embedded", "ios")
                if track.provider == "youtube" and self._yt_fallback
                else (None,)
            )
            proxy_order = self._next_proxy_order()

            last_exc: Exception | None = None
            info: dict[str, Any] | None = None
            for proxy_url in proxy_order:
                for yt_client in client_ladder:
                    opts = self._base_options(
                        flat=False,
                        playlist_end=None,
                        youtube_client=yt_client,
                        proxy_url=proxy_url,
                    )
                    try:
                        info = await self._run_extract(
                            validated_url, opts, provider_key=track.provider or "ytdlp"
                        )
                        break
                    except (
                        CircuitOpenError,
                        ProviderRateLimitError,
                        AgeRestrictedError,
                    ):
                        raise
                    except BotCheckError as exc:
                        last_exc = exc
                        # Try alternate client/proxy when yt_fallback is enabled before escalating.
                        if not self._yt_fallback:
                            raise
                        continue
                    except Exception as exc:
                        last_exc = exc
                        classified = _classify_ytdlp_error(exc)
                        if isinstance(
                            classified,
                            (
                                CircuitOpenError,
                                ProviderRateLimitError,
                                AgeRestrictedError,
                            ),
                        ):
                            raise classified from exc
                        if isinstance(classified, BotCheckError) and not self._yt_fallback:
                            raise classified from exc
                        if isinstance(classified, TrackUnavailableError):
                            low_err = str(exc).lower()
                            if any(
                                tok in low_err
                                for tok in (
                                    "private video",
                                    "copyright",
                                    "removed",
                                    "unsupported url",
                                )
                            ):
                                raise classified from exc
                        continue
                if info is not None:
                    break

            if info is None:
                if last_exc is not None:
                    raise _classify_ytdlp_error(last_exc) from last_exc
                raise TrackUnavailableError(f"Could not extract '{track.title}'.")

            if "entries" in info and isinstance(info["entries"], list) and info["entries"]:
                first = info["entries"][0]
                if isinstance(first, dict):
                    info = first

            refreshed = _info_to_track(info, include_stream=True)
            if not refreshed.stream_url:
                raise TrackUnavailableError(
                    f"Could not extract playable audio stream for '{track.title}'."
                )
            if not refreshed.is_live:
                self._set_cached_stream(cache_key, refreshed)
            return refreshed

        task = asyncio.create_task(_execute())
        self._inflight_streams[cache_key] = task

        def _cleanup_stream_task(done_task: asyncio.Task[TrackMetadata]) -> None:
            if self._inflight_streams.get(cache_key) is done_task:
                self._inflight_streams.pop(cache_key, None)

        task.add_done_callback(_cleanup_stream_task)
        try:
            return await asyncio.shield(task)
        finally:
            if self._inflight_streams.get(cache_key) is task and task.done():
                self._inflight_streams.pop(cache_key, None)

    async def get_related(
        self,
        track: TrackMetadata,
        *,
        exclude_urls: set[str],
        limit: int = 5,
        mode: str = "balanced",
    ) -> list[TrackMetadata]:
        """Fetch genuine related tracks via YouTube Mix or artist/title search with diversity."""
        candidates: list[TrackMetadata] = []
        norm_mode = mode.lower()

        if (
            not self._youtube_disabled
            and norm_mode in {"balanced", "discovery", "chill"}
            and track.provider == "youtube"
            and track.track_id
            and len(track.track_id) == 11
        ):
            mix_url = f"https://www.youtube.com/watch?v={track.track_id}&list=RD{track.track_id}"
            try:
                resolved = await self.resolve_url(mix_url, max_playlist_items=limit + 10)
                if isinstance(resolved, PlaylistResolution):
                    candidates.extend(resolved.tracks)
            except Exception as exc:
                logger.debug("YouTube Mix autoplay fallback triggered: %s", exc)

        if len(candidates) < limit or norm_mode in {"artist", "chill"}:
            artist_clean = normalize_artist_name(track.artist)
            if norm_mode == "artist" and artist_clean != "Unknown":
                search_query = f"{artist_clean} top songs"
            elif norm_mode == "chill":
                seed = artist_clean if artist_clean != "Unknown" else track.title
                search_query = f"{seed} chill acoustic lofi"
            else:
                query_parts = [p for p in (artist_clean, track.title) if p and p != "Unknown"]
                search_query = " ".join(query_parts) or track.title
            try:
                rel_source = "soundcloud" if self._youtube_disabled else "youtube"
                searched = await self.search(search_query, limit=limit + 6, source=rel_source)
                if norm_mode in {"artist", "chill"}:
                    candidates = [*searched, *candidates]
                else:
                    candidates.extend(searched)
            except Exception as exc:
                logger.debug("Related search fallback failed: %s", exc)

        filtered: list[TrackMetadata] = []
        seen_urls = set(exclude_urls)
        seen_urls.add(track.webpage_url)
        seen_titles: set[str] = {normalize_match_text(track.title)}
        artist_counts: dict[str, int] = {}

        for cand in candidates:
            if cand.webpage_url in seen_urls or (
                track.track_id and cand.track_id == track.track_id
            ):
                continue
            norm_title = normalize_match_text(cand.title)
            if norm_title and norm_title in seen_titles:
                continue
            artist_key = normalize_match_text(normalize_artist_name(cand.artist))
            if norm_mode == "discovery" and artist_key == normalize_match_text(
                normalize_artist_name(track.artist)
            ):
                continue
            if artist_key and artist_counts.get(artist_key, 0) >= 2:
                continue
            seen_urls.add(cand.webpage_url)
            if norm_title:
                seen_titles.add(norm_title)
            if artist_key:
                artist_counts[artist_key] = artist_counts.get(artist_key, 0) + 1
            filtered.append(cand)
            if len(filtered) >= limit:
                break
        return filtered
