"""Tests for expanded audio sources, ProviderRegistry, RadioProvider, Deezer/Tidal metadata, and source filtering."""

from __future__ import annotations

from typing import Any

import pytest

from szeckbot.providers.direct_provider import DirectStreamProvider
from szeckbot.providers.metadata_resolver import (
    MetadataCollection,
    MetadataResolver,
    is_metadata_only_url,
)
from szeckbot.providers.models import (
    PlaylistResolution,
    TrackMetadata,
    TrackNotFoundError,
    TrackUnavailableError,
)
from szeckbot.providers.radio_provider import RadioProvider, parse_icy_stream_title
from szeckbot.providers.registry import ProviderRegistry
from szeckbot.providers.resilience import BreakerRegistry
from szeckbot.providers.resolver import MediaResolver
from szeckbot.providers.ytdlp_provider import (
    YtDlpProvider,
    _detect_provider,
    _is_playlist_url,
)


def test_provider_registry_classification_and_guild_filtering() -> None:
    breakers = BreakerRegistry()
    reg = ProviderRegistry(breakers=breakers)

    assert reg.match_url("https://www.mixcloud.com/dj/sunset-mix/") == "mixcloud"
    assert reg.match_url("https://vimeo.com/12345678") == "vimeo"
    assert reg.match_url("https://www.twitch.tv/monstercat") == "twitch"
    assert reg.match_url("https://www.deezer.com/track/3135556") == "deezer"
    assert reg.match_url("https://listen.tidal.com/track/11223344") == "tidal"
    assert reg.match_url("https://ice1.somafm.com/groovesalad-128-mp3") == "radio"
    assert reg.match_url("https://cdn.example.com/audio.mp3") == "direct"

    assert reg.is_source_allowed("mixcloud", disabled_sources_csv="mixcloud,vimeo") is False
    assert reg.is_source_allowed("soundcloud", disabled_sources_csv="mixcloud,vimeo") is True
    assert reg.is_source_allowed("radio", enabled_sources_csv="youtube,radio") is True
    assert reg.is_source_allowed("soundcloud", enabled_sources_csv="youtube,radio") is False

    # Verify breaker snapshot surface
    breakers.get("radio").record_failure()
    snap = {row["key"]: row for row in reg.health_snapshot()}
    assert snap["radio"]["browserPlayable"] is True
    assert snap["youtube"]["browserPlayable"] is False


def test_ytdlp_provider_detects_mixcloud_vimeo_twitch() -> None:
    assert _detect_provider("https://www.mixcloud.com/artist/mix/") == "mixcloud"
    assert _detect_provider("https://vimeo.com/123456") == "vimeo"
    assert _detect_provider("https://www.twitch.tv/videos/987654") == "twitch"
    assert _is_playlist_url("https://www.mixcloud.com/artist/playlists/chill/") is True


def test_icy_metadata_parsing_and_curated_radio() -> None:
    raw = b"StreamTitle='Boards of Canada - Roygbiv';StreamUrl='';\x00\x00"
    assert parse_icy_stream_title(raw) == "Boards of Canada - Roygbiv"
    assert parse_icy_stream_title(b"\x00\x00") is None

    radio = RadioProvider(user_agent="Szeckbot/2.0.0")
    assert radio.get_curated("lofi") is not None
    assert radio.get_curated("synthwave") is not None


