"""Tests for Spotify OAuth state, encrypted tokens, API client, cog, and callback."""

from __future__ import annotations

from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from urllib.parse import parse_qs, urlparse

import pytest

from helpers import FakeChannel, FakeGuild, FakeInteraction, FakeMember, FakeVoiceClient
from szeckbot.audio.player import GuildPlayer
from szeckbot.cogs.spotify import SpotifyCog, SpotifyPlaylistSelectView
from szeckbot.config import BotConfig
from szeckbot.db.database import DatabaseManager
from szeckbot.db.repositories import (
    SettingsRepository,
    SpotifyRepository,
    UserPreferencesRepository,
)
from szeckbot.providers.spotify import (
    SpotifyAPIError,
    SpotifyClient,
    SpotifyPlaylist,
    SpotifyToken,
    SpotifyTrack,
    SpotifyUser,
    parse_playlist_items,
    parse_playlist_object,
)
from szeckbot.security.oauth_state import build_oauth_state, verify_oauth_state


def test_oauth_state_roundtrip_expiry_tamper() -> None:
    secret = "test-state-secret"
    token = build_oauth_state(secret, 12345, ttl_seconds=900)
    verified = verify_oauth_state(secret, token)
    assert verified is not None and verified[0] == 12345
    assert verify_oauth_state("other-secret", token) is None
    assert verify_oauth_state(secret, token + "x") is None
    assert verify_oauth_state(secret, "garbage") is None
    assert verify_oauth_state(secret, None) is None
    expired = build_oauth_state(secret, 12345, ttl_seconds=1)
    with patch("szeckbot.security.oauth_state.time.time", return_value=10**12):
        assert verify_oauth_state(secret, expired) is None
    with pytest.raises(ValueError):
        build_oauth_state("  ", 1)


def test_spotify_response_parsers() -> None:
    pl = parse_playlist_object(
        {
            "id": "abc",
            "name": "My Mix",
            "items": {"total": 12},
            "external_urls": {"spotify": "https://open.spotify.com/playlist/abc"},
            "owner": {"display_name": "Listener"},
            "images": [{"url": "https://i.scdn.co/image/x"}],
        }
    )
    assert pl is not None
    assert pl.track_count == 12 and pl.owner_name == "Listener"
    assert parse_playlist_object(None) is None
    assert parse_playlist_object({"id": "", "name": "x"}) is None
    tracks = parse_playlist_items(
        {
            "items": [
                {
                    "item": {
                        "id": "t1",
                        "type": "track",
                        "name": "Song",
                        "artists": [{"name": "A"}, {"name": "B"}],
                        "duration_ms": 125000,
                        "external_urls": {"spotify": "https://open.spotify.com/track/t1"},
                        "album": {"images": [{"url": "https://i.scdn.co/image/t"}]},
                    }
                },
                {"is_local": True, "item": {"id": "local", "name": "Local"}},
                {"item": {"id": "ep", "type": "episode", "name": "Podcast"}},
                {"track": {"id": "t2", "type": "track", "name": "Legacy"}},
                "garbage",
            ]
        }
    )
    assert [t.id for t in tracks] == ["t1", "t2"]
    assert tracks[0].artist == "A, B" and tracks[0].duration == 125
    assert tracks[1].artist == "Unknown"


class _Resp:
    def __init__(self, status: int, body: object) -> None:
        self.status = status
        self._body = body

    async def json(self, content_type=None):
        return self._body

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False


class _Session:
    def __init__(self, routes: dict[tuple[str, str], tuple[int, object]]) -> None:
        self.routes = routes
        self.calls: list[tuple[str, str, dict | None]] = []

    def request(self, method: str, url: str, *, headers=None, data=None, **kwargs):
        self.calls.append((method, url, data))
        path = urlparse(url)
        key = (method, path.path + (("?" + path.query) if path.query else ""))
        if key in self.routes:
            status, body = self.routes[key]
        else:
            for (m, p), val in self.routes.items():
                if m == method and path.path == p.split("?")[0]:
                    status, body = val
                    break
            else:
                status, body = 404, {"error": "not_found"}
        return _Resp(status, body)


