"""Tests for metadata-only provider resolution (Qobuz, JioSaavn, YouTube Music)."""

from __future__ import annotations

import pytest


async def test_metadata_resolver_qobuz_jiosaavn_and_youtube_music(
    monkeypatch,
) -> None:

    from szeckbot.providers.metadata_resolver import MetadataResolver, is_metadata_only_url
    from szeckbot.providers.models import TrackNotFoundError
    from szeckbot.providers.registry import ProviderRegistry

    html = (
        '<meta property="og:title" content="Song by Artist">'
        '<meta property="og:description" content="Song by Artist · 2024">'
        '<meta property="og:image" content="https://cdn.example.com/art.jpg">'
        '<meta property="music:duration" content="123">'
    ).encode()

    async def _fetch(session, url, **kwargs):
        return 200, {}, html

    monkeypatch.setattr("szeckbot.providers.metadata_resolver.safe_fetch_bytes", _fetch)
    resolver = MetadataResolver(user_agent="Szeckbot/test")
    for url, provider in (
        ("https://play.qobuz.com/album/abc", "qobuz"),
        ("https://open.qobuz.com/track/abc", "qobuz"),
        ("https://www.jiosaavn.com/song/abc", "jiosaavn"),
    ):
        assert is_metadata_only_url(url) == provider
        query = await resolver.resolve(object(), url)  # type: ignore[arg-type]
        assert query.source_provider == provider
        assert query.title == "Song" and query.artist == "Artist"
        assert query.duration == 123 and query.thumbnail_url == "https://cdn.example.com/art.jpg"

    registry = ProviderRegistry()
    assert registry.match_url("https://play.qobuz.com/album/1") == "qobuz"
    assert registry.match_url("https://www.jiosaavn.com/song/1") == "jiosaavn"
    assert registry.match_url("https://music.youtube.com/watch?v=abc") == "youtube"
    assert registry.match_url("https://youtu.be/abc") == "youtube"

    async def _fail(session, url, **kwargs):
        return 200, {}, b"<html>no meta</html>"

    monkeypatch.setattr("szeckbot.providers.metadata_resolver.safe_fetch_bytes", _fail)
    with pytest.raises(TrackNotFoundError, match="Qobuz"):
        await resolver.resolve(object(), "https://play.qobuz.com/album/missing")  # type: ignore[arg-type]
    with pytest.raises(TrackNotFoundError, match="JioSaavn"):
        await resolver.resolve(object(), "https://www.jiosaavn.com/song/missing")  # type: ignore[arg-type]
