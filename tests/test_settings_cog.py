"""Behavior and coverage tests for /settings and /setup."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from helpers import FakeChannel, FakeGuild, FakeInteraction, FakeMember
from szeckbot.cogs.settings import SettingsCog, SetupCog
from szeckbot.db.database import DatabaseManager
from szeckbot.db.repositories import (
    PlaylistRepository,
    SettingsRepository,
    UserPreferencesRepository,
)


async def _env(db_manager: DatabaseManager):
    settings_repo = SettingsRepository(db_manager)
    prefs_repo = UserPreferencesRepository(db_manager)
    playlist_repo = PlaylistRepository(db_manager)
    guild = FakeGuild(120, "Settings Guild")
    ch = FakeChannel(1201, "general")
    admin = FakeMember(701, "Admin", admin=True, guild_obj=guild, voice_channel=ch)
    member = FakeMember(702, "Member", guild_obj=guild, voice_channel=ch)
    bot = SimpleNamespace(
        intents=SimpleNamespace(message_content=True),
        settings_repo=settings_repo,
        user_prefs_repo=prefs_repo,
        playlist_repo=playlist_repo,
        refresh_now_playing_panel=AsyncMock(),
        ensure_request_channel_panel=AsyncMock(),
        get_channel=lambda cid: ch if cid == ch.id else None,
    )
    return bot, guild, ch, admin, member


def _choice(name: str, value):
    return SimpleNamespace(name=name, value=value)


async def test_settings_view_and_permission_guards(db_manager: DatabaseManager) -> None:
    bot, guild, ch, admin, member = await _env(db_manager)
    cog = SettingsCog(bot)  # type: ignore[arg-type]
    await bot.settings_repo.update_settings(
        120,
        dj_role_id=55,
        request_channel_id=ch.id,
        audit_channel_id=66,
        allowed_text_channel_ids="1201",
        blocked_words_json='["badword"]',
        max_track_duration=3600,
    )
    bot.intents.message_content = False
    inter = FakeInteraction(user=admin, guild=guild, channel=ch, client=bot)
    await cog.view_cmd.callback(cog, inter)  # type: ignore[arg-type]
    embed = inter.response.sent[0]["embed"]
    body = "\n".join([embed.description or ""] + [f"{f.name}: {f.value}" for f in embed.fields])
    assert "Message Content Intent is disabled" in body
    assert "<#1201>" in body
    assert "badword" not in body  # count shown, not raw list
    assert "Blocked Terms **1**" in body

    # Non-admin gets a permission denial for mutation commands.
    callee = FakeInteraction(user=member, guild=guild, channel=ch, client=bot)
    await cog.default_volume_cmd.callback(cog, callee, 50)  # type: ignore[arg-type]
    assert "Permission Denied" in callee.response.sent[0]["embed"].title
    assert (await bot.settings_repo.get_settings(120)).default_volume == 80

    # DM / no guild gets a server-only denial.
    dm_inter = FakeInteraction(user=member, guild=None, channel=ch, client=bot)
    await cog.default_volume_cmd.callback(cog, dm_inter, 50)  # type: ignore[arg-type]
    assert "Server Only" in dm_inter.response.sent[0]["embed"].title


async def test_settings_simple_setters_persist(db_manager: DatabaseManager) -> None:
    bot, guild, ch, admin, _ = await _env(db_manager)
    cog = SettingsCog(bot)  # type: ignore[arg-type]

    async def call(cmd, *args):
        inter = FakeInteraction(user=admin, guild=guild, channel=ch, client=bot)
        await cmd.callback(cog, inter, *args)  # type: ignore[arg-type]
        assert inter.response.sent or inter.response.deferred or inter.followup.sent
        return inter

    await call(cog.dj_role_cmd, SimpleNamespace(id=77, mention="<@&77>"))
    await call(cog.dj_role_cmd, None)
    await call(cog.request_channel_cmd, ch)
    await call(cog.request_channel_cmd, None)
    await call(cog.default_volume_cmd, 65)
    await call(cog.max_queue_size_cmd, 250)
    await call(cog.max_track_duration_cmd, 0)
    await call(cog.max_track_duration_cmd, 30)
    await call(cog.inactivity_timeout_cmd, 90)
    await call(cog.autoplay_default_cmd, True)
    await call(cog.vote_skip_ratio_cmd, 75)
    await call(cog.fair_queue_cmd, True)
    await call(cog.stay_24_7_cmd, True)
    await call(cog.announce_tracks_cmd, False)
    await call(cog.loudnorm_cmd, True)
    await call(cog.sponsorblock_cmd, True)
    await call(cog.autoplay_mode_cmd, _choice("Artist Radio", "artist"))
    await call(cog.crossfade_cmd, 2.34)
    await call(cog.user_queue_limit_cmd, 0)
    await call(cog.user_queue_limit_cmd, 12)
    await call(cog.dj_only_queue_cmd, True)
    await call(cog.audit_channel_cmd, ch)
    await call(cog.audit_channel_cmd, None)
    await call(cog.soundboard_cmd, True)
    await call(cog.player_style_cmd, _choice("Classic", "classic"))

    s = await bot.settings_repo.get_settings(120)
    assert s.dj_role_id is None
    assert s.request_channel_id is None
    assert s.default_volume == 65
    assert s.max_queue_size == 250
    assert s.max_track_duration == 1800
    assert s.inactivity_timeout == 90
    assert s.autoplay_default is True
    assert s.vote_skip_ratio == pytest.approx(0.75)
    assert s.fair_queue is True
    assert s.stay_24_7 is True
    assert s.announce_tracks is False
    assert s.loudnorm is True
    assert s.sponsorblock is True
    assert s.autoplay_mode == "artist"
    assert s.crossfade_seconds == pytest.approx(2.3)
    assert s.max_user_queue_items == 12
    assert s.dj_only_queue is True
    assert s.audit_channel_id is None
    assert s.soundboard_enabled is True
    assert s.player_style == "classic"


async def test_settings_sources_blocklist_channels_language(db_manager: DatabaseManager) -> None:
    bot, guild, ch, admin, _ = await _env(db_manager)
    cog = SettingsCog(bot)  # type: ignore[arg-type]

    async def call(cmd, *args):
        inter = FakeInteraction(user=admin, guild=guild, channel=ch, client=bot)
        await cmd.callback(cog, inter, *args)  # type: ignore[arg-type]
        return inter

    # Sources validation and persistence.
    bad = await call(cog.sources_cmd, "youtube,unknown", None)
    assert "Unknown Source Key" in bad.response.sent[0]["embed"].title
    bad2 = await call(cog.sources_cmd, None, "bad,source")
    assert "Unknown Source Key" in bad2.response.sent[0]["embed"].title
    await call(cog.sources_cmd, "youtube,radio", "spotify")
    s = await bot.settings_repo.get_settings(120)
    assert s.enabled_sources == "youtube,radio"
    assert s.disabled_sources == "spotify"
    await call(cog.sources_cmd, "all", "none")
    s = await bot.settings_repo.get_settings(120)
    assert s.enabled_sources == ""
    assert s.disabled_sources == ""

    # Blocklist actions.
    empty_list = await call(cog.blocklist_cmd, _choice("List", "list"))
    assert "empty" in empty_list.response.sent[0]["embed"].description.lower()
    await call(cog.blocklist_cmd, _choice("Add", "add"), "BadWord")
    await call(cog.blocklist_cmd, _choice("Add", "add"), "badword")  # idempotent
    listed = await call(cog.blocklist_cmd, _choice("List", "list"))
    assert "badword" in listed.response.sent[0]["embed"].description
    missing = await call(cog.blocklist_cmd, _choice("Add", "add"), "   ")
    assert "Term Required" in missing.response.sent[0]["embed"].title
    await call(cog.blocklist_cmd, _choice("Remove", "remove"), "badword")
    removed = await call(cog.blocklist_cmd, _choice("Remove", "remove"), "not-there")
    assert "0" in removed.response.sent[0]["embed"].description
    await call(cog.blocklist_cmd, _choice("Clear", "clear"))

    # Channel whitelist.
    await call(cog.command_channels_cmd, _choice("Allow", "add"), ch)
    s = await bot.settings_repo.get_settings(120)
    assert str(ch.id) in s.allowed_text_channel_ids
    await call(cog.command_channels_cmd, _choice("Remove", "remove"), ch)
    await call(cog.command_channels_cmd, _choice("Clear", "clear"))
    missing_ch = await call(cog.command_channels_cmd, _choice("Allow", "add"), None)
    assert "Channel Required" in missing_ch.response.sent[0]["embed"].title

    # Language personal and guild scopes.
    await call(cog.language_cmd, _choice("Español", "es"), _choice("Personal", "user"))
    assert (await bot.user_prefs_repo.get_preferences(admin.id)).locale == "es"
    await call(cog.language_cmd, _choice("Français", "fr"), None)
    assert (await bot.settings_repo.get_settings(120)).locale == "fr"


async def test_setup_idlefallback_controls_tts(db_manager: DatabaseManager) -> None:
    bot, guild, ch, admin, _ = await _env(db_manager)
    cog = SetupCog(bot)  # type: ignore[arg-type]

    async def call(cmd, *args):
        inter = FakeInteraction(user=admin, guild=guild, channel=ch, client=bot)
        await cmd.callback(cog, inter, *args)  # type: ignore[arg-type]
        assert inter.response.sent or inter.response.deferred or inter.followup.sent
        return inter

    off = await call(cog.idlefallback_cmd, _choice("Off", "off"), None)
    assert "Disabled" in off.response.sent[0]["embed"].title
    missing = await call(cog.idlefallback_cmd, _choice("Radio", "radio"), "  ")
    assert "Missing Target" in missing.response.sent[0]["embed"].title
    radio = await call(cog.idlefallback_cmd, _choice("Radio", "radio"), "lofi")
    assert "Idle Fallback Updated" in radio.response.sent[0]["embed"].title
    s = await bot.settings_repo.get_settings(120)
    assert s.idle_fallback_type == "radio" and s.idle_fallback_value == "lofi"

    not_found = await call(cog.idlefallback_cmd, _choice("Playlist", "playlist"), "missing")
    assert "Not Found" in not_found.response.sent[0]["embed"].title
    pl = await bot.playlist_repo.create_playlist(120, 701, "Shared Mix", visibility="shared")
    by_id = await call(cog.idlefallback_cmd, _choice("Playlist", "playlist"), str(pl.id))
    assert "Idle Fallback Updated" in by_id.response.sent[0]["embed"].title
    s = await bot.settings_repo.get_settings(120)
    assert s.idle_fallback_type == "playlist" and s.idle_fallback_value == "Shared Mix"

    await call(cog.idlefallback_cmd, _choice("Playlist", "playlist"), "Shared Mix")
    await call(cog.idlefallback_cmd, _choice("Off", "off"), None)

    reset = await call(cog.controls_cmd, "default")
    assert "Reset" in reset.response.sent[0]["embed"].title
    invalid = await call(cog.controls_cmd, "not_a_real_button,garbage")
    assert "Invalid Controls" in invalid.response.sent[0]["embed"].title
    ok = await call(cog.controls_cmd, "prev,pause_resume,skip")
    assert "Updated" in ok.response.sent[0]["embed"].title
    assert (await bot.settings_repo.get_settings(120)).np_controls == "prev,pause_resume,skip"
    all_valid = await call(cog.controls_cmd, "prev,pause_resume")
    assert "Updated" in all_valid.response.sent[0]["embed"].title

    await call(cog.tts_cmd, True)
    assert (await bot.settings_repo.get_settings(120)).tts_enabled is True
    await call(cog.tts_cmd, False)

    # SetupCog permission denial.
    member = FakeMember(702, "Member", guild_obj=guild, voice_channel=ch)
    denied = FakeInteraction(user=member, guild=guild, channel=ch, client=bot)
    await cog.tts_cmd.callback(cog, denied, True)  # type: ignore[arg-type]
    assert "Permission" in denied.response.sent[0]["embed"].title


async def test_botprofile_command_validation_and_edits(db_manager: DatabaseManager) -> None:
    import io
    from unittest.mock import AsyncMock

    import discord
    from PIL import Image

    from szeckbot.cogs.settings import SetupCog, validate_bot_profile_image

    # Image validator accepts PNG and rejects garbage/oversize dimensions.
    img = Image.new("RGB", (32, 32), (10, 20, 30))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    raw_png = buf.getvalue()
    assert validate_bot_profile_image(raw_png) == "PNG"
    for bad in (b"", b"not-an-image", b"x" * (6 * 1024 * 1024)):
        with pytest.raises(ValueError):
            validate_bot_profile_image(bad)

    bot, guild, ch, admin, member = await _env(db_manager)
    me = SimpleNamespace(edit=AsyncMock(return_value=None))
    guild.me = me
    cog = SetupCog(bot)  # type: ignore[arg-type]

    # Permission guard.
    denied = FakeInteraction(user=member, guild=guild, channel=ch, client=bot)
    await cog.botprofile_cmd.callback(cog, denied)  # type: ignore[arg-type]
    assert "Permission" in denied.response.sent[0]["embed"].title

    # Empty update / invalid values.
    empty = FakeInteraction(user=admin, guild=guild, channel=ch, client=bot)
    await cog.botprofile_cmd.callback(cog, empty)  # type: ignore[arg-type]
    assert "Nothing to Update" in empty.response.sent[0]["embed"].title

    class _Att:
        def __init__(self, data: bytes, size: int | None = None) -> None:
            self._data = data
            self.size = size if size is not None else len(data)

        async def read(self) -> bytes:
            return self._data

    class _Resp:
        pass

    # Valid updates.
    ok = FakeInteraction(user=admin, guild=guild, channel=ch, client=bot)
    await cog.botprofile_cmd.callback(  # type: ignore[arg-type]
        cog, ok, "Szeckbot DJ", "Music host", _Att(raw_png), _Att(raw_png)
    )
    assert ok.response.deferred
    kwargs = me.edit.await_args.kwargs
    assert kwargs["nick"] == "Szeckbot DJ"
    assert kwargs["bio"] == "Music host"
    assert kwargs["avatar"] == raw_png and kwargs["banner"] == raw_png
    assert "Bot Profile Updated" in ok.followup.sent[0]["embed"].title

    # Too long nickname/bio.
    long_nick = FakeInteraction(user=admin, guild=guild, channel=ch, client=bot)
    await cog.botprofile_cmd.callback(cog, long_nick, "x" * 40)  # type: ignore[arg-type]
    assert "Too Long" in long_nick.response.sent[0]["embed"].title
    long_bio = FakeInteraction(user=admin, guild=guild, channel=ch, client=bot)
    await cog.botprofile_cmd.callback(cog, long_bio, bio="x" * 200)  # type: ignore[arg-type]
    assert "Too Long" in long_bio.response.sent[0]["embed"].title
    big_avatar = FakeInteraction(user=admin, guild=guild, channel=ch, client=bot)
    await cog.botprofile_cmd.callback(cog, big_avatar, avatar=_Att(b"x", size=10**8))  # type: ignore[arg-type]
    assert "Too Large" in big_avatar.response.sent[0]["embed"].title
    bad_avatar = FakeInteraction(user=admin, guild=guild, channel=ch, client=bot)
    await cog.botprofile_cmd.callback(cog, bad_avatar, avatar=_Att(b"garbage"))  # type: ignore[arg-type]
    assert "Invalid Avatar" in bad_avatar.response.sent[0]["embed"].title

    # Reset and Discord errors.
    me.edit = AsyncMock(return_value=None)
    reset = FakeInteraction(user=admin, guild=guild, channel=ch, client=bot)
    await cog.botprofile_cmd.callback(cog, reset, reset=True)  # type: ignore[arg-type]
    assert me.edit.await_args.kwargs == {"nick": None, "avatar": None, "banner": None, "bio": None}

    class _HTTPErr(discord.HTTPException):
        def __init__(self) -> None:
            self.status = 400
            self.code = 50035
            super().__init__(SimpleNamespace(status=400, reason="Bad Request"), "bad")

    me.edit = AsyncMock(
        side_effect=discord.Forbidden(SimpleNamespace(status=403, reason="Forbidden"), "no")
    )
    forb = FakeInteraction(user=admin, guild=guild, channel=ch, client=bot)
    await cog.botprofile_cmd.callback(cog, forb, "nick")  # type: ignore[arg-type]
    assert "Missing Permission" in forb.followup.sent[0]["embed"].title
    me.edit = AsyncMock(side_effect=_HTTPErr())
    httperr = FakeInteraction(user=admin, guild=guild, channel=ch, client=bot)
    await cog.botprofile_cmd.callback(cog, httperr, "nick")  # type: ignore[arg-type]
    assert "Profile Update Failed" in httperr.followup.sent[0]["embed"].title
