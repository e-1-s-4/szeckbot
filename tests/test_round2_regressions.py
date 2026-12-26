"""Round 2 security, correctness, migration, and localization regression tests."""

from __future__ import annotations

import asyncio
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from szeckbot.audio.player_lastfm import LastFmMixin, _scrobble_pair_for_track
from szeckbot.audio.queue import QueuedTrack
from szeckbot.cogs.settings import SetupCog
from szeckbot.db import DatabaseManager
from szeckbot.db.repositories import (
    LastFmRepository,
    SpotifyRepository,
    UserPreferencesRepository,
)
from szeckbot.i18n import SUPPORTED_LOCALES, translate
from szeckbot.providers.lastfm import (
    clean_track_title,
    parse_artist_title,
    resolve_scrobble_metadata,
)
from szeckbot.providers.models import TrackMetadata
from szeckbot.security.pending_links import PendingLinkStore


def test_pending_link_store_single_use_and_user_bound() -> None:
    store: PendingLinkStore[dict[str, str]] = PendingLinkStore()
    code = store.put(user_id=101, provider="spotify", payload={"token": "secret"}, ttl_seconds=120)

    # Wrong user or wrong provider cannot redeem the code (and does not consume it).
    assert store.consume(user_id=202, provider="spotify", code=code) is None
    assert store.consume(user_id=101, provider="lastfm", code=code) is None

    # Matching user + provider redeems once (normalized hyphen/case insensitive).
    payload = store.consume(user_id=101, provider="spotify", code=code.replace("-", "").lower())
    assert payload == {"token": "secret"}

    # Single-use: replay fails.
    assert store.consume(user_id=101, provider="spotify", code=code) is None


def test_pending_link_store_expiry() -> None:
    store: PendingLinkStore[str] = PendingLinkStore()
    code = store.put(user_id=1, provider="lastfm", payload="sess", ttl_seconds=60)
    # Manually push expiry into the past (put clamps min ttl to 30s).
    for entry in store._entries.values():
        entry.expires_at = time.monotonic() - 1.0
    assert store.consume(user_id=1, provider="lastfm", code=code) is None


def test_lastfm_scrobble_metadata_cleaning_and_skipping() -> None:
    assert clean_track_title("Midnight City (Official Music Video) [HD]") == "Midnight City"
    assert parse_artist_title("Daft Punk - Harder, Better, Faster, Stronger (Official Video)") == (
        "Daft Punk",
        "Harder, Better, Faster, Stronger",
    )
    assert parse_artist_title("M83 \u2013 Midnight City [Official Audio]") == (
        "M83",
        "Midnight City",
    )
    assert parse_artist_title("Single Unstructured Video Title") is None

    # Structured fields win over messy title.
    assert resolve_scrobble_metadata(
        title="Random Upload Title",
        artist="UploaderChannel",
        track_field="Real Track (Remastered 2024)",
        structured_artist="Real Artist",
        artist_is_fallback=True,
    ) == ("Real Artist", "Real Track")

    # Unsure uploader fallback with no "Artist - Title" is skipped.
    assert (
        resolve_scrobble_metadata(
            title="Relaxing mixtape upload",
            artist="RandomUploader123",
            artist_is_fallback=True,
        )
        is None
    )


def test_scrobble_pair_skips_radio_tts_quiz_live_and_ineligible() -> None:
    for provider in ("radio", "tts", "soundboard", "quiz"):
        track = QueuedTrack(
            metadata=TrackMetadata(
                track_id=f"id-{provider}",
                title="Artist - Song",
                artist="Artist",
                webpage_url="https://example.com/x",
                provider=provider,
                duration=200,
            ),
            requester_id=1,
            requester_name="User",
            request_channel_id=1,
        )
        assert _scrobble_pair_for_track(track) is None

    live_track = QueuedTrack(
        metadata=TrackMetadata(
            track_id="live-1",
            title="Artist - Stream",
            artist="Artist",
            webpage_url="https://example.com/live",
            provider="youtube",
            duration=None,
            is_live=True,
        ),
        requester_id=1,
        requester_name="User",
        request_channel_id=1,
    )
    assert _scrobble_pair_for_track(live_track) is None

    unsure_track = QueuedTrack(
        metadata=TrackMetadata(
            track_id="u-1",
            title="Random Video",
            artist="Uploader",
            webpage_url="https://example.com/u",
            provider="youtube",
            duration=180,
            scrobble_eligible=False,
        ),
        requester_id=1,
        requester_name="User",
        request_channel_id=1,
    )
    assert _scrobble_pair_for_track(unsure_track) is None


class _DummyLastFmPlayer(LastFmMixin):
    def __init__(self, bot: SimpleNamespace, guild_id: int) -> None:
        self.bot = bot
        self.guild_id = guild_id
        self.current = None
        self._lastfm_play_key = None
        self._lastfm_started_unix = None
        self._lastfm_scrobbled = True

    def playback_position(self) -> float:
        return 120.0


