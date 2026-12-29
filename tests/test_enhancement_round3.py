"""Regression tests for Round 3 bug fixes and quality enhancements."""

from __future__ import annotations

import json
import os
import random
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from szeckbot.audio.disk_cache import DiskAudioCache
from szeckbot.audio.queue import GuildQueue, LoopMode, QueuedTrack
from szeckbot.db.models import GuildSettings
from szeckbot.providers.autoplay_ranker import choose_autoplay_candidate, rank_autoplay_candidates
from szeckbot.providers.lyrics import LrclibClient, _clean_search_title, parse_lrc_lines
from szeckbot.providers.metadata_resolver import (
    MetadataCollection,
    MetadataQuery,
    MetadataResolver,
    is_metadata_only_url,
)
from szeckbot.providers.models import (
    PlaylistResolution,
    TrackMetadata,
    TrackUnavailableError,
)
from szeckbot.providers.resolver import MediaResolver
from szeckbot.providers.sponsorblock import extract_youtube_video_id
from szeckbot.providers.ytdlp_provider import YtDlpProvider, score_candidate_match
from szeckbot.ui.embeds import build_queue_embed


def _meta(
    title: str,
    artist: str = "Artist",
    *,
    url: str | None = None,
    track_id: str = "",
    duration: int | None = 180,
    provider: str = "youtube",
    is_live: bool = False,
) -> TrackMetadata:
    return TrackMetadata(
        track_id=track_id,
        title=title,
        artist=artist,
        duration=duration,
        webpage_url=url or f"https://example.com/{title.lower().replace(' ', '-')}",
        provider=provider,
        is_live=is_live,
    )


def _queued(
    title: str,
    artist: str = "Artist",
    *,
    uid: int = 1,
    uname: str = "Alice",
    duration: int | None = 180,
    upvotes: set[int] | None = None,
) -> QueuedTrack:
    return QueuedTrack(
        metadata=_meta(title, artist, duration=duration),
        requester_id=uid,
        requester_name=uname,
        request_channel_id=100,
        upvotes=set(upvotes or ()),
    )


def test_disk_cache_cleans_checksums_on_prune_remove_and_clear(tmp_path: Path) -> None:
    cache = DiskAudioCache(tmp_path / "cache", max_bytes=120, ttl_seconds=60.0)
    p1 = cache.put_bytes("k1", b"a" * 50)
    p2 = cache.put_bytes("k2", b"b" * 50)
    assert p1 is not None and p2 is not None

    # Force p1 to expire via mtime, then prune.
    old = time.time() - 120.0
    os.utime(p1, (old, old))
    assert cache.prune() == 1
    meta = json.loads((cache.root / ".cache_meta.json").read_text(encoding="utf-8"))
    assert p1.name not in meta["checksums"]
    assert p2.name in meta["checksums"]

    # Overwriting k2 with a slightly larger payload should stay under cap cleanly.
    p2_new = cache.put_bytes("k2", b"c" * 100)
    assert p2_new is not None
    assert cache.get("k2") is not None

    # Explicit remove cleans metadata.
    assert cache.remove("k2") is True
    meta = json.loads((cache.root / ".cache_meta.json").read_text(encoding="utf-8"))
    assert p2.name not in meta["checksums"]
    assert p2.name not in meta["counts"]

    # Clear removes files and resets persisted metadata.
    cache.put_bytes("k3", b"d" * 40)
    assert cache.clear() == 1
    meta = json.loads((cache.root / ".cache_meta.json").read_text(encoding="utf-8"))
    assert meta == {"counts": {}, "checksums": {}}


def test_disk_cache_overwrite_does_not_evict_healthy_neighbor(tmp_path: Path) -> None:
    cache = DiskAudioCache(tmp_path / "cache", max_bytes=100)
    assert cache.put_bytes("a", b"a" * 45) is not None
    assert cache.put_bytes("b", b"b" * 45) is not None
    # Updating "a" in place (45 -> 48) yields total 93 <= 100, so "b" stays cached.
    assert cache.put_bytes("a", b"x" * 48) is not None
    assert cache.get("b") is not None
    assert cache.get("a") is not None


def test_queue_sort_and_moveuser_skip_noop_undo_and_tiebreak() -> None:
    q = GuildQueue()
    q.add(_queued("Beta", "Artist B", uid=1, uname="Alice", duration=120))
    q.add(_queued("Alpha", "Artist A", uid=2, uname="Bob", duration=120))

    assert q.sort_by("duration") == 2
    assert [t.metadata.title for t in q.items] == ["Alpha", "Beta"]
    assert q.can_undo is True
    assert q.undo() == ("sort (duration)", 2)

    # Already sorted by artist -> must not push a redundant undo snapshot.
    q.clear()
    q.undo()  # restore original [Beta, Alpha]
    q.sort_by("artist")
    assert q.can_undo is True
    q.undo()
    q.add(_queued("Gamma", "Artist C", uid=3, uname="Cara"))
    q.sort_by("artist")
    first_undo = q.last_undo_label
    q.sort_by("artist")
    assert q.last_undo_label == first_undo

    # move_user_tracks already at top should not push undo.
    q.clear()
    q.add(_queued("First", uid=9, uname="Zed"))
    q.add(_queued("Second", uid=1, uname="Alice"))
    assert q.move_user_tracks(9, to_top=True) == 1
    assert q.last_undo_label != "moveuser (1 top)"


