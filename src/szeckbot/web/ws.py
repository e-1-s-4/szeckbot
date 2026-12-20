"""Live WebSocket state hub and single-source player state serializer."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

import aiohttp
import discord
from aiohttp import web

from szeckbot.providers.models import TrackMetadata
from szeckbot.utils.permissions import (
    can_control_track,
    compute_vote_skip_threshold,
)
from szeckbot.web.auth import (
    SESSION_COOKIE_NAME,
    SessionManager,
    WebSession,
    authorize_guild_member_async,
    resolve_member_role,
)

if TYPE_CHECKING:
    from szeckbot.audio.player import GuildPlayer
    from szeckbot.bot import Szeckbot

logger = logging.getLogger(__name__)

# Strict legal/policy allowlist for synced browser <audio> playback inside the Activity.
BROWSER_PLAYABLE_PROVIDERS = frozenset({"radio", "direct", "attachment"})
MAX_TOTAL_SUBSCRIBERS = 500
MAX_SUBS_PER_USER = 10
_WS_SEND_TIMEOUT_SECONDS = 3.0


def is_browser_playable(meta: TrackMetadata) -> bool:
    return meta.provider.strip().lower() in BROWSER_PLAYABLE_PROVIDERS


def serialize_track(meta: TrackMetadata) -> dict[str, Any]:
    playable = is_browser_playable(meta)
    return {
        "trackId": meta.track_id,
        "title": meta.title,
        "artist": meta.artist,
        "webpageUrl": meta.webpage_url,
        "playQuery": meta.search_query or meta.webpage_url,
        "provider": meta.provider,
        "duration": meta.duration,
        "thumbnailUrl": meta.thumbnail_url,
        "isLive": meta.is_live,
        "browserPlayable": playable,
        "listenAlongNote": (
            "Open audio stream available for synced Activity listen-along."
            if playable
            else "Discord Voice only — browser listen-along disabled for third-party/yt-dlp sources."
        ),
        "chapters": [
            {"title": c.title, "startTime": c.start_time, "endTime": c.end_time}
            for c in meta.chapters[:40]
        ],
    }


async def _serialize_base_guild_state(
    bot: Szeckbot,
    guild_id: int,
    *,
    bot_index: int = 0,
) -> tuple[dict[str, Any], GuildPlayer, Any]:
    """Build shared guild playback snapshot once before applying per-member permission overlays."""
    player: GuildPlayer = bot.players.get(guild_id, bot_index=bot_index)
    settings = await bot.settings_repo.get_settings(guild_id)
    vc = player.get_voice_client()
    vc_chan = getattr(vc, "channel", None) if vc is not None else None

    members_list: list[dict[str, Any]] = []
    if vc_chan is not None:
        for m in getattr(vc_chan, "members", []):
            if getattr(m, "bot", False):
                continue
            avatar_obj = getattr(m, "display_avatar", None)
            members_list.append(
                {
                    "id": str(m.id),
                    "name": getattr(m, "display_name", str(m.id)),
                    "avatarUrl": str(avatar_obj.url) if avatar_obj is not None else None,
                    "deaf": bool(
                        getattr(m, "voice", None)
                        and (
                            getattr(m.voice, "deaf", False) or getattr(m.voice, "self_deaf", False)
                        )
                    ),
                }
            )

    threshold = compute_vote_skip_threshold(vc_chan, settings.vote_skip_ratio)
    fp = player.filter_profile
    current_payload: dict[str, Any] | None = None
    if player.current is not None:
        cur = player.current
        t_dict = serialize_track(cur.metadata)
        t_dict["requesterId"] = str(cur.requester_id)
        t_dict["requesterName"] = cur.requester_name
        current_payload = t_dict

    queue_payload = [
        {
            "position": idx,
            "trackId": qt.metadata.track_id,
            "title": qt.metadata.title,
            "artist": qt.metadata.artist,
            "webpageUrl": qt.metadata.webpage_url,
            "provider": qt.metadata.provider,
            "duration": qt.metadata.duration,
            "thumbnailUrl": qt.metadata.thumbnail_url,
            "requesterId": str(qt.requester_id),
            "requesterName": qt.requester_name,
            "browserPlayable": is_browser_playable(qt.metadata),
        }
        for idx, qt in enumerate(player.queue.items, start=1)
    ]

    orchestra = [
        {
            "botIndex": st.bot_index,
            "role": st.role,
            "name": st.name,
            "status": st.status,
            "ready": st.ready,
            "voiceChannelId": str(st.voice_channel_id) if st.voice_channel_id else None,
            "activePlayers": st.active_players,
        }
        for st in bot.orchestrator.status_list(guild_id=guild_id)
    ]

    base_state = {
        "guildId": str(guild_id),
        "botIndex": bot_index,
        "state": player.state.value,
        "audioBackend": getattr(bot.config, "audio_backend", "ffmpeg"),
        "activeBackend": getattr(player, "active_backend", "ffmpeg"),
        "volume": player.volume,
        "loopMode": player.loop_mode.value,
        "autoplay": player.autoplay,
        "autoplayMode": settings.autoplay_mode,
        "crossfadeSeconds": settings.crossfade_seconds,
        "positionSeconds": round(player.playback_position(), 3),
        "serverTimeMs": int(time.time() * 1000),
        "current": current_payload,
        "queue": queue_payload,
        "queueLength": len(queue_payload),
        "filterProfile": {
            "key": fp.key,
            "label": fp.label,
            "speed": fp.speed,
            "pitch": fp.pitch,
            "bass": fp.bass,
            "treble": fp.treble,
            "loudnorm": fp.loudnorm,
            "compressor": fp.compressor,
            "stereoWidth": fp.stereo_width,
            "mono": fp.mono,
            "vocalBoost": fp.vocal_boost,
            "reverb": fp.reverb,
            "echo": fp.echo,
            "eqBands": list(fp.eq_bands),
        },
        "voteSkips": {
            "count": len(player.vote_skips),
            "threshold": threshold,
            "userVoted": False,
        },
        "voiceChannel": (
            {
                "id": str(vc_chan.id),
                "name": getattr(vc_chan, "name", "Voice Channel"),
                "members": members_list,
            }
            if vc_chan is not None
            else None
        ),
        "orchestra": orchestra,
    }
    return base_state, player, settings


def _apply_member_overlay(
    base_state: dict[str, Any],
    player: GuildPlayer,
    settings: Any,
    member: discord.Member | None,
) -> dict[str, Any]:
    role = resolve_member_role(member, settings) if member is not None else "listener"
    can_ctrl = can_control_track(member, player, settings) if member is not None else False
    user_voted = bool(member is not None and member.id in player.vote_skips)
    out = dict(base_state)
    out["voteSkips"] = {**base_state["voteSkips"], "userVoted": user_voted}
    out["permissions"] = {
        "role": role,
        "canControl": can_ctrl,
        "isDj": role in {"dj", "admin"},
        "isAdmin": role == "admin",
    }
    return out


async def serialize_player_state(
    bot: Szeckbot,
    guild_id: int,
    *,
    bot_index: int = 0,
    member: discord.Member | None = None,
) -> dict[str, Any]:
    """Serialize live GuildPlayer state + permissions for Web/Activity clients."""
    base_state, player, settings = await _serialize_base_guild_state(
        bot, guild_id, bot_index=bot_index
    )
    return _apply_member_overlay(base_state, player, settings, member)


@dataclass(slots=True)
class _Subscriber:
    ws: web.WebSocketResponse
    session: WebSession
    guild_id: int | None = None
    bot_index: int = 0


@dataclass(slots=True)
class WebSocketHub:
    """Real-time fan-out hub for Web Dashboard & Discord Activity sockets."""

    bot: Szeckbot
    sessions: SessionManager
    _subscribers: list[_Subscriber] = field(default_factory=list)
    _lock: asyncio.Lock = field(default_factory=asyncio.Lock)

    async def handle_ws(self, request: web.Request) -> web.StreamResponse:
        ws = web.WebSocketResponse(heartbeat=25.0, max_msg_size=65536)
        await ws.prepare(request)

        token = request.query.get("token") or request.cookies.get(SESSION_COOKIE_NAME)
        if not token:
            auth_hdr = request.headers.get("Authorization", "")
            if auth_hdr.lower().startswith("bearer "):
                token = auth_hdr[7:].strip()

        session = self.sessions.get_session_from_token(token)
        if session is None:
            await ws.send_json({"type": "error", "error": "unauthorized"})
            await ws.close(code=4401, message=b"Unauthorized")
            return ws

        sub = _Subscriber(ws=ws, session=session)
        async with self._lock:
            user_count = sum(1 for s in self._subscribers if s.session.user_id == session.user_id)
            if len(self._subscribers) >= MAX_TOTAL_SUBSCRIBERS or user_count >= MAX_SUBS_PER_USER:
                await ws.send_json({"type": "error", "error": "too_many_connections"})
                await ws.close(code=4429, message=b"Too many connections")
                return ws
            self._subscribers.append(sub)

        try:
            # Optional initial guild/bot subscription from query string.
            raw_gid = request.query.get("guild_id")
            if raw_gid and raw_gid.isdigit():
                raw_bidx = request.query.get("bot_index", "0")
                bidx = int(raw_bidx) if raw_bidx.isdigit() else 0
                await self._try_subscribe(sub, int(raw_gid), bidx)

            async for msg in ws:
                if msg.type != aiohttp.WSMsgType.TEXT:
                    continue
                try:
                    payload = msg.json()
                except Exception as exc:
                    logger.debug("Ignoring malformed WebSocket payload: %s", exc)
                    continue
                if not isinstance(payload, dict):
                    continue
                mtype = payload.get("type")
                if mtype == "ping":
                    await ws.send_json({"type": "pong", "serverTimeMs": int(time.time() * 1000)})
                elif mtype == "subscribe":
                    gid_str = str(payload.get("guildId") or payload.get("guild_id") or "")
                    if not gid_str.isdigit():
                        continue
                    gid = int(gid_str)
                    bidx_raw = payload.get("botIndex", payload.get("bot_index", 0))
                    if isinstance(bidx_raw, int):
                        bidx = bidx_raw
                    elif isinstance(bidx_raw, str) and bidx_raw.isdigit():
                        bidx = int(bidx_raw)
                    else:
                        bidx = 0
                    await self._try_subscribe(sub, gid, bidx)
                elif mtype == "reaction" and sub.guild_id is not None:
                    allowed, _ = self.sessions.rate_limiter.check(
                        f"ws_react:{sub.session.user_id}:{sub.guild_id}",
                        limit=6,
                        window_seconds=5.0,
                    )
                    if not allowed:
                        continue
                    emoji = str(payload.get("emoji") or "").strip()[:8]
                    if emoji:
                        await self.broadcast_guild_event(
                            sub.guild_id,
                            {
                                "type": "reaction",
                                "guildId": str(sub.guild_id),
                                "botIndex": sub.bot_index,
                                "userId": str(sub.session.user_id),
                                "username": sub.session.username,
                                "user": sub.session.username,
                                "emoji": emoji,
                            },
                            bot_index=sub.bot_index,
                        )
        except Exception as exc:
            logger.debug("WebSocket closed with exception: %s", exc)
        finally:
            async with self._lock:
                with contextlib.suppress(ValueError):
                    self._subscribers.remove(sub)
        return ws

    async def _try_subscribe(self, sub: _Subscriber, guild_id: int, bot_index: int) -> None:
        if sub.ws.closed:
            return
        safe_bidx = max(0, min(9, int(bot_index)))
        try:
            settings = await self.bot.settings_repo.get_settings(guild_id)
            _, member, _, _ = await authorize_guild_member_async(
                self.bot, sub.session, guild_id, settings=settings
            )
        except (PermissionError, LookupError) as exc:
            with contextlib.suppress(Exception):
                await sub.ws.send_json({"type": "error", "error": str(exc)})
            return

        sub.guild_id = guild_id
        sub.bot_index = safe_bidx
        state = await serialize_player_state(
            self.bot, sub.guild_id, bot_index=sub.bot_index, member=member
        )
        with contextlib.suppress(Exception):
            await sub.ws.send_json({"type": "state_update", "data": state})

    async def _push_state_to_sub(
        self,
        sub: _Subscriber,
        *,
        base_snapshot: tuple[dict[str, Any], GuildPlayer, Any] | None = None,
    ) -> None:
        if sub.guild_id is None or sub.ws.closed:
            return
        try:
            if base_snapshot is not None:
                base_state, player, settings = base_snapshot
            else:
                base_state, player, settings = await _serialize_base_guild_state(
                    self.bot, sub.guild_id, bot_index=sub.bot_index
                )
            _, member, _, _ = await authorize_guild_member_async(
                self.bot, sub.session, sub.guild_id, settings=settings
            )
        except (PermissionError, LookupError) as exc:
            sub.guild_id = None
            with contextlib.suppress(Exception):
                await sub.ws.send_json({"type": "error", "error": str(exc)})
            return

        state = _apply_member_overlay(base_state, player, settings, member)
        with contextlib.suppress(Exception):
            await asyncio.wait_for(
                sub.ws.send_json({"type": "state_update", "data": state}),
                timeout=_WS_SEND_TIMEOUT_SECONDS,
            )

    async def broadcast_state(self, guild_id: int, *, bot_index: int = 0) -> None:
        async with self._lock:
            targets = [
                s
                for s in self._subscribers
                if s.guild_id == guild_id and s.bot_index == bot_index and not s.ws.closed
            ]
        if targets:
            base_snapshot = await _serialize_base_guild_state(
                self.bot, guild_id, bot_index=bot_index
            )
            await asyncio.gather(
                *(self._push_state_to_sub(sub, base_snapshot=base_snapshot) for sub in targets),
                return_exceptions=True,
            )

    async def _send_event_to_sub(self, sub: _Subscriber, event: dict[str, Any]) -> None:
        if sub.ws.closed:
            return
        with contextlib.suppress(Exception):
            await asyncio.wait_for(sub.ws.send_json(event), timeout=_WS_SEND_TIMEOUT_SECONDS)

    async def broadcast_guild_event(
        self, guild_id: int, event: dict[str, Any], *, bot_index: int | None = None
    ) -> None:
        async with self._lock:
            targets = [
                s
                for s in self._subscribers
                if s.guild_id == guild_id
                and (bot_index is None or s.bot_index == bot_index)
                and not s.ws.closed
            ]
        if targets:
            await asyncio.gather(
                *(self._send_event_to_sub(sub, event) for sub in targets),
                return_exceptions=True,
            )

    async def close_all(self) -> None:
        async with self._lock:
            subs = list(self._subscribers)
            self._subscribers.clear()
        for sub in subs:
            if not sub.ws.closed:
                with contextlib.suppress(Exception):
                    await sub.ws.close(code=1001, message=b"Server shutting down")
