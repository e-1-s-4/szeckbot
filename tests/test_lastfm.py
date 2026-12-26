"""Tests for Last.fm account linking, encrypted storage, and player scrobble hooks."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from szeckbot.audio.player import GuildPlayer
from szeckbot.audio.queue import QueuedTrack
from szeckbot.audio.state import PlayerState
from szeckbot.db.database import DatabaseManager
from szeckbot.db.repositories import LastFmRepository
from szeckbot.providers.lastfm import (
    LastFmClient,
    LastFmResult,
    LastFmSessionResult,
)
from szeckbot.providers.models import TrackMetadata
from szeckbot.security.secretbox import decrypt_secret, derive_encryption_key, encrypt_secret


class _FakeResp:
    def __init__(self, body: dict, status: int = 200) -> None:
        self.status = status
        self._body = body

    async def json(self, content_type=None):
        return self._body

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False


class _FakeSession:
    def __init__(self, body: dict, status: int = 200) -> None:
        self.body = body
        self.status = status
        self.calls: list[tuple[str, dict]] = []

    def post(self, url: str, *, data=None, timeout=None):
        self.calls.append((url, dict(data or {})))
        return _FakeResp(self.body, self.status)


def test_secretbox_roundtrip_and_tamper_detection() -> None:
    key = derive_encryption_key("test-secret")
    assert len(key) == 32
    token = encrypt_secret(key, "session-key-123")
    assert "session-key-123" not in token
    assert decrypt_secret(key, token) == "session-key-123"
    assert decrypt_secret(derive_encryption_key("other"), token) is None
    tampered = token[:-2] + ("AA" if token[-2:] != "AA" else "BB")
    assert decrypt_secret(key, tampered) is None
    with pytest.raises(ValueError):
        derive_encryption_key("   ")


async def test_lastfm_repository_encrypts_session_key_and_unlinks(tmp_path: Path) -> None:
    db = DatabaseManager(tmp_path / "lastfm.db")
    await db.connect()
    try:
        repo = LastFmRepository(db, encryption_secret="secret-one")
        assert repo.can_store is True
        assert await repo.get_account(42) is None
        assert await repo.get_username(42) is None

        assert await repo.link_account(42, "listener", "super-secret-session-key") is True
        cur = await db.conn.execute(
            "SELECT username, session_key_encrypted FROM lastfm_accounts WHERE user_id = ?",
            (42,),
        )
        row = await cur.fetchone()
        assert row is not None
        assert row["username"] == "listener"
        assert "super-secret-session-key" not in row["session_key_encrypted"]

        account = await repo.get_account(42)
        assert account is not None
        assert account.username == "listener"
        assert account.session_key == "super-secret-session-key"
        assert "super-secret-session-key" not in repr(account)

        # Overwriting a link keeps one row per user.
        await repo.link_account(42, "listener2", "new-secret")
        assert await repo.get_username(42) == "listener2"

        # A repository with the wrong secret cannot decrypt stored keys.
        wrong_repo = LastFmRepository(db, encryption_secret="wrong-secret")
        assert await wrong_repo.get_account(42) is None
        assert await wrong_repo.get_username(42) == "listener2"

        assert await repo.unlink_account(42) is True
        assert await repo.unlink_account(42) is False
        assert await repo.get_account(42) is None
    finally:
        await db.close()


async def test_lastfm_repository_refuses_storage_without_secret(
    db_manager: DatabaseManager,
) -> None:
    repo = LastFmRepository(db_manager, encryption_secret="")
    assert repo.can_store is False
    with pytest.raises(ValueError):
        await repo.link_account(1, "user", "key")


async def test_lastfm_client_auth_token_session_and_url() -> None:
    client = LastFmClient(api_key="key123", api_secret="secret456")
    assert client.configured is True
    assert client.auth_url("tok/1").startswith("https://www.last.fm/api/auth/?")
    assert "api_key=key123" in client.auth_url("tok/1")
    assert "token=tok%2F1" in client.auth_url("tok/1")

    session = _FakeSession({"token": "token-abc"})
    token_result = await client.get_token(session)  # type: ignore[arg-type]
    assert token_result.ok is True
    assert token_result.token == "token-abc"
    _, posted = session.calls[0]
    assert posted["method"] == "auth.getToken"
    assert posted["api_key"] == "key123"
    assert "api_sig" in posted and posted["format"] == "json"

    session2 = _FakeSession({"session": {"name": "Listener", "key": "sess-key"}})
    sess_result = await client.get_session(session2, token="token-abc")  # type: ignore[arg-type]
    assert isinstance(sess_result, LastFmSessionResult)
    assert sess_result.ok is True
    assert sess_result.username == "Listener"
    assert sess_result.session_key == "sess-key"
    assert "sess-key" not in repr(sess_result)
    _, posted2 = session2.calls[0]
    assert posted2["method"] == "auth.getSession"
    assert posted2["token"] == "token-abc"

    error_session = _FakeSession({"error": 4, "message": "Invalid token"}, status=200)
    failed = await client.get_session(error_session, token="token-abc")  # type: ignore[arg-type]
    assert failed.ok is False
    assert "Invalid token" in failed.message
    missing = await client.get_token(_FakeSession({}))  # type: ignore[arg-type]
    assert missing.ok is False


async def test_lastfm_client_auth_disabled_client() -> None:
    client = LastFmClient()
    assert client.configured is False
    failed = await client.get_token(_FakeSession({}))  # type: ignore[arg-type]
    assert failed.ok is False
    assert "not configured" in failed.message.lower()


def _track(duration: int = 200, requester_id: int = 7) -> QueuedTrack:
    return QueuedTrack(
        metadata=TrackMetadata(
            track_id="t-lastfm",
            title="Roygbiv",
            artist="Boards of Canada",
            webpage_url="https://example.com/roygbiv",
            provider="youtube",
            duration=duration,
            album="Music Has the Right to Children",
        ),
        requester_id=requester_id,
        requester_name="Listener",
        request_channel_id=1,
    )


def _player_with_lastfm() -> tuple[GuildPlayer, MagicMock, MagicMock, list]:
    account = SimpleNamespace(session_key="stored-session-key", username="listener")
    repo = MagicMock()
    repo.get_account = AsyncMock(return_value=account)
    client = MagicMock()
    client.configured = True
    client.update_now_playing = AsyncMock(
        return_value=LastFmResult(ok=True, status_code=200, message="ok")
    )
    client.scrobble = AsyncMock(return_value=LastFmResult(ok=True, status_code=200, message="ok"))
    tasks: list = []

    def _track_task(coro, name=""):
        tasks.append(coro)
        return None

    listener_member = SimpleNamespace(
        id=7,
        bot=False,
        voice=SimpleNamespace(self_deaf=False, deaf=False),
    )
    guild = SimpleNamespace(
        voice_client=SimpleNamespace(channel=SimpleNamespace(members=[listener_member]))
    )
    fake_bot = SimpleNamespace(
        lastfm_repo=repo,
        lastfm_client=client,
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
    return player, client, repo, tasks


async def test_player_lastfm_now_playing_and_scrobble_eligibility() -> None:
    player, client, repo, tasks = _player_with_lastfm()
    track = _track(duration=200)
    await player._send_lastfm_now_playing(track)
    repo.get_account.assert_awaited_once_with(7)
    client.update_now_playing.assert_awaited_once()
    kwargs = client.update_now_playing.await_args.kwargs
    assert kwargs["session_key"] == "stored-session-key"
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
    client.scrobble.assert_awaited_once()
    kwargs = client.scrobble.await_args.kwargs
    assert kwargs["session_key"] == "stored-session-key"
    assert kwargs["started_at_unix"] == 1_700_000_000
    assert kwargs["duration_seconds"] == 200

    # Duplicate finalize is ignored.
    player._finalize_lastfm_track_locked()
    assert len(tasks) == 1

    # Tracks shorter than 30s are not scrobbled.
    short = _track(duration=20)
    player.current = short
    player._lastfm_play_key = short.metadata.track_id
    player._lastfm_scrobbled = False
    player._finalize_lastfm_track_locked(played_seconds=20.0)
    assert len(tasks) == 1


async def test_lastfm_cog_link_status_unlink_flow(db_manager: DatabaseManager) -> None:
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    from szeckbot.cogs.lastfm import LastFmCog

    repo = LastFmRepository(db_manager, encryption_secret="test-secret")
    client = LastFmClient(api_key="key123", api_secret="secret456")
    client.get_token = AsyncMock(  # type: ignore[method-assign]
        return_value=SimpleNamespace(ok=True, token="tok123", message="ok")
    )
    bot = SimpleNamespace(
        lastfm_repo=repo,
        lastfm_client=client,
        http_session=object(),
    )
    cog = LastFmCog(bot)  # type: ignore[arg-type]

    class _Response:
        def __init__(self) -> None:
            self.messages: list[tuple[object, bool]] = []
            self.deferred = False

        async def send_message(self, *, embed=None, ephemeral=False, view=None, **kw) -> None:
            self.messages.append((embed, ephemeral))

        async def defer(self, *, ephemeral=False) -> None:
            self.deferred = True

    class _Followup:
        def __init__(self) -> None:
            self.messages: list[tuple[object, bool]] = []

        async def send(self, *, embed=None, ephemeral=False, **kw) -> None:
            self.messages.append((embed, ephemeral))

    class _User:
        id = 55
        mention = "<@55>"

    def _interaction() -> SimpleNamespace:
        return SimpleNamespace(
            user=_User(),
            response=_Response(),
            followup=_Followup(),
            guild=None,
            channel=None,
        )

    # Link creates a token and returns an auth link + button view (username required without web callback).
    inter = _interaction()
    await cog.link_cmd.callback(cog, inter, username="Listener")  # type: ignore[arg-type]
    assert inter.response.deferred is True
    assert len(inter.followup.messages) == 1
    embed, ephemeral = inter.followup.messages[0]
    assert ephemeral is True
    assert "last.fm/api/auth" in embed.description
    # Simulate the finish button using a session response.
    client.get_session = AsyncMock(  # type: ignore[method-assign]
        return_value=LastFmSessionResult(
            ok=True, username="Listener", session_key="sess-123", message="ok"
        )
    )
    await repo.link_account(55, "Listener", "sess-123")

    # Status reports the linked username.
    inter2 = _interaction()
    await cog.status_cmd.callback(cog, inter2)  # type: ignore[arg-type]
    assert len(inter2.response.messages) == 1
    embed2, _ = inter2.response.messages[0]
    assert "Listener" in embed2.description

    # Unlink removes it.
    inter3 = _interaction()
    await cog.unlink_cmd.callback(cog, inter3)  # type: ignore[arg-type]
    assert await repo.get_account(55) is None
    assert len(inter3.response.messages) == 1
    assert "unlinked" in inter3.response.messages[0][0].description.lower()


async def test_lastfm_link_view_finish_and_user_isolation() -> None:
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    from szeckbot.cogs.lastfm import _LastFmLinkView

    repo = SimpleNamespace(link_account=AsyncMock(return_value=True), can_store=True)
    client = SimpleNamespace(
        configured=True,
        get_session=AsyncMock(
            return_value=LastFmSessionResult(
                ok=True, username="Listener", session_key="sess-xyz", message="ok"
            )
        ),
    )
    bot = SimpleNamespace(lastfm_repo=repo, lastfm_client=client, http_session=object())

    class _Resp:
        def __init__(self) -> None:
            self.deferred = False

        async def defer(self, *, ephemeral=False) -> None:
            self.deferred = ephemeral

        async def send_message(self, *, embed=None, ephemeral=False, **kw) -> None:
            self.sent = (embed, ephemeral)

    class _Followup:
        def __init__(self) -> None:
            self.sent: list = []

        async def send(self, *, embed=None, ephemeral=False, **kw) -> None:
            self.sent.append((embed, ephemeral))

    view = _LastFmLinkView(
        bot,
        user_id=55,
        token="tok",
        expected_username="listener",
    )  # type: ignore[arg-type]

    # Another user cannot complete someone else's link.
    other = SimpleNamespace(
        user=SimpleNamespace(id=99),
        response=_Resp(),
        followup=_Followup(),
        edit_original_response=AsyncMock(),
    )
    await view.finish_btn.callback(other)  # type: ignore[arg-type]
    assert other.response.sent[1] is True
    repo.link_account.assert_not_awaited()

    ok_user = SimpleNamespace(
        user=SimpleNamespace(id=55),
        response=_Resp(),
        followup=_Followup(),
        edit_original_response=AsyncMock(),
    )
    await view.finish_btn.callback(ok_user)  # type: ignore[arg-type]
    assert ok_user.response.deferred is True
    repo.link_account.assert_awaited_once_with(55, "Listener", "sess-xyz")
    ok_user.edit_original_response.assert_awaited_once()
    assert "Last.fm Linked" in ok_user.edit_original_response.await_args.kwargs["embed"].title

    # Pending authorization returns an actionable error.
    client.get_session = AsyncMock(
        return_value=LastFmSessionResult(ok=False, message="Invalid token")
    )
    pending = SimpleNamespace(
        user=SimpleNamespace(id=55),
        response=_Resp(),
        followup=_Followup(),
        edit_original_response=AsyncMock(),
    )
    await view.finish_btn.callback(pending)  # type: ignore[arg-type]
    assert len(pending.followup.sent) == 1
    assert "Authorization Not Complete" in pending.followup.sent[0][0].title
    repo.link_account.assert_awaited_once()


def test_preflight_warns_on_partial_lastfm_credentials(tmp_path: Path) -> None:
    from dataclasses import replace

    from szeckbot.config import BotConfig
    from szeckbot.diagnostics import run_preflight

    cfg = replace(
        BotConfig(
            discord_token="dummy",
            dev_guild_id=None,
            db_path=tmp_path / "db.sqlite",
            log_level="INFO",
            log_dir=None,
            health_file=tmp_path / "health",
            user_agent="Szeckbot/test",
            sponsorblock_enabled=False,
        ),
        lastfm_api_key="only-key",
        lastfm_api_secret="",
    )
    report = run_preflight(cfg, require_token=False)
    check = next(c for c in report.checks if c.name == "lastfm")
    assert check.status == "warn"
    assert "SZECKBOT_LASTFM_API_SECRET" in check.detail