def test_listener_aware_scrobbling_skips_absent_deafened_bot_and_optout() -> None:
    requester_absent = 10
    active_listener = 20
    deafened_listener = 30
    opted_out_listener = 40
    bot_member_id = 999

    members = [
        SimpleNamespace(
            id=active_listener,
            bot=False,
            voice=SimpleNamespace(self_deaf=False, deaf=False),
        ),
        SimpleNamespace(
            id=deafened_listener,
            bot=False,
            voice=SimpleNamespace(self_deaf=True, deaf=False),
        ),
        SimpleNamespace(
            id=opted_out_listener,
            bot=False,
            voice=SimpleNamespace(self_deaf=False, deaf=False),
        ),
        SimpleNamespace(
            id=bot_member_id,
            bot=True,
            voice=SimpleNamespace(self_deaf=False, deaf=False),
        ),
    ]
    channel = SimpleNamespace(members=members)
    guild = SimpleNamespace(voice_client=SimpleNamespace(channel=channel))

    lastfm_client = MagicMock()
    lastfm_client.configured = True
    lastfm_client.scrobble = AsyncMock(return_value=SimpleNamespace(ok=True, message="ok"))

    async def get_account(uid: int):
        return SimpleNamespace(session_key=f"sk-{uid}", needs_relink=False)

    async def get_prefs(uid: int):
        return SimpleNamespace(scrobble_enabled=(uid != opted_out_listener))

    bot = SimpleNamespace(
        user=SimpleNamespace(id=bot_member_id),
        get_guild=lambda _gid: guild,
        lastfm_client=lastfm_client,
        lastfm_repo=SimpleNamespace(get_account=AsyncMock(side_effect=get_account)),
        user_prefs_repo=SimpleNamespace(get_preferences=AsyncMock(side_effect=get_prefs)),
        http_session=object(),
    )
    player = _DummyLastFmPlayer(bot, 123)
    track = QueuedTrack(
        metadata=TrackMetadata(
            track_id="t1",
            title="Daft Punk - One More Time",
            artist="Daft Punk",
            webpage_url="https://example.com/t1",
            provider="youtube",
            duration=200,
        ),
        requester_id=requester_absent,
        requester_name="AbsentRequester",
        request_channel_id=1,
    )

    asyncio.run(player._scrobble_lastfm_track(track, 150.0, 1_700_000_000))
    scrobbled_keys = [call.kwargs["session_key"] for call in lastfm_client.scrobble.await_args_list]
    assert scrobbled_keys == [f"sk-{active_listener}"]


def test_encryption_key_decoupling_legacy_migration_and_needs_relink(tmp_path: Path) -> None:
    db_path = tmp_path / "migration.db"

    async def scenario() -> None:
        db = DatabaseManager(db_path)
        await db.connect()
        try:
            # Step 1: store rows encrypted with legacy DISCORD_TOKEN.
            old_lastfm = LastFmRepository(db, encryption_secret="old-bot-token")
            old_spotify = SpotifyRepository(db, encryption_secret="old-bot-token")
            await old_lastfm.link_account(1, "alice", "lfm-secret-1")
            await old_spotify.link_account(
                1,
                spotify_user_id="sp1",
                display_name="Alice",
                access_token="sp-access",
                refresh_token="sp-refresh",
                expires_at=time.time() + 3600,
            )

            # Step 2: introduce dedicated SZECKBOT_SESSION_SECRET with legacy fallback.
            new_lastfm = LastFmRepository(
                db, encryption_secret="new-session-secret", legacy_secret="old-bot-token"
            )
            new_spotify = SpotifyRepository(
                db, encryption_secret="new-session-secret", legacy_secret="old-bot-token"
            )
            assert await new_lastfm.migrate_legacy_accounts() == (1, 0)
            assert await new_spotify.migrate_legacy_accounts() == (1, 0)

            # Step 3: rotate DISCORD_TOKEN completely — rows still decrypt using session secret!
            rotated_lastfm = LastFmRepository(
                db, encryption_secret="new-session-secret", legacy_secret="brand-new-bot-token"
            )
            rotated_spotify = SpotifyRepository(
                db, encryption_secret="new-session-secret", legacy_secret="brand-new-bot-token"
            )
            acct_l = await rotated_lastfm.get_account(1)
            acct_s = await rotated_spotify.get_account(1)
            assert acct_l is not None and acct_l.session_key == "lfm-secret-1"
            assert acct_s is not None and acct_s.access_token == "sp-access"

            # Step 4: completely unrelated secret marks unreadable rows needs_relink=True.
            broken_lastfm = LastFmRepository(db, encryption_secret="wrong-secret")
            broken_spotify = SpotifyRepository(db, encryption_secret="wrong-secret")
            assert await broken_lastfm.migrate_legacy_accounts() == (0, 1)
            assert await broken_spotify.migrate_legacy_accounts() == (0, 1)
            assert await broken_lastfm.needs_relink(1) is True
            assert await broken_spotify.needs_relink(1) is True

            # Step 5: privacy export includes scrobble_enabled and needs_relink flags.
            prefs_repo = UserPreferencesRepository(db)
            await prefs_repo.update_preferences(1, scrobble_enabled=False)
            exported = await prefs_repo.export_user_data(1)
            assert exported["preferences"]["scrobble_enabled"] is False
            assert exported["lastfm_needs_relink"] is True
            assert exported["spotify_needs_relink"] is True
            assert "playlist_votes" in exported
            assert "quiz_scores" in exported
        finally:
            await db.close()

    asyncio.run(scenario())


def test_setup_cog_requires_manage_guild_default_permission() -> None:
    perms = SetupCog.__discord_app_commands_default_permissions__  # type: ignore[attr-defined]
    assert perms is not None
    assert perms.manage_guild is True


@pytest.mark.parametrize("locale", sorted(SUPPORTED_LOCALES))
def test_all_five_locales_have_round2_keys(locale: str) -> None:
    assert translate("lastfm_needs_relink", locale=locale)
    assert translate("spotify_needs_relink", locale=locale)
    assert translate("privacy_only_requester_confirm", locale=locale)
    assert translate("privacy_only_requester_cancel", locale=locale)
    assert translate("setup_botprofile_title", locale=locale)
