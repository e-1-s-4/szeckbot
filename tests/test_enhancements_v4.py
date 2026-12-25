"""Tests for audio pacing patch, 100-track Spotify collection resolution, and Activity /radio + /dj API parity."""

from __future__ import annotations

import json
import threading
from typing import Any

import aiohttp
import discord
from aiohttp.test_utils import TestClient, TestServer

from szeckbot.audio.player import install_audio_player_pacing_patch
from szeckbot.bot import Szeckbot
from szeckbot.config import BotConfig
from szeckbot.providers.direct_provider import DirectStreamProvider
from szeckbot.providers.metadata_resolver import (
    MetadataCollection,
    MetadataQuery,
    MetadataResolver,
    _extract_spotify_embed_tracks,
)
from szeckbot.providers.models import PlaylistResolution, TrackMetadata
from szeckbot.providers.resolver import MediaResolver
from szeckbot.providers.ytdlp_provider import YtDlpProvider
from szeckbot.web.auth import SESSION_COOKIE_NAME, UserGuildClaim
from szeckbot.web.server import create_web_app


class _FakeChannel:
    def __init__(self, cid: int, name: str = "Stage") -> None:
        self.id = cid
        self.name = name
        self.members: list[Any] = []


class _FakeVC(discord.VoiceClient):
    def __init__(self, ch: _FakeChannel) -> None:
        self._ch = ch
        self._playing = True
        self._paused = False

    @property
    def channel(self) -> Any:
        return self._ch

    def is_connected(self) -> bool:
        return True

    def is_playing(self) -> bool:
        return self._playing and not self._paused

    def is_paused(self) -> bool:
        return self._paused

    def play(self, source: Any, after: Any = None, **kwargs: Any) -> None:
        self._playing = True
        self._paused = False

    def stop(self) -> None:
        self._playing = False
        self._paused = False


class _FakeMember(discord.Member):
    def __init__(
        self, uid: int, name: str, *, admin: bool = False, vc_channel: _FakeChannel | None = None
    ) -> None:
        self._uid = uid
        self._name = name
        self._admin = admin
        self._vc_channel = vc_channel

    @property
    def id(self) -> int:
        return self._uid

    @property
    def bot(self) -> bool:
        return False

    @property
    def display_name(self) -> str:
        return self._name

    @property
    def display_avatar(self) -> Any:
        return type(
            "Av", (), {"url": f"https://cdn.discordapp.com/embed/avatars/{self._uid % 5}.png"}
        )()

    @property
    def guild_permissions(self) -> Any:
        return type("P", (), {"administrator": self._admin, "manage_guild": self._admin})()

    @property
    def roles(self) -> list[Any]:
        return []

    @property
    def voice(self) -> Any:
        if self._vc_channel is None:
            return None
        return type("VS", (), {"channel": self._vc_channel, "deaf": False, "self_deaf": False})()


class _FakeGuild:
    def __init__(self, gid: int, name: str, members: dict[int, _FakeMember], vc: _FakeVC) -> None:
        self.id = gid
        self.name = name
        self._members = members
        self.voice_client = vc
        self.voice_channels = [vc.channel]
        vc.channel.guild = self

    def get_member(self, uid: int) -> _FakeMember | None:
        return self._members.get(uid)


def test_audio_player_pacing_patch_is_idempotent_and_avoids_burst_on_stall(
    monkeypatch: Any,
) -> None:
    install_audio_player_pacing_patch()
    first_ref = discord.player.AudioPlayer._do_run
    install_audio_player_pacing_patch()
    assert discord.player.AudioPlayer._do_run is first_ref

    sleep_delays: list[float] = []
    # _start=0.0 -> frame1 now=0.0 (sleep 0.02) -> frame2 now=0.02 (sleep 0.02)
    # -> frame3 stall now=0.17 (re-anchor _start=0.11, remaining=0) -> frame4 now=0.17 (sleep 0.02)
    clock_ticks = iter([0.0, 0.0, 0.02, 0.17, 0.17])

    def fake_perf_counter() -> float:
        try:
            return next(clock_ticks)
        except StopIteration:
            return 0.25

    def fake_sleep(seconds: float) -> None:
        sleep_delays.append(seconds)

    monkeypatch.setattr(discord.player.time, "perf_counter", fake_perf_counter)
    monkeypatch.setattr(discord.player.time, "sleep", fake_sleep)

    class _DummySource:
        def __init__(self) -> None:
            self.calls = 0

        def read(self) -> bytes:
            self.calls += 1
            return b"\x01\x02" * 960 if self.calls <= 4 else b""

        def is_opus(self) -> bool:
            return False

    audio_packets = 0

    class _DummyClient:
        encoder = object()

        def is_connected(self) -> bool:
            return True

        def send_audio_packet(self, data: bytes, *, encode: bool = True) -> None:
            nonlocal audio_packets
            if encode:
                audio_packets += 1

    player = discord.player.AudioPlayer.__new__(discord.player.AudioPlayer)
    player.source = _DummySource()  # type: ignore[assignment]
    player.client = _DummyClient()  # type: ignore[assignment]
    player.loops = 0
    player._start = 0.0
    player._end = threading.Event()
    player._resumed = threading.Event()
    player._resumed.set()
    player._connected = threading.Event()
    player._connected.set()
    player._current_error = None
    player._lock = threading.Lock()
    player.DELAY = 0.02
    player._speak = lambda state: None  # type: ignore[method-assign]

    player._do_run()

    assert audio_packets == 4
    assert len(sleep_delays) >= 3
    assert abs(sleep_delays[0] - 0.02) < 0.005
    assert sleep_delays[-1] > 0.015


