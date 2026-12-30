"""Direct HTTP/HTTPS audio streams and Discord uploaded audio attachments."""

from __future__ import annotations

import logging
from pathlib import PurePosixPath
from urllib.parse import urljoin, urlparse

import aiohttp

from szeckbot.providers.models import TrackMetadata, TrackUnavailableError
from szeckbot.security.ssrf import (
    SSRFError,
    _verify_response_peer_ip,
    sanitize_input_text,
    validate_http_url_async,
)

logger = logging.getLogger(__name__)

SUPPORTED_AUDIO_EXTENSIONS = frozenset(
    {".mp3", ".flac", ".wav", ".ogg", ".opus", ".m4a", ".aac", ".webm", ".weba"}
)
STREAM_PLAYLIST_EXTENSIONS = frozenset({".m3u", ".m3u8", ".pls"})


def is_supported_audio_attachment(filename: str, content_type: str | None = None) -> bool:
    ext = PurePosixPath(filename.lower()).suffix
    if ext in SUPPORTED_AUDIO_EXTENSIONS:
        return True
    return bool(content_type and content_type.lower().startswith("audio/"))


def looks_like_direct_audio_url(url: str) -> bool:
    parsed = urlparse(url)
    ext = PurePosixPath(parsed.path.lower()).suffix
    return ext in SUPPORTED_AUDIO_EXTENSIONS or ext in STREAM_PLAYLIST_EXTENSIONS


class DirectStreamProvider:
    """Resolves Discord audio attachments and SSRF-validated direct HTTP/HTTPS audio streams."""

    def __init__(self, *, user_agent: str) -> None:
        self._user_agent = user_agent

    async def from_attachment(
        self,
        *,
        attachment_id: int,
        filename: str,
        url: str,
        content_type: str | None = None,
    ) -> TrackMetadata:
        if not is_supported_audio_attachment(filename, content_type):
            raise TrackUnavailableError(
                f"Unsupported audio attachment '{filename}'. Supported: mp3, flac, wav, ogg, m4a, opus."
            )
        try:
            validated = await validate_http_url_async(url)
        except SSRFError as exc:
            raise TrackUnavailableError(str(exc)) from exc
        clean_title = sanitize_input_text(PurePosixPath(filename).stem or filename, max_length=200)
        return TrackMetadata(
            track_id=f"attachment:{attachment_id}",
            title=clean_title or "Uploaded Audio",
            artist="Discord Attachment",
            webpage_url=validated,
            provider="attachment",
            duration=None,
            stream_url=validated,
            needs_stream_refresh=False,
        )

    async def resolve_direct_url(
        self,
        session: aiohttp.ClientSession,
        url: str,
    ) -> TrackMetadata:
        try:
            validated = await validate_http_url_async(url)
        except SSRFError as exc:
            raise TrackUnavailableError(str(exc)) from exc

        parsed = urlparse(validated)
        ext = PurePosixPath(parsed.path.lower()).suffix
        is_known_audio = ext in SUPPORTED_AUDIO_EXTENSIONS or ext in STREAM_PLAYLIST_EXTENSIONS

        if not is_known_audio:
            # Probe headers safely (HEAD with redirect SSRF checks) to verify audio content-type
            is_audio_ct, is_live = await self._probe_audio_headers(session, validated)
            if not is_audio_ct:
                raise TrackUnavailableError(
                    "Direct URL does not advertise an audio stream or supported media extension."
                )
        else:
            is_live = ext in {".m3u", ".m3u8", ".pls"}

        filename = PurePosixPath(parsed.path).name or (parsed.hostname or "Direct Stream")
        title = sanitize_input_text(filename, max_length=200) or "Direct Audio Stream"
        artist = sanitize_input_text(parsed.hostname or "Direct Stream", max_length=120)
        return TrackMetadata(
            track_id=f"direct:{validated}",
            title=title,
            artist=artist,
            webpage_url=validated,
            provider="direct",
            duration=None,
            stream_url=validated,
            is_live=is_live,
            needs_stream_refresh=False,
        )

    async def _probe_audio_headers(
        self, session: aiohttp.ClientSession, url: str
    ) -> tuple[bool, bool]:
        headers = {"User-Agent": self._user_agent}
        timeout = aiohttp.ClientTimeout(total=6.0)
        for method in ("head", "get"):
            current = url
            retry_with_get = False
            req_headers = dict(headers)
            if method == "get":
                req_headers["Range"] = "bytes=0-0"
            for _ in range(4):
                try:
                    req_fn = session.head if method == "head" else session.get
                    async with req_fn(
                        current, headers=req_headers, timeout=timeout, allow_redirects=False
                    ) as resp:
                        _verify_response_peer_ip(resp)
                        if resp.status in {301, 302, 303, 307, 308}:
                            location = resp.headers.get("Location")
                            if not location:
                                return False, False
                            current = await validate_http_url_async(urljoin(current, location))
                            continue
                        if method == "head" and resp.status in {400, 403, 405, 501}:
                            retry_with_get = True
                            break
                        if resp.status >= 400:
                            return False, False
                        ct = (resp.headers.get("Content-Type") or "").lower()
                        is_audio = ct.startswith("audio/") or ct in {
                            "application/ogg",
                            "application/vnd.apple.mpegurl",
                            "application/x-mpegurl",
                        }
                        is_live = "icy-name" in {k.lower() for k in resp.headers} or "mpegurl" in ct
                        return is_audio, is_live
                except SSRFError as exc:
                    raise TrackUnavailableError(str(exc)) from exc
                except Exception as exc:
                    logger.debug(
                        "Direct audio %s probe failed for %s: %s",
                        method.upper(),
                        current,
                        exc,
                    )
                    if method == "head":
                        retry_with_get = True
                        break
                    return False, False
            if not retry_with_get:
                break
        return False, False
