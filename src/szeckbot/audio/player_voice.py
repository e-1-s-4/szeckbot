"""Voice diagnostics, encoder tuning, and DAVE readiness helpers for GuildPlayer."""

from __future__ import annotations

import asyncio
import contextlib
import inspect
import logging
import time
from collections.abc import Callable
from typing import TYPE_CHECKING, Any, cast

import discord

from szeckbot.audio.state import PlayerState

logger = logging.getLogger("szeckbot.audio.player")


def classify_voice_handshake_failure(exc: BaseException | str) -> tuple[str, str]:
    """Classify a voice connect/handshake error without leaking tokens or session IDs.

    Returns ``(stage, hint)`` where ``stage`` is one of ``OpeningWs``,
    ``UdpHandshaking``, ``DaveE2EE``, ``ChannelObfuscated``, or ``Unknown``.
    """
    msg = str(exc).lower()
    if any(k in msg for k in ("4017", "dave", "mls", "encrypt", "davey")):
        return (
            "DaveE2EE",
            "DAVE E2EE negotiation failed. Verify `davey>=0.1.7,<0.2` (or patched `discord.py`) via `szeckbot --check`.",
        )
    if any(k in msg for k in ("403", "forbidden", "missing access", "view_channel", "obfuscat")):
        return (
            "ChannelObfuscated",
            "Bot lacks VIEW_CHANNEL, CONNECT, or SPEAK in that voice channel (Discord Nov-16 channel obfuscation).",
        )
    if any(k in msg for k in ("ws", "websocket", "handshake", "1006", "4006", "4014")):
        return (
            "OpeningWs",
            "Outbound TCP/TLS voice WebSocket handshake failed or timed out. Verify DNS and outbound HTTPS/WSS access.",
        )
    if any(k in msg for k in ("udp", "ip discovery", "holepunch", "stun", "nat", "socket")):
        return (
            "UdpHandshaking",
            "Outbound UDP voice handshake failed. Allow outbound UDP 50000-65535 (or check container NAT/firewall).",
        )
    if any(k in msg for k in ("timeout", "timed out")):
        return (
            "OpeningWs",
            "Voice connection timed out during handshake. Verify DNS, outbound WSS, and UDP 50000-65535.",
        )
    return (
        "Unknown",
        "Voice connection failed unexpectedly. Run `szeckbot --check` and inspect redacted logs.",
    )