async def test_spotify_client_authorization_and_api_calls() -> None:
    client = SpotifyClient(
        client_id="cid",
        client_secret="csecret",
        redirect_uri="http://127.0.0.1:3000/api/bot/auth/spotify/callback",
    )
    assert client.configured is True
    url = client.authorization_url("state123")
    parsed = parse_qs(urlparse(url).query)
    assert parsed["client_id"] == ["cid"]
    assert parsed["state"] == ["state123"]
    assert parsed["redirect_uri"] == [client.redirect_uri]
    assert "playlist-read-private" in parsed["scope"][0]

    session = _Session(
        {
            ("POST", "/api/token"): (
                200,
                {
                    "access_token": "at",
                    "refresh_token": "rt",
                    "expires_in": 3600,
                    "scope": "playlist-read-private",
                },
            ),
            ("GET", "/v1/me"): (200, {"id": "u1", "display_name": "Listener"}),
            ("GET", "/v1/me/playlists"): (
                200,
                {"items": [{"id": "p1", "name": "Mix", "items": {"total": 2}}]},
            ),
            ("GET", "/v1/playlists/p1"): (
                200,
                {
                    "id": "p1",
                    "name": "Mix",
                    "external_urls": {"spotify": "https://open.spotify.com/playlist/p1"},
                },
            ),
            ("GET", "/v1/playlists/p1/items"): (
                200,
                {
                    "total": 1,
                    "items": [
                        {
                            "item": {
                                "id": "t1",
                                "name": "Track",
                                "artists": [{"name": "Artist"}],
                                "duration_ms": 60000,
                            }
                        }
                    ],
                },
            ),
        }
    )
    token, user = await client.exchange_code(session, code="code1")  # type: ignore[arg-type]
    assert token.access_token == "at" and token.refresh_token == "rt"
    assert user.display_name == "Listener"

    refreshed = await client.refresh_token(session, refresh_token="rt")  # type: ignore[arg-type]
    assert refreshed.refresh_token == "rt"

    pls = await client.list_playlists(session, "at")  # type: ignore[arg-type]
    assert pls and pls[0].name == "Mix"

    pl, tracks = await client.get_playlist(session, "at", "p1")  # type: ignore[arg-type]
    assert pl.id == "p1" and len(tracks) == 1
    assert any("/playlists/p1/items" in c[1] for c in session.calls)

    with pytest.raises(SpotifyAPIError):
        await client.get_playlist(session, "at", "../../bad")  # type: ignore[arg-type]
    error_session = _Session(
        {("POST", "/api/token"): (400, {"error": "invalid_grant", "error_description": "Bad code"})}
    )
    with pytest.raises(SpotifyAPIError, match="Bad code"):
        await client.exchange_code(error_session, code="x")  # type: ignore[arg-type]


async def test_spotify_repository_encryption_update_export_delete(tmp_path) -> None:
    db = DatabaseManager(tmp_path / "spotify.db")
    await db.connect()
    try:
        repo = SpotifyRepository(db, encryption_secret="spot-secret")
        assert repo.can_store is True
        await repo.link_account(
            42,
            spotify_user_id="spot42",
            display_name="Listener",
            access_token="access-secret",
            refresh_token="refresh-secret",
            expires_at=1234.0,
            scope="playlist-read-private",
        )
        cur = await db.conn.execute(
            "SELECT access_token_encrypted, refresh_token_encrypted FROM spotify_accounts WHERE user_id = 42"
        )
        row = await cur.fetchone()
        assert "access-secret" not in row[0] and "refresh-secret" not in row[1]
        account = await repo.get_account(42)
        assert account is not None and account.access_token == "access-secret"
        assert "access-secret" not in repr(account) and "refresh-secret" not in repr(account)
        assert await repo.get_display_name(42) == "Listener"

        assert await repo.update_tokens(42, access_token="new-access", expires_at=9999.0) is True
        updated = await repo.get_account(42)
        assert updated.access_token == "new-access" and updated.refresh_token == "refresh-secret"
        assert (
            await repo.update_tokens(
                42, access_token="a2", expires_at=1.0, refresh_token="new-refresh"
            )
            is True
        )
        assert (await repo.get_account(42)).refresh_token == "new-refresh"

        wrong = SpotifyRepository(db, encryption_secret="different")
        assert await wrong.get_account(42) is None
        with pytest.raises(ValueError):
            await SpotifyRepository(db, encryption_secret="").link_account(
                1,
                spotify_user_id="x",
                display_name="x",
                access_token="a",
                refresh_token="r",
                expires_at=1.0,
            )

        prefs = UserPreferencesRepository(db)
        exported = await prefs.export_user_data(42)
        assert exported["spotify_display_name"] == "Listener"
        assert "new-access" not in str(exported)
        counts = await prefs.delete_user_data(42)
        assert counts["spotify_accounts"] == 1
        assert await repo.get_account(42) is None
        assert await repo.unlink_account(42) is False
    finally:
        await db.close()


