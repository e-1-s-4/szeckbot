"""Offline tests for Podcast RSS/Atom provider, resume persistence, resolver routing, and cog."""

from __future__ import annotations

from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from helpers import FakeInteraction
from szeckbot.audio.player import GuildPlayer
from szeckbot.audio.queue import QueuedTrack
from szeckbot.db.models import GuildSettings
from szeckbot.db.repositories import PodcastRepository, UserPreferencesRepository
from szeckbot.providers.models import (
    PlaylistResolution,
    TrackMetadata,
    TrackNotFoundError,
    TrackUnavailableError,
)
from szeckbot.providers.podcast_provider import (
    PodcastProvider,
    looks_like_podcast_feed_url,
    parse_podcast_duration,
    parse_podcast_feed,
)

RSS_SAMPLE = b"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0" xmlns:itunes="http://www.itunes.com/dtds/podcast-1.0.dtd">
  <channel>
    <title>Test Show</title>
    <description>A test podcast</description>
    <itunes:image href="https://example.com/show.jpg"/>
    <item>
      <title>Episode One</title>
      <guid isPermaLink="false">ep-1</guid>
      <link>https://example.com/eps/1</link>
      <enclosure url="https://cdn.example.com/ep1.mp3" length="1000" type="audio/mpeg"/>
      <itunes:duration>1:02:03</itunes:duration>
      <pubDate>Mon, 01 Jan 2026</pubDate>
    </item>
    <item>
      <title>Episode Two</title>
      <guid>ep-2</guid>
      <enclosure url="https://cdn.example.com/ep2.mp3" type="audio/mpeg"/>
      <itunes:duration>320</itunes:duration>
    </item>
    <item>
      <title>No Audio Bonus</title>
      <guid>ep-3</guid>
    </item>
  </channel>
</rss>
"""

ATOM_SAMPLE = b"""<?xml version="1.0" encoding="utf-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <title>Atom Show</title>
  <entry>
    <id>tag:example.com,2026:1</id>
    <title>Atom Episode</title>
    <link rel="alternate" href="https://example.com/atom/1"/>
    <link rel="enclosure" href="https://cdn.example.com/atom1.mp3" type="audio/mpeg"/>
    <updated>2026-01-02T00:00:00Z</updated>
  </entry>