class VoiceDiagnosticsMixin:
    """Voice transport diagnostics, Opus tuning, and stage/DAVE helpers."""

    bot: Any
    guild_id: int
    assigned_bot_index: int
    _voice_generation: int
    _generation: int
    state: PlayerState
    _active_source: Any
    _active_backend: str
    _lavalink_used_http_bridge: bool

    if TYPE_CHECKING:

        def _lavalink_manager(self) -> Any: ...

    async def _try_unsuppress_stage(self, vc: Any) -> None:
        """Attempt to promote the bot to Speaker on Stage channels safely."""
        channel = getattr(vc, "channel", None)
        if not isinstance(channel, discord.StageChannel):
            return
        guild = getattr(channel, "guild", None)
        me = getattr(guild, "me", None) if guild is not None else None
        voice_state = getattr(me, "voice", None) if me is not None else None
        if me is None or not bool(getattr(voice_state, "suppress", False)):
            return
        try:
            await me.edit(suppress=False)
            logger.info(
                "Auto-unsuppressed bot in Stage channel '%s'.",
                getattr(channel, "name", channel.id),
                extra={"guild_id": self.guild_id},
            )
            return
        except (discord.Forbidden, discord.HTTPException):
            pass
        request_fn = getattr(me, "request_to_speak", None)
        if callable(request_fn):
            with contextlib.suppress(discord.Forbidden, discord.HTTPException, TypeError):
                await request_fn()
                logger.info(
                    "Requested to speak in Stage channel '%s'.",
                    getattr(channel, "name", channel.id),
                    extra={"guild_id": self.guild_id},
                )

    @staticmethod
    def _target_opus_kbps(vc: Any) -> int:
        channel = getattr(vc, "channel", None)
        raw_bitrate = getattr(channel, "bitrate", 128000) or 128000
        return max(64, min(384, int(raw_bitrate) // 1000))

    def _build_vc_play_kwargs(
        self, vc: Any, *, after: Callable[[Exception | None], Any]
    ) -> dict[str, Any]:
        """Supply studio Opus parameters only when vc.play supports them cleanly."""
        kwargs: dict[str, Any] = {"after": after}
        desired = {
            "application": "audio",
            "bitrate": self._target_opus_kbps(vc),
            "fec": True,
            "expected_packet_loss": 0.02,
            "bandwidth": "full",
            "signal_type": "music",
        }
        side_effect = getattr(vc.play, "side_effect", None)
        inspect_fn = side_effect if callable(side_effect) else vc.play
        try:
            params = inspect.signature(inspect_fn).parameters
        except (TypeError, ValueError):
            return kwargs
        accepts_var_kw = any(p.kind is inspect.Parameter.VAR_KEYWORD for p in params.values())
        for k, v in desired.items():
            if accepts_var_kw or k in params:
                kwargs[k] = v
        return kwargs

    def _tune_voice_encoder(self, vc: Any) -> None:
        """Align Opus encoder bitrate/bandwidth/signal/complexity/VBR with voice channel capability."""
        encoder = getattr(vc, "encoder", None)
        if encoder is None:
            return
        target_kbps = self._target_opus_kbps(vc)
        with contextlib.suppress(Exception):
            if hasattr(encoder, "set_bitrate"):
                encoder.set_bitrate(target_kbps)
            if hasattr(encoder, "set_fec"):
                encoder.set_fec(True)
            if hasattr(encoder, "set_expected_packet_loss_percent"):
                encoder.set_expected_packet_loss_percent(0.02)
            if hasattr(encoder, "set_bandwidth"):
                bw_legacy = getattr(discord.opus, "BANDWIDTH_FULL", None)
                try:
                    encoder.set_bandwidth("full")
                except (TypeError, ValueError, KeyError):
                    if bw_legacy is not None:
                        encoder.set_bandwidth(bw_legacy)
            if hasattr(encoder, "set_signal_type"):
                sig_legacy = getattr(discord.opus, "SIGNAL_MUSIC", None)
                try:
                    encoder.set_signal_type("music")
                except (TypeError, ValueError, KeyError):
                    if sig_legacy is not None:
                        encoder.set_signal_type(sig_legacy)
            if hasattr(encoder, "set_application"):
                app_legacy = getattr(discord.opus, "APPLICATION_AUDIO", None)
                try:
                    encoder.set_application("audio")
                except (TypeError, ValueError, KeyError):
                    if app_legacy is not None:
                        encoder.set_application(app_legacy)
            if hasattr(encoder, "set_complexity"):
                encoder.set_complexity(10)

            # Configure native libopus CTL options only on genuine discord.opus.Encoder C pointers.
            if isinstance(encoder, discord.opus.Encoder):
                opus_lib = getattr(discord.opus, "_lib", None)
                enc_state = getattr(encoder, "_state", None)
                if (
                    opus_lib is not None
                    and enc_state is not None
                    and hasattr(opus_lib, "opus_encoder_ctl")
                ):
                    for req_id, val in (
                        (4000, 2049),  # OPUS_SET_APPLICATION_REQUEST -> OPUS_APPLICATION_AUDIO
                        (4006, 1),  # OPUS_SET_VBR_REQUEST -> enabled
                        (4020, 0),  # OPUS_SET_VBR_CONSTRAINT_REQUEST -> unconstrained VBR
                        (4010, 10),  # OPUS_SET_COMPLEXITY_REQUEST -> max quality (10)
                        (4036, 16),  # OPUS_SET_LSB_DEPTH_REQUEST -> 16-bit PCM depth
                    ):
                        with contextlib.suppress(Exception):
                            opus_lib.opus_encoder_ctl(enc_state, req_id, val)

    def audio_health(self) -> dict[str, Any]:
        """Return non-blocking snapshot of PCM buffer health, live levels, and Lavalink node stats."""
        src = self._active_source
        if src is None:
            result: dict[str, Any] = {
                "bufferFrames": 0,
                "underruns": 0,
                "pcmFrames": 0,
                "rms": 0.0,
                "peak": 0.0,
            }
        else:
            pcm_frames, _ = src.pcm_stats if hasattr(src, "pcm_stats") else (0, 0)
            buf_frames, underruns = (
                src.pcm_buffer_stats if hasattr(src, "pcm_buffer_stats") else (0, 0)
            )
            rms, peak = src.audio_level if hasattr(src, "audio_level") else (0.0, 0.0)
            result = {
                "bufferFrames": int(buf_frames),
                "underruns": int(underruns),
                "pcmFrames": int(pcm_frames),
                "rms": float(rms),
                "peak": float(peak),
            }
        if self._active_backend == "lavalink":
            ll = self._lavalink_manager()
            node = (
                ll.get_guild_node(self.guild_id, assign=False)
                if ll is not None and callable(getattr(ll, "get_guild_node", None))
                else None
            )
            if node is not None:
                stats = getattr(node, "stats", None)
                result["lavalink"] = {
                    "nodeName": str(getattr(node, "name", "")),
                    "pingMs": getattr(node, "ping_ms", None),
                    "framesSent": int(getattr(stats, "frames_sent", 0) or 0) if stats else 0,
                    "framesDeficit": int(getattr(stats, "frames_deficit", 0) or 0) if stats else 0,
                    "framesNulled": int(getattr(stats, "frames_nulled", 0) or 0) if stats else 0,
                    "players": int(getattr(stats, "players", 0) or 0) if stats else 0,
                    "playingPlayers": int(getattr(stats, "playing_players", 0) or 0)
                    if stats
                    else 0,
                    "cpuLoad": round(float(getattr(stats, "lavalink_load", 0.0) or 0.0), 4)
                    if stats
                    else 0.0,
                    "memoryUsedMb": getattr(stats, "memory_used_mb", None) if stats else None,
                    "sourceMode": "http-bridge" if self._lavalink_used_http_bridge else "native",
                }
        return result

    async def _clear_voice_status_before_disconnect(self, vc: Any) -> None:
        """Clear and forget Voice Channel Status while vc.channel is still attached."""
        voice_status = getattr(self.bot, "voice_status", None)
        if voice_status is None:
            return
        vc_channel = getattr(vc, "channel", None)
        if vc_channel is None:
            return
        cid = int(getattr(vc_channel, "id", 0) or 0)
        with contextlib.suppress(Exception):
            settings_repo = getattr(self.bot, "settings_repo", None)
            if settings_repo is not None:
                settings_now = await settings_repo.get_settings(self.guild_id)
                if getattr(settings_now, "voice_channel_status", False):
                    await voice_status.clear(vc_channel)
        if cid > 0:
            with contextlib.suppress(Exception):
                voice_status.forget(cid)

    @property
    def voice_generation(self) -> int:
        return self._voice_generation

    def _is_bot_in_voice_channel(self) -> bool:
        guild = self.bot.get_guild(self.guild_id)
        orchestrator = getattr(self.bot, "orchestrator", None)
        if orchestrator is not None and self.assigned_bot_index != 0:
            worker_guild = orchestrator.get_guild(self.guild_id, self.assigned_bot_index)
            if worker_guild is not None:
                guild = worker_guild
        if guild is None:
            return False
        me = getattr(guild, "me", None)
        voice = getattr(me, "voice", None) if me is not None else None
        return getattr(voice, "channel", None) is not None

    async def _wait_for_dave_ready(self, vc: Any, *, timeout: float = 8.0) -> bool:  # noqa: ASYNC109
        """Wait for Discord DAVE E2EE MLS handshake to finish before sending Opus."""
        conn = getattr(vc, "_connection", None)
        if conn is None:
            return True
        dave_ver = getattr(conn, "dave_protocol_version", 0)
        if not isinstance(dave_ver, int) or isinstance(dave_ver, bool) or dave_ver <= 0:
            return True
        can_encrypt_attr = getattr(conn, "can_encrypt", False)
        if can_encrypt_attr() if callable(can_encrypt_attr) else bool(can_encrypt_attr):
            return True
        deadline = time.monotonic() + max(0.0, timeout)
        started = time.monotonic()
        reinit_attempted = False
        while time.monotonic() < deadline:
            if not getattr(vc, "is_connected", lambda: False)():
                return False
            dave_ver = getattr(conn, "dave_protocol_version", 0)
            if not isinstance(dave_ver, int) or isinstance(dave_ver, bool) or dave_ver <= 0:
                return True
            can_encrypt_attr = getattr(conn, "can_encrypt", False)
            if can_encrypt_attr() if callable(can_encrypt_attr) else bool(can_encrypt_attr):
                logger.info(
                    "DAVE E2EE ready after %.2fs (v%s)",
                    time.monotonic() - started,
                    dave_ver,
                    extra={"guild_id": self.guild_id},
                )
                return True
            if (
                not reinit_attempted
                and (time.monotonic() - started) >= 3.0
                and getattr(conn, "dave_session", None) is None
                and callable(getattr(conn, "reinit_dave_session", None))
            ):
                reinit_attempted = True
                with contextlib.suppress(Exception):
                    await conn.reinit_dave_session()
            await asyncio.sleep(0.02)
        logger.warning(
            "Timed out waiting %.1fs for DAVE E2EE session (v%s) to become ready.",
            timeout,
            dave_ver,
            extra={"guild_id": self.guild_id},
        )
        return False

    def _schedule_voice_diag_followup(
        self, vc: Any, generation: int, *, delay: float = 4.0
    ) -> None:
        conn = getattr(vc, "_connection", None)
        if conn is None:
            return

        async def _followup() -> None:
            try:
                await asyncio.sleep(delay)
                if generation != self._generation or self.state != PlayerState.PLAYING:
                    return
                self._log_voice_playback_diagnostics(vc, label=f"Voice state (+{int(delay)}s)")
            except asyncio.CancelledError:
                return

        self.bot.track_task(_followup(), name=f"voice_diag:{self.guild_id}")

    def _log_voice_playback_diagnostics(self, vc: Any, *, label: str = "Voice state") -> None:
        guild = self.bot.get_guild(self.guild_id)
        orchestrator = getattr(self.bot, "orchestrator", None)
        if orchestrator is not None and self.assigned_bot_index != 0:
            worker_guild = orchestrator.get_guild(self.guild_id, self.assigned_bot_index)
            if worker_guild is not None:
                guild = worker_guild
        me = getattr(guild, "me", None) if guild is not None else None
        voice = getattr(me, "voice", None) if me is not None else None
        channel = getattr(vc, "channel", None)
        chan_type = getattr(getattr(channel, "type", None), "name", type(channel).__name__)
        server_mute = bool(getattr(voice, "mute", False)) if voice is not None else None
        self_mute = bool(getattr(voice, "self_mute", False)) if voice is not None else None
        self_deaf = bool(getattr(voice, "self_deaf", False)) if voice is not None else None
        suppress = bool(getattr(voice, "suppress", False)) if voice is not None else None
        mode = getattr(vc, "mode", None)
        conn = getattr(vc, "_connection", None)
        dave_ver = getattr(conn, "dave_protocol_version", None)
        dave_session = getattr(conn, "dave_session", None)
        dave_ready = getattr(dave_session, "ready", None) if dave_session is not None else None
        dave_epoch = getattr(dave_session, "epoch", None) if dave_session is not None else None
        dave_status = getattr(dave_session, "status", None) if dave_session is not None else None
        dave_can_encrypt = getattr(conn, "can_encrypt", None)
        if callable(dave_can_encrypt):
            dave_can_encrypt = dave_can_encrypt()
        dave_enc_summary = "n/a"
        if dave_session is not None and hasattr(dave_session, "get_encryption_stats"):
            with contextlib.suppress(Exception):
                import davey  # type: ignore[import-not-found]

                enc = dave_session.get_encryption_stats(davey.MediaType.audio)
                dave_enc_summary = (
                    f"att={getattr(enc, 'attempts', 0)}/"
                    f"ok={getattr(enc, 'successes', 0)}/"
                    f"fail={getattr(enc, 'failures', 0)}/"
                    f"miss={getattr(enc, 'missing_keys', 0)}"
                )
        pcm_frames, pcm_peak = (0, 0)
        buf_frames, underruns = (0, 0)
        if self._active_source is not None:
            if hasattr(self._active_source, "pcm_stats"):
                pcm_frames, pcm_peak = self._active_source.pcm_stats
            if hasattr(self._active_source, "pcm_buffer_stats"):
                buf_frames, underruns = self._active_source.pcm_buffer_stats
        opus_loaded = bool(discord.opus.is_loaded()) if hasattr(discord, "opus") else None
        logger.info(
            "%s: channel=%s connected=%s mode=%s dave_ver=%s dave_ready=%s dave_encrypt=%s epoch=%s status=%s enc=%s pcm_frames=%d pcm_peak=%d buf=%d underruns=%d opus=%s mute=%s self_mute=%s self_deaf=%s suppress=%s",
            label,
            chan_type,
            getattr(vc, "is_connected", lambda: None)(),
            mode,
            dave_ver,
            dave_ready,
            dave_can_encrypt,
            dave_epoch,
            dave_status,
            dave_enc_summary,
            pcm_frames,
            pcm_peak,
            buf_frames,
            underruns,
            opus_loaded,
            server_mute,
            self_mute,
            self_deaf,
            suppress,
            extra={"guild_id": self.guild_id},
        )
        if server_mute:
            logger.warning(
                "Bot is server-muted in Discord; listeners will not hear audio until unmuted.",
                extra={"guild_id": self.guild_id},
            )
        if suppress:
            logger.warning(
                "Bot is suppressed in a Stage channel; attempting auto-unsuppress / speak request.",
                extra={"guild_id": self.guild_id},
            )
            self.bot.track_task(
                self._try_unsuppress_stage(vc),
                name=f"stage_unsuppress:{self.guild_id}",
            )
        if dave_ver and dave_ver > 0 and not dave_can_encrypt:
            logger.warning(
                "DAVE E2EE is active (v%s) but session is not ready to encrypt yet (ready=%s, status=%s, epoch=%s); Discord may drop audio packets.",
                dave_ver,
                dave_ready,
                dave_status,
                dave_epoch,
                extra={"guild_id": self.guild_id},
            )

    def get_voice_client(self) -> discord.VoiceClient | None:
        orchestrator = getattr(self.bot, "orchestrator", None)
        if orchestrator is not None:
            return cast(
                discord.VoiceClient | None,
                orchestrator.voice_client_for(self.guild_id, self.assigned_bot_index),
            )
        guild = self.bot.get_guild(self.guild_id)
        if guild is None:
            return None
        vc = getattr(guild, "voice_client", None)
        if vc is not None and callable(getattr(vc, "is_connected", None)):
            return cast(discord.VoiceClient, vc)
        return None

    def _get_voice_client(self) -> discord.VoiceClient | None:
        return self.get_voice_client()