async def _cog_env(db_manager: DatabaseManager):
    settings_repo = SettingsRepository(db_manager)
    prefs_repo = UserPreferencesRepository(db_manager)
    spotify_repo = SpotifyRepository(db_manager, encryption_secret="secret")
    ch = FakeChannel(81, "Music", members=[])
    guild = FakeGuild(160, "Spotify Guild")
    guild.voice_client = FakeVoiceClient(ch)
    user = FakeMember(1001, "Listener", guild_obj=guild, voice_channel=ch)
    ch.members = [user]
    token_state = {"access": "token1", "refresh": "refresh1", "expires": 9999999999.0}

    client = SimpleNamespace(
        configured=True,
        redirect_uri="http://127.0.0.1:3000/api/bot/auth/spotify/callback",
        authorization_url=lambda state: f"https://accounts.spotify.com/authorize?state={state}",
        refresh_token=AsyncMock(
            return_value=SpotifyToken(
                access_token="fresh", refresh_token="refresh2", expires_at=9999999999.0
            )
        ),
        list_playlists=AsyncMock(
            return_value=[
                SpotifyPlaylist(
                    id="p1",
                    name="Road Trip",
                    url="https://open.spotify.com/playlist/p1",
                    track_count=2,
                )
            ]
        ),
        get_playlist=AsyncMock(
            return_value=(
                SpotifyPlaylist(
                    id="p1",
                    name="Road Trip",
                    url="https://open.spotify.com/playlist/p1",
                    track_count=2,
                ),
                [
                    SpotifyTrack(
                        id="t1",
                        title="Song One",
                        artist="Artist",
                        duration=180,
                        url="https://open.spotify.com/track/t1",
                        thumbnail_url="https://i.scdn.co/image/a",
                    ),
                    SpotifyTrack(
                        id="t2",
                        title="Too Long",
                        artist="Artist",
                        duration=9000,
                        url="https://open.spotify.com/track/t2",
                    ),
                ],
            )
        ),
    )
    bot = SimpleNamespace(
        settings_repo=settings_repo,
        user_prefs_repo=prefs_repo,
        spotify_repo=spotify_repo,
        spotify_client=client,
        config=SimpleNamespace(
            session_secret="secret", discord_token="token", spotify_redirect_uri=client.redirect_uri
        ),
        http_session=object(),
        svc_token_state=token_state,
        provider_registry=None,
        refresh_now_playing_panel=AsyncMock(),
        send_now_playing_panel=AsyncMock(),
        track_task=lambda coro, **kw: getattr(coro, "close", lambda: None)(),
        get_guild=lambda gid: guild if gid == guild.id else None,
        get_channel=lambda cid: None,
    )
    player = GuildPlayer(bot, guild.id)  # type: ignore[arg-type]
    player.enqueue_and_play = AsyncMock(return_value=(True, []))  # type: ignore[method-assign]
    bot.players = SimpleNamespace(
        for_interaction=lambda interaction: player,
        for_voice=lambda gid, cid: player,
        get=lambda gid, **kw: player,
        get_existing=lambda gid, **kw: player,
        all_for_guild=lambda gid: [player],
    )
    return bot, player, guild, ch, user


