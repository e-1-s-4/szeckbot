"""Listener-aware Last.fm Now Playing and scrobble hooks for :class:`GuildPlayer`."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

from szeckbot.providers.lastfm import is_scrobble_eligible, resolve_scrobble_metadata

if TYPE_CHECKING:
    from szeckbot.audio.queue import QueuedTrack

logger = logging.getLogger("szeckbot.audio.player")

_NON_SCROBBLABLE_PROVIDERS = frozenset({"radio", "tts", "soundboard", "quiz", "podcast"})


def _scrobble_pair_for_track(track: QueuedTrack) -> tuple[str, str] | None:
    meta = track.metadata
    if meta.is_live:
        return None
    if (meta.provider or "").strip().lower() in _NON_SCROBBLABLE_PROVIDERS:
        return None
    if meta.scrobble_eligible is False:
        return None
    return resolve_scrobble_metadata(title=meta.title or "", artist=meta.artist or "")


class LastFmMixin:
    """Listener-aware Last.fm Now Playing updates and scrobble finalization."""

    bot: Any
    guild_id: int
    current: QueuedTrack | None
    _lastfm_play_key: str | None
    _lastfm_started_unix: int | None
    _lastfm_scrobbled: bool

    if TYPE_CHECKING:

        def playback_position(self) -> float: ...

    def _eligible_listener_ids(self) -> list[int]:
        """Return human, undeafened members currently listening in the bot's voice channel."""
        vc = getattr(self, "get_voice_client", lambda: None)()
        if vc is None:
            guild = self.bot.get_guild(self.guild_id) if hasattr(self.bot, "get_guild") else None
            if guild is None:
                return []
            vc = getattr(guild, "voice_client", None)
        channel = getattr(vc, "channel", None) if vc is not None else None
        if channel is None:
            return []
        return self._filter_listening_members(getattr(channel, "members", ()))

    def _filter_listening_members(self, members: Any) -> list[int]:
        bot_user = getattr(self.bot, "user", None)
        bot_user_id = getattr(bot_user, "id", None)
        listeners: list[int] = []
        seen: set[int] = set()
        for member in members or ():
            if getattr(member, "bot", False):
                continue
            uid = int(getattr(member, "id", 0) or 0)
            if not uid or uid == bot_user_id or uid in seen:
                continue
            voice = getattr(member, "voice", None)
            if voice is not None and (
                getattr(voice, "self_deaf", False) or getattr(voice, "deaf", False)
            ):
                continue
            seen.add(uid)
            listeners.append(uid)
        return listeners

    async def _scrobble_enabled_for_user(self, user_id: int) -> bool:
        prefs_repo = getattr(self.bot, "user_prefs_repo", None)
        if prefs_repo is None or not hasattr(prefs_repo, "get_preferences"):
            return True
        prefs = await prefs_repo.get_preferences(user_id)
        return bool(getattr(prefs, "scrobble_enabled", True))

    async def _send_lastfm_now_playing(self, track: QueuedTrack) -> None:
        """Send Last.fm Now Playing updates to undeafened linked listeners in voice."""
        client = getattr(self.bot, "lastfm_client", None)
        repo = getattr(self.bot, "lastfm_repo", None)
        http_session = getattr(self.bot, "http_session", None)
        if (
            client is None
            or repo is None
            or http_session is None
            or not getattr(client, "configured", False)
        ):
            return
        pair = _scrobble_pair_for_track(track)
        if pair is None:
            return
        artist, title = pair
        listeners = self._eligible_listener_ids()
        if not listeners:
            return
        meta = track.metadata
        for uid in listeners:
            try:
                if not await self._scrobble_enabled_for_user(uid):
                    continue
                account = await repo.get_account(uid)
                if account is None or getattr(account, "needs_relink", False):
                    continue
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
                        "Last.fm Now Playing update skipped for guild %s user %s: %s",
                        self.guild_id,
                        uid,
                        result.message,
                    )
            except Exception as exc:
                logger.debug(
                    "Last.fm Now Playing update failed for guild %s user %s: %s",
                    self.guild_id,
                    uid,
                    type(exc).__name__,
                )

    async def _scrobble_lastfm_track(
        self, track: QueuedTrack, played_seconds: float, started_at_unix: int | None
    ) -> None:
        client = getattr(self.bot, "lastfm_client", None)
        repo = getattr(self.bot, "lastfm_repo", None)
        http_session = getattr(self.bot, "http_session", None)
        if (
            client is None
            or repo is None
            or http_session is None
            or not getattr(client, "configured", False)
        ):
            return
        meta = track.metadata
        if not is_scrobble_eligible(duration_seconds=meta.duration, played_seconds=played_seconds):
            return
        pair = _scrobble_pair_for_track(track)
        if pair is None:
            return
        artist, title = pair
        listeners = self._eligible_listener_ids()
        if not listeners:
            return
        for uid in listeners:
            try:
                if not await self._scrobble_enabled_for_user(uid):
                    continue
                account = await repo.get_account(uid)
                if account is None or getattr(account, "needs_relink", False):
                    continue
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
                        "Last.fm scrobble failed for guild %s user %s: %s",
                        self.guild_id,
                        uid,
                        result.message,
                    )
            except Exception as exc:
                logger.debug(
                    "Last.fm scrobble failed for guild %s user %s: %s",
                    self.guild_id,
                    uid,
                    type(exc).__name__,
                )

    def _finalize_lastfm_track_locked(self, played_seconds: float | None = None) -> None:
        """Schedule at most one Last.fm scrobble batch for the track that just left playback."""
        record_progress = getattr(self, "_record_podcast_progress_locked", None)
        if callable(record_progress):
            record_progress()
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
        finalize_lb = getattr(self, "_finalize_listenbrainz_track_locked", None)
        if callable(finalize_lb):
            finalize_lb(track, played, started_unix)
        if not is_scrobble_eligible(
            duration_seconds=track.metadata.duration, played_seconds=played
        ):
            return
        client = getattr(self.bot, "lastfm_client", None)
        repo = getattr(self.bot, "lastfm_repo", None)
        if client is None or repo is None or not getattr(client, "configured", False):
            return
        if _scrobble_pair_for_track(track) is None:
            return
        self.bot.track_task(
            self._scrobble_lastfm_track(track, played, started_unix),
            name=f"lastfm_scrobble:{self.guild_id}",
        )
