"""Broad REST API route behavior tests (auth, playback, queue, playlists, settings, quiz)."""

from __future__ import annotations

from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from szeckbot.audio.queue import QueuedTrack
from szeckbot.audio.state import PlayerState
from szeckbot.config import BotConfig
from szeckbot.providers.models import LyricsResult, PlaylistResolution, ProviderError, TrackMetadata
from szeckbot.web.auth import SESSION_COOKIE_NAME, UserGuildClaim
from test_web_api import _FakeChannel, _FakeMember, _make_test_env


def _admin_headers(sessions, uid: int = 1002, gid: int = 4200):
    _sess, tok = sessions.create_session(
        user_id=uid,
        username="AdminDJ",
        avatar_url=None,
        guilds=[UserGuildClaim(gid, "Szeck Guild", None, 8, True)],
    )
    return {"Authorization": f"Bearer {tok}"}


def _listener_headers(sessions, uid: int = 1001, gid: int = 4200):
    _sess, tok = sessions.create_session(
        user_id=uid,
        username="Listener",
        avatar_url=None,
        guilds=[UserGuildClaim(gid, "Szeck Guild", None, 0, False)],
    )
    return {"Authorization": f"Bearer {tok}"}


def _track(idx: int = 1, title: str = "Song", requester_id: int = 1002) -> QueuedTrack:
    return QueuedTrack(
        metadata=TrackMetadata(
            track_id=f"t{idx}",
            title=title,
            artist="Artist",
            webpage_url=f"https://example.com/{idx}",
            provider="direct",
            duration=120,
        ),
        requester_id=requester_id,
        requester_name="AdminDJ",
        request_channel_id=1,
    )


async def test_api_auth_oauth_activity_and_me(bot_config: BotConfig) -> None:
    cfg = replace(bot_config, discord_client_id="cid", discord_client_secret="csecret")
    bot, client, _sessions, _ = await _make_test_env(cfg)
    try:
        # Unconfigured login/activity paths on a second env? Test configured login flows here.
        login = await client.get("/api/auth/login?format=json")
        assert login.status == 200
        body = await login.json()
        assert "discord.com/oauth2/authorize" in body["url"]
        assert login.cookies
        state = next(c.value for k, c in login.cookies.items() if k == "szeckbot_oauth_state")
        redirect = await client.get("/api/auth/login", allow_redirects=False)
        assert redirect.status == 302

        # Invalid callback state.
        bad_cb = await client.get("/api/auth/callback?code=x&state=wrong")
        assert bad_cb.status == 400

        # Valid callback with mocked Discord exchange.
        claim = UserGuildClaim(4200, "Szeck Guild", None, 8, True)
        with patch(
            "szeckbot.web.routes.exchange_discord_oauth_code",
            new=AsyncMock(return_value=(1002, "AdminDJ", None, [claim])),
        ):
            ok_cb = await client.get(
                f"/api/auth/callback?code=abc&state={state}",
                cookies={"szeckbot_oauth_state": state},
                allow_redirects=False,
            )
        assert ok_cb.status == 302
        assert SESSION_COOKIE_NAME in ok_cb.cookies
        session_cookie = ok_cb.cookies[SESSION_COOKIE_NAME].value

        me = await client.get("/api/auth/me", cookies={SESSION_COOKIE_NAME: session_cookie})
        me_data = await me.json()
        assert me_data["authenticated"] is True
        assert me_data["user"]["isBotOwner"] in (True, False)

        client.session.cookie_jar.clear()
        unauth_me = await client.get("/api/auth/me")
        assert (await unauth_me.json())["authenticated"] is False

        # Logout without CSRF (cookie session) rejected, with CSRF accepted.
        no_csrf = await client.post(
            "/api/auth/logout", cookies={SESSION_COOKIE_NAME: session_cookie}
        )
        assert no_csrf.status == 403
        csrf = me_data["csrfToken"]
        logout = await client.post(
            "/api/auth/logout",
            cookies={SESSION_COOKIE_NAME: session_cookie},
            headers={"X-CSRF-Token": csrf},
        )
        assert logout.status == 200

        # Activity auth: missing code, invalid guild, success, failure.
        no_code = await client.post("/api/auth/activity", json={})
        assert no_code.status == 400
        with patch(
            "szeckbot.web.routes.exchange_discord_oauth_code",
            new=AsyncMock(side_effect=PermissionError("denied")),
        ):
            failed = await client.post("/api/auth/activity", json={"code": "bad"})
            assert failed.status == 401
        with patch(
            "szeckbot.web.routes.exchange_discord_oauth_code",
            new=AsyncMock(return_value=(1002, "AdminDJ", None, [claim])),
        ):
            bad_gid = await client.post(
                "/api/auth/activity", json={"code": "ok", "guildId": "9999"}
            )
            assert bad_gid.status == 403
            act_ok = await client.post("/api/auth/activity", json={"code": "ok", "guildId": "4200"})
            assert act_ok.status == 200
            act_body = await act_ok.json()
            assert act_body["authenticated"] is True
    finally:
        await client.close()
        await bot.close()

    # Unconfigured OAuth returns 503/ready flags.
    bot2, client2, _sessions2, _ = await _make_test_env(bot_config)
    try:
        r_login = await client2.get("/api/auth/login")
        assert r_login.status == 503
        r_act = await client2.post("/api/auth/activity", json={"code": "x"})
        assert r_act.status == 503
    finally:
        await client2.close()
        await bot2.close()