async def test_spotify_cog_linking_listing_and_playing(db_manager: DatabaseManager) -> None:
    bot, player, guild, ch, user = await _cog_env(db_manager)
    cog = SpotifyCog(bot)  # type: ignore[arg-type]

    # Unconfigured paths.
    bot.spotify_client.configured = False
    unconf = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await cog.link_cmd.callback(cog, unconf)  # type: ignore[arg-type]
    assert "Not Configured" in unconf.response.sent[0]["embed"].title
    unconf2 = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await cog.playlists_cmd.callback(cog, unconf2)  # type: ignore[arg-type]
    assert "Not Configured" in unconf2.response.sent[0]["embed"].title
    bot.spotify_client.configured = True

    link = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await cog.link_cmd.callback(cog, link)  # type: ignore[arg-type]
    desc = link.response.sent[0]["embed"].description
    assert "accounts.spotify.com/authorize" in desc
    assert "Premium" in desc and "test users" in desc

    status_unlinked = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await cog.status_cmd.callback(cog, status_unlinked)  # type: ignore[arg-type]
    assert "Not linked" in status_unlinked.response.sent[0]["embed"].description

    await bot.spotify_repo.link_account(
        user.id,
        spotify_user_id="spot1",
        display_name="Spotify Listener",
        access_token="access",
        refresh_token="refresh",
        expires_at=9999999999.0,
    )
    status_linked = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await cog.status_cmd.callback(cog, status_linked)  # type: ignore[arg-type]
    assert "Spotify Listener" in status_linked.response.sent[0]["embed"].description

    # Expired token refresh path.
    await bot.spotify_repo.update_tokens(user.id, access_token="old", expires_at=0.0)
    await bot.spotify_repo.update_tokens(user.id, access_token="old", expires_at=0.0)
    # Note: second update keeps old refresh token; force account expiry by SQL.
    async with db_manager.lock:
        await db_manager.conn.execute(
            "UPDATE spotify_accounts SET expires_at = 0 WHERE user_id = ?", (user.id,)
        )
        await db_manager.conn.commit()
    playlists = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await cog.playlists_cmd.callback(cog, playlists)  # type: ignore[arg-type]
    assert playlists.response.deferred and playlists.followup.sent
    view = playlists.followup.sent[0]["view"]
    assert isinstance(view, SpotifyPlaylistSelectView)
    bot.spotify_client.refresh_token.assert_awaited()

    # Playlist selection from the view (owner only check + queueing).
    wrong = FakeInteraction(
        user=FakeMember(999, "Other", guild_obj=guild, voice_channel=ch),
        guild=guild,
        channel=ch,
        client=bot,
    )
    await view.handle_selection(wrong, ["0"])  # type: ignore[arg-type]
    assert "Not Your" in wrong.response.sent[0]["embed"].title
    await bot.settings_repo.update_settings(160, max_track_duration=600)
    selected = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await view.handle_selection(selected, ["0"])  # type: ignore[arg-type]
    assert selected.response.deferred and selected.edits
    queued = player.enqueue_and_play.await_args.args[0]
    assert len(queued) == 1
    assert queued[0].metadata.provider == "spotify"
    assert queued[0].metadata.search_query == "Artist - Song One"
    assert queued[0].metadata.needs_stream_refresh is True
    assert "over duration limit" in selected.edits[0]["embed"].description

    cancel_wrong = FakeInteraction(
        user=FakeMember(999, "Other", guild_obj=guild, voice_channel=ch),
        guild=guild,
        channel=ch,
        client=bot,
    )
    await view.cancel_btn.callback(cancel_wrong)  # type: ignore[arg-type]
    assert "Not Your" in cancel_wrong.response.sent[0]["embed"].title
    cancel = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await view.cancel_btn.callback(cancel)  # type: ignore[arg-type]
    assert cancel.response.edited

    # /spotify play by name and by ID; missing/error paths.
    play = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await cog.play_cmd.callback(cog, play, "road")  # type: ignore[arg-type]
    assert play.response.deferred and play.followup.sent
    assert "Spotify Playlist Queued" in play.followup.sent[0]["embed"].title
    play_id = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await cog.play_cmd.callback(cog, play_id, "p1")  # type: ignore[arg-type]
    assert play_id.followup.sent
    bot.spotify_client.list_playlists = AsyncMock(return_value=[])  # type: ignore[attr-defined]
    missing = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await cog.play_cmd.callback(cog, missing, "Nope")  # type: ignore[arg-type]
    assert "Unavailable" in missing.followup.sent[0]["embed"].title
    bot.spotify_client.list_playlists = AsyncMock(  # type: ignore[attr-defined]
        side_effect=SpotifyAPIError("rate limited", status_code=429)
    )
    api_fail = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await cog.play_cmd.callback(cog, api_fail, "Road Trip")  # type: ignore[arg-type]
    assert "Unavailable" in api_fail.followup.sent[0]["embed"].title

    # Empty playlist path.
    bot.spotify_client.list_playlists = AsyncMock(  # type: ignore[attr-defined]
        return_value=[
            SpotifyPlaylist(id="p1", name="Road Trip", url="https://open.spotify.com/playlist/p1")
        ]
    )
    bot.spotify_client.get_playlist = AsyncMock(  # type: ignore[attr-defined]
        return_value=(
            SpotifyPlaylist(id="p1", name="Road Trip", url="https://open.spotify.com/playlist/p1"),
            [],
        )
    )
    empty = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await cog.play_cmd.callback(cog, empty, "Road Trip")  # type: ignore[arg-type]
    assert "Empty Playlist" in empty.followup.sent[0]["embed"].title

    # Unlink paths.
    unlink = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await cog.unlink_cmd.callback(cog, unlink)  # type: ignore[arg-type]
    assert "Unlinked" in unlink.response.sent[0]["embed"].title
    unlink2 = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await cog.unlink_cmd.callback(cog, unlink2)  # type: ignore[arg-type]
    assert "No Spotify account" in unlink2.response.sent[0]["embed"].description