def test_sponsorblock_extract_youtube_video_id_rejects_lookalike_hosts() -> None:
    assert extract_youtube_video_id("https://notyoutube.com/watch?v=dQw4w9WgXcQ") is None
    assert extract_youtube_video_id("https://evil-youtu.be.example.com/dQw4w9WgXcQ") is None
    assert extract_youtube_video_id("https://youtu.be/dQw4w9WgXcQ") == "dQw4w9WgXcQ"
    assert extract_youtube_video_id("https://www.youtube.com/live/dQw4w9WgXcQ") == "dQw4w9WgXcQ"
    assert (
        extract_youtube_video_id("https://www.youtube-nocookie.com/embed/dQw4w9WgXcQ")
        == "dQw4w9WgXcQ"
    )


def test_metadata_resolver_rejects_fake_amazon_host() -> None:
    assert is_metadata_only_url("https://music.amazon.evil.com/tracks/123") is None
    assert is_metadata_only_url("https://music.amazon.com/tracks/123") == "amazon_music"
    assert is_metadata_only_url("https://music.amazon.co.uk/albums/123") == "amazon_music"


async def test_metadata_resolver_strips_platform_suffix_and_splits_artist() -> None:
    resolver = MetadataResolver(user_agent="szeckbot-test")
    html_body = (
        b'<html><head><meta property="og:title" content="Digital Love by Daft Punk | Qobuz" />'
        b'<meta property="og:description" content="Discovery" /></head></html>'
    )
    with patch(
        "szeckbot.providers.metadata_resolver.safe_fetch_bytes",
        new=AsyncMock(return_value=(200, {}, html_body)),
    ):
        res = await resolver.resolve(MagicMock(), "https://open.qobuz.com/track/12345")
    assert isinstance(res, MetadataQuery)
    assert res.title == "Digital Love"
    assert res.artist == "Daft Punk"


async def test_metadata_resolver_deezer_mid_page_truncation_flag() -> None:
    resolver = MetadataResolver(user_agent="szeckbot-test")
    payload = {
        "title": "Short Playlist",
        "tracks": {
            "data": [
                {
                    "title": "T1",
                    "artist": {"name": "A1"},
                    "duration": 100,
                    "link": "https://deezer.com/track/1",
                },
                {
                    "title": "T2",
                    "artist": {"name": "A2"},
                    "duration": 110,
                    "link": "https://deezer.com/track/2",
                },
                {
                    "title": "T3",
                    "artist": {"name": "A3"},
                    "duration": 120,
                    "link": "https://deezer.com/track/3",
                },
            ]
        },
    }
    with patch(
        "szeckbot.providers.metadata_resolver.safe_fetch_json",
        new=AsyncMock(return_value=(200, payload)),
    ):
        res = await resolver.resolve(
            MagicMock(), "https://www.deezer.com/playlist/999", max_items=2
        )
    assert isinstance(res, MetadataCollection)
    assert len(res.tracks) == 2
    assert res.truncated is True


def test_lyrics_parse_offset_and_clean_title() -> None:
    lrc = "[offset:+1500]\n[00:05.00]First line\n[00:10.00]Second line"
    lines = parse_lrc_lines(lrc)
    assert len(lines) == 2
    assert lines[0].timestamp_seconds == pytest.approx(3.5)
    assert lines[1].timestamp_seconds == pytest.approx(8.5)
    assert _clean_search_title("Song Name (feat. Someone) - Official Audio") == "Song Name"
    assert _clean_search_title("Track ft. Guest [Lyric Video]") == "Track"


async def test_lyrics_search_prefers_matching_title_and_artist_over_unrelated_synced() -> None:
    client = LrclibClient(user_agent="szeckbot-test")
    payload = [
        {
            "trackName": "Completely Unrelated",
            "artistName": "Other Person",
            "duration": 200,
            "syncedLyrics": "[00:01.00]Wrong song",
        },
        {
            "trackName": "Target Song",
            "artistName": "Exact Artist",
            "duration": 195,
            "plainLyrics": "Right lyrics here",
        },
    ]
    with patch.object(
        client,
        "_request_json_with_backoff",
        new=AsyncMock(return_value=(200, payload)),
    ):
        res = await client.get_lyrics(
            MagicMock(), query="Target Song", artist="Exact Artist", duration=200
        )
    assert res is not None
    assert res.track_name == "Target Song"