async def test_spotify_100_track_playlist_preview_and_deferred_resolution(
    monkeypatch: Any,
) -> None:
    async with aiohttp.ClientSession() as session:
        ytdlp = YtDlpProvider()
        direct = DirectStreamProvider(user_agent="SzeckbotTest/1.0")
        metadata = MetadataResolver(user_agent="SzeckbotTest/1.0")
        resolver = MediaResolver(
            ytdlp=ytdlp,
            direct=direct,
            metadata=metadata,
            http_session=session,
        )

        items = [
            MetadataQuery(
                title=f"Track {i}",
                artist=f"Artist\xa0{i % 10}",
                source_provider="spotify",
                source_url=f"https://open.spotify.com/track/trk{i}",
                duration=180 + i,
                thumbnail_url=f"https://i.scdn.co/image/{i}",
            )
            for i in range(100)
        ]

        async def fake_resolve(sess: Any, url: str, *, max_items: int = 100) -> MetadataCollection:
            return MetadataCollection(
                title="Big 100 Playlist",
                source_provider="spotify",
                source_url=url,
                tracks=items[:max_items],
                truncated=False,
            )

        search_calls: list[str] = []

        async def fake_search_best_match(
            *,
            title: str,
            artist: str | None = None,
            target_duration: int | None = None,
            fallback_to_soundcloud: bool = True,
        ) -> TrackMetadata:
            label = f"{artist} - {title}" if artist else title
            search_calls.append(label)
            return TrackMetadata(
                track_id=f"yt-{len(search_calls)}",
                title=title,
                artist=artist or "Resolved Artist",
                webpage_url=f"https://www.youtube.com/watch?v=vid{len(search_calls)}",
                provider="youtube",
                duration=target_duration or 180,
                thumbnail_url="https://img.example.com/thumb.jpg",
            )

        async def fake_resolve_stream(meta: TrackMetadata) -> TrackMetadata:
            meta.stream_url = "https://cdn.example.com/stream.webm"
            meta.needs_stream_refresh = False
            return meta

        async def fake_validate_url(url: str, **_kwargs: Any) -> str:
            return url

        monkeypatch.setattr(
            "szeckbot.providers.resolver.validate_http_url_async", fake_validate_url
        )
        monkeypatch.setattr(resolver._metadata, "resolve", fake_resolve)
        monkeypatch.setattr(resolver._ytdlp, "search_best_match", fake_search_best_match)
        monkeypatch.setattr(resolver._ytdlp, "resolve_stream", fake_resolve_stream)

        preview = await resolver.preview_metadata_link(
            "https://open.spotify.com/playlist/0ZqkLRqfCz5kkNGzRDbmo0", max_items=100
        )
        assert isinstance(preview, PlaylistResolution)
        assert len(preview.tracks) == 100
        assert preview.tracks[0].search_query == "Artist\xa00 - Track 0"
        assert preview.tracks[99].webpage_url == "https://open.spotify.com/track/trk99"
        assert len(search_calls) == 0

        full = await resolver.resolve_query(
            "https://open.spotify.com/playlist/0ZqkLRqfCz5kkNGzRDbmo0", max_playlist_items=100
        )
        assert isinstance(full, PlaylistResolution)
        assert len(full.tracks) == 100
        assert len(search_calls) == 1
        assert full.tracks[0].stream_url == "https://cdn.example.com/stream.webm"
        assert full.tracks[0].needs_stream_refresh is False
        assert full.tracks[1].needs_stream_refresh is True
        assert full.tracks[1].webpage_url == "https://open.spotify.com/track/trk1"

        ready = await resolver.ensure_stream_ready(full.tracks[1])
        assert ready.stream_url == "https://cdn.example.com/stream.webm"
        assert ready.needs_stream_refresh is False
        assert len(search_calls) == 2


