"""API regression tests for validation, side-effect safety, and corrupt-data handling."""

from __future__ import annotations

import json

from szeckbot.audio.queue import QueuedTrack
from szeckbot.config import BotConfig
from szeckbot.db.repositories import FilterPresetRepository
from szeckbot.providers.models import TrackMetadata
from szeckbot.web.auth import UserGuildClaim
from test_web_api import _make_test_env


async def test_autoplay_validation_and_mode_permissions(bot_config: BotConfig) -> None:
    bot, client, sessions, _ = await _make_test_env(bot_config)
    try:
        _sess_admin, tok_admin = sessions.create_session(
            user_id=1002,
            username="AdminDJ",
            avatar_url=None,
            guilds=[UserGuildClaim(4200, "Szeck Guild", None, 8, True)],
        )
        sess_listener, tok_listener = sessions.create_session(
            user_id=1001,
            username="Listener",
            avatar_url=None,
            guilds=[UserGuildClaim(4200, "Szeck Guild", None, 0, False)],
        )
        player = bot.players.get(4200)
        player.current = QueuedTrack(
            metadata=TrackMetadata(
                track_id="t1",
                title="Song",
                artist="Artist",
                webpage_url="https://example.com/1",
                provider="direct",
                duration=180,
            ),
            requester_id=1002,
            requester_name="AdminDJ",
            request_channel_id=1,
        )
        player.autoplay = False

        # Invalid mode must not toggle autoplay as a side effect.
        resp = await client.post(
            "/api/guilds/4200/player/autoplay",
            json={"enabled": True, "mode": "bogus"},
            headers={"Authorization": f"Bearer {tok_admin}"},
        )
        assert resp.status == 400
        assert player.autoplay is False

        # Requesters can toggle autoplay, but changing the server autoplay mode
        # requires Manage Server (parity with /settings autoplay_mode).
        player.current.requester_id = 1001
        resp_listener = await client.post(
            "/api/guilds/4200/player/autoplay",
            json={"mode": "artist"},
            cookies={"szeckbot_session": tok_listener},
            headers={"X-CSRF-Token": sess_listener.csrf_token},
        )
        assert resp_listener.status == 403
        settings = await bot.settings_repo.get_settings(4200)
        assert settings.autoplay_mode == "balanced"

        resp_ok = await client.post(
            "/api/guilds/4200/player/autoplay",
            json={"enabled": True, "mode": "artist"},
            headers={"Authorization": f"Bearer {tok_admin}"},
        )
        assert resp_ok.status == 200
        assert player.autoplay is True
        assert (await bot.settings_repo.get_settings(4200)).autoplay_mode == "artist"
    finally:
        await client.close()
        await bot.close()


async def test_corrupt_filter_preset_extra_json_returns_defaults(bot_config: BotConfig) -> None:
    bot, client, sessions, _ = await _make_test_env(bot_config)
    try:
        _sess, tok = sessions.create_session(
            user_id=1001,
            username="Listener",
            avatar_url=None,
            guilds=[UserGuildClaim(4200, "Szeck Guild", None, 0, False)],
        )
        repo = FilterPresetRepository(bot.db)
        await repo.save_preset(
            user_id=1001,
            name="Corrupt",
            filter_key="custom",
            speed=1.0,
            pitch=1.0,
            bass=0.0,
            treble=0.0,
            loudnorm=False,
            extra_json=json.dumps({"stereo_width": "oops", "reverb": None}),
        )
        resp = await client.get(
            "/api/filter-presets",
            headers={"Authorization": f"Bearer {tok}"},
        )
        assert resp.status == 200
        preset = (await resp.json())["presets"][0]
        assert preset["stereoWidth"] == 1.0
        assert preset["reverb"] == 0.0
    finally:
        await client.close()
        await bot.close()


async def test_unknown_filter_preset_is_rejected_and_empty_idle_fallback_rejected(
    bot_config: BotConfig,
) -> None:
    bot, client, sessions, _ = await _make_test_env(bot_config)
    try:
        _sess, tok = sessions.create_session(
            user_id=1002,
            username="AdminDJ",
            avatar_url=None,
            guilds=[UserGuildClaim(4200, "Szeck Guild", None, 8, True)],
        )
        headers = {"Authorization": f"Bearer {tok}"}
        bad_filter = await client.post(
            "/api/guilds/4200/player/filter",
            json={"preset": "definitely-not-a-preset"},
            headers=headers,
        )
        assert bad_filter.status == 400

        bad_fallback = await client.patch(
            "/api/guilds/4200/settings",
            json={"idleFallbackType": "radio", "idleFallbackValue": ""},
            headers=headers,
        )
        assert bad_fallback.status == 400
        settings = await bot.settings_repo.get_settings(4200)
        assert settings.idle_fallback_type == "none"
    finally:
        await client.close()
        await bot.close()
