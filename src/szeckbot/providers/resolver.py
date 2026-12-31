"""Unified media resolver routing URLs, searches, radio, attachments, and metadata links."""

from __future__ import annotations

import hashlib
import logging
from typing import Any
from urllib.parse import urlparse

import aiohttp

from szeckbot.providers.direct_provider import (
    DirectStreamProvider,
    looks_like_direct_audio_url,
)
from szeckbot.providers.metadata_resolver import (
    MetadataCollection,
    MetadataQuery,
    MetadataResolver,
    is_metadata_only_url,
)
from szeckbot.providers.models import (
    BotCheckError,
    PlaylistResolution,
    ProviderError,
    TrackMetadata,
    TrackNotFoundError,
    TrackUnavailableError,
)
from szeckbot.providers.podcast_provider import (
    PodcastProvider,
    looks_like_podcast_feed_url,
)
from szeckbot.providers.radio_provider import RadioProvider
from szeckbot.providers.registry import ProviderRegistry
from szeckbot.providers.resilience import extraction_guild_id
from szeckbot.providers.ytdlp_provider import YtDlpProvider
from szeckbot.security.ssrf import SSRFError, sanitize_input_text, validate_http_url_async

logger = logging.getLogger(__name__)


def is_http_url(text: str) -> bool:
    stripped = text.strip()
    if " " in stripped:
        return False
    parsed = urlparse(stripped)
    return parsed.scheme.lower() in {"http", "https"} and bool(parsed.netloc)