async def test_api_search_lyrics_sources_radio_lavalink(bot_config: BotConfig) -> None:
    bot, client, sessions, _ = await _make_test_env(bot_config)
    try:
        admin = _admin_headers(sessions)
        listener = _listener_headers(sessions)
        bot._media_resolver = SimpleNamespace(  # type: ignore[assignment]
            search_tracks=AsyncMock(return_value=[_track(1).metadata]),
            resolve_query=AsyncMock(return_value=_track(2).metadata),
            preview_metadata_link=AsyncMock(
                return_value=PlaylistResolution(
                    title="Meta",
                    webpage_url="https://open.spotify.com/album/1",
                    tracks=[_track(3).metadata],
                )
            ),
        )
        bot.lyrics_client = SimpleNamespace(  # type: ignore[assignment]
            get_lyrics=AsyncMock(
                return_value=LyricsResult("Song", "Artist", "Album", 100, "plain", [])
            )
        )
        bot.refresh_now_playing_panel = AsyncMock()  # type: ignore[method-assign]

        # Sources and radio station list.
        src = await client.get("/api/sources", headers=admin)
        assert src.status == 200 and "sources" in await src.json()
        radio = await client.get("/api/radio/stations", headers=listener)
        assert radio.status == 200 and (await radio.json())["stations"]

        # Search: empty query, blocked content, link metadata, playlist resolve, text search.
        empty_q = await client.get("/api/guilds/4200/search", headers=admin)
        assert (await empty_q.json())["results"] == []
        await bot.settings_repo.update_settings(4200, blocked_words_json='["blocked"]')
        blocked = await client.get("/api/guilds/4200/search?q=blocked", headers=admin)
        assert blocked.status == 400
        await bot.settings_repo.update_settings(4200, blocked_words_json="")
        meta = await client.get(
            "/api/guilds/4200/search?q=https://open.spotify.com/album/1", headers=admin
        )
        assert meta.status == 200
        assert (await meta.json())["playlist"]["count"] == 1
        text = await client.get("/api/guilds/4200/search?q=hello&source=bogus", headers=admin)
        assert text.status == 200
        assert (await text.json())["results"][0]["title"] == "Song"
        bot._media_resolver.search_tracks = AsyncMock(side_effect=ProviderError("fail"))  # type: ignore[attr-defined]
        search_fail = await client.get("/api/guilds/4200/search?q=hello", headers=admin)
        assert search_fail.status == 400

        # Lyrics: nothing playing, explicit query found, none found.
        no_track = await client.get("/api/guilds/4200/lyrics", headers=admin)
        assert (await no_track.json())["lyrics"] is None
        found = await client.get("/api/guilds/4200/lyrics?q=Song", headers=admin)
        body = await found.json()
        assert body["lyrics"]["title"] == "Song"
        bot.lyrics_client.get_lyrics = AsyncMock(return_value=None)  # type: ignore[attr-defined]
        none_found = await client.get("/api/guilds/4200/lyrics?q=missing", headers=admin)
        assert (await none_found.json())["lyrics"] is None

        # Lavalink status unconfigured + owner controls denied.
        ll_status = await client.get("/api/lavalink", headers=admin)
        assert ll_status.status == 200
        assert (await ll_status.json())["canManage"] is False
        non_owner = await client.post("/api/lavalink/nodes/main/drain", json={}, headers=admin)
        assert non_owner.status == 403
        bot.owner_id = 1002
        no_ll = await client.post("/api/lavalink/nodes/main/drain", json={}, headers=admin)
        assert no_ll.status == 404

        ll = SimpleNamespace(
            configured=True,
            available=True,
            nodes=[SimpleNamespace(name="main", draining=False)],
            snapshot=lambda: {"nodes": [], "configured": True},
            set_draining=lambda name, draining=True: name == "main",
            migrate_node_guilds=AsyncMock(
                return_value={
                    "ok": True,
                    "node": "main",
                    "targets": [],
                    "migrated": 0,
                    "skipped": 0,
                    "failed": 0,
                }
            ),
            reconnect_node=AsyncMock(return_value=True),
            clear_provider_cooldown=lambda provider=None: ["youtube"],
        )
        bot.lavalink = ll  # type: ignore[assignment]
        status2 = await client.get("/api/lavalink", headers=admin)
        assert (await status2.json())["canManage"] is True
        drain_ok = await client.post(
            "/api/lavalink/nodes/main/drain",
            json={"draining": True, "migrate": True},
            headers=admin,
        )
        assert drain_ok.status == 200
        bad_body = await client.post(
            "/api/lavalink/nodes/main/drain", json={"draining": "yes"}, headers=admin
        )
        assert bad_body.status == 400
        missing_node = await client.post(
            "/api/lavalink/nodes/missing/drain", json={}, headers=admin
        )
        assert missing_node.status == 404
        mig = await client.post("/api/lavalink/nodes/main/migrate", headers=admin)
        assert mig.status == 200
        rec = await client.post("/api/lavalink/nodes/main/reconnect", headers=admin)
        assert rec.status == 200
        ll.reconnect_node = AsyncMock(return_value=False)
        rec_missing = await client.post("/api/lavalink/nodes/nope/reconnect", headers=admin)
        assert rec_missing.status == 404
        cd = await client.post(
            "/api/lavalink/cooldowns/clear", json={"provider": "youtube"}, headers=admin
        )
        assert cd.status == 200
        cd_bad = await client.post(
            "/api/lavalink/cooldowns/clear", json={"provider": 123}, headers=admin
        )
        assert cd_bad.status == 400
    finally:
        await client.close()
        await bot.close()


