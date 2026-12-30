"""Tests for ListenBrainz encrypted linking, API client payloads, player hooks, and privacy."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from helpers import FakeInteraction
from szeckbot.audio.player import GuildPlayer
from szeckbot.audio.queue import QueuedTrack
from szeckbot.audio.state import PlayerState
from szeckbot.db.repositories import ListenBrainzRepository, UserPreferencesRepository
from szeckbot.providers.listenbrainz import ListenBrainzClient, ListenBrainzResult
from szeckbot.providers.models import TrackMetadata


async def test_listenbrainz_repository_encrypts_and_unlinks(db_manager) -> None:
    repo = ListenBrainzRepository(db_manager, encryption_secret="secret-one")
    assert repo.can_store is True
    assert await repo.get_account(42) is None
    assert await repo.get_username(42) is None

    assert await repo.link_account(42, "listener", "super-secret-token") is True
    cur = await db_manager.conn.execute(
        "SELECT username, token_encrypted FROM listenbrainz_accounts WHERE user_id = ?",
        (42,),
    )
    row = await cur.fetchone()
    assert row is not None
    assert row["username"] == "listener"
    assert "super-secret-token" not in row["token_encrypted"]

    account = await repo.get_account(42)
    assert account is not None
    assert account.username == "listener"
    assert account.token == "super-secret-token"
    assert "super-secret-token" not in repr(account)
    assert await repo.needs_relink(42) is False

    # A repository with a different secret cannot decrypt and flags relink.
    wrong = ListenBrainzRepository(db_manager, encryption_secret="other-secret")
    assert await wrong.get_account(42) is None
    assert await wrong.needs_relink(42) is True
    assert await wrong.get_username(42) == "listener"

    # Relinking with the current secret clears the relink flag.
    await repo.link_account(42, "listener", "new-token")
    assert await repo.needs_relink(42) is False
    assert (await repo.get_account(42)).token == "new-token"

    assert await repo.unlink_account(42) is True
    assert await repo.unlink_account(42) is False
    assert await repo.get_account(42) is None


async def test_listenbrainz_repository_requires_secret(db_manager) -> None:
    repo = ListenBrainzRepository(db_manager, encryption_secret="")
    assert repo.can_store is False
    with pytest.raises(ValueError):
        await repo.link_account(1, "u", "token")


async def test_listenbrainz_privacy_export_and_delete(db_manager) -> None:
    repo = ListenBrainzRepository(db_manager, encryption_secret="secret-one")
    await repo.link_account(42, "listener", "secret-token-value")
    prefs_repo = UserPreferencesRepository(db_manager)
    await prefs_repo.update_preferences(42, listenbrainz_enabled=False)
    prefs = await prefs_repo.get_preferences(42)
    assert prefs.listenbrainz_enabled is False

    exported = await prefs_repo.export_user_data(42)
    assert exported["listenbrainz_username"] == "listener"
    assert exported["listenbrainz_needs_relink"] is False
    assert exported["preferences"]["listenbrainz_enabled"] is False
    serialized = repr(exported)
    assert "secret-token-value" not in serialized
    assert "token_encrypted" not in serialized

    counts = await prefs_repo.delete_user_data(42)
    assert counts["listenbrainz_accounts"] == 1
    assert await repo.get_account(42) is None


class _FakeResp:
    def __init__(self, status: int = 200, body: bytes = b"{}") -> None:
        self.status = status
        self._body = body

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    @property
    def content(self):
        body = self._body

        class _Content:
            async def read(self, limit: int) -> bytes:
                return body[:limit]

        return _Content()


class _FakePostSession:
    def __init__(self, status: int = 200, body: bytes = b"{}") -> None:
        self.status = status
        self.body = body
        self.calls: list[dict] = []

    def post(self, url: str, *, json=None, headers=None, timeout=None, allow_redirects=True):
        self.calls.append(
            {
                "url": url,
                "json": json,
                "headers": dict(headers or {}),
                "allow_redirects": allow_redirects,
            }
        )
        return _FakeResp(self.status, self.body)


async def test_listenbrainz_client_validate_and_submit_payloads(monkeypatch) -> None:
    client = ListenBrainzClient()
    calls: list[dict] = []

    async def fake_fetch_json(session, url, **kwargs):
        calls.append({"url": url, "kwargs": kwargs})
        if "bad" in kwargs["headers"]["Authorization"]:
            return 200, {"valid": False, "message": "Invalid token"}
        return 200, {"valid": True, "user_name": "listener"}

    monkeypatch.setattr("szeckbot.providers.listenbrainz.safe_fetch_json", fake_fetch_json)
    ok = await client.validate_token(object(), token="good-token")  # type: ignore[arg-type]
    assert ok.ok is True and ok.username == "listener"
    assert calls[0]["url"].endswith("/validate-token")
    assert calls[0]["kwargs"]["headers"]["Authorization"] == "Token good-token"
    assert calls[0]["kwargs"]["allowed_hosts"] == {"api.listenbrainz.org"}

    bad = await client.validate_token(object(), token="bad-token")  # type: ignore[arg-type]
    assert bad.ok is False and "Invalid" in bad.message
    empty = await client.validate_token(object(), token="  ")  # type: ignore[arg-type]
    assert empty.ok is False

    session = _FakePostSession()
    now = await client.submit_now_playing(
        session,  # type: ignore[arg-type]
        token="user-token",
        artist="Boards of Canada",
        track="Roygbiv",
        duration_seconds=200,
        album="Music Has the Right to Children",
    )
    assert now.ok is True
    assert session.calls[0]["allow_redirects"] is False
    assert session.calls[0]["headers"]["Authorization"] == "Token user-token"
    assert session.calls[0]["json"] == {
        "listen_type": "playing_now",
        "payload": [
            {
                "track_metadata": {
                    "artist_name": "Boards of Canada",
                    "track_name": "Roygbiv",
                    "release_name": "Music Has the Right to Children",
                    "additional_info": {"duration_ms": 200000},
                }
            }
        ],
    }

    single = await client.submit_listen(
        session,  # type: ignore[arg-type]
        token="user-token",
        artist="A",
        track="B",
        listened_at_unix=1700000000,
    )
    assert single.ok is True
    assert session.calls[1]["json"]["listen_type"] == "single"
    assert session.calls[1]["json"]["payload"][0]["listened_at"] == 1700000000

    failing = _FakePostSession(status=401, body=b"invalid token")
    res = await client.submit_listen(
        failing,
        token="t",
        artist="A",
        track="B",  # type: ignore[arg-type]
    )
    assert res.ok is False and res.status_code == 401
    assert "invalid token" in res.message


def _track(*, duration: int = 200, provider: str = "youtube", requester_id: int = 7) -> QueuedTrack:
    return QueuedTrack(
        metadata=TrackMetadata(
            track_id="t-lb",
            title="Roygbiv",
            artist="Boards of Canada",
            webpage_url="https://example.com/roygbiv",
            provider=provider,
            duration=duration,
            album="Music Has the Right to Children",
        ),
        requester_id=requester_id,
        requester_name="Listener",
        request_channel_id=1,
    )


def _player_with_listenbrainz(
    *, enabled: bool = True, needs_relink: bool = False
) -> tuple[GuildPlayer, MagicMock, MagicMock, MagicMock, list]:
    account = SimpleNamespace(token="lb-token", username="listener", needs_relink=needs_relink)
    repo = MagicMock()
    repo.can_store = True
    repo.get_account = AsyncMock(return_value=account)
    client = MagicMock()
    client.submit_now_playing = AsyncMock(
        return_value=ListenBrainzResult(ok=True, status_code=200, message="ok")
    )
    client.submit_listen = AsyncMock(
        return_value=ListenBrainzResult(ok=True, status_code=200, message="ok")
    )
    prefs = MagicMock()
    prefs.get_preferences = AsyncMock(return_value=SimpleNamespace(listenbrainz_enabled=enabled))
    tasks: list = []

    def _track_task(coro, name=""):
        tasks.append(coro)
        return None

    listener_member = SimpleNamespace(
        id=7, bot=False, voice=SimpleNamespace(self_deaf=False, deaf=False)
    )
    deaf_member = SimpleNamespace(
        id=8, bot=False, voice=SimpleNamespace(self_deaf=True, deaf=False)
    )
    bot_member = SimpleNamespace(id=9, bot=True, voice=SimpleNamespace(self_deaf=False, deaf=False))
    guild = SimpleNamespace(
        voice_client=SimpleNamespace(
            channel=SimpleNamespace(members=[listener_member, deaf_member, bot_member])
        )
    )
    fake_bot = SimpleNamespace(
        listenbrainz_repo=repo,
        listenbrainz_client=client,
        user_prefs_repo=prefs,
        http_session=object(),
        user=SimpleNamespace(id=999),
        get_guild=lambda _gid: guild,
        track_task=_track_task,
        settings_repo=SimpleNamespace(get_settings=AsyncMock()),
        refresh_now_playing_panel=AsyncMock(),
        config=SimpleNamespace(audio_backend="ffmpeg", sponsorblock_enabled=False),
        metrics=None,
        lavalink=None,
        orchestrator=None,
        skip_signal_repo=None,
        history_repo=SimpleNamespace(mark_status=AsyncMock(), record_play=AsyncMock()),
    )
    player = GuildPlayer(fake_bot, 1)  # type: ignore[arg-type]
    return player, client, repo, prefs, tasks


async def test_player_listenbrainz_now_playing_and_finalize() -> None:
    player, client, repo, _prefs, tasks = _player_with_listenbrainz()
    track = _track(duration=200)
    await player._send_listenbrainz_now_playing(track)
    assert repo.get_account.await_count == 1
    client.submit_now_playing.assert_awaited_once()
    kwargs = client.submit_now_playing.await_args.kwargs
    assert kwargs["token"] == "lb-token"
    assert kwargs["artist"] == "Boards of Canada"
    assert kwargs["track"] == "Roygbiv"
    assert kwargs["duration_seconds"] == 200
    assert kwargs["album"] == "Music Has the Right to Children"

    player.current = track
    player._lastfm_play_key = track.metadata.track_id
    player._lastfm_started_unix = 1_700_000_000
    player._lastfm_scrobbled = False
    player._base_position = 120.0
    player.state = PlayerState.PLAYING
    player._started_monotonic = None
    player._finalize_lastfm_track_locked()
    assert player._lastfm_scrobbled is True
    assert len(tasks) == 1
    await tasks[0]
    client.submit_listen.assert_awaited_once()
    kwargs = client.submit_listen.await_args.kwargs
    assert kwargs["token"] == "lb-token"
    assert kwargs["listened_at_unix"] == 1_700_000_000
    assert kwargs["duration_seconds"] == 200

    # Duplicate finalize is ignored.
    player._finalize_lastfm_track_locked()
    assert len(tasks) == 1

    # Radio/podcast/live tracks are never submitted.
    for bad in (
        _track(provider="radio"),
        _track(provider="podcast"),
    ):
        player.current = bad
        player._lastfm_play_key = bad.metadata.track_id + "x"
        player._lastfm_scrobbled = False
        player._finalize_lastfm_track_locked(played_seconds=200.0)
        assert len(tasks) == 1


async def test_player_listenbrainz_respects_opt_out_and_relink() -> None:
    player, client, _repo, _prefs, tasks = _player_with_listenbrainz(enabled=False)
    await player._send_listenbrainz_now_playing(_track())
    assert client.submit_now_playing.await_count == 0
    player.current = _track()
    player._lastfm_play_key = "t-lb"
    player._lastfm_scrobbled = False
    player._base_position = 150.0
    player.state = PlayerState.PLAYING
    player._started_monotonic = None
    player._finalize_lastfm_track_locked()
    assert len(tasks) == 1
    await tasks[0]
    assert client.submit_listen.await_count == 0

    player2, client2, _repo2, _prefs2, _tasks2 = _player_with_listenbrainz(needs_relink=True)
    await player2._send_listenbrainz_now_playing(_track())
    assert client2.submit_now_playing.await_count == 0

    player3, client3, repo3, _prefs3, _tasks3 = _player_with_listenbrainz()
    repo3.can_store = False
    await player3._send_listenbrainz_now_playing(_track())
    assert client3.submit_now_playing.await_count == 0


async def test_listenbrainz_cog_link_status_scrobbling_unlink(db_manager) -> None:
    from szeckbot.cogs.listenbrainz import ListenBrainzCog

    repo = ListenBrainzRepository(db_manager, encryption_secret="test-secret")
    client = MagicMock()
    client.validate_token = AsyncMock(
        return_value=ListenBrainzResult(ok=True, username="listener", message="ok")
    )
    prefs_repo = UserPreferencesRepository(db_manager)
    bot = SimpleNamespace(
        listenbrainz_repo=repo,
        listenbrainz_client=client,
        user_prefs_repo=prefs_repo,
        http_session=object(),
        settings_repo=SimpleNamespace(get_settings=AsyncMock()),
    )
    cog = ListenBrainzCog(bot)  # type: ignore[arg-type]

    def interaction() -> FakeInteraction:
        return FakeInteraction(
            user=SimpleNamespace(id=55, __str__=lambda self: "User#0055"),
            guild=None,
            channel=SimpleNamespace(id=1),
        )

    # `/listenbrainz link` opens a private modal instead of accepting token as a visible option.
    link_inter = interaction()
    await cog.link_cmd.callback(cog, link_inter)  # type: ignore[arg-type]
    assert link_inter.response.modals
    modal = link_inter.response.modals[0]
    modal.token_input._value = "secret-user-token"
    submit_inter = interaction()
    await modal.on_submit(submit_inter)  # type: ignore[arg-type]
    assert submit_inter.response.deferred
    assert submit_inter.followup.sent
    assert "Linked to **listener**" in submit_inter.followup.sent[0]["embed"].description
    account = await repo.get_account(55)
    assert account is not None and account.token == "secret-user-token"

    status_inter = interaction()
    await cog.status_cmd.callback(cog, status_inter)  # type: ignore[arg-type]
    body = status_inter.response.sent[0]["embed"].description
    assert "Linked as **listener**" in body
    assert "Enabled" in body

    pause_inter = interaction()
    await cog.scrobbling_cmd.callback(cog, pause_inter, False)  # type: ignore[arg-type]
    assert "paused" in pause_inter.response.sent[0]["embed"].description
    assert (await prefs_repo.get_preferences(55)).listenbrainz_enabled is False

    unlink_inter = interaction()
    await cog.unlink_cmd.callback(cog, unlink_inter)  # type: ignore[arg-type]
    assert "unlinked" in unlink_inter.response.sent[0]["embed"].description.lower()
    assert await repo.get_account(55) is None

    again_inter = interaction()
    await cog.unlink_cmd.callback(cog, again_inter)  # type: ignore[arg-type]
    assert "No ListenBrainz account" in again_inter.response.sent[0]["embed"].description

    # Missing encryption secret is refused with clear storage guidance.
    bot.listenbrainz_repo = ListenBrainzRepository(db_manager, encryption_secret="")  # type: ignore[attr-defined]
    no_secret_inter = interaction()
    await cog.link_cmd.callback(cog, no_secret_inter)  # type: ignore[arg-type]
    assert "Encrypted Storage Unavailable" in no_secret_inter.response.sent[0]["embed"].title
