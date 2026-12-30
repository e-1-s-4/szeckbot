"""ListenBrainz unofficial-friendly API client for listener-aware Now Playing and scrobbling."""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from szeckbot.security.ssrf import SSRFError, _verify_response_peer_ip, safe_fetch_json

if TYPE_CHECKING:
    import aiohttp

logger = logging.getLogger(__name__)

LISTENBRAINZ_API_BASE = "https://api.listenbrainz.org/1"
LISTENBRAINZ_VALIDATE_URL = f"{LISTENBRAINZ_API_BASE}/validate-token"
LISTENBRAINZ_SUBMIT_URL = f"{LISTENBRAINZ_API_BASE}/submit-listens"
_LISTENBRAINZ_HOSTS = {"api.listenbrainz.org"}
_MAX_RESPONSE_BYTES = 256 * 1024


@dataclass(frozen=True, slots=True)
class ListenBrainzResult:
    ok: bool
    status_code: int = 0
    message: str = "ok"
    username: str = ""


def build_track_metadata(
    *,
    artist: str,
    track: str,
    duration_seconds: int | None = None,
    album: str | None = None,
) -> dict[str, Any]:
    metadata: dict[str, Any] = {
        "artist_name": artist.strip()[:200],
        "track_name": track.strip()[:200],
    }
    if album and album.strip():
        metadata["release_name"] = album.strip()[:200]
    if duration_seconds and duration_seconds > 0:
        metadata["additional_info"] = {"duration_ms": int(duration_seconds * 1000)}
    return metadata


class ListenBrainzClient:
    """Thin async client for validating a user token and submitting listens.

    ListenBrainz uses per-user tokens (no app-level API key). Tokens are sent as
    ``Authorization: Token <token>`` and never logged here.
    """

    def __init__(self, *, timeout_seconds: float = 8.0) -> None:
        self._timeout_seconds = max(2.0, min(float(timeout_seconds), 20.0))

    async def validate_token(
        self, http_session: aiohttp.ClientSession, *, token: str
    ) -> ListenBrainzResult:
        clean = (token or "").strip()
        if not clean:
            return ListenBrainzResult(ok=False, message="Missing ListenBrainz user token.")
        try:
            status, data = await safe_fetch_json(
                http_session,
                LISTENBRAINZ_VALIDATE_URL,
                headers={
                    "Authorization": f"Token {clean}",
                    "Accept": "application/json",
                },
                timeout_seconds=self._timeout_seconds,
                allowed_hosts=_LISTENBRAINZ_HOSTS,
            )
        except (SSRFError, ValueError) as exc:
            return ListenBrainzResult(ok=False, message=str(exc)[:200])
        except Exception as exc:
            logger.debug("ListenBrainz token validation request failed: %s", type(exc).__name__)
            return ListenBrainzResult(ok=False, message="Could not reach ListenBrainz.")
        if status != 200 or not isinstance(data, dict):
            message = (
                str(data.get("message") or "")
                if isinstance(data, dict)
                else f"ListenBrainz returned HTTP {status}."
            )
            return ListenBrainzResult(
                ok=False,
                status_code=status,
                message=message or f"ListenBrainz returned HTTP {status}.",
            )
        if not bool(data.get("valid")):
            return ListenBrainzResult(
                ok=False,
                status_code=status,
                message=str(data.get("message") or "Token is not valid."),
            )
        username = str(data.get("user_name") or data.get("username") or "").strip()[:100]
        if not username:
            return ListenBrainzResult(
                ok=False,
                status_code=status,
                message="ListenBrainz did not return a username.",
            )
        return ListenBrainzResult(ok=True, status_code=200, message="ok", username=username)

    async def submit_now_playing(
        self,
        http_session: aiohttp.ClientSession,
        *,
        token: str,
        artist: str,
        track: str,
        duration_seconds: int | None = None,
        album: str | None = None,
    ) -> ListenBrainzResult:
        if not (token or "").strip() or not artist.strip() or not track.strip():
            return ListenBrainzResult(ok=False, message="Missing required fields.")
        payload = {
            "listen_type": "playing_now",
            "payload": [
                {
                    "track_metadata": build_track_metadata(
                        artist=artist,
                        track=track,
                        duration_seconds=duration_seconds,
                        album=album,
                    )
                }
            ],
        }
        return await self._submit(http_session, token=token, payload=payload)

    async def submit_listen(
        self,
        http_session: aiohttp.ClientSession,
        *,
        token: str,
        artist: str,
        track: str,
        listened_at_unix: int | None = None,
        duration_seconds: int | None = None,
        album: str | None = None,
    ) -> ListenBrainzResult:
        if not (token or "").strip() or not artist.strip() or not track.strip():
            return ListenBrainzResult(ok=False, message="Missing required fields.")
        payload = {
            "listen_type": "single",
            "payload": [
                {
                    "listened_at": int(
                        listened_at_unix if listened_at_unix is not None else time.time()
                    ),
                    "track_metadata": build_track_metadata(
                        artist=artist,
                        track=track,
                        duration_seconds=duration_seconds,
                        album=album,
                    ),
                }
            ],
        }
        return await self._submit(http_session, token=token, payload=payload)

    async def _submit(
        self,
        http_session: aiohttp.ClientSession,
        *,
        token: str,
        payload: dict[str, Any],
    ) -> ListenBrainzResult:
        import aiohttp

        try:
            timeout = aiohttp.ClientTimeout(total=self._timeout_seconds)
            async with http_session.post(
                LISTENBRAINZ_SUBMIT_URL,
                json=payload,
                headers={
                    "Authorization": f"Token {token.strip()}",
                    "Accept": "application/json",
                },
                timeout=timeout,
                allow_redirects=False,
            ) as resp:
                _verify_response_peer_ip(resp)
                raw = await resp.content.read(_MAX_RESPONSE_BYTES + 1)
                if len(raw) > _MAX_RESPONSE_BYTES:
                    return ListenBrainzResult(
                        ok=False,
                        status_code=resp.status,
                        message="ListenBrainz response too large.",
                    )
                if resp.status >= 400:
                    text = raw.decode("utf-8", errors="ignore").strip()
                    return ListenBrainzResult(
                        ok=False,
                        status_code=resp.status,
                        message=(text or f"ListenBrainz returned HTTP {resp.status}.")[:200],
                    )
                return ListenBrainzResult(ok=True, status_code=resp.status, message="ok")
        except Exception as exc:
            logger.debug("ListenBrainz submit request failed: %s", type(exc).__name__)
            return ListenBrainzResult(ok=False, message="Could not reach ListenBrainz.")