class MediaResolver:
    """Routes user queries and URLs to the appropriate AudioProvider."""

    def __init__(
        self,
        *,
        ytdlp: YtDlpProvider,
        direct: DirectStreamProvider,
        metadata: MetadataResolver,
        http_session: aiohttp.ClientSession,
        radio: RadioProvider | None = None,
        podcast: PodcastProvider | None = None,
        registry: ProviderRegistry | None = None,
        lavalink: object | None = None,
        audio_backend: str = "ffmpeg",
        library_repo: Any = None,
        allowlisted_lan_hosts: tuple[str, ...] = (),
    ) -> None:
        self._ytdlp = ytdlp
        self._direct = direct
        self._metadata = metadata
        self._http = http_session
        self._radio = radio
        self._podcast = podcast or PodcastProvider(user_agent="Szeckbot")
        self._registry = registry or ProviderRegistry()
        self._lavalink = lavalink
        self._audio_backend = audio_backend
        self._library_repo = library_repo
        self._allowlisted_lan_hosts = tuple(allowlisted_lan_hosts)

    def _lavalink_ready(self) -> bool:
        return (
            self._lavalink is not None
            and self._audio_backend in {"lavalink", "auto"}
            and bool(getattr(self._lavalink, "available", False))
        )

    async def _try_lavalink_load(
        self,
        query: str,
        *,
        max_playlist_items: int = 100,
        default_source: str | None = None,
    ) -> TrackMetadata | PlaylistResolution | None:
        if not self._lavalink_ready() or self._lavalink is None:
            return None
        source = default_source or self._ytdlp.default_search_source or "youtube"
        try:
            load_fn = self._lavalink.load_tracks  # type: ignore[attr-defined]
            result = await load_fn(query, default_source=source)
        except Exception as exc:
            logger.debug("Lavalink load skipped for %r: %s", query[:80], exc)
            return None

        load_type = getattr(result, "load_type", "empty")
        tracks = list(getattr(result, "tracks", []) or [])
        if load_type == "playlist" and tracks:
            truncated = len(tracks) > max_playlist_items
            return PlaylistResolution(
                title=getattr(result, "playlist_name", None) or "Playlist",
                webpage_url=query,
                tracks=tracks[:max_playlist_items],
                truncated=truncated,
            )
        if load_type in {"track", "search"} and tracks:
            first = tracks[0]
            return first if isinstance(first, TrackMetadata) else None
        return None

    def _assert_source_allowed(
        self,
        provider_key: str,
        *,
        enabled_sources_csv: str = "",
        disabled_sources_csv: str = "",
    ) -> None:
        if not self._registry.is_source_allowed(
            provider_key,
            enabled_sources_csv=enabled_sources_csv,
            disabled_sources_csv=disabled_sources_csv,
        ):
            raise TrackUnavailableError(
                f"Source '{provider_key}' is disabled by server administrators."
            )

    async def resolve_query(
        self,
        query: str,
        *,
        max_playlist_items: int = 100,
        guild_id: int | None = None,
        enabled_sources_csv: str = "",
        disabled_sources_csv: str = "",
    ) -> TrackMetadata | PlaylistResolution:
        clean = sanitize_input_text(query, max_length=2048)
        if not clean:
            raise TrackNotFoundError("Please provide a song name or URL.")

        token = extraction_guild_id.set(guild_id) if guild_id is not None else None
        try:
            if clean.lower().startswith("radio:") and self._radio is not None:
                self._assert_source_allowed(
                    "radio",
                    enabled_sources_csv=enabled_sources_csv,
                    disabled_sources_csv=disabled_sources_csv,
                )
                station_q = clean.split(":", 1)[1].strip()
                station = self._radio.get_curated(station_q)
                if station is None:
                    matches = await self._radio.search_stations(self._http, station_q, limit=1)
                    if not matches:
                        raise TrackNotFoundError(f"No radio station matched '{station_q}'.")
                    station = matches[0]
                return await self._radio.station_to_track(self._http, station)

            if is_http_url(clean):
                validated = await validate_http_url_async(clean)
                matched_key = self._registry.match_url(validated)
                if matched_key != "ytdlp":
                    self._assert_source_allowed(
                        matched_key,
                        enabled_sources_csv=enabled_sources_csv,
                        disabled_sources_csv=disabled_sources_csv,
                    )

                if is_metadata_only_url(validated):
                    meta = await self._metadata.resolve(
                        self._http, validated, max_items=max_playlist_items
                    )
                    if isinstance(meta, MetadataCollection):
                        return await self._resolve_metadata_collection(
                            meta,
                            enabled_sources_csv=enabled_sources_csv,
                            disabled_sources_csv=disabled_sources_csv,
                        )
                    yt_allowed = self._registry.is_source_allowed(
                        "youtube",
                        enabled_sources_csv=enabled_sources_csv,
                        disabled_sources_csv=disabled_sources_csv,
                    )
                    sc_allowed = self._registry.is_source_allowed(
                        "soundcloud",
                        enabled_sources_csv=enabled_sources_csv,
                        disabled_sources_csv=disabled_sources_csv,
                    )
                    if not yt_allowed and not sc_allowed:
                        self._assert_source_allowed(
                            "youtube",
                            enabled_sources_csv=enabled_sources_csv,
                            disabled_sources_csv=disabled_sources_csv,
                        )
                    if sc_allowed and (
                        not yt_allowed or self._ytdlp.default_search_source == "soundcloud"
                    ):
                        try:
                            return await self._resolve_soundcloud_alternative(
                                title=meta.title,
                                artist=meta.artist,
                                target_duration=meta.duration,
                            )
                        except (TrackNotFoundError, TrackUnavailableError):
                            if not yt_allowed:
                                raise
                    best = await self._ytdlp.search_best_match(
                        title=meta.title,
                        artist=meta.artist,
                        target_duration=meta.duration,
                        fallback_to_soundcloud=sc_allowed,
                    )
                    try:
                        return await self._ytdlp.resolve_stream(best)
                    except BotCheckError:
                        if best.provider == "youtube" and sc_allowed:
                            return await self._resolve_soundcloud_alternative(
                                title=meta.title,
                                artist=meta.artist,
                                target_duration=meta.duration,
                            )
                        raise

                podcast_candidate = matched_key == "podcast" or (
                    matched_key == "ytdlp" and looks_like_podcast_feed_url(validated)
                )
                podcast_allowed = self._registry.is_source_allowed(
                    "podcast",
                    enabled_sources_csv=enabled_sources_csv,
                    disabled_sources_csv=disabled_sources_csv,
                )
                if podcast_candidate and podcast_allowed:
                    try:
                        podcast_resolution = await self._podcast.resolve_feed(
                            self._http,
                            validated,
                            max_items=min(max_playlist_items, 100),
                        )
                    except (ProviderError, SSRFError, ValueError) as exc:
                        if matched_key == "podcast":
                            if isinstance(exc, ProviderError):
                                raise
                            raise TrackUnavailableError(str(exc)) from exc
                        logger.debug("Podcast feed probe skipped for %r: %s", validated[:120], exc)
                    else:
                        return podcast_resolution

                if matched_key == "radio" and self._radio is not None:
                    return await self._radio.resolve_radio_url(self._http, validated)

                if looks_like_direct_audio_url(validated):
                    return await self._direct.resolve_direct_url(self._http, validated)

                if self._lavalink_ready():
                    ll_resolved = await self._try_lavalink_load(
                        validated, max_playlist_items=max_playlist_items
                    )
                    if isinstance(ll_resolved, TrackMetadata):
                        self._assert_source_allowed(
                            ll_resolved.provider,
                            enabled_sources_csv=enabled_sources_csv,
                            disabled_sources_csv=disabled_sources_csv,
                        )
                        return ll_resolved
                    if isinstance(ll_resolved, PlaylistResolution):
                        return ll_resolved

                try:
                    resolved = await self._ytdlp.resolve_url(
                        validated, max_playlist_items=max_playlist_items
                    )
                    if isinstance(resolved, TrackMetadata):
                        self._assert_source_allowed(
                            resolved.provider,
                            enabled_sources_csv=enabled_sources_csv,
                            disabled_sources_csv=disabled_sources_csv,
                        )
                    return resolved
                except TrackUnavailableError:
                    raise
                except Exception as ytdlp_exc:
                    try:
                        self._assert_source_allowed(
                            "direct",
                            enabled_sources_csv=enabled_sources_csv,
                            disabled_sources_csv=disabled_sources_csv,
                        )
                        return await self._direct.resolve_direct_url(self._http, validated)
                    except TrackUnavailableError:
                        raise
                    except Exception:
                        raise ytdlp_exc from None

            sc_allowed = self._registry.is_source_allowed(
                "soundcloud",
                enabled_sources_csv=enabled_sources_csv,
                disabled_sources_csv=disabled_sources_csv,
            )
            yt_allowed = self._registry.is_source_allowed(
                "youtube",
                enabled_sources_csv=enabled_sources_csv,
                disabled_sources_csv=disabled_sources_csv,
            )
            if not yt_allowed and not sc_allowed:
                self._assert_source_allowed(
                    "youtube",
                    enabled_sources_csv=enabled_sources_csv,
                    disabled_sources_csv=disabled_sources_csv,
                )
            if self._lavalink_ready():
                preferred_src = (
                    "soundcloud"
                    if (self._ytdlp.default_search_source == "soundcloud" and sc_allowed)
                    or (not yt_allowed and sc_allowed)
                    else "youtube"
                )
                ll_match = await self._try_lavalink_load(
                    clean,
                    max_playlist_items=max_playlist_items,
                    default_source=preferred_src,
                )
                if isinstance(ll_match, TrackMetadata):
                    return ll_match
            if self._ytdlp.default_search_source == "soundcloud" and sc_allowed:
                return await self._resolve_soundcloud_alternative(title=clean)
            if not yt_allowed and sc_allowed:
                return await self._resolve_soundcloud_alternative(title=clean)
            best = await self._ytdlp.search_best_match(
                title=clean, fallback_to_soundcloud=sc_allowed
            )
            try:
                return await self._ytdlp.resolve_stream(best)
            except BotCheckError:
                if best.provider == "youtube" and sc_allowed:
                    logger.info(
                        "YouTube bot check hit for '%s'; falling back to SoundCloud.",
                        best.title,
                    )
                    return await self._resolve_soundcloud_alternative(
                        title=best.title,
                        artist=best.artist,
                        target_duration=best.duration,
                    )
                raise
        finally:
            if token is not None:
                extraction_guild_id.reset(token)

    def _deferred_track_from_meta(self, item: MetadataQuery, index: int) -> TrackMetadata:
        item_url = item.source_url
        digest = hashlib.sha256(
            f"{item.source_provider}:{index}:{item.search_query}".encode()
        ).hexdigest()[:12]
        track_id = f"{item.source_provider}:{digest}"
        if "/track/" in item_url:
            tail = item_url.rsplit("/track/", 1)[-1].split("?")[0].strip("/")
            if tail:
                track_id = tail
        return TrackMetadata(
            track_id=track_id,
            title=item.title,
            artist=item.artist or "Unknown",
            webpage_url=item_url,
            provider=item.source_provider,
            duration=item.duration,
            thumbnail_url=item.thumbnail_url,
            needs_stream_refresh=True,
            search_query=item.search_query,
        )

    async def preview_metadata_link(
        self,
        url: str,
        *,
        max_items: int = 100,
    ) -> TrackMetadata | PlaylistResolution:
        """Fast metadata-only preview for UI/Search (no synchronous YouTube resolution)."""
        validated = await validate_http_url_async(url)
        res = await self._metadata.resolve(self._http, validated, max_items=max_items)
        if isinstance(res, MetadataCollection):
            tracks = [
                self._deferred_track_from_meta(item, idx) for idx, item in enumerate(res.tracks)
            ]
            if not tracks:
                raise TrackNotFoundError(f"No tracks found in '{res.title}'.")
            return PlaylistResolution(
                title=res.title,
                webpage_url=res.source_url,
                tracks=tracks,
                truncated=res.truncated,
            )
        return self._deferred_track_from_meta(res, 0)

    async def _resolve_metadata_collection(
        self,
        collection: MetadataCollection,
        *,
        enabled_sources_csv: str = "",
        disabled_sources_csv: str = "",
    ) -> PlaylistResolution:
        yt_allowed = self._registry.is_source_allowed(
            "youtube",
            enabled_sources_csv=enabled_sources_csv,
            disabled_sources_csv=disabled_sources_csv,
        )
        sc_allowed = self._registry.is_source_allowed(
            "soundcloud",
            enabled_sources_csv=enabled_sources_csv,
            disabled_sources_csv=disabled_sources_csv,
        )
        if not yt_allowed and not sc_allowed:
            self._assert_source_allowed(
                "youtube",
                enabled_sources_csv=enabled_sources_csv,
                disabled_sources_csv=disabled_sources_csv,
            )

        # Eagerly resolve only the first track so playback begins immediately; defer remaining tracks
        # so large playlists (up to 100 tracks) never trigger timeout on /play or /activity.
        first_resolved: TrackMetadata | None = None
        first_resolved_idx = -1
        last_exc: Exception | None = None
        for idx, item in enumerate(collection.tracks[:3]):
            try:
                if sc_allowed and (
                    not yt_allowed or self._ytdlp.default_search_source == "soundcloud"
                ):
                    resolved = await self._resolve_soundcloud_alternative(
                        title=item.title,
                        artist=item.artist,
                        target_duration=item.duration,
                    )
                else:
                    best = await self._ytdlp.search_best_match(
                        title=item.title,
                        artist=item.artist,
                        target_duration=item.duration,
                        fallback_to_soundcloud=sc_allowed,
                    )
                    try:
                        resolved = await self._ytdlp.resolve_stream(best)
                    except BotCheckError:
                        if best.provider == "youtube" and sc_allowed:
                            resolved = await self._resolve_soundcloud_alternative(
                                title=item.title,
                                artist=item.artist,
                                target_duration=item.duration,
                            )
                        else:
                            raise
                if item.thumbnail_url and not resolved.thumbnail_url:
                    resolved.thumbnail_url = item.thumbnail_url
                first_resolved = resolved
                first_resolved_idx = idx
                break
            except Exception as exc:
                last_exc = exc
                continue

        tracks: list[TrackMetadata] = []
        if first_resolved is not None:
            tracks.append(first_resolved)
            for idx, item in enumerate(collection.tracks):
                if idx != first_resolved_idx:
                    tracks.append(self._deferred_track_from_meta(item, idx))
        else:
            logger.debug(
                "Eager first-track resolution failed for collection '%s': %s; deferring tracks.",
                collection.title,
                last_exc,
            )
            tracks = [
                self._deferred_track_from_meta(item, idx)
                for idx, item in enumerate(collection.tracks)
            ]

        if not tracks:
            raise TrackNotFoundError(
                f"Could not match any playable tracks from '{collection.title}'."
            )
        return PlaylistResolution(
            title=collection.title,
            webpage_url=collection.source_url,
            tracks=tracks,
            truncated=collection.truncated,
        )

    async def search_tracks(
        self,
        query: str,
        *,
        limit: int = 5,
        source: str = "youtube",
        guild_id: int | None = None,
        enabled_sources_csv: str = "",
        disabled_sources_csv: str = "",
    ) -> list[TrackMetadata]:
        self._assert_source_allowed(
            source,
            enabled_sources_csv=enabled_sources_csv,
            disabled_sources_csv=disabled_sources_csv,
        )
        token = extraction_guild_id.set(guild_id) if guild_id is not None else None
        try:
            if source == "radio" and self._radio is not None:
                stations = await self._radio.search_stations(self._http, query, limit=limit)
                return [
                    await self._radio.station_to_track(self._http, st, probe_title=False)
                    for st in stations
                ]
            if self._lavalink_ready() and self._lavalink is not None:
                try:
                    res = await self._lavalink.load_tracks(query, default_source=source)  # type: ignore[attr-defined]
                    ll_tracks = list(getattr(res, "tracks", []) or [])
                    if ll_tracks:
                        return ll_tracks[:limit]
                except Exception as exc:
                    logger.debug("Lavalink search fallback to yt-dlp for %r: %s", query[:80], exc)
            return await self._ytdlp.search(query, limit=limit, source=source)
        finally:
            if token is not None:
                extraction_guild_id.reset(token)

    async def _resolve_soundcloud_alternative(
        self,
        *,
        title: str,
        artist: str = "",
        target_duration: int | None = None,
    ) -> TrackMetadata:
        from szeckbot.providers.ytdlp_provider import score_candidate_match

        query = f"{artist} - {title}".strip(" -") if artist and artist != "Unknown" else title
        candidates = await self._ytdlp.search(query, limit=5, source="soundcloud")
        if not candidates:
            raise TrackNotFoundError(f"No playable SoundCloud match found for '{query}'.")
        best = max(
            candidates,
            key=lambda c: score_candidate_match(title, artist, c, target_duration=target_duration),
        )
        return await self._ytdlp.resolve_stream(best)

    async def fallback_to_soundcloud(
        self,
        track: TrackMetadata,
        *,
        reason: str = "bot_check",
        guild_id: int | None = None,
        enabled_sources_csv: str = "",
        disabled_sources_csv: str = "",
    ) -> TrackMetadata:
        """Attempt SoundCloud playback fallback when YouTube rejects a cloud/server IP."""
        if not getattr(self._ytdlp, "yt_fallback_enabled", True):
            raise TrackUnavailableError("YouTube fallback to SoundCloud is disabled by config.")
        self._assert_source_allowed(
            "soundcloud",
            enabled_sources_csv=enabled_sources_csv,
            disabled_sources_csv=disabled_sources_csv,
        )
        token = extraction_guild_id.set(guild_id) if guild_id is not None else None
        try:
            alt = await self._resolve_soundcloud_alternative(
                title=track.title,
                artist=track.artist,
                target_duration=track.duration,
            )
            alt.fallback_from = "youtube"
            alt.fallback_reason = reason
            return alt
        finally:
            if token is not None:
                extraction_guild_id.reset(token)

    async def ensure_stream_ready(
        self,
        track: TrackMetadata,
        *,
        guild_id: int | None = None,
        force_ffmpeg: bool = False,
        enabled_sources_csv: str = "",
        disabled_sources_csv: str = "",
    ) -> TrackMetadata:
        if not force_ffmpeg and track.encoded_track and self._lavalink_ready():
            self._assert_source_allowed(
                track.provider,
                enabled_sources_csv=enabled_sources_csv,
                disabled_sources_csv=disabled_sources_csv,
            )
            return track
        if track.provider == "podcast":
            self._assert_source_allowed(
                "podcast",
                enabled_sources_csv=enabled_sources_csv,
                disabled_sources_csv=disabled_sources_csv,
            )
            if not track.stream_url:
                raise TrackUnavailableError(
                    "Podcast episode stream URL is missing. Re-queue it with `/podcast play`."
                )
            try:
                track.stream_url = await validate_http_url_async(track.stream_url)
            except SSRFError as exc:
                raise TrackUnavailableError(f"Podcast audio URL rejected: {exc}") from exc
            track.needs_stream_refresh = False
            return track
        if track.provider == "library" or track.webpage_url.startswith("library://"):
            self._assert_source_allowed(
                "library",
                enabled_sources_csv=enabled_sources_csv,
                disabled_sources_csv=disabled_sources_csv,
            )
            from szeckbot.providers.media_library import MediaLibraryError, resolve_library_stream

            try:
                return await resolve_library_stream(
                    track,
                    library_repo=self._library_repo,
                    allowlisted_lan_hosts=self._allowlisted_lan_hosts,
                )
            except (MediaLibraryError, SSRFError) as exc:
                raise TrackUnavailableError(f"Personal library track unavailable: {exc}") from exc
        if track.provider in {"direct", "attachment", "radio"} and track.stream_url:
            if track.provider == "radio" and self._radio is not None:
                icy_name, stream_title = await self._radio.probe_icy_metadata(
                    self._http, track.stream_url
                )
                if stream_title:
                    return TrackMetadata(
                        track_id=track.track_id,
                        title=stream_title,
                        artist=icy_name or track.artist,
                        webpage_url=track.webpage_url,
                        provider="radio",
                        duration=None,
                        thumbnail_url=track.thumbnail_url,
                        stream_url=track.stream_url,
                        is_live=True,
                        needs_stream_refresh=False,
                    )
            return track
        token = extraction_guild_id.set(guild_id) if guild_id is not None else None
        try:
            if track.search_query or is_metadata_only_url(track.webpage_url):
                yt_allowed = self._registry.is_source_allowed(
                    "youtube",
                    enabled_sources_csv=enabled_sources_csv,
                    disabled_sources_csv=disabled_sources_csv,
                )
                sc_allowed = self._registry.is_source_allowed(
                    "soundcloud",
                    enabled_sources_csv=enabled_sources_csv,
                    disabled_sources_csv=disabled_sources_csv,
                )
                allowed_list = tuple(
                    s for s, ok in (("youtube", yt_allowed), ("soundcloud", sc_allowed)) if ok
                )
                if not allowed_list:
                    raise TrackUnavailableError(
                        "Neither YouTube nor SoundCloud is enabled to play this metadata track."
                    )
                search_kwargs: dict[str, Any] = {
                    "title": track.title,
                    "artist": "" if track.artist == "Unknown" else track.artist,
                    "target_duration": track.duration,
                    "fallback_to_soundcloud": sc_allowed,
                }
                if allowed_list and len(allowed_list) < 2:
                    search_kwargs["allowed_sources"] = allowed_list
                best = await self._ytdlp.search_best_match(**search_kwargs)
                try:
                    resolved = await self._ytdlp.resolve_stream(best)
                except BotCheckError:
                    if best.provider == "youtube" and sc_allowed:
                        resolved = await self._resolve_soundcloud_alternative(
                            title=track.title,
                            artist="" if track.artist == "Unknown" else track.artist,
                            target_duration=track.duration,
                        )
                    else:
                        raise
                if track.thumbnail_url and not resolved.thumbnail_url:
                    resolved.thumbnail_url = track.thumbnail_url
                return resolved
            self._assert_source_allowed(
                track.provider,
                enabled_sources_csv=enabled_sources_csv,
                disabled_sources_csv=disabled_sources_csv,
            )
            return await self._ytdlp.resolve_stream(track)
        finally:
            if token is not None:
                extraction_guild_id.reset(token)

    async def get_related_tracks(
        self,
        track: TrackMetadata,
        *,
        exclude_urls: set[str],
        limit: int = 5,
        mode: str = "balanced",
        guild_id: int | None = None,
    ) -> list[TrackMetadata]:
        token = extraction_guild_id.set(guild_id) if guild_id is not None else None
        try:
            return await self._ytdlp.get_related(
                track, exclude_urls=exclude_urls, limit=limit, mode=mode
            )
        finally:
            if token is not None:
                extraction_guild_id.reset(token)
