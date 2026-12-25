"""Offline tests covering Phase 3 & Phase 4 overhaul features and SQLite migrations."""

from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import aiosqlite
import pytest

from szeckbot.audio.player import GuildPlayer
from szeckbot.audio.queue import GuildQueue
from szeckbot.cogs.playback import PlaybackCog
from szeckbot.cogs.utility import build_onboarding_summary
from szeckbot.config import BotConfig
from szeckbot.db.database import DatabaseManager
from szeckbot.db.models import GuildSettings
from szeckbot.db.repositories import (
    PlaylistRepository,
    SettingsRepository,
    SkipSignalRepository,
    TrackInput,
)
from szeckbot.providers.metadata_resolver import MetadataResolver, is_metadata_only_url
from szeckbot.providers.models import TrackMetadata, TrackUnavailableError
from szeckbot.providers.registry import ProviderRegistry
from szeckbot.providers.resolver import MediaResolver
from szeckbot.providers.ytdlp_provider import YtDlpProvider
from szeckbot.ui.views import DEFAULT_NP_CONTROLS, NowPlayingView, parse_np_controls


@pytest.mark.asyncio
async def test_sqlite_migration_preserves_legacy_rows(tmp_path: Path) -> None:
    db_path = tmp_path / "legacy.db"
    async with aiosqlite.connect(db_path) as conn:
        await conn.executescript(
            """
            CREATE TABLE guild_settings (
                guild_id INTEGER PRIMARY KEY,
                dj_role_id INTEGER,
                request_channel_id INTEGER,
                now_playing_channel_id INTEGER,
                now_playing_message_id INTEGER,
                default_volume INTEGER NOT NULL DEFAULT 80,
                max_queue_size INTEGER NOT NULL DEFAULT 500,
                max_track_duration INTEGER NOT NULL DEFAULT 14400,
                inactivity_timeout INTEGER NOT NULL DEFAULT 180,
                autoplay_default INTEGER NOT NULL DEFAULT 0,
                autoplay_mode TEXT NOT NULL DEFAULT 'balanced',
                crossfade_seconds REAL NOT NULL DEFAULT 0.0,
                dj_only_queue INTEGER NOT NULL DEFAULT 0,
                max_user_queue_items INTEGER NOT NULL DEFAULT 0,
                vote_skip_ratio REAL NOT NULL DEFAULT 0.5,
                fair_queue INTEGER NOT NULL DEFAULT 0,
                stay_24_7 INTEGER NOT NULL DEFAULT 0,
                announce_tracks INTEGER NOT NULL DEFAULT 1,
                loudnorm INTEGER NOT NULL DEFAULT 0,
                sponsorblock INTEGER NOT NULL DEFAULT 0,
                sponsorblock_categories TEXT NOT NULL DEFAULT 'music_offtopic,intro,outro',
                voice_channel_status INTEGER NOT NULL DEFAULT 1,
                voice_ducking INTEGER NOT NULL DEFAULT 0,
                duck_volume_pct INTEGER NOT NULL DEFAULT 20,
                message_pruning INTEGER NOT NULL DEFAULT 0,
                enabled_sources TEXT NOT NULL DEFAULT '',
                disabled_sources TEXT NOT NULL DEFAULT '',
                allowed_text_channel_ids TEXT NOT NULL DEFAULT '',
                blocked_words_json TEXT NOT NULL DEFAULT '[]',
                audit_channel_id INTEGER,
                soundboard_enabled INTEGER NOT NULL DEFAULT 0,
                locale TEXT NOT NULL DEFAULT 'en',
                player_style TEXT NOT NULL DEFAULT 'modern',
                updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE skip_signals (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                guild_id INTEGER NOT NULL,
                track_key TEXT NOT NULL,
                artist TEXT NOT NULL DEFAULT '',
                skipped_at_seconds REAL NOT NULL DEFAULT 0.0,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            INSERT INTO guild_settings (guild_id, default_volume, locale) VALUES (12345, 55, 'fr');
            INSERT INTO skip_signals (guild_id, track_key, artist, skipped_at_seconds)
            VALUES (12345, 'https://example.com/old', 'Legacy Artist', 12.0);
            """
        )
        await conn.commit()

    db = DatabaseManager(db_path)
    await db.connect()
    try:
        settings_repo = SettingsRepository(db)
        settings = await settings_repo.get_settings(12345)
        assert settings.default_volume == 55
        assert settings.locale == "fr"
        assert settings.idle_fallback_type == "none"
        assert settings.idle_fallback_value == ""
        assert settings.np_controls == ""
        assert settings.tts_enabled is False

        await settings_repo.update_settings(
            12345,
            idle_fallback_type="radio",
            idle_fallback_value="lofi",
            np_controls="prev,pause_resume,skip",
            tts_enabled=True,
        )
        updated = await settings_repo.get_settings(12345)
        assert updated.idle_fallback_type == "radio"
        assert updated.idle_fallback_value == "lofi"
        assert updated.np_controls == "prev,pause_resume,skip"
        assert updated.tts_enabled is True

        skip_repo = SkipSignalRepository(db)
        urls, artists = await skip_repo.get_downweighted(12345)
        assert "https://example.com/old" in urls
        assert "legacy artist" in artists

        # Idempotency check
        await db.initialize()
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_skip_signal_dislike_record_dedupe_and_remove(tmp_path: Path) -> None:
    db = DatabaseManager(tmp_path / "dislike.db")
    await db.connect()
    try:
        repo = SkipSignalRepository(db)
        url = "https://soundcloud.com/artist/track"
        assert await repo.record_dislike(guild_id=7, track_key=url, artist="Some Artist") is True
        assert await repo.record_dislike(guild_id=7, track_key=url, artist="Some Artist") is False
        urls, artists = await repo.get_downweighted(7)
        assert url in urls
        assert "some artist" in artists

        assert await repo.remove_dislike(guild_id=7, track_key=url) is True
        assert await repo.remove_dislike(guild_id=7, track_key=url) is False
        urls_after, artists_after = await repo.get_downweighted(7)
        assert url not in urls_after
        assert "some artist" not in artists_after
    finally:
        await db.close()


