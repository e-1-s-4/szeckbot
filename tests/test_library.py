"""Tests for personal media library playback (Navidrome/Subsonic & Jellyfin)."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from szeckbot.cogs.library import LibraryCog
from szeckbot.config import BotConfig
from szeckbot.db import DatabaseManager, MediaLibraryRepository, UserPreferencesRepository
from szeckbot.providers.media_library import (
    JellyfinClient,
    SubsonicClient,
    parse_library_uri,
    resolve_library_stream,
)
from szeckbot.providers.models import TrackMetadata, TrackUnavailableError
from szeckbot.providers.registry import ProviderRegistry
from szeckbot.providers.resolver import MediaResolver
from szeckbot.security.ssrf import (
    SSRFError,
    validate_http_url_async,
    validate_media_server_url_async,
)


def test_allowlisted_lan_hosts_config_parsing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(
        "SZECKBOT_ALLOWLISTED_LAN_HOSTS", "192.168.1.50, Navidrome.Home.LAN. ; [::1]"
    )
    cfg = BotConfig.from_env(load_dotenv_file=False)
    assert cfg.allowlisted_lan_hosts == ("192.168.1.50", "navidrome.home.lan", "::1")


@pytest.mark.asyncio
async def test_media_server_ssrf_exact_allowlist_and_global_strictness() -> None:
    # Unallowlisted private IP rejected
    with pytest.raises(SSRFError):
        await validate_media_server_url_async("http://192.168.1.50:4533")

    # Exact allowlisted LAN IP permitted
    ok_url = await validate_media_server_url_async(
        "http://192.168.1.50:4533",
        allowlisted_lan_hosts=("192.168.1.50",),
    )
    assert ok_url == "http://192.168.1.50:4533"

    # Global SSRF guard remains strict even for the same host
    with pytest.raises(SSRFError):
        await validate_http_url_async("http://192.168.1.50:4533")

    # Allowlist is exact-match only (different IP or subdomain still rejected)
    with pytest.raises(SSRFError):
        await validate_media_server_url_async(
            "http://192.168.1.51:4533",
            allowlisted_lan_hosts=("192.168.1.50",),
        )

    # Cloud metadata host and IP are ALWAYS blocked even if erroneously allowlisted
    with pytest.raises(SSRFError):
        await validate_media_server_url_async(
            "http://169.254.169.254/latest/meta-data",
            allowlisted_lan_hosts=("169.254.169.254",),
        )
    with pytest.raises(SSRFError):
        await validate_media_server_url_async(
            "http://metadata.google.internal/computeMetadata/v1",
            allowlisted_lan_hosts=("metadata.google.internal",),
        )

    # DNS resolution returning private IP requires exact hostname allowlist
    async def _lan_dns(_host: str, _port: int) -> list[str]:
        return ["10.0.0.42"]

    with pytest.raises(SSRFError):
        await validate_media_server_url_async(
            "http://music.home.lan:4533",
            allowlisted_lan_hosts=("other.home.lan",),
            resolver=_lan_dns,
        )
    allowed = await validate_media_server_url_async(
        "http://music.home.lan:4533",
        allowlisted_lan_hosts=("music.home.lan",),
        resolver=_lan_dns,
    )
    assert allowed == "http://music.home.lan:4533"

    # Embedded URL credentials rejected
    with pytest.raises(SSRFError):
        await validate_media_server_url_async(
            "https://alice:secret@music.example.com",
            allowlisted_lan_hosts=("music.example.com",),
        )


@pytest.mark.asyncio
async def test_media_library_repo_encryption_relink_and_privacy(tmp_path: Path) -> None:
    db = DatabaseManager(tmp_path / "lib.db")
    await db.connect()
    try:
        repo = MediaLibraryRepository(db, encryption_secret="super-secret-app-key")
        prefs = UserPreferencesRepository(db)

        await repo.link_account(
            42,
            service="subsonic",
            server_url="https://music.example.com/",
            username="alice",
            secret="my-navidrome-password",
        )

        # Plaintext password must never be stored in SQLite
        cur = await db.conn.execute(
            "SELECT secret_encrypted FROM media_library_accounts WHERE user_id = 42"
        )
        row = await cur.fetchone()
        assert row is not None
        assert "my-navidrome-password" not in str(row["secret_encrypted"])
        assert str(row["secret_encrypted"]).startswith("v1:")

        acc = await repo.get_account(42)
        assert acc is not None
        assert acc.service == "subsonic"
        assert acc.server_url == "https://music.example.com"
        assert acc.username == "alice"
        assert acc.secret == "my-navidrome-password"

        # Privacy export includes safe metadata only (no secret / ciphertext)
        exported = await prefs.export_user_data(42)
        assert exported["media_library"] is not None
        assert exported["media_library"]["service"] == "subsonic"
        assert "secret" not in exported["media_library"]
        assert "my-navidrome-password" not in str(exported)
        assert str(row["secret_encrypted"]) not in str(exported)

        # Wrong encryption key marks needs_relink=1 and returns None
        wrong_repo = MediaLibraryRepository(db, encryption_secret="different-key")
        assert await wrong_repo.get_account(42) is None
        meta = await wrong_repo.get_metadata(42)
        assert meta is not None and meta["needs_relink"] is True

        # Privacy delete removes account row
        counts = await prefs.delete_user_data(42)
        assert counts["media_library_accounts"] == 1
        assert await repo.get_metadata(42) is None
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_subsonic_and_jellyfin_clients_mocked() -> None:
    sub = SubsonicClient(
        server_url="http://192.168.1.50:4533",
        username="alice",
        password="pw",
        owner_user_id=7,
        allowlisted_lan_hosts=("192.168.1.50",),
    )

    async def _sub_fetch(url: str, *, headers=None):
        if "/rest/ping" in url:
            return 200, {"subsonic-response": {"status": "ok"}}
        if "/rest/search3" in url and "songCount=5" in url:
            return 200, {
                "subsonic-response": {
                    "status": "ok",
                    "searchResult3": {
                        "song": [
                            {
                                "id": "s1",
                                "title": "Midnight City",
                                "artist": "M83",
                                "album": "Hurry Up",
                                "duration": 243,
                            }
                        ]
                    },
                }
            }
        if "/rest/search3" in url and "albumCount=5" in url:
            return 200, {
                "subsonic-response": {
                    "status": "ok",
                    "searchResult3": {
                        "album": [{"id": "a1", "name": "Hurry Up", "artist": "M83", "songCount": 2}]
                    },
                }
            }
        if "/rest/getAlbum" in url:
            return 200, {
                "subsonic-response": {
                    "status": "ok",
                    "album": {
                        "name": "Hurry Up",
                        "song": [{"id": "s1", "title": "Intro", "artist": "M83", "duration": 322}],
                    },
                }
            }
        if "/rest/getPlaylists" in url:
            return 200, {
                "subsonic-response": {
                    "status": "ok",
                    "playlists": {"playlist": [{"id": "p1", "name": "Roadtrip", "songCount": 1}]},
                }
            }
        if "/rest/getPlaylist" in url:
            return 200, {
                "subsonic-response": {
                    "status": "ok",
                    "playlist": {
                        "name": "Roadtrip",
                        "entry": [{"id": "s2", "title": "Outro", "artist": "M83", "duration": 240}],
                    },
                }
            }
        return 404, {}

    with patch.object(sub, "_fetch_json", side_effect=_sub_fetch):
        ok, _ = await sub.ping()
        assert ok is True
        songs = await sub.search_songs("Midnight", limit=5)
        assert len(songs) == 1
        assert songs[0].provider == "library"
        assert songs[0].webpage_url == "library://subsonic/7/s1"
        assert parse_library_uri(songs[0].webpage_url) == ("subsonic", 7, "s1")
        assert "pw" not in songs[0].webpage_url
        albums = await sub.search_albums("Hurry", limit=5)
        assert albums[0].id == "a1"
        alb_title, alb_tracks = await sub.get_album_tracks("a1")
        assert alb_title == "Hurry Up" and len(alb_tracks) == 1
        playlists = await sub.list_playlists()
        assert playlists[0].name == "Roadtrip"
        pl_name, pl_tracks = await sub.get_playlist_tracks("p1")
        assert pl_name == "Roadtrip" and len(pl_tracks) == 1

    # Jellyfin keeps API key in header only, never in stream URL or webpage_url
    jf = JellyfinClient(
        server_url="http://192.168.1.60:8096",
        api_key="jf-secret-key",
        owner_user_id=9,
        allowlisted_lan_hosts=("192.168.1.60",),
    )

    async def _jf_fetch(url: str, *, headers=None):
        assert headers and headers.get("X-Emby-Token") == "jf-secret-key"
        if "/System/Info" in url:
            return 200, {"ServerName": "HomeJelly"}
        if "IncludeItemTypes=Audio" in url:
            return 200, {
                "Items": [
                    {
                        "Id": "item-99",
                        "Name": "Resonance",
                        "Artists": ["HOME"],
                        "Album": "Odyssey",
                        "RunTimeTicks": 212_000_0000,
                    }
                ]
            }
        if "IncludeItemTypes=Playlist" in url:
            return 200, {"Items": [{"Id": "jf-pl-1", "Name": "Synth", "ChildCount": 1}]}
        return 404, {}

    with patch.object(jf, "_fetch_json", side_effect=_jf_fetch):
        ok, msg = await jf.ping()
        assert ok is True and "HomeJelly" in msg
        jf_songs = await jf.search_songs("Resonance", limit=5)
        assert jf_songs[0].duration == 212
        assert jf_songs[0].webpage_url == "library://jellyfin/9/item-99"
        stream_url, headers = jf.resolve_stream_spec("item-99")
        assert "jf-secret-key" not in stream_url
        assert headers == {"X-Emby-Token": "jf-secret-key"}
        jf_pls = await jf.list_playlists()
        assert jf_pls[0].name == "Synth"


@pytest.mark.asyncio
async def test_media_resolver_library_stream_and_source_toggle(tmp_path: Path) -> None:
    db = DatabaseManager(tmp_path / "res.db")
    await db.connect()
    try:
        repo = MediaLibraryRepository(db, encryption_secret="resolver-secret")
        await repo.link_account(
            11,
            service="jellyfin",
            server_url="http://192.168.1.77:8096",
            username="",
            secret="token-xyz",
        )
        track = TrackMetadata(
            track_id="jellyfin:abc",
            title="Track",
            artist="Artist",
            webpage_url="library://jellyfin/11/abc",
            provider="library",
            needs_stream_refresh=True,
        )
        ready = await resolve_library_stream(
            track,
            library_repo=repo,
            allowlisted_lan_hosts=("192.168.1.77",),
        )
        assert ready.stream_url == "http://192.168.1.77:8096/Audio/abc/stream?static=true"
        assert ready.http_headers == {"X-Emby-Token": "token-xyz"}
        assert ready.needs_stream_refresh is False

        resolver = MediaResolver(
            ytdlp=MagicMock(),
            direct=MagicMock(),
            metadata=MagicMock(),
            http_session=MagicMock(),
            registry=ProviderRegistry(),
            library_repo=repo,
            allowlisted_lan_hosts=("192.168.1.77",),
        )
        with pytest.raises(TrackUnavailableError):
            await resolver.ensure_stream_ready(track, disabled_sources_csv="library")

        # Unallowlisted host rejected at playback time
        with pytest.raises(SSRFError):
            await resolve_library_stream(track, library_repo=repo, allowlisted_lan_hosts=())
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_library_cog_status_and_unlink(tmp_path: Path) -> None:
    db = DatabaseManager(tmp_path / "cog.db")
    await db.connect()
    try:
        repo = MediaLibraryRepository(db, encryption_secret="cog-secret")
        await repo.link_account(
            100,
            service="subsonic",
            server_url="http://192.168.1.88:4533",
            username="bob",
            secret="secret-pw",
        )
        bot = SimpleNamespace(
            media_library_repo=repo,
            config=SimpleNamespace(allowlisted_lan_hosts=("192.168.1.88",)),
        )
        cog = LibraryCog(bot)  # type: ignore[arg-type]

        def _make_interaction():
            sent: list[dict] = []
            resp = SimpleNamespace(
                send_message=AsyncMock(side_effect=lambda **kw: sent.append(kw)),
            )
            return SimpleNamespace(
                guild=None,
                user=SimpleNamespace(id=100),
                response=resp,
                sent=sent,
            )

        st_ix = _make_interaction()
        await cog.status_cmd.callback(cog, st_ix)  # type: ignore[arg-type]
        assert "Subsonic" in (st_ix.sent[0]["embed"].description or "")
        assert "secret-pw" not in (st_ix.sent[0]["embed"].description or "")

        un_ix = _make_interaction()
        await cog.unlink_cmd.callback(cog, un_ix)  # type: ignore[arg-type]
        assert await repo.get_metadata(100) is None
    finally:
        await db.close()