async def test_api_guild_play_and_player_controls(bot_config: BotConfig) -> None:
    bot, client, sessions, _ = await _make_test_env(bot_config)
    try:
        admin = _admin_headers(sessions)
        listener = _listener_headers(sessions)
        bot.refresh_now_playing_panel = AsyncMock()  # type: ignore[method-assign]
        ch = _FakeChannel(555)
        listener_obj = _FakeMember(1001, "Listener", admin=False, vc_channel=ch)
        other = _FakeMember(1003, "Other", admin=False, vc_channel=ch)
        ch.members = [listener_obj, other]
        guild = bot.get_guild(4200)
        assert guild is not None
        guild.voice_client.channel.members = ch.members  # type: ignore[attr-defined]
        player = bot.players.get(4200)
        player.current = _track(1)
        player.state = PlayerState.PLAYING
        bot._media_resolver = SimpleNamespace(  # type: ignore[assignment]
            resolve_query=AsyncMock(return_value=_track(2, "Added").metadata),
            ensure_stream_ready=AsyncMock(side_effect=lambda meta: meta),
        )
        await bot.settings_repo.update_settings(4200, default_volume=80)

        # Guild list/players/state.
        gl = await client.get("/api/guilds", headers=admin)
        assert gl.status == 200 and (await gl.json())["guilds"]
        gp = await client.get("/api/guilds/4200/players", headers=admin)
        assert gp.status == 200 and (await gp.json())["players"]
        st = await client.get("/api/guilds/4200/state", headers=admin)
        assert st.status == 200

        # Play validation/error paths and success.
        no_q = await client.post("/api/guilds/4200/play", json={}, headers=admin)
        assert no_q.status == 400
        await bot.settings_repo.update_settings(4200, dj_only_queue=True)
        denied = await client.post(
            "/api/guilds/4200/play", json={"query": "song"}, headers=listener
        )
        assert denied.status == 403
        await bot.settings_repo.update_settings(4200, dj_only_queue=False)
        await bot.settings_repo.update_settings(4200, blocked_words_json='["bad"]')
        blocked = await client.post("/api/guilds/4200/play", json={"query": "bad"}, headers=admin)
        assert blocked.status == 400
        await bot.settings_repo.update_settings(4200, blocked_words_json="")
        player.enqueue_and_play = AsyncMock(return_value=(False, [1]))  # type: ignore[method-assign]
        play = await client.post("/api/guilds/4200/play", json={"query": "song"}, headers=admin)
        assert play.status == 200
        assert (await play.json())["queuedCount"] == 1
        bot._media_resolver.resolve_query = AsyncMock(side_effect=ProviderError("bad"))  # type: ignore[attr-defined]
        play_fail = await client.post(
            "/api/guilds/4200/play", json={"query": "song"}, headers=admin
        )
        assert play_fail.status == 400

        # Pause / resume / skip / previous / stop / seek / volume / loop / autoplay.
        player.pause = AsyncMock(return_value=True)  # type: ignore[method-assign]
        assert (await client.post("/api/guilds/4200/player/pause", headers=admin)).status == 200
        player.resume = AsyncMock(return_value=True)  # type: ignore[method-assign]
        assert (await client.post("/api/guilds/4200/player/resume", headers=admin)).status == 200
        player.skip = AsyncMock(return_value=_track(1))  # type: ignore[method-assign]
        skip = await client.post("/api/guilds/4200/player/skip", headers=admin)
        assert (await skip.json())["skipped"] is True
        # Listener vote-skip from same voice channel (atomic vote_skip advances empty queue).
        player.vote_skips.clear()
        vote = await client.post("/api/guilds/4200/player/skip", headers=listener)
        assert vote.status == 200
        vote_body = await vote.json()
        assert vote_body["skipped"] is True and vote_body["votes"] >= 1
        player.current = _track(1)
        player.previous = AsyncMock(return_value=_track(2))  # type: ignore[method-assign]
        assert (await client.post("/api/guilds/4200/player/previous", headers=admin)).status == 200
        player.stop = AsyncMock()  # type: ignore[method-assign]
        assert (
            await client.post(
                "/api/guilds/4200/player/stop", json={"disconnect": True}, headers=admin
            )
        ).status == 200
        player.seek = AsyncMock(return_value=12.0)  # type: ignore[method-assign]
        assert (
            await client.post("/api/guilds/4200/player/seek", json={"position": 12}, headers=admin)
        ).status == 200
        bad_seek = await client.post(
            "/api/guilds/4200/player/seek", json={"position": "nan"}, headers=admin
        )
        assert bad_seek.status == 400
        no_seek = await client.post("/api/guilds/4200/player/seek", json={}, headers=admin)
        assert no_seek.status == 400
        player.set_volume = AsyncMock(return_value=40)  # type: ignore[method-assign]
        vol = await client.post(
            "/api/guilds/4200/player/volume", json={"volume": 40}, headers=admin
        )
        assert vol.status == 200
        player.set_loop_mode = AsyncMock(return_value=player.loop_mode)  # type: ignore[method-assign]
        assert (
            await client.post("/api/guilds/4200/player/loop", json={"mode": "queue"}, headers=admin)
        ).status == 200
        bad_loop = await client.post(
            "/api/guilds/4200/player/loop", json={"mode": "bogus"}, headers=admin
        )
        assert bad_loop.status == 400
        player.set_autoplay = AsyncMock(return_value=True)  # type: ignore[method-assign]
        auto = await client.post(
            "/api/guilds/4200/player/autoplay", json={"enabled": True}, headers=admin
        )
        assert auto.status == 200

        # Dislike endpoints.
        bot.skip_signal_repo.record_dislike = AsyncMock(return_value=True)  # type: ignore[attr-defined]
        bot.skip_signal_repo.remove_dislike = AsyncMock(return_value=True)  # type: ignore[attr-defined]
        bot.skip_signal_repo.list_dislikes = AsyncMock(  # type: ignore[attr-defined]
            return_value=[{"trackKey": "k", "artist": "A"}]
        )
        bot.skip_signal_repo.clear_dislikes = AsyncMock(return_value=1)  # type: ignore[attr-defined]
        dis = await client.post("/api/guilds/4200/player/dislike", json={}, headers=admin)
        assert dis.status == 200
        undo_dis = await client.post(
            "/api/guilds/4200/player/dislike", json={"undo": True}, headers=admin
        )
        assert undo_dis.status == 200
        dlist = await client.get("/api/guilds/4200/autoplay/dislikes", headers=admin)
        assert dlist.status == 200
        ddeny = await client.delete(
            "/api/guilds/4200/autoplay/dislikes?trackKey=k", headers=listener
        )
        assert ddeny.status == 403
        drem = await client.delete("/api/guilds/4200/autoplay/dislikes?trackKey=k", headers=admin)
        assert drem.status == 200
        dclear = await client.request(
            "DELETE",
            "/api/guilds/4200/autoplay/dislikes",
            json={"clearAll": True},
            headers=admin,
        )
        assert dclear.status == 200
        dmissing = await client.request(
            "DELETE", "/api/guilds/4200/autoplay/dislikes", json={}, headers=admin
        )
        assert dmissing.status == 400

        # Filter endpoints (preset & custom).
        player.apply_filter = AsyncMock(return_value=None)  # type: ignore[method-assign]
        pf = await client.post(
            "/api/guilds/4200/player/filter", json={"preset": "bassboost"}, headers=admin
        )
        assert pf.status == 200
        pf_custom = await client.post(
            "/api/guilds/4200/player/filter", json={"bass": 5, "loudnorm": True}, headers=admin
        )
        assert pf_custom.status == 200
    finally:
        await client.close()
        await bot.close()