def test_spotify_embed_html_parsing_normalizes_artists_and_tracks() -> None:
    next_data = {
        "props": {
            "pageProps": {
                "state": {
                    "data": {
                        "entity": {
                            "name": "My 100 Songs",
                            "coverArt": {"sources": [{"url": "https://i.scdn.co/cover"}]},
                            "trackList": [
                                {
                                    "title": "Song One",
                                    "subtitle": "Artist\xa0One, Guest\xa0Two",
                                    "uri": "spotify:track:abc123",
                                    "duration": 215000,
                                }
                            ],
                        }
                    }
                }
            }
        }
    }
    html = (
        f'<html><script id="__NEXT_DATA__" type="application/json">'
        f"{json.dumps(next_data)}</script></html>"
    )
    col = _extract_spotify_embed_tracks(
        html,
        source_url="https://open.spotify.com/playlist/0ZqkLRqfCz5kkNGzRDbmo0",
        max_items=100,
    )
    assert col is not None
    assert col.title == "My 100 Songs"
    assert len(col.tracks) == 1
    assert col.tracks[0].artist == "Artist One, Guest Two"
    assert col.tracks[0].search_query == "Artist One, Guest Two - Song One"
    assert col.tracks[0].source_url == "https://open.spotify.com/track/abc123"
    assert col.tracks[0].duration == 215
    assert col.tracks[0].thumbnail_url == "https://i.scdn.co/cover"


async def test_web_api_radio_stations_spotify_search_preview_and_dj(
    bot_config: BotConfig,
) -> None:
    bot = Szeckbot(bot_config)
    await bot.db.connect()

    class _FakeWebResolver:
        async def preview_metadata_link(
            self, url: str, *, max_items: int = 100
        ) -> PlaylistResolution:
            tracks = [
                TrackMetadata(
                    track_id=f"sp-{i}",
                    title=f"Spotify Track {i}",
                    artist="Spotify Artist",
                    webpage_url=f"https://open.spotify.com/track/sp{i}",
                    provider="spotify",
                    duration=190,
                    search_query=f"Spotify Artist - Spotify Track {i}",
                    needs_stream_refresh=True,
                )
                for i in range(50)
            ]
            return PlaylistResolution(
                title="Spotify Playlist",
                webpage_url=url,
                tracks=tracks[:max_items],
            )

        async def search_tracks(self, query: str, **kwargs: Any) -> list[TrackMetadata]:
            return [
                TrackMetadata(
                    track_id=f"dj-{abs(hash(query)) % 1000}",
                    title=f"Mix for {query}",
                    artist="Synth Artist",
                    webpage_url=f"https://youtube.com/watch?v={abs(hash(query)) % 10000}",
                    provider="youtube",
                    duration=200,
                )
            ]

        async def ensure_stream_ready(self, meta: TrackMetadata) -> TrackMetadata:
            meta.stream_url = "pipe:0"
            meta.needs_stream_refresh = False
            return meta

    bot._media_resolver = _FakeWebResolver()  # type: ignore[assignment]
    app, sessions, _ = create_web_app(bot)

    ch = _FakeChannel(555, "Stage")
    admin = _FakeMember(2001, "AdminDJ", admin=True, vc_channel=ch)
    ch.members = [admin]
    guild = _FakeGuild(4200, "Szeck Guild", {2001: admin}, _FakeVC(ch))
    bot.get_guild = lambda gid: guild if gid == 4200 else None  # type: ignore[method-assign]

    server = TestServer(app)
    client = TestClient(server)
    await client.start_server()

    try:
        sess, tok = sessions.create_session(
            user_id=2001,
            username="AdminDJ",
            avatar_url=None,
            guilds=[
                UserGuildClaim(
                    guild_id=4200,
                    name="Szeck Guild",
                    icon=None,
                    permissions=8,
                    owner=True,
                )
            ],
        )
        cookies = {SESSION_COOKIE_NAME: tok}
        headers = {"X-CSRF-Token": sess.csrf_token}

        r_radio = await client.get("/api/radio/stations", cookies=cookies)
        assert r_radio.status == 200
        radio_data = await r_radio.json()
        assert len(radio_data["stations"]) >= 4
        assert any(st["key"] == "lofi" for st in radio_data["stations"])

        sp_url = "https://open.spotify.com/playlist/0ZqkLRqfCz5kkNGzRDbmo0"
        r_search = await client.get(
            f"/api/guilds/4200/search?q={sp_url}",
            cookies=cookies,
        )
        assert r_search.status == 200
        s_data = await r_search.json()
        assert s_data["playlist"]["title"] == "Spotify Playlist"
        assert s_data["playlist"]["count"] == 50
        assert len(s_data["results"]) == 50
        assert s_data["results"][0]["playQuery"] == "Spotify Artist - Spotify Track 0"

        r_dj_no_csrf = await client.post(
            "/api/guilds/4200/dj",
            cookies=cookies,
            json={"prompt": "chill night synthwave", "applyFilter": True},
        )
        assert r_dj_no_csrf.status == 403

        r_dj = await client.post(
            "/api/guilds/4200/dj",
            cookies=cookies,
            headers=headers,
            json={"prompt": "chill night synthwave", "applyFilter": True},
        )
        assert r_dj.status == 200
        dj_data = await r_dj.json()
        assert dj_data["ok"] is True
        assert dj_data["queuedCount"] >= 1
        assert dj_data["moodLabel"]
    finally:
        await client.close()
        await bot.close()
