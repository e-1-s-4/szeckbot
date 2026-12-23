"""Tests for providers, match scoring, LRCLIB lyrics, SponsorBlock, permissions, and Discord UI."""

from __future__ import annotations

import json
from typing import Any

import discord
import pytest

from szeckbot.audio.player import GuildPlayer
from szeckbot.audio.queue import QueuedTrack
from szeckbot.bot import Szeckbot
from szeckbot.config import BotConfig
from szeckbot.db.models import GuildSettings
from szeckbot.providers import (
    AgeRestrictedError,
    DirectStreamProvider,
    LrclibClient,
    MetadataCollection,
    MetadataResolver,
    ProviderRateLimitError,
    SponsorBlockClient,
    TrackMetadata,
    TrackNotFoundError,
    TrackUnavailableError,
    YtDlpProvider,
    is_supported_audio_attachment,
    parse_lrc_lines,
)
from szeckbot.providers.ytdlp_provider import (
    _classify_ytdlp_error,
    _parse_chapters,
    score_candidate_match,
)
from szeckbot.security import SSRFError
from szeckbot.ui.embeds import (
    build_lyrics_embed,
    build_now_playing_embed,
    build_queue_embed,
    build_session_embed,
)
from szeckbot.ui.views import NowPlayingView
from szeckbot.utils.permissions import compute_vote_skip_threshold, is_dj_or_admin


def test_ytdlp_error_classification_chapters_and_scoring() -> None:
    assert isinstance(
        _classify_ytdlp_error(Exception("Sign in to confirm your age")), AgeRestrictedError
    )
    from szeckbot.providers.models import BotCheckError

    assert isinstance(
        _classify_ytdlp_error(Exception("Sign in to confirm you\u2019re not a bot.")),
        BotCheckError,
    )
    assert isinstance(
        _classify_ytdlp_error(Exception("HTTP Error 429: Too Many Requests")),
        ProviderRateLimitError,
    )
    assert isinstance(_classify_ytdlp_error(Exception("Private video")), TrackUnavailableError)
    assert isinstance(_classify_ytdlp_error(Exception("No video results")), TrackNotFoundError)

    chapters = _parse_chapters(
        {
            "chapters": [
                {"title": "Intro", "start_time": 0, "end_time": 30},
                {"title": "Verse 1", "start_time": 30, "end_time": 90},
            ]
        }
    )
    assert len(chapters) == 2
    assert chapters[1].title == "Verse 1"

    clean = TrackMetadata(
        track_id="1",
        title="Midnight City",
        artist="M83 - Topic",
        webpage_url="https://youtube.com/watch?v=1",
        provider="youtube",
        duration=243,
    )
    noisy = TrackMetadata(
        track_id="2",
        title="Midnight City (Nightcore Remix Live)",
        artist="Random",
        webpage_url="https://youtube.com/watch?v=2",
        provider="youtube",
        duration=150,
    )
    assert score_candidate_match(
        "Midnight City", "M83", clean, target_duration=243
    ) > score_candidate_match("Midnight City", "M83", noisy, target_duration=243)


async def test_ytdlp_provider_distinguishes_url_vs_search(monkeypatch: pytest.MonkeyPatch) -> None:
    seen_targets: list[str] = []

    def fake_extract(self: Any, target: str, opts: dict[str, Any]) -> dict[str, Any]:
        seen_targets.append(target)
        if target.startswith("ytsearch"):
            return {
                "entries": [
                    {
                        "id": "abc12345678",
                        "title": "Result One",
                        "uploader": "Artist",
                        "duration": 180,
                        "webpage_url": "https://www.youtube.com/watch?v=abc12345678",
                    }
                ]
            }
        return {
            "id": "abc12345678",
            "title": "Direct Video",
            "uploader": "Artist",
            "duration": 200,
            "webpage_url": target,
            "url": "https://cdn.example.com/stream.webm",
        }

    async def fake_validate(url: str, **kwargs: Any) -> str:
        return url

    monkeypatch.setattr(YtDlpProvider, "_extract_sync", fake_extract)
    monkeypatch.setattr("szeckbot.providers.ytdlp_provider.validate_http_url_async", fake_validate)

    provider = YtDlpProvider()
    search_hits = await provider.search("lofi beats", limit=3)
    assert seen_targets[0] == "ytsearch3:lofi beats"
    assert search_hits[0].title == "Result One"

    # Cached repeat search does not hit _extract_sync again
    search_hits_cached = await provider.search("lofi beats", limit=3)
    assert len(search_hits_cached) == 1
    assert len(seen_targets) == 1

    direct = await provider.resolve_url("https://www.youtube.com/watch?v=abc12345678")
    assert isinstance(direct, TrackMetadata)
    assert seen_targets[1] == "https://www.youtube.com/watch?v=abc12345678"
    assert direct.stream_url == "https://cdn.example.com/stream.webm"