async def test_api_queue_playlists_favorites_settings_quiz_dj(bot_config: BotConfig) -> None:
    bot, client, sessions, _ = await _make_test_env(bot_config)
    try:
        admin = _admin_headers(sessions)
        listener = _listener_headers(sessions)
        bot.refresh_now_playing_panel = AsyncMock()  # type: ignore[method-assign]
        guild = bot.get_guild(4200)
        assert guild is not None
        channel = _FakeChannel(777)
        channel.send = AsyncMock()  # type: ignore[attr-defined]
        guild.get_channel = lambda cid: channel if cid == 777 else None  # type: ignore[attr-defined]
        player = bot.players.get(4200)
        player.current = _track(1)
        player.state = PlayerState.PLAYING
        player.queue.add_many([_track(2, "Two"), _track(3, "Three")])

        # Queue reorder / jump / ballot / shuffle / reverse / dedupe / undo / bulk / clear / remove.
        player.jump = AsyncMock(return_value=_track(2, "Two"))  # type: ignore[method-assign]
        reordered = await client.post(
            "/api/guilds/4200/queue/reorder",
            json={"fromPos": 1, "toPos": 2},
            headers=admin,
        )
        assert reordered.status == 200
        jumped = await client.post(
            "/api/guilds/4200/queue/jump", json={"position": 1}, headers=admin
        )
        assert jumped.status == 200
        bad_jump = await client.post(
            "/api/guilds/4200/queue/jump", json={"position": 0}, headers=admin
        )
        assert bad_jump.status == 400
        vote = await client.post("/api/guilds/4200/queue/vote", json={"position": 1}, headers=admin)
        assert vote.status == 200
        voter = await client.post(
            "/api/guilds/4200/queue/vote", json={"position": 1}, headers=listener
        )
        assert voter.status == 200
        sh = await client.post(
            "/api/guilds/4200/queue/shuffle", json={"smart": True}, headers=admin
        )
        assert sh.status == 200
        rev = await client.post("/api/guilds/4200/queue/reverse", headers=admin)
        assert rev.status == 200
        ded = await client.post("/api/guilds/4200/queue/dedupe", headers=admin)
        assert ded.status == 200
        und = await client.post("/api/guilds/4200/queue/undo", headers=admin)
        assert und.status == 200
        bulk = await client.post(
            "/api/guilds/4200/queue/bulk",
            json={"action": "move_top", "positions": [1]},
            headers=admin,
        )
        assert bulk.status == 200
        bulk_bad = await client.post(
            "/api/guilds/4200/queue/bulk", json={"action": "x", "positions": [1]}, headers=admin
        )
        assert bulk_bad.status == 400
        bulk_bad2 = await client.post(
            "/api/guilds/4200/queue/bulk", json={"action": "remove", "positions": []}, headers=admin
        )
        assert bulk_bad2.status == 400
        clr = await client.post("/api/guilds/4200/queue/clear", headers=admin)
        assert clr.status == 200
        player.queue.add(_track(4, "Four", requester_id=1002))
        removed_denied = await client.delete("/api/guilds/4200/queue/1", headers=listener)
        assert removed_denied.status == 403
        removed_ok = await client.delete("/api/guilds/4200/queue/1", headers=admin)
        assert removed_ok.status == 200

        # Stats endpoint.
        await bot.history_repo.record_play(
            guild_id=4200,
            user_id=1002,
            track_key="k",
            title="T",
            url="https://example.com/t",
            artist="A",
            duration=100,
            provider="youtube",
        )
        stats = await client.get("/api/guilds/4200/stats?days=7", headers=admin)
        assert stats.status == 200
        sbody = await stats.json()
        assert sbody["period"] == "7"

        # Playlists: create, list, detail, update, add item, reorder, remove item, share, clone, play, delete.
        created = await client.post(
            "/api/guilds/4200/playlists",
            json={"name": "Mix", "visibility": "shared"},
            headers=admin,
        )
        assert created.status == 200
        plist = await client.get("/api/guilds/4200/playlists", headers=admin)
        assert (await plist.json())["playlists"]
        detail = await client.get("/api/guilds/4200/playlists/Mix", headers=admin)
        assert detail.status == 200
        upd = await client.patch(
            "/api/guilds/4200/playlists/Mix",
            json={"newName": "Mix2", "visibility": "private"},
            headers=admin,
        )
        assert upd.status == 200
        add_item = await client.post(
            "/api/guilds/4200/playlists/Mix2/items",
            json={"url": "https://example.com/track", "title": "Track"},
            headers=admin,
        )
        assert add_item.status == 200
        add_from_current = await client.post(
            "/api/guilds/4200/playlists/Mix2/items", json={"fromCurrent": True}, headers=admin
        )
        assert add_from_current.status == 200
        reorder = await client.post(
            "/api/guilds/4200/playlists/Mix2/items/reorder",
            json={"fromPos": 1, "toPos": 2},
            headers=admin,
        )
        assert reorder.status == 200
        rem_item = await client.delete("/api/guilds/4200/playlists/Mix2/items/1", headers=admin)
        assert rem_item.status == 200
        share = await client.post("/api/guilds/4200/playlists/Mix2/share", headers=admin)
        assert share.status == 200
        code = (await share.json())["shareCode"]
        clone = await client.post(
            "/api/guilds/4200/playlists/clone", json={"shareCode": code}, headers=listener
        )
        assert clone.status == 200
        bad_clone = await client.post(
            "/api/guilds/4200/playlists/clone", json={"shareCode": "SZK-NOPE"}, headers=admin
        )
        assert bad_clone.status == 400
        player.enqueue_and_play = AsyncMock(return_value=(True, []))  # type: ignore[method-assign]
        bot._media_resolver = SimpleNamespace(  # type: ignore[assignment]
            ensure_stream_ready=AsyncMock(side_effect=lambda m: m)
        )
        play_pl = await client.post("/api/guilds/4200/playlists/Mix2/play", json={}, headers=admin)
        assert play_pl.status == 200
        delete = await client.delete("/api/guilds/4200/playlists/Mix2", headers=admin)
        assert delete.status == 200
        delete_missing = await client.delete("/api/guilds/4200/playlists/Mix2", headers=admin)
        assert delete_missing.status == 404

        # Favorites.
        await bot.settings_repo.update_settings(4200, max_user_queue_items=0)
        fav_toggle = await client.post(
            "/api/favorites/toggle",
            json={
                "url": "https://example.com/fav",
                "title": "Fav",
                "duration": 120,
                "guildId": "4200",
            },
            headers=admin,
        )
        assert fav_toggle.status == 200
        fav_list = await client.get("/api/favorites", headers=admin)
        assert (await fav_list.json())["favorites"]
        player.queue._items.clear()
        fav_play = await client.post("/api/guilds/4200/favorites/play", json={}, headers=admin)
        assert fav_play.status == 200

        # Filter presets list/save/delete.
        save_preset = await client.post(
            "/api/filter-presets",
            json={"name": "P1", "speed": 1.1, "bass": 2.0},
            headers=admin,
        )
        assert save_preset.status == 200
        del_preset = await client.delete("/api/filter-presets/P1", headers=admin)
        assert del_preset.status == 200
        del_missing = await client.delete("/api/filter-presets/Nope", headers=admin)
        assert del_missing.status == 404

        # Settings GET/PATCH including audit channel and validation errors.
        sget = await client.get("/api/guilds/4200/settings", headers=admin)
        assert sget.status == 200
        patch_ok = await client.patch(
            "/api/guilds/4200/settings",
            json={
                "defaultVolume": 60,
                "maxQueueSize": 100,
                "maxUserQueueItems": 5,
                "inactivityTimeout": 60,
                "voteSkipRatio": 0.6,
                "autoplayDefault": True,
                "autoplayMode": "chill",
                "crossfadeSeconds": 1.5,
                "fairQueue": True,
                "stay24_7": True,
                "loudnorm": True,
                "sponsorblock": True,
                "djOnlyQueue": False,
                "enabledSources": "youtube, radio",
                "disabledSources": "spotify",
                "allowedTextChannelIds": "777,abc",
                "blockedWords": ["one", "TWO"],
                "auditChannelId": "777",
                "soundboardEnabled": True,
                "locale": "de",
                "idleFallbackType": "radio",
                "idleFallbackValue": "lofi",
                "npControls": "default",
                "ttsEnabled": True,
            },
            headers=admin,
        )
        assert patch_ok.status == 200
        pbody = await patch_ok.json()
        assert pbody["settings"]["defaultVolume"] == 60
        assert pbody["settings"]["locale"] == "de"
        bad_locale = await client.patch(
            "/api/guilds/4200/settings", json={"locale": "xx"}, headers=admin
        )
        assert bad_locale.status == 400
        bad_audit = await client.patch(
            "/api/guilds/4200/settings", json={"auditChannelId": "abc"}, headers=admin
        )
        assert bad_audit.status == 400
        bad_audit2 = await client.patch(
            "/api/guilds/4200/settings", json={"auditChannelId": "999"}, headers=admin
        )
        assert bad_audit2.status == 400
        bad_mode = await client.patch(
            "/api/guilds/4200/settings", json={"autoplayMode": "x"}, headers=admin
        )
        assert bad_mode.status == 400
        bad_fb = await client.patch(
            "/api/guilds/4200/settings", json={"idleFallbackType": "x"}, headers=admin
        )
        assert bad_fb.status == 400
        bad_words = await client.patch(
            "/api/guilds/4200/settings", json={"blockedWords": "not-a-list"}, headers=admin
        )
        assert bad_words.status == 400
        no_updates = await client.patch("/api/guilds/4200/settings", json={}, headers=admin)
        assert no_updates.status == 200

        # Quiz GET/start/answer.
        bot.quiz_manager = SimpleNamespace(  # type: ignore[assignment]
            get_snapshot=lambda gid: {"active": False},
            start_background_game=AsyncMock(),
            submit_answer=AsyncMock(
                return_value=SimpleNamespace(
                    correct=True,
                    points_awarded=100,
                    total_points=100,
                    correct_answer="A",
                    is_fastest=True,
                )
            ),
        )
        qget = await client.get("/api/guilds/4200/quiz", headers=admin)
        assert qget.status == 200
        qstart = await client.post("/api/guilds/4200/quiz/start", json={"rounds": 3}, headers=admin)
        assert qstart.status == 200
        qanswer = await client.post(
            "/api/guilds/4200/quiz/answer", json={"optionIndex": 0}, headers=admin
        )
        assert qanswer.status == 200
        qanswer_missing = await client.post("/api/guilds/4200/quiz/answer", json={}, headers=admin)
        assert qanswer_missing.status == 400

        # Smart DJ route.
        bot._media_resolver = SimpleNamespace(  # type: ignore[assignment]
            search_tracks=AsyncMock(return_value=[_track(5, "DJ Track").metadata]),
            ensure_stream_ready=AsyncMock(side_effect=lambda m: m),
        )
        from szeckbot.providers.smart_dj import SmartDJPlan

        plan = SmartDJPlan(
            prompt="chill",
            search_queries=("q",),
            suggested_filter="bassboost",
            mood_label="Mood",
            energy_level="medium",
            era_hint=None,
            used_llm=False,
        )
        sessions.rate_limiter.buckets.clear()
        with patch("szeckbot.web.routes.plan_smart_dj", new=AsyncMock(return_value=plan)):
            dj = await client.post(
                "/api/guilds/4200/dj",
                json={"prompt": "chill", "applyFilter": True},
                headers=admin,
            )
        assert dj.status == 200
        dj_missing = await client.post("/api/guilds/4200/dj", json={}, headers=admin)
        assert dj_missing.status == 400
    finally:
        await client.close()
        await bot.close()
