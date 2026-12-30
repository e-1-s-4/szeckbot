"""Settings, personal filter preset, and Music Quiz API routes."""

from __future__ import annotations

import json
import re
from typing import TYPE_CHECKING, Any

from aiohttp import web

from szeckbot.audio.filters import (
    clamp_extended_values,
    clamp_filter_values,
    finite_float,
    normalize_eq_bands,
)
from szeckbot.security.moderation import (
    log_audit_event,
    parse_allowed_channel_ids,
    parse_blocked_words,
)
from szeckbot.security.ssrf import SSRFError, validate_http_url_async
from szeckbot.web.auth import WebSession, authorize_guild_member_async
from szeckbot.web.route_helpers import (
    _json_body,
    _parse_int_param,
    _safe_float,
    _safe_int,
)

if TYPE_CHECKING:
    pass


class SettingsQuizRoutesMixin:
    """Mixin implementing settings, filter preset, and quiz endpoints for ApiRouter."""

    bot: Any
    ws_hub: Any

    if TYPE_CHECKING:

        def _require_session(
            self, request: web.Request, *, mutation: bool = False
        ) -> WebSession: ...

    async def filter_presets_list(self, request: web.Request) -> web.Response:
        sess = self._require_session(request)
        presets = await self.bot.filter_repo.list_presets(sess.user_id)
        out: list[dict[str, Any]] = []
        for p in presets:
            extra: dict[str, Any] = {}
            try:
                parsed = json.loads(p.extra_json or "{}")
                if isinstance(parsed, dict):
                    extra = parsed
            except json.JSONDecodeError:
                extra = {}
            out.append(
                {
                    "name": p.name,
                    "key": p.filter_key,
                    "speed": p.speed,
                    "pitch": p.pitch,
                    "bass": p.bass,
                    "treble": p.treble,
                    "loudnorm": p.loudnorm,
                    "compressor": bool(extra.get("compressor", False)),
                    "stereoWidth": finite_float(extra.get("stereo_width"), 1.0),
                    "mono": bool(extra.get("mono", False)),
                    "vocalBoost": bool(extra.get("vocal_boost", False)),
                    "reverb": finite_float(extra.get("reverb"), 0.0),
                    "echo": bool(extra.get("echo", False)),
                    "eqBands": list(normalize_eq_bands(extra.get("eq_bands"))),
                }
            )
        return web.json_response({"presets": out})

    async def filter_presets_save(self, request: web.Request) -> web.Response:
        sess = self._require_session(request, mutation=True)
        body = await _json_body(request)
        name = str(body.get("name") or "").strip()[:50]
        s, p, b, t = clamp_filter_values(
            speed=_safe_float(body.get("speed"), "speed", default=1.0),
            pitch=_safe_float(body.get("pitch"), "pitch", default=1.0),
            bass=_safe_float(body.get("bass"), "bass", default=0.0),
            treble=_safe_float(body.get("treble"), "treble", default=0.0),
        )
        sw, rev = clamp_extended_values(
            stereo_width=_safe_float(body.get("stereoWidth"), "stereoWidth", default=1.0),
            reverb=_safe_float(body.get("reverb"), "reverb", default=0.0),
        )
        eq = normalize_eq_bands(
            body.get("eqBands") if isinstance(body.get("eqBands"), list) else None
        )
        extra = json.dumps(
            {
                "compressor": bool(body.get("compressor", False)),
                "stereo_width": sw,
                "mono": bool(body.get("mono", False)),
                "vocal_boost": bool(body.get("vocalBoost", False)),
                "reverb": rev,
                "echo": bool(body.get("echo", False)),
                "eq_bands": list(eq),
            }
        )
        try:
            saved = await self.bot.filter_repo.save_preset(
                user_id=sess.user_id,
                name=name,
                filter_key=str(body.get("key") or "custom")[:32],
                speed=s,
                pitch=p,
                bass=b,
                treble=t,
                loudnorm=bool(body.get("loudnorm", False)),
                extra_json=extra,
            )
            return web.json_response({"ok": True, "name": saved.name})
        except ValueError as exc:
            return web.json_response({"error": str(exc)}, status=400)

    async def filter_presets_delete(self, request: web.Request) -> web.Response:
        sess = self._require_session(request, mutation=True)
        name = request.match_info["name"]
        deleted = await self.bot.filter_repo.delete_preset(sess.user_id, name)
        if not deleted:
            return web.json_response({"error": "Preset not found."}, status=404)
        return web.json_response({"ok": True})

    async def settings_get(self, request: web.Request) -> web.Response:
        sess = self._require_session(request)
        gid = _parse_int_param(request.match_info["guild_id"], "guild_id")
        try:
            settings = await self.bot.settings_repo.get_settings(gid)
            _, member, role, _ = await authorize_guild_member_async(
                self.bot, sess, gid, settings=settings
            )
        except PermissionError as exc:
            raise web.HTTPForbidden(
                text=json.dumps({"error": str(exc)}), content_type="application/json"
            ) from exc
        except LookupError as exc:
            raise web.HTTPNotFound(
                text=json.dumps({"error": str(exc)}), content_type="application/json"
            ) from exc

        return web.json_response(
            {
                "role": role,
                "canEdit": member.guild_permissions.administrator
                or member.guild_permissions.manage_guild,
                "settings": {
                    "defaultVolume": settings.default_volume,
                    "maxQueueSize": settings.max_queue_size,
                    "maxUserQueueItems": settings.max_user_queue_items,
                    "inactivityTimeout": settings.inactivity_timeout,
                    "voteSkipRatio": settings.vote_skip_ratio,
                    "autoplayDefault": settings.autoplay_default,
                    "autoplayMode": settings.autoplay_mode,
                    "crossfadeSeconds": settings.crossfade_seconds,
                    "fairQueue": settings.fair_queue,
                    "stay24_7": settings.stay_24_7,
                    "loudnorm": settings.loudnorm,
                    "sponsorblock": settings.sponsorblock,
                    "djOnlyQueue": settings.dj_only_queue,
                    "enabledSources": settings.enabled_sources,
                    "disabledSources": settings.disabled_sources,
                    "allowedTextChannelIds": settings.allowed_text_channel_ids,
                    "blockedWords": parse_blocked_words(settings.blocked_words_json),
                    "auditChannelId": (
                        str(settings.audit_channel_id) if settings.audit_channel_id else None
                    ),
                    "soundboardEnabled": settings.soundboard_enabled,
                    "locale": settings.locale,
                    "idleFallbackType": getattr(settings, "idle_fallback_type", ""),
                    "idleFallbackValue": getattr(settings, "idle_fallback_value", ""),
                    "npControls": getattr(settings, "np_controls", ""),
                    "ttsEnabled": bool(getattr(settings, "tts_enabled", False)),
                    "weeklyRecapChannelId": (
                        str(settings.weekly_recap_channel_id)
                        if settings.weekly_recap_channel_id
                        else None
                    ),
                },
            }
        )

    async def settings_patch(self, request: web.Request) -> web.Response:
        sess = self._require_session(request, mutation=True)
        gid = _parse_int_param(request.match_info["guild_id"], "guild_id")
        body = await _json_body(request)
        try:
            settings = await self.bot.settings_repo.get_settings(gid)
            guild, member, _, _ = await authorize_guild_member_async(
                self.bot, sess, gid, settings=settings
            )
        except PermissionError as exc:
            raise web.HTTPForbidden(
                text=json.dumps({"error": str(exc)}), content_type="application/json"
            ) from exc
        except LookupError as exc:
            raise web.HTTPNotFound(
                text=json.dumps({"error": str(exc)}), content_type="application/json"
            ) from exc

        if not (member.guild_permissions.administrator or member.guild_permissions.manage_guild):
            return web.json_response(
                {"error": "Manage Server or Administrator permission required to edit settings."},
                status=403,
            )

        updates: dict[str, Any] = {}
        if "defaultVolume" in body:
            updates["default_volume"] = max(
                0, min(200, _safe_int(body["defaultVolume"], "defaultVolume"))
            )
        if "maxQueueSize" in body:
            updates["max_queue_size"] = max(
                10, min(2000, _safe_int(body["maxQueueSize"], "maxQueueSize"))
            )
        if "maxUserQueueItems" in body:
            updates["max_user_queue_items"] = max(
                0, min(200, _safe_int(body["maxUserQueueItems"], "maxUserQueueItems"))
            )
        if "inactivityTimeout" in body:
            updates["inactivity_timeout"] = max(
                30, min(3600, _safe_int(body["inactivityTimeout"], "inactivityTimeout"))
            )
        if "voteSkipRatio" in body:
            updates["vote_skip_ratio"] = max(
                0.1, min(1.0, _safe_float(body["voteSkipRatio"], "voteSkipRatio"))
            )
        if "autoplayDefault" in body:
            updates["autoplay_default"] = bool(body["autoplayDefault"])
        if "autoplayMode" in body:
            raw_mode = str(body["autoplayMode"] or "").strip().lower()
            if raw_mode not in {"balanced", "discovery", "artist", "chill"}:
                return web.json_response(
                    {"error": "autoplayMode must be one of: balanced, discovery, artist, chill."},
                    status=400,
                )
            updates["autoplay_mode"] = raw_mode
        if "crossfadeSeconds" in body:
            updates["crossfade_seconds"] = round(
                max(0.0, min(5.0, _safe_float(body["crossfadeSeconds"], "crossfadeSeconds"))), 1
            )
        if "fairQueue" in body:
            updates["fair_queue"] = bool(body["fairQueue"])
        if "stay24_7" in body:
            updates["stay_24_7"] = bool(body["stay24_7"])
        if "loudnorm" in body:
            updates["loudnorm"] = bool(body["loudnorm"])
        if "sponsorblock" in body:
            updates["sponsorblock"] = bool(body["sponsorblock"])
        if "djOnlyQueue" in body:
            updates["dj_only_queue"] = bool(body["djOnlyQueue"])
        if "enabledSources" in body:
            tokens = [
                re.sub(r"[^a-z0-9_-]", "", part.strip().lower())
                for part in str(body["enabledSources"] or "").split(",")
            ]
            updates["enabled_sources"] = ",".join(dict.fromkeys(t for t in tokens if t))[:250]
        if "disabledSources" in body:
            tokens_d = [
                re.sub(r"[^a-z0-9_-]", "", part.strip().lower())
                for part in str(body["disabledSources"] or "").split(",")
            ]
            updates["disabled_sources"] = ",".join(dict.fromkeys(t for t in tokens_d if t))[:250]
        if "allowedTextChannelIds" in body:
            parsed_chans = parse_allowed_channel_ids(str(body["allowedTextChannelIds"] or ""))
            updates["allowed_text_channel_ids"] = ",".join(str(cid) for cid in sorted(parsed_chans))
        if "blockedWords" in body:
            if not isinstance(body["blockedWords"], list):
                return web.json_response(
                    {"error": "blockedWords must be a JSON array of strings."}, status=400
                )
            clean_words = parse_blocked_words(json.dumps(body["blockedWords"]))
            updates["blocked_words_json"] = json.dumps(clean_words)
        if "auditChannelId" in body:
            raw_audit = str(body["auditChannelId"] or "").strip()
            if not raw_audit:
                updates["audit_channel_id"] = None
            elif not raw_audit.isdigit():
                return web.json_response(
                    {"error": "auditChannelId must be a valid numeric channel ID."}, status=400
                )
            else:
                from szeckbot.audio.persistence import is_accessible_guild_channel

                audit_cid = int(raw_audit)
                audit_channel = guild.get_channel(audit_cid)
                if (
                    audit_channel is None
                    or not hasattr(audit_channel, "send")
                    or not is_accessible_guild_channel(audit_channel, getattr(guild, "me", None))
                ):
                    return web.json_response(
                        {"error": "Audit channel does not exist or is inaccessible to Szeckbot."},
                        status=400,
                    )
                updates["audit_channel_id"] = audit_cid
        if "weeklyRecapChannelId" in body:
            raw_recap = str(body["weeklyRecapChannelId"] or "").strip()
            if not raw_recap:
                updates["weekly_recap_channel_id"] = None
            elif not raw_recap.isdigit():
                return web.json_response(
                    {"error": "weeklyRecapChannelId must be a valid numeric channel ID."},
                    status=400,
                )
            else:
                from szeckbot.audio.persistence import is_accessible_guild_channel

                recap_cid = int(raw_recap)
                recap_channel = guild.get_channel(recap_cid)
                if (
                    recap_channel is None
                    or not hasattr(recap_channel, "send")
                    or not is_accessible_guild_channel(recap_channel, getattr(guild, "me", None))
                ):
                    return web.json_response(
                        {
                            "error": "Weekly recap channel does not exist or is inaccessible to Szeckbot."
                        },
                        status=400,
                    )
                updates["weekly_recap_channel_id"] = recap_cid
        if "soundboardEnabled" in body:
            updates["soundboard_enabled"] = bool(body["soundboardEnabled"])
        if "locale" in body:
            raw_locale = str(body["locale"] or "").strip()
            if raw_locale not in {"en", "de", "es", "fr", "pt-BR", "tr", "ja", "ru"}:
                return web.json_response(
                    {"error": "locale must be one of: en, de, es, fr, pt-BR, tr, ja, ru."},
                    status=400,
                )
            updates["locale"] = raw_locale
        if "idleFallbackType" in body:
            fb_type = str(body["idleFallbackType"] or "").strip().lower()
            if fb_type in {"", "off", "none"}:
                updates["idle_fallback_type"] = "none"
                updates["idle_fallback_value"] = ""
            elif fb_type in {"radio", "playlist"}:
                updates["idle_fallback_type"] = fb_type
            else:
                return web.json_response(
                    {"error": "idleFallbackType must be one of: none, radio, playlist."},
                    status=400,
                )
        effective_fb_type = updates.get("idle_fallback_type", settings.idle_fallback_type)
        if effective_fb_type == "none":
            if "idleFallbackType" in body:
                updates["idle_fallback_value"] = ""
        elif "idleFallbackValue" in body:
            updates["idle_fallback_value"] = str(body["idleFallbackValue"] or "").strip()[:160]
        if effective_fb_type in {"radio", "playlist"}:
            effective_fb_value = str(
                updates.get("idle_fallback_value", settings.idle_fallback_value) or ""
            ).strip()
            if not effective_fb_value:
                return web.json_response(
                    {
                        "error": "idleFallbackValue is required when idle fallback is radio or playlist."
                    },
                    status=400,
                )
            if effective_fb_type == "radio" and "://" in effective_fb_value:
                try:
                    await validate_http_url_async(effective_fb_value)
                except SSRFError as exc:
                    return web.json_response(
                        {"error": f"Invalid radio idle fallback URL: {exc}"},
                        status=400,
                    )
        if "npControls" in body:
            raw_controls = str(body["npControls"] or "").strip()
            if not raw_controls or raw_controls.lower() in {"default", "reset", "all"}:
                updates["np_controls"] = ""
            else:
                from szeckbot.ui.views import parse_np_controls

                updates["np_controls"] = ",".join(parse_np_controls(raw_controls))
        if "ttsEnabled" in body:
            updates["tts_enabled"] = bool(body["ttsEnabled"])

        if updates:
            await self.bot.settings_repo.update_settings(gid, **updates)
            await self.bot.refresh_now_playing_panel(gid)
            await log_audit_event(
                self.bot,
                gid,
                "Web Settings Updated",
                f"Updated fields: {', '.join(sorted(updates.keys()))}",
                actor_id=member.id,
            )
        broadcast_indexes = {0}
        orchestrator = getattr(self.bot, "orchestrator", None)
        status_list_fn = getattr(orchestrator, "status_list", None) if orchestrator else None
        if callable(status_list_fn):
            for st in status_list_fn(guild_id=gid):
                raw_idx = getattr(st, "bot_index", None)
                if isinstance(raw_idx, int) and not isinstance(raw_idx, bool) and raw_idx >= 0:
                    broadcast_indexes.add(raw_idx)
        for idx in sorted(broadcast_indexes):
            await self.ws_hub.broadcast_state(gid, bot_index=idx)
        return await self.settings_get(request)

    async def quiz_get(self, request: web.Request) -> web.Response:
        sess = self._require_session(request)
        gid = _parse_int_param(request.match_info["guild_id"], "guild_id")
        try:
            settings = await self.bot.settings_repo.get_settings(gid)
            guild, _, _, _ = await authorize_guild_member_async(
                self.bot, sess, gid, settings=settings
            )
        except PermissionError as exc:
            raise web.HTTPForbidden(
                text=json.dumps({"error": str(exc)}), content_type="application/json"
            ) from exc
        except LookupError as exc:
            raise web.HTTPNotFound(
                text=json.dumps({"error": str(exc)}), content_type="application/json"
            ) from exc

        rows = await self.bot.quiz_repo.get_leaderboard(gid, limit=10)
        leaderboard: list[dict[str, Any]] = []
        for idx, row in enumerate(rows, start=1):
            m_obj = guild.get_member(row.user_id)
            display_name = (
                getattr(m_obj, "display_name", None) or f"Listener #{str(row.user_id)[-4:]}"
            )
            leaderboard.append(
                {
                    "rank": idx,
                    "userId": str(row.user_id),
                    "name": display_name,
                    "points": row.points,
                    "wins": row.wins,
                    "gamesPlayed": row.games_played,
                }
            )
        return web.json_response(
            {
                "quiz": self.bot.quiz_manager.get_snapshot(gid),
                "leaderboard": leaderboard,
            }
        )

    async def quiz_start(self, request: web.Request) -> web.Response:
        sess = self._require_session(request, mutation=True)
        gid = _parse_int_param(request.match_info["guild_id"], "guild_id")
        body = await _json_body(request)
        try:
            settings = await self.bot.settings_repo.get_settings(gid)
            _, member, _, _ = await authorize_guild_member_async(
                self.bot, sess, gid, settings=settings
            )
        except PermissionError as exc:
            raise web.HTTPForbidden(
                text=json.dumps({"error": str(exc)}), content_type="application/json"
            ) from exc
        except LookupError as exc:
            raise web.HTTPNotFound(
                text=json.dumps({"error": str(exc)}), content_type="application/json"
            ) from exc

        rounds = max(1, min(10, _safe_int(body.get("rounds"), "rounds", default=5)))
        try:
            await self.bot.quiz_manager.start_background_game(
                gid,
                member.id,
                rounds=rounds,
            )
        except RuntimeError as exc:
            return web.json_response({"error": str(exc)}, status=409)

        return web.json_response(
            {
                "ok": True,
                "quiz": self.bot.quiz_manager.get_snapshot(gid),
            }
        )

    async def quiz_answer(self, request: web.Request) -> web.Response:
        sess = self._require_session(request, mutation=True)
        gid = _parse_int_param(request.match_info["guild_id"], "guild_id")
        body = await _json_body(request)
        try:
            settings = await self.bot.settings_repo.get_settings(gid)
            _, member, _, _ = await authorize_guild_member_async(
                self.bot, sess, gid, settings=settings
            )
        except PermissionError as exc:
            raise web.HTTPForbidden(
                text=json.dumps({"error": str(exc)}), content_type="application/json"
            ) from exc
        except LookupError as exc:
            raise web.HTTPNotFound(
                text=json.dumps({"error": str(exc)}), content_type="application/json"
            ) from exc

        if "optionIndex" in body:
            raw_idx = body.get("optionIndex")
        elif "option_index" in body:
            raw_idx = body.get("option_index")
        else:
            raise web.HTTPBadRequest(
                text=json.dumps({"error": "Missing optionIndex."}),
                content_type="application/json",
            )
        opt_idx = _safe_int(raw_idx, "optionIndex")
        try:
            result = await self.bot.quiz_manager.submit_answer(
                gid,
                member.id,
                member.display_name,
                opt_idx,
            )
        except LookupError as exc:
            return web.json_response({"error": str(exc)}, status=404)
        except ValueError as exc:
            return web.json_response({"error": str(exc)}, status=400)

        return web.json_response(
            {
                "ok": True,
                "correct": result.correct,
                "pointsAwarded": result.points_awarded,
                "totalPoints": result.total_points,
                "correctAnswer": result.correct_answer,
                "isFastest": result.is_fastest,
                "quiz": self.bot.quiz_manager.get_snapshot(gid),
            }
        )
