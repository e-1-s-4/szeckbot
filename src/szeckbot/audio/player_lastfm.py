"""Last.fm Now Playing and scrobble hooks for :class:`GuildPlayer`."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

from szeckbot.providers.lastfm import is_scrobble_eligible

if TYPE_CHECKING:
    from szeckbot.audio.queue import QueuedTrack

logger = logging.getLogger("szeckbot.audio.player")


class LastFmMixin:
    """Per-requester Last.fm Now Playing updates and scrobble finalization."""

    bot: Any
    guild_id: int
    current: QueuedTrack | None
    _lastfm_play_key: str | None
    _lastfm_started_unix: int | None
    _lastfm_scrobbled: bool

    if TYPE_CHECKING:

        def playback_position(self) -> float: ...

    async def _send_lastfm_now_playing(self, track: QueuedTrack) -> None:
        """Send a Last.fm Now Playing update for the requesting user's linked account."""
        client = getattr(self.bot, "lastfm_client", None)
        repo = getattr(self.bot, "lastfm_repo", None)
        if client is None or repo is None or not getattr(client, "configured", False):
            return
        meta = track.metadata
        artist = (meta.artist or "").strip()
        title = (meta.title or "").strip()
        if not title or not artist or artist.lower() == "unknown":
            return
        requester_id = int(track.requester_id or 0)
        bot_user = getattr(self.bot, "user", None)
        bot_user_id = getattr(bot_user, "id", None)
        if not requester_id or requester_id == bot_user_id:
            return
        try:
            account = await repo.get_account(requester_id)
            if account is None:
                return
            http_session = getattr(self.bot, "http_session", None)
            if http_session is None:
                return
            result = await client.update_now_playing(
                http_session,
                session_key=account.session_key,
                artist=artist,
                track=title,
                duration_seconds=meta.duration,
                album=meta.album,
            )
            if not result.ok:
                logger.debug(
                    "Last.fm Now Playing update skipped for guild %s: %s",
                    self.guild_id,
                    result.message,
                )
        except Exception as exc:
            logger.debug(
                "Last.fm Now Playing update failed for guild %s: %s",
                self.guild_id,
                type(exc).__name__,
            )

    async def _scrobble_lastfm_track(
        self, track: QueuedTrack, played_seconds: float, started_at_unix: int | None
    ) -> None:
        client = getattr(self.bot, "lastfm_client", None)
        repo = getattr(self.bot, "lastfm_repo", None)
        if client is None or repo is None or not getattr(client, "configured", False):
            return
        meta = track.metadata
        if not is_scrobble_eligible(duration_seconds=meta.duration, played_seconds=played_seconds):
            return
        artist = (meta.artist or "").strip()
        title = (meta.title or "").strip()
        if not title or not artist or artist.lower() == "unknown":
            return
        requester_id = int(track.requester_id or 0)
        bot_user = getattr(self.bot, "user", None)
        bot_user_id = getattr(bot_user, "id", None)
        if not requester_id or requester_id == bot_user_id:
            return
        try:
            account = await repo.get_account(requester_id)
            if account is None:
                return
            http_session = getattr(self.bot, "http_session", None)
            if http_session is None:
                return
            result = await client.scrobble(
                http_session,
                session_key=account.session_key,
                artist=artist,
                track=title,
                started_at_unix=started_at_unix,
                duration_seconds=meta.duration,
                album=meta.album,
            )
            if not result.ok:
                logger.debug(
                    "Last.fm scrobble failed for guild %s: %s",
                    self.guild_id,
                    result.message,
                )
        except Exception as exc:
            logger.debug(
                "Last.fm scrobble failed for guild %s: %s",
                self.guild_id,
                type(exc).__name__,
            )

    def _finalize_lastfm_track_locked(self, played_seconds: float | None = None) -> None:
        """Schedule at most one Last.fm scrobble for the track that just left playback."""
        track = self.current
        if track is None or self._lastfm_scrobbled:
            return
        play_key = track.metadata.track_id or track.metadata.webpage_url
        if self._lastfm_play_key != play_key:
            return
        played = self.playback_position() if played_seconds is None else max(0.0, played_seconds)
        started_unix = self._lastfm_started_unix
        self._lastfm_scrobbled = True
        self._lastfm_play_key = None
        self._lastfm_started_unix = None
        if not is_scrobble_eligible(
            duration_seconds=track.metadata.duration, played_seconds=played
        ):
            return
        self.bot.track_task(
            self._scrobble_lastfm_track(track, played, started_unix),
            name=f"lastfm_scrobble:{self.guild_id}",
        )