async def test_deezer_and_tidal_metadata_resolvers(monkeypatch: pytest.MonkeyPatch) -> None:
    assert is_metadata_only_url("https://www.deezer.com/track/3135556") == "deezer"
    assert is_metadata_only_url("https://listen.tidal.com/track/998877") == "tidal"

    async def fake_json(session: Any, url: str, **kwargs: Any) -> tuple[int, dict[str, Any]]:
        if "api.deezer.com/track/3135556" in url:
            return 200, {
                "title": "Harder, Better, Faster, Stronger",
                "duration": 224,
                "artist": {"name": "Daft Punk"},
            }
        if "api.deezer.com/album/302127" in url:
            return 200, {
                "title": "Discovery",
                "tracks": {
                    "data": [
                        {
                            "title": "One More Time",
                            "duration": 320,
                            "artist": {"name": "Daft Punk"},
                        },
                        {"title": "Aerodynamic", "duration": 212, "artist": {"name": "Daft Punk"}},
                    ]
                },
            }
        return 404, {}

    async def fake_bytes(
        session: Any, url: str, **kwargs: Any
    ) -> tuple[int, dict[str, str], bytes]:
        if "tidal.com" in url and "gated" not in url:
            return (
                200,
                {},
                b'<meta property="og:title" content="Digital Love by Daft Punk">'
                b'<meta property="music:duration" content="298">',
            )
        return 403, {}, b""

    monkeypatch.setattr("szeckbot.providers.metadata_resolver.safe_fetch_json", fake_json)
    monkeypatch.setattr("szeckbot.providers.metadata_resolver.safe_fetch_bytes", fake_bytes)

    resolver = MetadataResolver(user_agent="Szeckbot/2.0.0")
    dz_track = await resolver.resolve(None, "https://www.deezer.com/track/3135556")  # type: ignore[arg-type]
    assert dz_track.search_query == "Daft Punk - Harder, Better, Faster, Stronger"
    assert dz_track.duration_seconds == 224

    dz_album = await resolver.resolve(None, "https://www.deezer.com/album/302127")  # type: ignore[arg-type]
    assert isinstance(dz_album, MetadataCollection)
    assert dz_album.title == "Discovery"
    assert [t.title for t in dz_album.tracks] == ["One More Time", "Aerodynamic"]

    tidal_track = await resolver.resolve(None, "https://listen.tidal.com/track/998877")  # type: ignore[arg-type]
    assert tidal_track.title == "Digital Love"
    assert tidal_track.artist == "Daft Punk"

    with pytest.raises(TrackNotFoundError, match="Tidal"):
        await resolver.resolve(None, "https://listen.tidal.com/gated/123")  # type: ignore[arg-type]

    with pytest.raises(TrackNotFoundError, match="Deezer playlist"):
        await resolver.resolve(None, "https://www.deezer.com/playlist/999999999")  # type: ignore[arg-type]


async def test_media_resolver_radio_routing_and_guild_source_blocking(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def fake_validate(url: str) -> str:
        return url

    monkeypatch.setattr("szeckbot.providers.resolver.validate_http_url_async", fake_validate)
    monkeypatch.setattr("szeckbot.providers.radio_provider.validate_http_url_async", fake_validate)

    radio = RadioProvider(user_agent="Szeckbot/2.0.0")

    async def fake_probe(session: Any, stream_url: str) -> tuple[str | None, str | None]:
        return "SomaFM", "Groove Salad — Live Ambient"

    monkeypatch.setattr(radio, "probe_icy_metadata", fake_probe)

    ytdlp = YtDlpProvider()

    async def fake_search_best(
        *, title: str, artist: str = "", target_duration: int | None = None
    ) -> TrackMetadata:
        return TrackMetadata(
            track_id=title,
            title=title,
            artist=artist or "Artist",
            webpage_url=f"https://www.youtube.com/watch?v={title.replace(' ', '')}",
            provider="youtube",
            duration=target_duration or 200,
            stream_url="https://stream.example.com/audio.webm",
            needs_stream_refresh=False,
        )

    async def fake_resolve_stream(track: TrackMetadata) -> TrackMetadata:
        return track

    monkeypatch.setattr(ytdlp, "search_best_match", fake_search_best)
    monkeypatch.setattr(ytdlp, "resolve_stream", fake_resolve_stream)

    registry = ProviderRegistry()
    media = MediaResolver(
        ytdlp=ytdlp,
        direct=DirectStreamProvider(user_agent="Szeckbot/2.0.0"),
        metadata=MetadataResolver(user_agent="Szeckbot/2.0.0"),
        http_session=None,  # type: ignore[arg-type]
        radio=radio,
        registry=registry,
    )

    # Curated radio routing works via `radio:lofi`
    rad_meta = await media.resolve_query("radio:lofi", guild_id=1)
    assert isinstance(rad_meta, TrackMetadata)
    assert rad_meta.provider == "radio"
    assert rad_meta.is_live is True
    assert "Groove Salad" in rad_meta.title

    # Source allow/deny enforcement blocks disabled sources cleanly
    with pytest.raises(TrackUnavailableError, match="disabled by server administrators"):
        await media.resolve_query(
            "radio:lofi",
            guild_id=1,
            disabled_sources_csv="radio",
        )

    with pytest.raises(TrackUnavailableError, match="disabled by server administrators"):
        await media.search_tracks(
            "sunset",
            source="soundcloud",
            guild_id=1,
            enabled_sources_csv="youtube,radio",
        )

    # Ensure PlaylistResolution still supported cleanly via mixed metadata collection
    assert isinstance(
        PlaylistResolution(title="Mix", webpage_url="https://example.com", tracks=[rad_meta]),
        PlaylistResolution,
    )
