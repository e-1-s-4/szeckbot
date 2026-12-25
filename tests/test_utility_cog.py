"""Behavior and coverage tests for onboarding, utility, stats, and Lavalink cogs."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock

from helpers import (
    FakeChannel,
    FakeGuild,
    FakeInteraction,
    FakeMember,
    FakeVoiceClient,
)
from szeckbot.audio.queue import GuildQueue
from szeckbot.cogs.utility import StartOnboardingView, UtilityCog, build_onboarding_summary
from szeckbot.db.database import DatabaseManager
from szeckbot.db.models import GuildSettings
from szeckbot.db.repositories import SettingsRepository, UserPreferencesRepository
from szeckbot.providers.models import TrackMetadata


def test_onboarding_summary_uses_real_dj_command_name() -> None:
    settings = GuildSettings(guild_id=1)
    _intro, checks = build_onboarding_summary(FakeGuild(1), settings)
    joined = "\n".join(checks)
    assert "/settings dj_role" in joined
    assert "djrole" not in joined


async def _make_onboarding_env(db_manager: DatabaseManager):
    settings_repo = SettingsRepository(db_manager)
    prefs_repo = UserPreferencesRepository(db_manager)
    ch = FakeChannel(21, "Music", members=[])
    guild = FakeGuild(70, "Utility Guild")
    guild.voice_client = FakeVoiceClient(ch)
    user = FakeMember(401, "Listener", guild_obj=guild, voice_channel=ch)
    other = FakeMember(402, "Other", guild_obj=guild, voice_channel=ch)
    ch.members = [user, other]
    player = SimpleNamespace(
        bot_index=0,
        queue=GuildQueue(),
        enqueue_and_play=AsyncMock(return_value=(True, [])),
    )
    bot = SimpleNamespace(
        settings_repo=settings_repo,
        user_prefs_repo=prefs_repo,
        players=SimpleNamespace(
            for_voice=lambda gid, cid: player,
            for_interaction=lambda interaction: player,
            get=lambda *a, **k: player,
            active_count=lambda: 1,
            total_queued_count=lambda: 0,
        ),
        media_resolver=SimpleNamespace(
            resolve_query=AsyncMock(
                return_value=TrackMetadata(
                    track_id="radio:lofi",
                    title="Lo-Fi Radio",
                    artist="Station",
                    webpage_url="https://radio.example/stream",
                    provider="radio",
                    is_live=True,
                )
            )
        ),
        provider_registry=None,
        config=SimpleNamespace(
            disable_youtube=False,
            public_url="http://localhost:3000",
            audio_backend="ffmpeg",
            repo_url="https://github.com/e-1-s-4/szeckbot",
            discord_token="dummy",
            lavalink_nodes=(),
            db_path=db_manager.path,
        ),
        refresh_now_playing_panel=AsyncMock(),
        track_task=lambda coro, **kw: getattr(coro, "close", lambda: None)(),
        get_guild=lambda gid: guild if gid == guild.id else None,
        get_channel=lambda cid: None,
        db=SimpleNamespace(measure_latency_ms=AsyncMock(return_value=1.0)),
        metrics=None,
        latency=0.05,
        guilds=[],
        started_at=0.0,
        orchestrator=SimpleNamespace(
            status_list=lambda guild_id: [],
            instance_count=1,
            bot_index_in_channel=lambda gid, cid: 0,
            active_voice_channels=lambda gid: {0: ch.id},
            select_bot_for_voice=lambda gid, cid: 0,
        ),
    )
    return bot, player, guild, ch, user, other


async def test_onboarding_station_respects_dj_only_queue(db_manager: DatabaseManager) -> None:
    bot, player, guild, ch, user, _ = await _make_onboarding_env(db_manager)
    await bot.settings_repo.update_settings(70, dj_only_queue=True)
    view = StartOnboardingView(bot)  # type: ignore[arg-type]
    inter = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await view._start_station(inter, "lofi", "Lo-Fi Beats")  # type: ignore[arg-type]
    assert inter.response.sent
    embed = inter.response.sent[0]["embed"]
    assert "DJ" in embed.title or "DJ" in embed.description
    bot.media_resolver.resolve_query.assert_not_awaited()
    player.enqueue_and_play.assert_not_awaited()


async def test_onboarding_station_respects_channel_whitelist_and_queue_limit(
    db_manager: DatabaseManager,
) -> None:
    bot, player, guild, ch, user, _ = await _make_onboarding_env(db_manager)
    await bot.settings_repo.update_settings(70, allowed_text_channel_ids="999")
    view = StartOnboardingView(bot)  # type: ignore[arg-type]
    inter = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await view._start_station(inter, "lofi", "Lo-Fi Beats")  # type: ignore[arg-type]
    assert "restricted" in inter.response.sent[0]["embed"].description.lower()

    await bot.settings_repo.update_settings(70, allowed_text_channel_ids="", max_queue_size=10)
    for i in range(10):
        player.queue.add(
            __import__("szeckbot.audio.queue", fromlist=["QueuedTrack"]).QueuedTrack(
                metadata=TrackMetadata(
                    track_id=f"q{i}",
                    title=f"Q{i}",
                    artist="A",
                    webpage_url=f"https://example.com/{i}",
                    provider="youtube",
                ),
                requester_id=402,
                requester_name="Other",
                request_channel_id=21,
            )
        )
    inter2 = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await view._start_station(inter2, "lofi", "Lo-Fi Beats")  # type: ignore[arg-type]
    assert inter2.response.sent
    assert "full" in inter2.response.sent[0]["embed"].title.lower()
    player.enqueue_and_play.assert_not_awaited()


async def test_activity_command_handles_launch_failure_without_double_response(
    db_manager: DatabaseManager,
) -> None:
    bot, _player, guild, ch, user, _ = await _make_onboarding_env(db_manager)
    cog = UtilityCog(bot)  # type: ignore[arg-type]
    inter = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)

    async def _fail_after_ack() -> None:
        inter.response._done = True
        raise RuntimeError("activity unsupported")

    inter.response.launch_activity = _fail_after_ack  # type: ignore[method-assign]
    await cog.activity_cmd.callback(cog, inter)  # type: ignore[arg-type]
    # Must not attempt a second response after launch_activity acknowledged.
    assert inter.response.sent == []