async def test_spotify_oauth_callback_route(bot_config: BotConfig) -> None:
    from test_web_api import _make_test_env

    cfg = replace(
        bot_config,
        session_secret="state-secret",
        spotify_client_id="cid",
        spotify_client_secret="csec",
        spotify_redirect_uri="http://127.0.0.1:3000/api/bot/auth/spotify/callback",
    )
    bot, client, _sessions, _ = await _make_test_env(cfg)
    try:
        state = build_oauth_state("state-secret", 1001)
        bot.spotify_client.exchange_code = AsyncMock(  # type: ignore[method-assign]
            return_value=(
                SpotifyToken(access_token="at", refresh_token="rt", expires_at=9999999999.0),
                SpotifyUser(id="spot1", display_name="Listener"),
            )
        )
        bad = await client.get("/api/auth/spotify/callback?code=x&state=bad")
        assert bad.status == 400
        cancelled = await client.get("/api/auth/spotify/callback?error=access_denied")
        assert cancelled.status == 400
        import re

        ok = await client.get(f"/api/auth/spotify/callback?code=code1&state={state}")
        assert ok.status == 200
        text = await ok.text()
        assert "Confirm Spotify Link in Discord" in text and "Listener" in text
        code_match = re.search(r"\b([A-HJ-NP-Z2-9]{4}-[A-HJ-NP-Z2-9]{4})\b", text)
        assert code_match is not None, text
        confirm_code = code_match.group(1)
        # Callback alone must NEVER save the Spotify account link.
        assert await bot.spotify_repo.get_account(1001) is None
        # Another Discord user cannot claim the code.
        assert (
            bot.pending_links.consume(user_id=9999, provider="spotify", code=confirm_code) is None
        )
        # Initiating Discord user can claim it exactly once.
        claimed = bot.pending_links.consume(user_id=1001, provider="spotify", code=confirm_code)
        assert claimed is not None and claimed["access_token"] == "at"
        assert (
            bot.pending_links.consume(user_id=1001, provider="spotify", code=confirm_code) is None
        )
        replay = await client.get(f"/api/auth/spotify/callback?code=code1&state={state}")
        assert replay.status == 400
        bot.spotify_client.exchange_code = AsyncMock(
            side_effect=SpotifyAPIError("bad", status_code=400)
        )  # type: ignore[method-assign]
        state2 = build_oauth_state("state-secret", 1002)
        failed = await client.get(f"/api/auth/spotify/callback?code=bad&state={state2}")
        assert failed.status == 502
    finally:
        await client.close()
        await bot.close()


async def test_spotify_access_token_refreshes_when_expired(db_manager: DatabaseManager) -> None:
    bot, _player, _guild, _ch, user = await _cog_env(db_manager)
    cog = SpotifyCog(bot)  # type: ignore[arg-type]
    await bot.spotify_repo.link_account(
        user.id,
        spotify_user_id="spot1",
        display_name="Listener",
        access_token="expired-token",
        refresh_token="refresh-old",
        expires_at=0.0,
    )
    # list_playlists goes through _access_token -> refresh_token -> update_tokens.
    token = await cog._access_token(user.id)
    assert token == "fresh"
    refreshed_account = await bot.spotify_repo.get_account(user.id)
    assert refreshed_account is not None
    assert refreshed_account.access_token == "fresh"
    assert refreshed_account.refresh_token == "refresh2"
    bot.spotify_client.refresh_token.assert_awaited_once()

    # Unlinked account raises actionable SpotifyAPIError.
    with pytest.raises(SpotifyAPIError, match="/spotify link"):
        await cog._access_token(999)