def test_autoplay_ranker_chill_mode_and_margin_guard() -> None:
    cands = [
        _meta("Summer Jam (Bass Boosted)", "Artist A", url="https://ex/1"),
        _meta("Summer Rain (Acoustic)", "Artist B", url="https://ex/2"),
    ]
    ranked = rank_autoplay_candidates(cands, mode="chill")
    assert ranked[0].title == "Summer Rain (Acoustic)"

    # Margin guard prevents picking a heavily penalized recent artist when a fresh track exists.
    pool = [
        _meta("Fresh Track", "Fresh Artist", url="https://ex/fresh"),
        _meta("Repeat Artist 1", "Just Played", url="https://ex/r1"),
        _meta("Repeat Artist 2", "Just Played", url="https://ex/r2"),
    ]
    rng = random.Random(42)
    for _ in range(25):
        picked = choose_autoplay_candidate(
            pool,
            mode="balanced",
            recent_artists=["Just Played"],
            top_k=3,
            rng=rng,
        )
        assert picked is not None
        assert picked.artist == "Fresh Artist"


async def test_ytdlp_get_related_handles_empty_track_id_and_prioritizes_chill() -> None:
    provider = YtDlpProvider(max_concurrent=2, yt_fallback=False)
    seed = _meta("Midnight", "Artist Seed", track_id="abc12345678", provider="youtube")
    mix_track = _meta("Generic Mix Track", "Mix Artist", url="https://ex/mix", track_id="")
    chill_track = _meta("Chill Acoustic Song", "Soft Artist", url="https://ex/chill", track_id="")

    with (
        patch.object(
            provider,
            "resolve_url",
            new=AsyncMock(
                return_value=PlaylistResolution(
                    title="Mix", webpage_url="https://youtube.com/mix", tracks=[mix_track]
                )
            ),
        ),
        patch.object(provider, "search", new=AsyncMock(return_value=[chill_track])),
    ):
        results = await provider.get_related(seed, exclude_urls=set(), limit=2, mode="chill")
    assert [t.title for t in results] == ["Chill Acoustic Song", "Generic Mix Track"]


async def test_ytdlp_resolve_stream_fails_fast_on_private_video() -> None:
    provider = YtDlpProvider(max_concurrent=2, yt_fallback=True)
    track = _meta(
        "Private",
        "Artist",
        url="https://www.youtube.com/watch?v=dQw4w9WgXcQ",
        provider="youtube",
    )
    mock_extract = AsyncMock(side_effect=RuntimeError("ERROR: Private video"))
    with (
        patch.object(provider, "_run_extract", new=mock_extract),
        pytest.raises(TrackUnavailableError),
    ):
        await provider.resolve_stream(track)
    assert mock_extract.await_count == 1


def test_score_candidate_match_penalizes_unrequested_remix_and_sped_up() -> None:
    orig = _meta("Blinding Lights", "The Weeknd", duration=200)
    remix = _meta("Blinding Lights (Sped Up Remix)", "Random", duration=160)
    assert score_candidate_match("Blinding Lights", "The Weeknd", orig, target_duration=200) > (
        score_candidate_match("Blinding Lights", "The Weeknd", remix, target_duration=200)
    )


async def test_resolver_falls_back_to_youtube_when_preferred_soundcloud_misses() -> None:
    ytdlp = MagicMock()
    ytdlp.default_search_source = "soundcloud"
    yt_track = _meta("Found on YT", "Artist", url="https://www.youtube.com/watch?v=dQw4w9WgXcQ")
    ytdlp.search_best_match = AsyncMock(return_value=yt_track)
    ytdlp.resolve_stream = AsyncMock(return_value=yt_track)

    metadata = MagicMock()
    metadata.resolve = AsyncMock(
        return_value=MetadataQuery(
            title="Song",
            artist="Artist",
            source_provider="spotify",
            source_url="https://open.spotify.com/track/123",
            duration=180,
        )
    )
    resolver = MediaResolver(
        ytdlp=ytdlp,
        direct=MagicMock(),
        metadata=metadata,
        http_session=MagicMock(),
    )
    with patch.object(
        resolver,
        "_resolve_soundcloud_alternative",
        new=AsyncMock(side_effect=TrackUnavailableError("Not on SC")),
    ):
        res = await resolver.resolve_query("https://open.spotify.com/track/123")
    assert isinstance(res, TrackMetadata)
    assert res.title == "Found on YT"


def test_queue_embed_displays_upvote_badge_and_total_wait() -> None:
    q = GuildQueue()
    q.add(_queued("Voted Song", duration=120, upvotes={1, 2, 3}))
    fake_player = SimpleNamespace(
        queue=q,
        current=_queued("Now Playing", duration=100),
        playback_position=lambda: 40.0,
        loop_mode=LoopMode.OFF,
        autoplay=False,
    )
    embed, page, total_pages = build_queue_embed(fake_player, GuildSettings(guild_id=1))  # type: ignore[arg-type]
    assert page == 1 and total_pages == 1
    assert embed.description is not None
    assert "▲3" in embed.description
    # 60s remaining on current + 120s queued = 180s (3:00) total
    assert "3:00" in embed.description
    assert "total" in embed.description