def test_disable_youtube_config_and_registry(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SZECKBOT_DISABLE_YOUTUBE", "true")
    monkeypatch.setenv("SZECKBOT_DEFAULT_SEARCH_SOURCE", "youtube")
    monkeypatch.setenv("SZECKBOT_LAVALINK_SEARCH_PREFIX", "ytsearch:")
    cfg = BotConfig.from_env()
    assert cfg.disable_youtube is True
    assert cfg.default_search_source == "soundcloud"
    assert cfg.lavalink_search_prefix == "scsearch:"

    reg = ProviderRegistry(youtube_disabled=True)
    assert reg.is_source_allowed("youtube") is False
    assert reg.is_source_allowed("soundcloud") is True
    yt_snap = next(p for p in reg.health_snapshot() if p["key"] == "youtube")
    assert yt_snap["enabled"] is False


@pytest.mark.asyncio
async def test_disable_youtube_blocks_direct_and_routes_metadata_to_soundcloud() -> None:
    reg = ProviderRegistry(youtube_disabled=True)
    ytdlp = YtDlpProvider(youtube_disabled=True)
    assert ytdlp.default_search_source == "soundcloud"

    sc_track = TrackMetadata(
        track_id="sc1",
        title="Test Song",
        artist="Test Artist",
        webpage_url="https://soundcloud.com/test/song",
        provider="soundcloud",
        stream_url="https://cf-media.sndcdn.com/song.mp3",
    )
    ytdlp.search = AsyncMock(return_value=[sc_track])  # type: ignore[method-assign]
    ytdlp.resolve_stream = AsyncMock(return_value=sc_track)  # type: ignore[method-assign]

    resolver = MediaResolver(
        http_session=MagicMock(),
        ytdlp=ytdlp,
        registry=reg,
        metadata=MagicMock(),
        radio=MagicMock(),
        direct=MagicMock(),
    )

    yt_track = TrackMetadata(
        track_id="yt1",
        title="Blocked YT",
        artist="Someone",
        webpage_url="https://www.youtube.com/watch?v=dQw4w9WgXcQ",
        provider="youtube",
    )
    with pytest.raises(TrackUnavailableError, match="youtube"):
        await resolver.ensure_stream_ready(yt_track)

    deferred_meta = TrackMetadata(
        track_id="sp1",
        title="Test Song",
        artist="Test Artist",
        webpage_url="https://open.spotify.com/track/123",
        provider="spotify",
        search_query="Test Artist - Test Song",
        needs_stream_refresh=True,
    )
    resolved = await resolver.ensure_stream_ready(deferred_meta)
    assert resolved.provider == "soundcloud"
    ytdlp.search.assert_awaited()


def test_amazon_music_detection_and_opengraph_parsing() -> None:
    url = "https://music.amazon.com/tracks/B08EXAMPLE"
    assert is_metadata_only_url(url) == "amazon_music"
    reg = ProviderRegistry()
    assert reg.match_url(url) == "amazon_music"
    assert reg.get("amazon_music") is not None
    assert reg.get("amazon_music").kind == "metadata_only"  # type: ignore[union-attr]

    html = (
        "<html><head>"
        '<meta property="og:title" content="Midnight City by M83 on Amazon Music" />'
        '<meta property="og:image" content="https://m.media-amazon.com/images/I/cover.jpg" />'
        "</head></html>"
    )
    meta_resolver = MetadataResolver(user_agent="Szeckbot-Test/1.0")
    with patch(
        "szeckbot.providers.metadata_resolver.safe_fetch_bytes",
        new=AsyncMock(return_value=(200, {}, html.encode("utf-8"))),
    ):
        res = asyncio.run(meta_resolver.resolve(MagicMock(), url))
    assert getattr(res, "source_provider", None) == "amazon_music"
    assert getattr(res, "title", "") == "Midnight City"
    assert getattr(res, "artist", "") == "M83"


@pytest.mark.asyncio
async def test_idle_fallback_radio_and_shared_playlist(tmp_path: Path) -> None:
    db = DatabaseManager(tmp_path / "fallback.db")
    await db.connect()
    try:
        pl_repo = PlaylistRepository(db)
        shared = await pl_repo.create_playlist(99, 1, "Chill Lounge", visibility="shared")
        await pl_repo.add_items(
            shared.id,
            1,
            [
                TrackInput(
                    title="Track One",
                    url="https://soundcloud.com/a/1",
                    artist="Artist A",
                    duration=180,
                    thumbnail_url="",
                    provider="soundcloud",
                ),
                TrackInput(
                    title="Track Two",
                    url="https://soundcloud.com/a/2",
                    artist="Artist B",
                    duration=200,
                    thumbnail_url="",
                    provider="soundcloud",
                ),
            ],
        )
        private = await pl_repo.create_playlist(99, 1, "Secret Mix", visibility="private")
        await pl_repo.add_items(
            private.id,
            1,
            [
                TrackInput(
                    title="Private Song",
                    url="https://soundcloud.com/a/priv",
                    artist="Artist P",
                    duration=150,
                    thumbnail_url="",
                    provider="soundcloud",
                )
            ],
        )

        radio_track = TrackMetadata(
            track_id="r1",
            title="SomaFM Groove Salad",
            artist="SomaFM",
            webpage_url="https://ice1.somafm.com/groovesalad-128-mp3",
            provider="radio",
            stream_url="https://ice1.somafm.com/groovesalad-128-mp3",
            is_live=True,
        )
        fake_bot = SimpleNamespace(
            user=SimpleNamespace(id=999),
            playlist_repo=pl_repo,
            media_resolver=SimpleNamespace(resolve_query=AsyncMock(return_value=radio_track)),
            config=SimpleNamespace(audio_backend="ffmpeg"),
            get_guild=lambda _gid: None,
            track_task=lambda coro, name="": (coro.close(), None)[1],
        )
        player = GuildPlayer(fake_bot, guild_id=99)  # type: ignore[arg-type]
        player.queue = GuildQueue()

        # Radio fallback works and respects 15s cooldown
        radio_settings = GuildSettings(
            guild_id=99, idle_fallback_type="radio", idle_fallback_value="lofi"
        )
        first = await player._resolve_idle_fallback_locked(radio_settings)
        assert first is not None
        assert first.metadata.provider == "radio"
        second = await player._resolve_idle_fallback_locked(radio_settings)
        assert second is None

        # Private playlist must NOT be used as guild idle fallback
        priv_settings = GuildSettings(
            guild_id=99, idle_fallback_type="playlist", idle_fallback_value="Secret Mix"
        )
        assert await player._resolve_idle_fallback_locked(priv_settings) is None

        # Shared playlist loads first track and queues remainder
        pl_settings = GuildSettings(
            guild_id=99, idle_fallback_type="playlist", idle_fallback_value="Chill Lounge"
        )
        pl_first = await player._resolve_idle_fallback_locked(pl_settings)
        assert pl_first is not None
        assert pl_first.metadata.title == "Track One"
        assert len(player.queue) == 1
        assert player.queue.items[0].metadata.title == "Track Two"
    finally:
        await db.close()


def test_parse_np_controls_and_view_layout() -> None:
    assert parse_np_controls("") == list(DEFAULT_NP_CONTROLS)
    assert parse_np_controls("invalid,unknown") == list(DEFAULT_NP_CONTROLS)
    parsed = parse_np_controls("play, next, fav, prev, filters, invalid, next")
    assert parsed == ["pause_resume", "skip", "favorite", "prev", "filters"]

    fake_bot = MagicMock()
    view = NowPlayingView(fake_bot)
    assert len(view.children) == 17  # 14 buttons + filter select + all_fx + dislike
    default_row_counts: dict[int, int] = {}
    for c in view.children:
        r = c.row if c.row is not None else 0
        assert 0 <= r <= 4
        default_row_counts[r] = default_row_counts.get(r, 0) + 1
    assert all(count <= 5 for count in default_row_counts.values())

    view.apply_custom_controls("prev,pause_resume,skip,loop,shuffle,queue,favorite,filters")
    custom_ids = [getattr(c, "custom_id", None) for c in view.children]
    assert "szeckbot:np:stop" not in custom_ids
    assert "szeckbot:np:filter_select" in custom_ids
    row_counts: dict[int, int] = {}
    for c in view.children:
        r = c.row if c.row is not None else 0
        assert 0 <= r <= 4
        row_counts[r] = row_counts.get(r, 0) + 1
    assert all(count <= 5 for count in row_counts.values())


@pytest.mark.asyncio
async def test_tts_disabled_length_blocklist_and_missing_binary() -> None:
    settings = GuildSettings(guild_id=1, tts_enabled=False, blocked_words_json='["forbidden"]')
    fake_bot = SimpleNamespace(
        settings_repo=SimpleNamespace(get_settings=AsyncMock(return_value=settings)),
        players=SimpleNamespace(for_interaction=lambda _i: MagicMock()),
    )
    cog = PlaybackCog(fake_bot)  # type: ignore[arg-type]

    import discord

    def _make_interaction() -> SimpleNamespace:
        return SimpleNamespace(
            guild=SimpleNamespace(id=1),
            user=MagicMock(spec=discord.Member),
            response=SimpleNamespace(
                send_message=AsyncMock(),
                defer=AsyncMock(),
                is_done=lambda: False,
            ),
            followup=SimpleNamespace(send=AsyncMock()),
        )

    with patch("szeckbot.cogs.playback.ensure_same_voice", new=AsyncMock(return_value=MagicMock())):
        # 1) Disabled by default
        ix = _make_interaction()
        await cog.tts_cmd.callback(cog, ix, "hello")  # type: ignore[arg-type]
        assert "TTS Disabled" in ix.response.send_message.call_args.kwargs["embed"].title

        # 2) Too long
        settings.tts_enabled = True
        ix2 = _make_interaction()
        await cog.tts_cmd.callback(cog, ix2, "a" * 201)  # type: ignore[arg-type]
        assert "Too Long" in ix2.response.send_message.call_args.kwargs["embed"].title

        # 3) Blocklist rejected
        ix3 = _make_interaction()
        await cog.tts_cmd.callback(cog, ix3, "this has forbidden word")  # type: ignore[arg-type]
        assert "Blocked" in ix3.response.send_message.call_args.kwargs["embed"].title

        # 4) Missing synthesizer binary gives clear message
        with (
            patch("szeckbot.cogs.playback.can_control_track", return_value=True),
            patch("shutil.which", return_value=None),
        ):
            ix4 = _make_interaction()
            await cog.tts_cmd.callback(cog, ix4, "hello everyone")  # type: ignore[arg-type]
            assert "Engine Missing" in ix4.response.send_message.call_args.kwargs["embed"].title


def test_build_onboarding_summary_permissions_and_youtube_status() -> None:
    perms = SimpleNamespace(send_messages=True, embed_links=True, connect=True, speak=False)
    guild = SimpleNamespace(me=SimpleNamespace(guild_permissions=perms))
    channel = SimpleNamespace(permissions_for=lambda _m: perms)
    settings = GuildSettings(
        guild_id=1,
        stay_24_7=True,
        idle_fallback_type="radio",
        idle_fallback_value="lofi",
    )
    intro, checks = build_onboarding_summary(
        guild,
        settings,
        channel=channel,
        youtube_enabled=False,  # type: ignore[arg-type]
    )
    assert "free" in intro.lower()
    joined = "\n".join(checks)
    assert "Send & Embed ready" in joined
    assert "Grant Connect and Speak" in joined
    assert "radio: lofi" in joined
    assert "YouTube disabled by operator" in joined
