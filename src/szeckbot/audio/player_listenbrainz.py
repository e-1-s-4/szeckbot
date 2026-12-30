"""Listener-aware ListenBrainz Now Playing and scrobble hooks for :class:`GuildPlayer`."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

from szeckbot.providers.lastfm import (
    is_scrobble_eligible,
    resolve_scrobble_metadata,
)

if TYPE_CHECKING:
    from szeckbot.audio.queue import QueuedTrack

logger = logging.getLogger("szeckbot.audio.player")

_NON_SCROBBLABLE_PROVIDERS = frozenset({"radio", "tts", "soundboard", "quiz", "podcast"})
_UNKNOWN_ARTISTS = frozenset({"", "unknown", "unknown artist", "various artists"})


def _listenbrainz_pair_for_track(track: QueuedTrack) -> tuple[str, str] | None:
    meta = track.metadata
    if meta.is_live or meta.scrobble_eligible is False:
        return None
    if (meta.provider or "").strip().lower() in _NON_SCROBBLABLE_PROVIDERS:
        return None
    resolved = resolve_scrobble_metadata(title=meta.title or "", artist=meta.artist or "")
    if resolved is None:
        return None
    artist, title = resolved
    if not artist.strip() or not title.strip() or artist.strip().lower() in _UNKNOWN_ARTISTS:
        return None
    return artist.strip(), title.strip()


class ListenBrainzMixin:
    """Listener-aware ListenBrainz Now Playing updates and listens."""

    bot: Any
    guild_id: int
    current: QueuedTrack | None

    if TYPE_CHECKING:

        def _eligible_listener_ids(self) -> list[int]: ...

        def playback_position(self) -> float: ...

    async def _listenbrainz_enabled_for_user(self, user_id: int) -> bool:
        prefs_repo = getattr(self.bot, "user_prefs_repo", None)
        if prefs_repo is None or not hasattr(prefs_repo, "get_preferences"):
            return True
        prefs = await prefs_repo.get_preferences(user_id)
        return bool(getattr(prefs, "listenbrainz_enabled", True))

    async def _listenbrainz_account_for(self, user_id: int) -> Any:
        repo = getattr(self.bot, "listenbrainz_repo", None)
        if repo is None or not getattr(repo, "can_store", False):
            return None
        account = await repo.get_account(user_id)
        if account is None or getattr(account, "needs_relink", False):
            return None
        return account

    async def _send_listenbrainz_now_playing(self, track: QueuedTrack) -> None:
        """Submit Now Playing updates for undeafened linked listeners in voice."""
        client = getattr(self.bot, "listenbrainz_client", None)
        http_session = getattr(self.bot, "http_session", None)
        if client is None or http_session is None:
            return
        pair = _listenbrainz_pair_for_track(track)
        if pair is None:
            return
        artist, title = pair
        listeners = self._eligible_listener_ids()
        if not listeners:
            return
        meta = track.metadata
        for uid in listeners:
            try:
                if not await self._listenbrainz_enabled_for_user(uid):
                    continue
                account = await self._listenbrainz_account_for(uid)
                if account is None:
                    continue
                result = await client.submit_now_playing(
                    http_session,
                    token=account.token,
                    artist=artist,
                    track=title,
                    duration_seconds=meta.duration,
                    album=meta.album,
                )
                if not result.ok:
                    logger.debug(
                        "ListenBrainz Now Playing skipped for guild %s user %s: %s",
                        self.guild_id,
                        uid,
                        result.message,
                    )
            except Exception as exc:
                logger.debug(
                    "ListenBrainz Now Playing failed for guild %s user %s: %s",
                    self.guild_id,
                    uid,
                    type(exc).__name__,
                )

    async def _scrobble_listenbrainz_track(
        self, track: QueuedTrack, played_seconds: float, started_at_unix: int | None
    ) -> None:
        client = getattr(self.bot, "listenbrainz_client", None)
        http_session = getattr(self.bot, "http_session", None)
        if client is None or http_session is None:
            return
        meta = track.metadata
        if not is_scrobble_eligible(duration_seconds=meta.duration, played_seconds=played_seconds):
            return
        pair = _listenbrainz_pair_for_track(track)
        if pair is None:
            return
        artist, title = pair
        listeners = self._eligible_listener_ids()
        if not listeners:
            return
        for uid in listeners:
            try:
                if not await self._listenbrainz_enabled_for_user(uid):
                    continue
                account = await self._listenbrainz_account_for(uid)
                if account is None:
                    continue
                result = await client.submit_listen(
                    http_session,
                    token=account.token,
                    artist=artist,
                    track=title,
                    listened_at_unix=started_at_unix,
                    duration_seconds=meta.duration,
                    album=meta.album,
                )
                if not result.ok:
                    logger.debug(
                        "ListenBrainz listen failed for guild %s user %s: %s",
                        self.guild_id,
                        uid,
                        result.message,
                    )
            except Exception as exc:
                logger.debug(
                    "ListenBrainz listen failed for guild %s user %s: %s",
                    self.guild_id,
                    uid,
                    type(exc).__name__,
                )

    def _finalize_listenbrainz_track_locked(
        self, track: QueuedTrack, played_seconds: float, started_at_unix: int | None
    ) -> None:
        """Schedule one ListenBrainz listen submission if the track meets eligibility rules."""
        client = getattr(self.bot, "listenbrainz_client", None)
        repo = getattr(self.bot, "listenbrainz_repo", None)
        http_session = getattr(self.bot, "http_session", None)
        if (
            client is None
            or repo is None
            or http_session is None
            or not getattr(repo, "can_store", False)
        ):
            return
        if not is_scrobble_eligible(
            duration_seconds=track.metadata.duration, played_seconds=played_seconds
        ):
            return
        if _listenbrainz_pair_for_track(track) is None:
            return
        self.bot.track_task(
            self._scrobble_listenbrainz_track(track, played_seconds, started_at_unix),
            name=f"listenbrainz_scrobble:{self.guild_id}",
        )
