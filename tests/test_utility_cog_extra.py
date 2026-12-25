"""Extended behavior and coverage tests for utility, stats, and Lavalink cogs."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock

from helpers import FakeChannel, FakeGuild, FakeInteraction, FakeMember
from szeckbot.cogs.utility import (
    LavalinkCog,
    StartOnboardingView,
    StatsCog,
    UtilityCog,
    _get_peak_rss_mb,
    build_onboarding_summary,
)
from szeckbot.db.database import DatabaseManager
from szeckbot.db.models import GuildSettings
from szeckbot.db.repositories import (
    HistoryRepository,
)
from szeckbot.providers.models import TrackMetadata
from test_utility_cog import _make_onboarding_env


def _resp(**kwargs):
    return SimpleNamespace(**kwargs)


async def test_onboarding_station_success_queued_unavailable_and_buttons(
    db_manager: DatabaseManager,
) -> None:
    bot, player, guild, ch, user, _ = await _make_onboarding_env(db_manager)
    await bot.settings_repo.update_settings(70, allowed_text_channel_ids="", dj_only_queue=False)
    view = StartOnboardingView(bot)  # type: ignore[arg-type]

    # Success started now.
    inter = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await view._start_station(inter, "lofi", "Lo-Fi Beats")  # type: ignore[arg-type]
    assert inter.response.deferred
    assert "Started Playing" in inter.followup.sent[0]["embed"].title

    # Queued (not started).
    player.enqueue_and_play = AsyncMock(return_value=(False, [3]))  # type: ignore[method-assign]
    queued = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await view._start_station(queued, "lofi", "Lo-Fi Beats")  # type: ignore[arg-type]
    assert "Queued" in queued.followup.sent[0]["embed"].title

    # Unavailable resolver returns non-TrackMetadata.
    bot.media_resolver.resolve_query = AsyncMock(return_value=SimpleNamespace(tracks=[]))  # type: ignore[attr-defined]
    unavailable = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await view._start_station(unavailable, "lofi", "Lo-Fi Beats")  # type: ignore[arg-type]
    assert "Unavailable" in unavailable.followup.sent[0]["embed"].title

    # Exception path.
    bot.media_resolver.resolve_query = AsyncMock(side_effect=RuntimeError("boom"))  # type: ignore[attr-defined]
    failed = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await view._start_station(failed, "lofi", "Lo-Fi Beats")  # type: ignore[arg-type]
    assert "Could Not Start Radio" in failed.followup.sent[0]["embed"].title

    # Button callbacks route to station keys.
    bot.media_resolver.resolve_query = AsyncMock(  # type: ignore[attr-defined]
        return_value=TrackMetadata(
            track_id="r",
            title="Station",
            artist="Radio",
            webpage_url="https://radio.example/s",
            provider="radio",
            is_live=True,
        )
    )
    player.enqueue_and_play = AsyncMock(return_value=(True, []))  # type: ignore[method-assign]
    for btn, _key in (
        (view.lofi_btn, "lofi"),
        (view.synth_btn, "synthwave"),
        (view.jazz_btn, "jazz"),
        (view.focus_btn, "focus"),
    ):
        called = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
        await btn.callback(called)  # type: ignore[arg-type]
        assert called.followup.sent
    assert bot.media_resolver.resolve_query.await_count >= 4

    # Source policy disabled + blocked content.
    bot.provider_registry = SimpleNamespace(is_source_allowed=lambda *a, **k: False)
    src_blocked = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await view._start_station(src_blocked, "lofi", "Lo-Fi Beats")  # type: ignore[arg-type]
    assert "Source Disabled" in src_blocked.response.sent[0]["embed"].title
    bot.provider_registry = None
    await bot.settings_repo.update_settings(70, blocked_words_json='["jazz"]')
    mod_blocked = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await view._start_station(mod_blocked, "jazz", "Nu-Jazz")  # type: ignore[arg-type]
    assert "Moderation" in mod_blocked.response.sent[0]["embed"].title


def test_build_onboarding_summary_variants() -> None:
    guild = FakeGuild(1)
    me = SimpleNamespace(
        guild_permissions=SimpleNamespace(connect=True, speak=True),
    )
    guild.me = me
    ch = FakeChannel(5, "chat")
    ch.permissions_for = lambda m: SimpleNamespace(send_messages=True, embed_links=False)
    settings = GuildSettings(
        guild_id=1,
        dj_role_id=55,
        stay_24_7=True,
        idle_fallback_type="radio",
        idle_fallback_value="lofi",
    )
    intro, checks = build_onboarding_summary(guild, settings, channel=ch, youtube_enabled=False)
    assert "Szeckbot" in intro
    joined = "\n".join(checks)
    assert "WARN · Text channel" in joined
    assert "OK · Voice" in joined
    assert "<@&55>" in joined
    assert "radio: lofi" in joined
    assert "YouTube disabled" in joined
    rss = _get_peak_rss_mb()
    assert rss is None or rss >= 0


def _ll_stub():
    node = SimpleNamespace(
        name="main",
        uri="http://127.0.0.1:2333",
        draining=False,
        configured=True,
    )
    ll = SimpleNamespace(
        configured=True,
        available=True,
        nodes=[node],
        health=lambda: SimpleNamespace(
            healthy=True, detail="1/1 healthy", node_count=1, healthy_nodes=1
        ),
        stats=lambda: SimpleNamespace(
            active_players=2,
            failover_events=1,
            cpu_load=0.25,
            memory_mb=128.0,
        ),
        snapshot=lambda: {
            "nodes": [
                {
                    "name": "main",
                    "uri": "http://127.0.0.1:2333",
                    "connected": True,
                    "draining": False,
                    "version": "4.3.0",
                    "pingMs": 12,
                    "plugins": ["youtube"],
                    "assignedGuilds": 1,
                    "framesSent": 100,
                    "framesDeficit": 0,
                    "framesNulled": 0,
                    "playingPlayers": 1,
                    "players": 2,
                    "penalty": 0,
                    "lavalinkLoad": 0.2,
                    "memoryUsedMb": 64,
                },
                {
                    "name": "down",
                    "uri": "http://x:2333",
                    "connected": False,
                    "lastError": "timeout",
                },
            ]
        },
        provider_cooldowns=lambda: {"youtube": 30},
        set_draining=lambda name, draining=True: name == "main",
        migrate_node_guilds=AsyncMock(
            return_value={
                "ok": True,
                "node": "main",
                "targets": ["backup"],
                "migrated": 1,
                "skipped": 0,
                "failed": 0,
            }
        ),
        reconnect_node=AsyncMock(return_value=True),
        clear_provider_cooldown=lambda provider=None: ["youtube"],
        best_node=lambda: SimpleNamespace(ping_ms=12),
    )
    return ll


async def test_utility_commands_and_diagnostics(db_manager: DatabaseManager) -> None:
    bot, player, guild, ch, _user, _ = await _make_onboarding_env(db_manager)
    bot.latency = 0.05
    bot.guilds = [guild]
    bot.players = SimpleNamespace(
        active_count=lambda: 1,
        total_queued_count=lambda: 3,
        for_voice=lambda gid, cid: player,
        get=lambda *a, **k: player,
    )
    bot.metrics = SimpleNamespace(
        tracks_played=5,
        stream_recoveries=2,
        autoplay_selections=1,
        sponsorblock_skips=0,
        cache_hit_rate=0.5,
        ffmpeg_failures=1,
        extraction_failures=0,
        playback_failures=0,
        record_db_latency=lambda ms: None,
    )
    bot.lavalink = _ll_stub()
    bot.started_at = 0.0
    cog = UtilityCog(bot)  # type: ignore[arg-type]
    admin = FakeMember(900, "Admin", admin=True, guild_obj=guild, voice_channel=ch)
    member = FakeMember(901, "Member", guild_obj=guild, voice_channel=ch)

    start = FakeInteraction(user=member, guild=guild, channel=ch, client=bot)
    await cog.start_cmd.callback(cog, start)  # type: ignore[arg-type]
    assert start.response.sent[0]["view"] is not None
    dm_start = FakeInteraction(user=member, guild=None, channel=ch, client=bot)
    await cog.start_cmd.callback(cog, dm_start)  # type: ignore[arg-type]
    assert "Server Only" in dm_start.response.sent[0]["embed"].title

    help_i = FakeInteraction(user=member, guild=guild, channel=ch, client=bot)
    await cog.help_cmd.callback(cog, help_i)  # type: ignore[arg-type]
    assert help_i.response.sent[0]["view"] is not None
    about = FakeInteraction(user=member, guild=guild, channel=ch, client=bot)
    await cog.about_cmd.callback(cog, about)  # type: ignore[arg-type]
    assert "Szeckbot v" in about.response.sent[0]["embed"].title
    ping = FakeInteraction(user=member, guild=guild, channel=ch, client=bot)
    await cog.ping_cmd.callback(cog, ping)  # type: ignore[arg-type]
    assert "Lavalink" in ping.response.sent[0]["embed"].description

    diag_denied = FakeInteraction(user=member, guild=guild, channel=ch, client=bot)
    await cog.diagnostics_cmd.callback(cog, diag_denied)  # type: ignore[arg-type]
    assert "Permission Denied" in diag_denied.response.sent[0]["embed"].title
    diag = FakeInteraction(user=admin, guild=guild, channel=ch, client=bot)
    await cog.diagnostics_cmd.callback(cog, diag)  # type: ignore[arg-type]
    body = diag.response.sent[0]["embed"].description
    assert "Lavalink Pool" in body and "Operational Metrics" in body

    inst = FakeInteraction(user=member, guild=guild, channel=ch, client=bot)
    await cog.instances_cmd.callback(cog, inst)  # type: ignore[arg-type]
    assert "Bot Orchestra" in inst.response.sent[0]["embed"].title

    act_fallback = FakeInteraction(user=member, guild=guild, channel=ch, client=bot)
    await cog.activity_cmd.callback(cog, act_fallback)  # type: ignore[arg-type]
    assert act_fallback.response.launch_calls == 1

    await bot.settings_repo.update_settings(70, stay_24_7=False)
    empty_inst = FakeInteraction(user=member, guild=guild, channel=ch, client=bot)
    await cog.instances_cmd.callback(cog, empty_inst)  # type: ignore[arg-type]
    assert "Bot Orchestra" in empty_inst.response.sent[0]["embed"].title


async def test_stats_cog_commands(db_manager: DatabaseManager) -> None:
    bot, player, guild, ch, user, _ = await _make_onboarding_env(db_manager)
    bot.latency = 0.04
    bot.guilds = [guild]
    bot.players = SimpleNamespace(
        active_count=lambda: 1,
        total_queued_count=lambda: 2,
        for_voice=lambda gid, cid: player,
        get=lambda *a, **k: player,
    )
    bot.metrics = SimpleNamespace(
        tracks_played=4,
        stream_recoveries=1,
        autoplay_selections=2,
        sponsorblock_skips=1,
        cache_hit_rate=0.25,
        ffmpeg_failures=1,
        extraction_failures=2,
        playback_failures=0,
    )
    bot.lavalink = _ll_stub()
    bot.started_at = 0.0
    bot.history_repo = HistoryRepository(db_manager)
    cog = StatsCog(bot)  # type: ignore[arg-type]

    rt = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await cog.runtime_stats_cmd.callback(cog, rt)  # type: ignore[arg-type]
    assert "Runtime Stats" in rt.response.sent[0]["embed"].title

    empty_srv = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await cog.server_stats_cmd.callback(cog, empty_srv)  # type: ignore[arg-type]
    assert "No tracks" in empty_srv.response.sent[0]["embed"].description

    await bot.history_repo.record_play(
        guild_id=70,
        user_id=user.id,
        track_key="k",
        title="Track",
        url="https://example.com/t",
        artist="Artist",
        duration=120,
        provider="youtube",
    )
    srv = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await cog.server_stats_cmd.callback(cog, srv)  # type: ignore[arg-type]
    assert "Listening Analytics" in srv.response.sent[0]["embed"].title

    empty_me = FakeInteraction(
        user=FakeMember(999, "Nobody", guild_obj=guild), guild=guild, channel=ch, client=bot
    )
    await cog.me_stats_cmd.callback(cog, empty_me)  # type: ignore[arg-type]
    assert "not queued" in empty_me.response.sent[0]["embed"].description
    me = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await cog.me_stats_cmd.callback(cog, me)  # type: ignore[arg-type]
    assert "Listening Analytics" in me.response.sent[0]["embed"].title


async def test_lavalink_cog_status_nodes_and_owner_ops(db_manager: DatabaseManager) -> None:
    bot, player, guild, ch, user, _ = await _make_onboarding_env(db_manager)
    bot.owner_id = user.id
    bot.players = SimpleNamespace(
        for_voice=lambda gid, cid: player,
        for_interaction=lambda interaction: player,
        get=lambda *a, **k: player,
    )
    cog = LavalinkCog(bot)  # type: ignore[arg-type]
    non_owner = FakeMember(999, "Other", guild_obj=guild, voice_channel=ch)

    bot.lavalink = SimpleNamespace(configured=False)
    status = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await cog.status_cmd.callback(cog, status)  # type: ignore[arg-type]
    assert "None configured" in status.response.sent[0]["embed"].description
    nodes = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await cog.nodes_cmd.callback(cog, nodes)  # type: ignore[arg-type]
    assert "No Lavalink nodes" in nodes.response.sent[0]["embed"].description
    deny = FakeInteraction(user=non_owner, guild=guild, channel=ch, client=bot)
    await cog.drain_cmd.callback(cog, deny, "main")  # type: ignore[arg-type]
    assert "Owner Only" in deny.response.sent[0]["embed"].title

    bot.lavalink = _ll_stub()
    status2 = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await cog.status_cmd.callback(cog, status2)  # type: ignore[arg-type]
    assert "Healthy" in status2.response.sent[0]["embed"].description

    nodes2 = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await cog.nodes_cmd.callback(cog, nodes2)  # type: ignore[arg-type]
    body = nodes2.response.sent[0]["embed"].description
    assert "READY" in body and "OFFLINE" in body

    drain = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await cog.drain_cmd.callback(cog, drain, "main", True, True)  # type: ignore[arg-type]
    assert "Node Updated" in drain.response.sent[0]["embed"].title
    drain_missing = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await cog.drain_cmd.callback(cog, drain_missing, "nope")  # type: ignore[arg-type]
    assert "Node Not Found" in drain_missing.response.sent[0]["embed"].title

    migrate = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await cog.migrate_cmd.callback(cog, migrate, "main")  # type: ignore[arg-type]
    assert "Migration Complete" in migrate.response.sent[0]["embed"].title

    reconnect = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await cog.reconnect_cmd.callback(cog, reconnect, "main")  # type: ignore[arg-type]
    assert "Reconnect" in reconnect.response.sent[0]["embed"].title
    bot.lavalink.reconnect_node = AsyncMock(return_value=False)  # type: ignore[attr-defined]
    reconnect_missing = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await cog.reconnect_cmd.callback(cog, reconnect_missing, "nope")  # type: ignore[arg-type]
    assert "Node Not Found" in reconnect_missing.response.sent[0]["embed"].title

    clear = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await cog.clearcooldown_cmd.callback(cog, clear)  # type: ignore[arg-type]
    assert "youtube" in clear.response.sent[0]["embed"].description
    bot.lavalink.clear_provider_cooldown = lambda provider=None: []  # type: ignore[attr-defined]
    clear_none = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await cog.clearcooldown_cmd.callback(cog, clear_none, "spotify")  # type: ignore[arg-type]
    assert "No matching" in clear_none.response.sent[0]["embed"].description

    ac_nodes = await cog._node_name_autocomplete(
        FakeInteraction(user=user, guild=guild, channel=ch, client=bot),
        "ma",  # type: ignore[arg-type]
    )
    assert ac_nodes and ac_nodes[0].value == "main"
    ac_cd = await cog._cooldown_provider_autocomplete(
        FakeInteraction(user=user, guild=guild, channel=ch, client=bot),
        "you",  # type: ignore[arg-type]
    )
    assert ac_cd and ac_cd[0].value == "youtube"