async def test_direct_attachment_and_ssrf_blocking() -> None:
    assert is_supported_audio_attachment("song.flac") is True
    assert is_supported_audio_attachment("malware.exe") is False

    provider = DirectStreamProvider(user_agent="Szeckbot/2.0.0")
    with pytest.raises(TrackUnavailableError):
        await provider.from_attachment(
            attachment_id=1,
            filename="script.sh",
            url="https://cdn.discordapp.com/attachments/1/2/script.sh",
        )
    with pytest.raises(SSRFError):
        await provider.from_attachment(
            attachment_id=2, filename="track.mp3", url="http://127.0.0.1/track.mp3"
        )


async def test_metadata_only_resolver_spotify_playlist_and_apple_music(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def fake_json(session: Any, url: str, **kwargs: Any) -> tuple[int, Any]:
        return 200, {"title": "Midnight City", "author_name": "M83"}

    async def fake_bytes(
        session: Any, url: str, **kwargs: Any
    ) -> tuple[int, dict[str, str], bytes]:
        if "embed/playlist" in url:
            next_data = {
                "props": {
                    "pageProps": {
                        "state": {
                            "data": {
                                "entity": {
                                    "name": "Synthwave Hits",
                                    "trackList": [
                                        {
                                            "title": "Nightcall",
                                            "subtitle": "Kavinsky",
                                            "duration": 258000,
                                        },
                                        {
                                            "title": "Tech Noir",
                                            "subtitle": "GUNSHIP",
                                            "duration": 297000,
                                        },
                                    ],
                                }
                            }
                        }
                    }
                }
            }
            payload = (
                f'<script id="__NEXT_DATA__" type="application/json">'
                f"{json.dumps(next_data)}</script>"
            )
            return 200, {}, payload.encode("utf-8")
        html_doc = (
            b'<meta property="og:title" content="Starlight by Muse">'
            b'<meta property="og:description" content="Song">'
            b'<meta property="music:duration" content="240">'
        )
        return 200, {}, html_doc

    monkeypatch.setattr("szeckbot.providers.metadata_resolver.safe_fetch_json", fake_json)
    monkeypatch.setattr("szeckbot.providers.metadata_resolver.safe_fetch_bytes", fake_bytes)

    resolver = MetadataResolver(user_agent="Szeckbot/2.0.0")
    sp = await resolver.resolve(None, "https://open.spotify.com/track/123")  # type: ignore[arg-type]
    assert sp.search_query == "M83 - Midnight City"

    sp_pl = await resolver.resolve_collection(None, "https://open.spotify.com/playlist/999")  # type: ignore[arg-type]
    assert isinstance(sp_pl, MetadataCollection)
    assert sp_pl.title == "Synthwave Hits"
    assert [t.title for t in sp_pl.tracks] == ["Nightcall", "Tech Noir"]
    assert sp_pl.tracks[0].duration_seconds == 258

    am = await resolver.resolve(None, "https://music.apple.com/us/album/starlight/123")  # type: ignore[arg-type]
    assert am.title == "Starlight"
    assert am.artist == "Muse"
    assert am.duration_seconds == 240


def test_lrc_parsing_and_lyrics_embed() -> None:
    lrc = "[00:05.00]First line\n[00:12.50]Second line\n[00:20.00]Third line"
    lines = parse_lrc_lines(lrc)
    assert len(lines) == 3
    assert lines[1].timestamp_seconds == pytest.approx(12.5)
    assert lines[1].text == "Second line"


async def test_lrclib_client_caching_candidates_and_offset(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = 0

    async def fake_fetch_bytes(
        session: Any, url: str, **kwargs: Any
    ) -> tuple[int, dict[str, str], bytes]:
        nonlocal calls
        calls += 1
        assert kwargs["headers"]["User-Agent"].startswith("Szeckbot/")
        if calls == 1:
            return 429, {}, b""
        payload = [
            {
                "trackName": "Test Song",
                "artistName": "Test Artist",
                "duration": 180,
                "plainLyrics": "Line A\nLine B",
                "syncedLyrics": "[00:01.00]Line A\n[00:10.00]Line B",
            }
        ]
        return 200, {}, json.dumps(payload).encode("utf-8")

    monkeypatch.setattr("szeckbot.providers.lyrics.safe_fetch_bytes", fake_fetch_bytes)
    client = LrclibClient(user_agent="Szeckbot/2.0.0 (https://github.com/e-1-s-4/szeckbot)")

    res1 = await client.get_lyrics(None, query="Test Song")  # type: ignore[arg-type]
    assert res1 is not None
    assert len(res1.synced_lyrics) == 2
    assert calls == 2

    # Second identical lookup hits LRU cache without HTTP call
    res2 = await client.get_lyrics(None, query="Test Song")  # type: ignore[arg-type]
    assert res2 is res1
    assert calls == 2

    # Candidates lookup & offset embedding
    candidates = await client.search_candidates(None, query="Test Song")  # type: ignore[arg-type]
    assert len(candidates) == 1

    embed, _ = build_lyrics_embed(res1, synced=True, position_seconds=8.0, offset_seconds=2.5)
    assert "▶ **`[00:10] Line B`**" in (embed.description or "")
    assert "Offset +2.5s" in (embed.footer.text or "")


async def test_sponsorblock_fail_open(monkeypatch: pytest.MonkeyPatch) -> None:
    async def broken_fetch(*args: Any, **kwargs: Any) -> Any:
        raise TimeoutError("timed out")

    monkeypatch.setattr("szeckbot.providers.sponsorblock.safe_fetch_json", broken_fetch)
    sb = SponsorBlockClient(user_agent="Szeckbot/2.0.0")
    assert await sb.get_segments(None, "dQw4w9WgXcQ") == []  # type: ignore[arg-type]


def test_permissions_and_vote_skip_math() -> None:
    class _Voice:
        def __init__(self, self_deaf: bool = False, deaf: bool = False) -> None:
            self.self_deaf = self_deaf
            self.deaf = deaf

    class _Member:
        def __init__(self, uid: int, *, bot: bool = False, self_deaf: bool = False) -> None:
            self.id = uid
            self.bot = bot
            self.voice = _Voice(self_deaf=self_deaf)
            self.roles = [type("R", (), {"id": 500})()]
            self.guild_permissions = type(
                "P", (), {"administrator": False, "manage_guild": False}
            )()

    vc = type(
        "VC",
        (),
        {
            "members": [
                _Member(1),
                _Member(2),
                _Member(3, self_deaf=True),  # excluded deafened user
                _Member(4, bot=True),  # excluded bot
            ]
        },
    )()
    assert compute_vote_skip_threshold(vc, 0.5) == 1  # type: ignore[arg-type]
    assert compute_vote_skip_threshold(vc, 0.75) == 2  # type: ignore[arg-type]
    assert is_dj_or_admin(_Member(1), GuildSettings(guild_id=1, dj_role_id=500)) is True  # type: ignore[arg-type]
    assert is_dj_or_admin(_Member(1), GuildSettings(guild_id=1, dj_role_id=999)) is False  # type: ignore[arg-type]


async def test_persistent_view_custom_ids_and_embeds(bot_config: BotConfig) -> None:
    bot = Szeckbot(bot_config)
    await bot.db.connect()
    try:
        view = NowPlayingView(bot)
        custom_ids = [getattr(item, "custom_id", None) for item in view.children]
        assert "szeckbot:np:pause_resume" in custom_ids
        assert "szeckbot:np:skip" in custom_ids
        assert "szeckbot:np:favorite" in custom_ids
        assert "szeckbot:np:lyrics" in custom_ids
        assert "szeckbot:np:filter_select" in custom_ids

        player = GuildPlayer(bot, 1)
        player.current = QueuedTrack(
            metadata=TrackMetadata(
                track_id="1",
                title="Test Title",
                artist="Test Artist",
                webpage_url="https://example.com/1",
                provider="youtube",
                duration=240,
            ),
            requester_id=1,
            requester_name="Bob",
            request_channel_id=10,
        )
        player.session_tracks_played = 3
        player.session_listeners = {1, 2}
        settings = GuildSettings(guild_id=1)
        np_embed = build_now_playing_embed(player, settings, is_favorited=True)
        assert "♥" in (np_embed.title or "")
        np_desc = np_embed.description or ""
        assert "### [Test Title](https://example.com/1)" in np_desc
        assert "**Test Artist**" in np_desc
        assert "-# Added by <@1>" in np_desc
        assert "4:00" in np_desc
        assert not np_embed.fields

        session_embed = build_session_embed(player, settings)
        assert session_embed.title == "Listening Session Overview"

        q_embed, page, total = build_queue_embed(player, settings, page=1)
        assert page == 1 and total == 1
        assert q_embed.title == "Szeckbot Queue"
        assert "### Now Playing" in (q_embed.description or "")
        assert "<@1>" in (q_embed.description or "")

        # Verify panel recovery clears deleted message reference gracefully
        await bot.settings_repo.set_now_playing_message(1, 200, 300)

        class _DeletedMsgChannel(discord.abc.Messageable):
            async def _get_channel(self) -> Any:
                return self

            async def fetch_message(self, msg_id: int) -> Any:
                raise discord.NotFound(
                    type("R", (), {"status": 404, "reason": "Not Found"})(),
                    "Unknown Message",
                )

        bot.get_channel = lambda cid: _DeletedMsgChannel() if cid == 200 else None  # type: ignore[method-assign]
        await bot.refresh_now_playing_panel(1)
        refreshed_settings = await bot.settings_repo.get_settings(1)
        assert refreshed_settings.now_playing_message_id is None
    finally:
        await bot.close()


def test_ytdlp_cookie_options_applied(tmp_path: Any) -> None:
    cookies_path = tmp_path / "cookies.txt"
    cookies_path.write_text("# Netscape HTTP Cookie File\n", encoding="utf-8")

    with_file = YtDlpProvider(cookies_file=str(cookies_path))
    assert with_file._base_options()["cookiefile"] == str(cookies_path)

    with_browser = YtDlpProvider(cookies_from_browser="firefox")
    assert with_browser._base_options()["cookiesfrombrowser"] == ("firefox",)

    missing_file = YtDlpProvider(cookies_file=str(tmp_path / "missing.txt"))
    assert "cookiefile" not in missing_file._base_options()


async def test_media_resolver_falls_back_to_soundcloud_on_bot_check(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from szeckbot.providers.direct_provider import DirectStreamProvider
    from szeckbot.providers.metadata_resolver import MetadataResolver
    from szeckbot.providers.models import BotCheckError
    from szeckbot.providers.resolver import MediaResolver

    yt = YtDlpProvider()
    yt_track = TrackMetadata(
        track_id="mdJaqO5_J1M",
        title="Dead Fresh",
        artist="Lil Baby",
        webpage_url="https://www.youtube.com/watch?v=mdJaqO5_J1M",
        provider="youtube",
        duration=180,
    )
    sc_track = TrackMetadata(
        track_id="sc-99",
        title="Dead Fresh",
        artist="Lil Baby",
        webpage_url="https://soundcloud.com/lilbaby/dead-fresh",
        provider="soundcloud",
        duration=180,
        stream_url="https://cdn.example.com/sc-dead-fresh.mp3",
        needs_stream_refresh=False,
    )

    async def fake_search(
        query: str, *, limit: int = 5, source: str = "youtube"
    ) -> list[TrackMetadata]:
        if source == "soundcloud":
            return [sc_track]
        return [yt_track]

    async def fake_resolve_stream(track: TrackMetadata) -> TrackMetadata:
        if track.provider == "youtube":
            raise BotCheckError("YouTube blocked this server IP with a bot check.")
        return sc_track

    monkeypatch.setattr(yt, "search", fake_search)
    monkeypatch.setattr(yt, "resolve_stream", fake_resolve_stream)

    resolver = MediaResolver(
        ytdlp=yt,
        direct=DirectStreamProvider(user_agent="Szeckbot/2.0.0"),
        metadata=MetadataResolver(user_agent="Szeckbot/2.0.0"),
        http_session=None,  # type: ignore[arg-type]
    )
    result = await resolver.resolve_query("Lil Baby - Dead Fresh")
    assert isinstance(result, TrackMetadata)
    assert result.provider == "soundcloud"
    assert result.stream_url == sc_track.stream_url


async def test_now_playing_sync_queue_controls_and_announce_panel(bot_config: BotConfig) -> None:
    from szeckbot.audio.filters import FILTER_PRESETS
    from szeckbot.audio.queue import LoopMode
    from szeckbot.audio.state import PlayerState
    from szeckbot.ui.views import QueuePaginationView

    bot = Szeckbot(bot_config)
    await bot.db.connect()
    try:
        player = bot.players.get(77)
        t1 = QueuedTrack(
            metadata=TrackMetadata(
                track_id="t1",
                title="Track One",
                artist="Artist One",
                webpage_url="https://example.com/t1",
                provider="youtube",
                duration=200,
            ),
            requester_id=10,
            requester_name="Alice",
            request_channel_id=500,
        )
        t2 = QueuedTrack(
            metadata=TrackMetadata(
                track_id="t2",
                title="Track Two",
                artist="Artist Two",
                webpage_url="https://example.com/t2",
                provider="soundcloud",
                duration=180,
            ),
            requester_id=11,
            requester_name="Bob",
            request_channel_id=500,
        )
        player.current = t1
        player.state = PlayerState.PAUSED
        player.loop_mode = LoopMode.TRACK
        player.autoplay = True
        player.filter_profile = FILTER_PRESETS["nightcore"]
        player.queue._history.append(t2)
        player.queue.add(t2)

        view = NowPlayingView(bot).sync_for_player(player, is_favorited=True)
        custom_ids = [getattr(item, "custom_id", None) for item in view.children]
        assert "szeckbot:np:autoplay" in custom_ids
        assert "szeckbot:np:seek_back" in custom_ids
        assert "szeckbot:np:seek_fwd" in custom_ids

        assert view.pause_resume_btn.label == "Resume"
        assert view.pause_resume_btn.style == discord.ButtonStyle.success
        assert view.previous_btn.disabled is False
        assert view.shuffle_btn.disabled is True  # only 1 item in queue
        assert view.loop_btn.label == "Loop: Track"
        assert view.autoplay_btn.label == "Autoplay: On"
        assert view.autoplay_btn.style == discord.ButtonStyle.success
        assert view.favorite_btn.style == discord.ButtonStyle.success
        assert view.seek_back_btn.disabled is False
        assert "Nightcore" in (view.filter_select.placeholder or "")
        assert any(opt.default and opt.value == "nightcore" for opt in view.filter_select.options)

        # QueuePaginationView disables Shuffle when < 2 queued tracks, enables Clear when >= 1
        q_view_one = QueuePaginationView(bot, 77, page=1, total_pages=1)
        assert q_view_one.shuffle_btn.disabled is True
        assert q_view_one.clear_btn.disabled is False
        player.queue.add(t1)
        q_view_two = QueuePaginationView(bot, 77, page=1, total_pages=1)
        assert q_view_two.shuffle_btn.disabled is False

        # Auto-announce retires old unpinned panel and posts sleek live panel
        edited_calls: list[dict[str, Any]] = []
        sent_calls: list[dict[str, Any]] = []
        deleted_ids: list[int] = []

        class _FakeMsg:
            def __init__(self, msg_id: int, ch: Any) -> None:
                self.id = msg_id
                self.channel = ch

            async def edit(self, **kwargs: Any) -> None:
                edited_calls.append({"id": self.id, **kwargs})

            async def delete(self) -> None:
                deleted_ids.append(self.id)

        class _FakeChannel(discord.abc.Messageable):
            def __init__(self, cid: int) -> None:
                self.id = cid

            async def _get_channel(self) -> Any:
                return self

            def get_partial_message(self, msg_id: int) -> _FakeMsg:
                return _FakeMsg(msg_id, self)

            async def send(self, **kwargs: Any) -> _FakeMsg:
                sent_calls.append(kwargs)
                return _FakeMsg(902, self)

        ch = _FakeChannel(500)
        bot.get_channel = lambda cid: ch if cid == 500 else None  # type: ignore[method-assign]
        await bot.settings_repo.set_now_playing_message(77, 500, 901)

        from szeckbot.ui.player_card import NowPlayingCardView, supports_components_v2

        await bot.announce_now_playing_panel(77, channel_id=500)
        assert len(sent_calls) == 1
        if supports_components_v2():
            assert deleted_ids == [901]
            assert isinstance(sent_calls[0]["view"], NowPlayingCardView)
        else:
            assert len(edited_calls) == 1
            assert edited_calls[0]["id"] == 901
            assert edited_calls[0]["view"] is None
            assert isinstance(sent_calls[0]["view"], NowPlayingView)
        updated = await bot.settings_repo.get_settings(77)
        assert updated.now_playing_message_id == 902

        # Classic style still posts classic embed + NowPlayingView
        await bot.settings_repo.update_settings(77, player_style="classic")
        await bot.announce_now_playing_panel(77, channel_id=500)
        assert len(sent_calls) == 2
        assert isinstance(sent_calls[1]["view"], NowPlayingView)

        # When announce_tracks is False, no new message is posted
        await bot.settings_repo.update_settings(77, announce_tracks=False)
        await bot.announce_now_playing_panel(77, channel_id=500)
        assert len(sent_calls) == 2
    finally:
        await bot.close()
