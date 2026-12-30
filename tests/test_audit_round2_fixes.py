"""Regression tests for second audit round fixes (migration, privacy, lockdown, errors)."""

from __future__ import annotations

import sqlite3
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock

from helpers import FakeInteraction
from szeckbot.providers.models import (
    AgeRestrictedError,
    PlaylistResolution,
    ProviderTemporaryError,
    TrackMetadata,
)
from szeckbot.providers.ytdlp_provider import _classify_ytdlp_error
from szeckbot.web.auth import UserGuildClaim


async def test_legacy_locale_check_migration_preserves_data_and_allows_new_locales(
    tmp_path,
) -> None:
    from szeckbot.db.database import DatabaseManager
    from szeckbot.db.repositories import SettingsRepository

    db_path = tmp_path / "old-locale.db"
    conn = sqlite3.connect(db_path)
    conn.executescript(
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
            locale TEXT NOT NULL DEFAULT 'en' CHECK (locale IN ('en', 'es', 'pt-BR', 'fr', 'de')),
            player_style TEXT NOT NULL DEFAULT 'modern',
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        INSERT INTO guild_settings (guild_id, default_volume, locale, dj_role_id)
        VALUES (123, 55, 'fr', 777);
        """
    )
    conn.commit()
    conn.close()

    db = DatabaseManager(db_path)
    await db.connect()
    try:
        repo = SettingsRepository(db)
        before = await repo.get_settings(123)
        assert before.default_volume == 55
        assert before.locale == "fr"
        assert before.dj_role_id == 777
        updated = await repo.update_settings(123, locale="ja")
        assert updated.locale == "ja"
        assert updated.default_volume == 55
    finally:
        await db.close()


async def test_corrupt_settings_row_falls_back_safely(db_manager) -> None:
    from szeckbot.db.repositories import SettingsRepository

    # Insert a row with values that bypass normal validation/coercion.
    await db_manager.conn.execute("PRAGMA ignore_check_constraints = ON")
    try:
        await db_manager.conn.execute(
            "INSERT INTO guild_settings (guild_id, default_volume, locale, player_style, "
            "autoplay_mode, idle_fallback_type) VALUES (?, ?, ?, ?, ?, ?)",
            (555, 999, "zz", "bogus", "weird", "nope"),
        )
        await db_manager.conn.commit()
    finally:
        await db_manager.conn.execute("PRAGMA ignore_check_constraints = OFF")
    repo = SettingsRepository(db_manager)
    settings = await repo.get_settings(555)
    assert settings.default_volume == 200
    assert settings.locale == "en"
    assert settings.player_style == "modern"
    assert settings.autoplay_mode == "balanced"
    assert settings.idle_fallback_type == "none"


async def test_privacy_export_and_delete_include_owned_playlists(db_manager) -> None:
    from szeckbot.db.repositories import UserPreferencesRepository

    prefs = UserPreferencesRepository(db_manager)
    await db_manager.conn.execute(
        "INSERT INTO playlists (guild_id, owner_id, name, visibility) VALUES (10, 42, 'Mine', 'shared')"
    )
    cur = await db_manager.conn.execute("SELECT id FROM playlists WHERE owner_id = 42")
    pl_id = int((await cur.fetchone())[0])
    await db_manager.conn.execute(
        "INSERT INTO playlist_items (playlist_id, position, title, url, added_by) "
        "VALUES (?, 1, 'Owned Track', 'https://example.com/o', 42)",
        (pl_id,),
    )
    await db_manager.conn.execute(
        "INSERT INTO playlists (guild_id, owner_id, name, visibility) VALUES (10, 99, 'Other', 'shared')"
    )
    cur = await db_manager.conn.execute("SELECT id FROM playlists WHERE owner_id = 99")
    other_id = int((await cur.fetchone())[0])
    await db_manager.conn.execute(
        "INSERT INTO playlist_items (playlist_id, position, title, url, added_by) "
        "VALUES (?, 1, 'Added By User', 'https://example.com/a', 42)",
        (other_id,),
    )
    await db_manager.conn.execute(
        "INSERT INTO web_sessions (sid, user_id, username, csrf_token, expires_at) "
        "VALUES ('sid1', 42, 'U', 'c', 9999999999)"
    )
    await db_manager.conn.commit()

    exported = await prefs.export_user_data(42)
    assert [p["name"] for p in exported["playlists"]] == ["Mine"]
    assert [i["title"] for i in exported["playlist_items"]] == ["Owned Track"]

    counts = await prefs.delete_user_data(42)
    assert counts["playlists"] == 1
    assert counts["playlist_items"] == 1
    assert counts["web_sessions"] == 1
    cur = await db_manager.conn.execute("SELECT COUNT(*) FROM playlists WHERE owner_id = 42")
    assert int((await cur.fetchone())[0]) == 0
    cur = await db_manager.conn.execute(
        "SELECT added_by FROM playlist_items WHERE playlist_id = ?", (other_id,)
    )
    assert int((await cur.fetchone())[0]) == 0


def test_ytdlp_error_classification_does_not_flag_webpage_as_age_restricted() -> None:
    err = _classify_ytdlp_error(RuntimeError("Unable to download webpage: HTTP Error 503"))
    assert not isinstance(err, AgeRestrictedError)
    assert isinstance(err, ProviderTemporaryError)
    age = _classify_ytdlp_error(RuntimeError("This video is age-restricted and requires sign in"))
    assert isinstance(age, AgeRestrictedError)


async def test_web_playback_surfaces_enforce_lockdown_and_playlist_ssrf(bot_config) -> None:
    from test_web_api import _make_test_env

    bot, client, sessions, _ = await _make_test_env(bot_config)
    try:
        _sess_listener, tok_listener = sessions.create_session(
            user_id=1001,
            username="Listener",
            avatar_url=None,
            guilds=[UserGuildClaim(4200, "Szeck Guild", None, 0, False)],
        )
        _sess_admin, tok_admin = sessions.create_session(
            user_id=1002,
            username="AdminDJ",
            avatar_url=None,
            guilds=[UserGuildClaim(4200, "Szeck Guild", None, 8, True)],
        )
        player = bot.players.get(4200)
        player.current = SimpleNamespace(
            metadata=TrackMetadata(
                track_id="t1",
                title="Song",
                artist="Artist",
                webpage_url="https://example.com/1",
                provider="youtube",
                duration=180,
            ),
            requester_id=1002,
            requester_name="AdminDJ",
            request_channel_id=1,
        )
        player.lockdown_until = time.monotonic() + 300.0
        player.enqueue_and_play = AsyncMock(return_value=(False, [1]))  # type: ignore[method-assign]
        bot._media_resolver = SimpleNamespace(  # type: ignore[assignment]
            resolve_query=AsyncMock(
                return_value=PlaylistResolution(
                    title="Mock",
                    webpage_url="https://example.com/2",
                    tracks=[
                        TrackMetadata(
                            track_id="t2",
                            title="Another",
                            artist="Artist",
                            webpage_url="https://example.com/2",
                            provider="youtube",
                            duration=120,
                        )
                    ],
                )
            )
        )
        denied = await client.post(
            "/api/guilds/4200/play",
            json={"query": "song", "voiceChannelId": "555"},
            headers={"Authorization": f"Bearer {tok_listener}"},
        )
        assert denied.status == 403
        assert "restricted" in (await denied.json())["error"].lower()
        player.enqueue_and_play.assert_not_awaited()

        ok = await client.post(
            "/api/guilds/4200/play",
            json={"query": "song", "voiceChannelId": "555"},
            headers={"Authorization": f"Bearer {tok_admin}"},
        )
        assert ok.status == 200

        pl = await bot.playlist_repo.create_playlist(4200, 1002, "Mix")
        bad_item = await client.post(
            "/api/guilds/4200/playlists/Mix/items",
            json={"url": "http://127.0.0.1/secret.mp3", "title": "Bad"},
            headers={"Authorization": f"Bearer {tok_admin}"},
        )
        assert bad_item.status == 400
        assert pl.name == "Mix"
    finally:
        await client.close()
        await bot.close()


def test_lastfm_listeners_use_orchestra_voice_client(monkeypatch) -> None:
    from szeckbot.audio.player import GuildPlayer

    channel = SimpleNamespace(
        members=[
            SimpleNamespace(id=10, bot=False, voice=None),
            SimpleNamespace(id=11, bot=True, voice=None),
            SimpleNamespace(
                id=12,
                bot=False,
                voice=SimpleNamespace(self_deaf=True, deaf=False),
            ),
        ]
    )
    vc = SimpleNamespace(channel=channel)
    bot = SimpleNamespace(
        get_guild=lambda _gid: None,
        user=SimpleNamespace(id=1),
        settings_repo=SimpleNamespace(get_settings=AsyncMock()),
    )
    player = GuildPlayer(bot, 42)  # type: ignore[arg-type]
    monkeypatch.setattr(player, "get_voice_client", lambda: vc)
    assert player._eligible_listener_ids() == [10]


async def test_now_playing_view_stop_and_seek_send_followup_and_menu_checks_permissions(
    db_manager,
) -> None:
    from szeckbot.ui.player_card import MoreMenuView
    from szeckbot.ui.views import NowPlayingView
    from test_views_and_card import _env

    bot, player, guild, ch, admin, other = await _env(db_manager)
    view = NowPlayingView(bot)  # type: ignore[arg-type]
    player.stop = AsyncMock()  # type: ignore[method-assign]
    stop_inter = FakeInteraction(user=admin, guild=guild, channel=ch, client=bot)
    await view.stop_btn.callback(stop_inter)  # type: ignore[arg-type]
    assert stop_inter.response.deferred
    assert stop_inter.followup.sent
    player.stop.assert_awaited_once_with(disconnect=False)

    player.seek = AsyncMock(return_value=32.0)  # type: ignore[method-assign]
    seek_inter = FakeInteraction(user=admin, guild=guild, channel=ch, client=bot)
    await view.seek_fwd_btn.callback(seek_inter)  # type: ignore[arg-type]
    assert seek_inter.response.deferred
    assert seek_inter.followup.sent
    player.seek.assert_awaited_once()

    settings = await bot.settings_repo.get_settings(150)
    menu = MoreMenuView(bot, 150, settings=settings)  # type: ignore[arg-type]
    denied_dislike = FakeInteraction(user=other, guild=guild, channel=ch, client=bot)
    await menu._on_not_for_me(denied_dislike)  # type: ignore[arg-type]
    assert "Permission" in denied_dislike.response.sent[0]["embed"].title
    bot.skip_signal_repo.record_dislike.assert_not_awaited()

    denied_lyrics = FakeInteraction(user=other, guild=guild, channel=ch, client=bot)
    await menu._on_toggle_lyrics(denied_lyrics)  # type: ignore[arg-type]
    assert "Permission" in denied_lyrics.response.sent[0]["embed"].title
    assert player.inline_lyrics_enabled is False

    # Admin still succeeds on dislike.
    allowed = FakeInteraction(user=admin, guild=guild, channel=ch, client=bot)
    await menu._on_not_for_me(allowed)  # type: ignore[arg-type]
    assert "Not for Me" in allowed.response.sent[0]["embed"].title