</feed>
"""


def test_parse_podcast_feed_rss_and_atom() -> None:
    feed = parse_podcast_feed(RSS_SAMPLE, "https://feeds.example.com/show.rss")
    assert feed.title == "Test Show"
    assert feed.image_url == "https://example.com/show.jpg"
    assert len(feed.episodes) == 2
    first = feed.episodes[0]
    assert first.title == "Episode One"
    assert first.guid == "ep-1"
    assert first.duration == 3723
    assert first.enclosure_url == "https://cdn.example.com/ep1.mp3"
    assert first.webpage_url == "https://example.com/eps/1"
    assert feed.episodes[1].duration == 320

    atom = parse_podcast_feed(ATOM_SAMPLE, "https://example.com/feed.atom")
    assert atom.title == "Atom Show"
    assert len(atom.episodes) == 1
    assert atom.episodes[0].title == "Atom Episode"
    assert atom.episodes[0].enclosure_url == "https://cdn.example.com/atom1.mp3"


def test_parse_podcast_feed_rejects_malformed_and_unsafe_xml() -> None:
    with pytest.raises(TrackNotFoundError):
        parse_podcast_feed(b"<html><body>not a feed</body></html>", "https://example.com/x")
    with pytest.raises(TrackNotFoundError):
        parse_podcast_feed(
            b'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY y "boom">]><rss></rss>',
            "https://example.com/x",
        )
    with pytest.raises(TrackNotFoundError):
        parse_podcast_feed(
            b"<rss><channel><title>Empty</title></channel></rss>", "https://example.com/x"
        )
    padded_doctype = b"<!--" + b"x" * 5000 + b'--><!DOCTYPE rss [<!ENTITY x "boom">]><rss></rss>'
    with pytest.raises(TrackNotFoundError):
        parse_podcast_feed(padded_doctype, "https://example.com/x")


def test_parse_podcast_duration_and_url_heuristics() -> None:
    assert parse_podcast_duration("90") == 90
    assert parse_podcast_duration("02:30") == 150
    assert parse_podcast_duration("01:02:03") == 3723
    assert parse_podcast_duration("bogus") is None
    assert parse_podcast_duration("-5") is None
    assert looks_like_podcast_feed_url("https://feeds.example.com/show.rss")
    assert looks_like_podcast_feed_url("https://example.com/feed")
    assert looks_like_podcast_feed_url("https://example.com/?format=rss")
    assert not looks_like_podcast_feed_url("https://example.com/podcast")
    assert not looks_like_podcast_feed_url("https://example.com/song.mp3")


async def test_provider_resolves_feed_and_validates_enclosure(monkeypatch) -> None:
    provider = PodcastProvider(user_agent="test")

    async def fake_fetch(*args, **kwargs):
        return 200, {"Content-Type": "application/rss+xml"}, RSS_SAMPLE

    monkeypatch.setattr("szeckbot.providers.podcast_provider.safe_fetch_bytes", fake_fetch)
    session = object()
    resolution = await provider.resolve_feed(
        session,
        "https://feeds.example.com/show.rss",
        max_items=10,  # type: ignore[arg-type]
    )
    assert isinstance(resolution, PlaylistResolution)
    assert resolution.title == "Test Show"
    assert [t.title for t in resolution.tracks] == ["Episode One", "Episode Two"]
    assert all(t.provider == "podcast" for t in resolution.tracks)
    assert resolution.tracks[0].podcast_feed_url == "https://feeds.example.com/show.rss"
    assert resolution.tracks[0].podcast_episode_guid == "ep-1"

    feed = await provider.fetch_feed(session, "https://feeds.example.com/show.rss")  # type: ignore[arg-type]
    track = await provider.episode_to_track(feed, feed.episodes[0])
    assert track.track_id.startswith("podcast:")
    assert track.stream_url == "https://cdn.example.com/ep1.mp3"
    assert track.duration == 3723

    bad = replace(feed.episodes[0], enclosure_url="http://127.0.0.1/secret.mp3")
    with pytest.raises(TrackUnavailableError):
        await provider.episode_to_track(feed, bad)


async def test_resolver_routes_feed_urls_to_podcast_and_respects_policy() -> None:
    from szeckbot.providers.resolver import MediaResolver

    playlist = PlaylistResolution(
        title="Show",
        webpage_url="https://example.com/show.rss",
        tracks=[
            TrackMetadata(
                track_id="podcast:1",
                title="Ep",
                artist="Show",
                webpage_url="https://example.com/show.rss",
                provider="podcast",
                stream_url="https://cdn.example.com/ep.mp3",
                needs_stream_refresh=False,
            )
        ],
    )
    podcast = SimpleNamespace(resolve_feed=AsyncMock(return_value=playlist))
    resolver = MediaResolver(
        ytdlp=MagicMock(),
        direct=MagicMock(),
        metadata=MagicMock(),
        http_session=MagicMock(),
        podcast=podcast,  # type: ignore[arg-type]
    )
    res = await resolver.resolve_query("https://example.com/show.rss")
    assert res is playlist
    podcast.resolve_feed.assert_awaited_once()

    podcast.resolve_feed = AsyncMock(return_value=playlist)
    with pytest.raises(TrackUnavailableError):
        await resolver.resolve_query("https://example.com/show.rss", enabled_sources_csv="youtube")


async def test_podcast_progress_repository_and_privacy(db_manager) -> None:
    repo = PodcastRepository(db_manager)
    await repo.save_progress(
        user_id=42,
        feed_url="https://example.com/feed.rss",
        episode_key="ep1",
        title="Episode One",
        position_seconds=123.5,
        duration=600,
    )
    rec = await repo.get_progress(42, "ep1")
    assert rec is not None and rec.position_seconds == 123.5 and rec.duration == 600
    listed = await repo.list_progress(42)
    assert [r.episode_key for r in listed] == ["ep1"]

    prefs = UserPreferencesRepository(db_manager)
    exported = await prefs.export_user_data(42)
    assert exported["podcast_progress"][0]["episode_key"] == "ep1"
    counts = await prefs.delete_user_data(42)
    assert counts["podcast_progress"] == 1
    assert await repo.get_progress(42, "ep1") is None

    await repo.save_progress(
        user_id=43,
        feed_url="https://example.com/feed.rss",
        episode_key="fin",
        title="Done",
        position_seconds=595.0,
        duration=600,
    )
    assert await repo.get_progress(43, "fin") is None
    await repo.save_progress(
        user_id=43,
        feed_url="https://example.com/feed.rss",
        episode_key="ep2",
        title="Two",
        position_seconds=10.0,
        duration=600,
    )
    assert await repo.clear_progress(user_id=43, feed_url="https://example.com/feed.rss") == 1


async def test_player_loads_and_records_podcast_progress() -> None:
    settings = GuildSettings(guild_id=7)
    repo = SimpleNamespace(
        get_progress=AsyncMock(
            return_value=SimpleNamespace(
                position_seconds=42.0,
                duration=600,
                episode_key="ep1",
                feed_url="https://example.com/f.rss",
            )
        ),
        save_progress=AsyncMock(),
    )
    captured: list[object] = []

    def track_task(coro, **kwargs):
        captured.append(coro)
        return MagicMock()

    bot = SimpleNamespace(
        settings_repo=SimpleNamespace(get_settings=AsyncMock(return_value=settings)),
        podcast_repo=repo,
        track_task=track_task,
        refresh_now_playing_panel=AsyncMock(),
        config=SimpleNamespace(audio_backend="ffmpeg", sponsorblock_enabled=False),
        metrics=None,
        orchestrator=None,
        user=SimpleNamespace(id=1),
    )
    player = GuildPlayer(bot, 7)  # type: ignore[arg-type]
    meta = TrackMetadata(
        track_id="podcast:1",
        title="Ep",
        artist="Show",
        webpage_url="https://example.com/f.rss",
        provider="podcast",
        duration=600,
        stream_url="https://cdn.example.com/ep.mp3",
        needs_stream_refresh=False,
        podcast_feed_url="https://example.com/f.rss",
        podcast_episode_guid="ep1",
    )
    queued = QueuedTrack(
        metadata=meta,
        requester_id=42,
        requester_name="U",
        request_channel_id=1,
    )
    player.ensure_voice_connected = AsyncMock(return_value=MagicMock())  # type: ignore[method-assign]
    player._start_track_locked = AsyncMock(return_value=True)  # type: ignore[method-assign]
    started, _positions = await player.enqueue_and_play([queued], MagicMock())  # type: ignore[arg-type]
    assert started is True
    assert queued.pending_resume_position == 42.0

    player.current = queued
    player.state = __import__("szeckbot.audio.state", fromlist=["PlayerState"]).PlayerState.PAUSED
    player._base_position = 55.0
    player._record_podcast_progress_locked()
    assert captured
    await captured[0]  # type: ignore[misc]
    repo.save_progress.assert_awaited_once()
    kwargs = repo.save_progress.await_args.kwargs
    assert kwargs["user_id"] == 42
    assert kwargs["episode_key"] == "ep1"
    assert kwargs["position_seconds"] == pytest.approx(55.0)


async def test_podcast_cog_play_episodes_progress_and_reset(db_manager) -> None:
    from szeckbot.cogs.podcast import PodcastCog
    from szeckbot.providers.podcast_provider import PodcastEpisode, PodcastFeed
    from test_playback_cog import _make_env

    bot, player, guild, ch, user = await _make_env(db_manager)
    feed = PodcastFeed(
        title="Test Show",
        webpage_url="https://example.com/show.rss",
        image_url=None,
        episodes=[
            PodcastEpisode(
                guid="ep1",
                title="Episode One",
                enclosure_url="https://cdn.example.com/1.mp3",
                webpage_url="https://example.com/1",
                duration=120,
            ),
            PodcastEpisode(
                guid="ep2",
                title="Episode Two",
                enclosure_url="https://cdn.example.com/2.mp3",
                webpage_url="https://example.com/2",
                duration=None,
            ),
        ],
    )
    provider = PodcastProvider(user_agent="test")
    meta = TrackMetadata(
        track_id=provider.episode_track_id(feed.webpage_url, feed.episodes[0]),
        title="Episode One",
        artist="Test Show",
        webpage_url="https://example.com/1",
        provider="podcast",
        duration=120,
        stream_url="https://cdn.example.com/1.mp3",
        needs_stream_refresh=False,
        podcast_feed_url=feed.webpage_url,
        podcast_episode_guid="ep1",
    )
    bot.podcast_provider = SimpleNamespace(  # type: ignore[attr-defined]
        fetch_feed=AsyncMock(return_value=feed),
        episode_to_track=AsyncMock(return_value=meta),
        episode_track_id=provider.episode_track_id,
    )
    bot.podcast_repo = PodcastRepository(db_manager)  # type: ignore[attr-defined]
    bot.http_session = object()  # type: ignore[attr-defined]
    bot.provider_registry = None  # type: ignore[attr-defined]
    await bot.podcast_repo.save_progress(
        user_id=user.id,
        feed_url=feed.webpage_url,
        episode_key="ep1",
        title="Episode One",
        position_seconds=30.0,
        duration=120,
    )
    cog = PodcastCog(bot)  # type: ignore[arg-type]

    eps_inter = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await cog.episodes_cmd.callback(cog, eps_inter, feed.webpage_url, 2)  # type: ignore[arg-type]
    assert eps_inter.response.deferred
    assert eps_inter.followup.sent
    assert "Episode One" in eps_inter.followup.sent[0]["embed"].description
    assert "--:--" in eps_inter.followup.sent[0]["embed"].description

    player.enqueue_and_play = AsyncMock(return_value=(True, []))  # type: ignore[method-assign]
    play_inter = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await cog.play_cmd.callback(cog, play_inter, feed.webpage_url, "1")  # type: ignore[arg-type]
    assert play_inter.response.deferred and play_inter.followup.sent
    assert "Episode One" in play_inter.followup.sent[0]["embed"].description
    assert "Resuming" in play_inter.followup.sent[0]["embed"].description

    bad_inter = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await cog.play_cmd.callback(cog, bad_inter, feed.webpage_url, "99")  # type: ignore[arg-type]
    assert "No episode matched" in bad_inter.followup.sent[0]["embed"].description

    progress_inter = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await cog.progress_cmd.callback(cog, progress_inter)  # type: ignore[arg-type]
    assert "Episode One" in progress_inter.response.sent[0]["embed"].description

    reset_inter = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await cog.reset_cmd.callback(cog, reset_inter, feed.webpage_url)  # type: ignore[arg-type]
    assert "1" in reset_inter.response.sent[0]["embed"].description
    assert await bot.podcast_repo.list_progress(user.id) == []
