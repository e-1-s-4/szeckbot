"""Utility, diagnostics, help, and listening analytics cog."""

from __future__ import annotations

import ctypes
import platform
import sys
import time
from typing import TYPE_CHECKING, Any

try:
    import resource
except ImportError:
    resource = None  # type: ignore[assignment]

import discord
import yt_dlp
from discord import app_commands
from discord.ext import commands

from szeckbot import __version__
from szeckbot.audio.ffmpeg import active_ffmpeg_count, get_ffmpeg_cap
from szeckbot.diagnostics import run_preflight
from szeckbot.i18n import resolve_interaction_locale, resolve_locale, resolve_user_locale, translate
from szeckbot.security.moderation import check_blocked_content, is_text_channel_allowed
from szeckbot.ui.embeds import error_embed, info_embed, success_embed
from szeckbot.ui.views import HelpView
from szeckbot.utils.formatting import format_duration
from szeckbot.utils.permissions import ensure_same_voice, is_bot_owner_async, is_dj_or_admin

if TYPE_CHECKING:
    from szeckbot.bot import Szeckbot


class StartOnboardingView(discord.ui.View):
    """One-click mood/genre radio starters shown inside the /start onboarding panel."""

    def __init__(self, bot: Szeckbot) -> None:
        super().__init__(timeout=180)
        self.bot = bot

    async def _start_station(
        self, interaction: discord.Interaction, station_key: str, label: str
    ) -> None:
        vc_channel = await ensure_same_voice(interaction)
        if (
            vc_channel is None
            or interaction.guild is None
            or not isinstance(interaction.user, discord.Member)
        ):
            return
        settings = await self.bot.settings_repo.get_settings(interaction.guild.id)
        prefs = await self.bot.user_prefs_repo.get_preferences(interaction.user.id)
        loc = resolve_locale(prefs.locale, settings.locale)
        if not is_text_channel_allowed(interaction.channel_id, settings):
            await interaction.response.send_message(
                embed=error_embed(
                    translate("disc_channel_restricted_f69032", locale=loc),
                    translate("channel_not_allowed", locale=loc),
                ),
                ephemeral=True,
            )
            return
        is_dj = is_dj_or_admin(interaction.user, settings)
        if settings.dj_only_queue and not is_dj:
            await interaction.response.send_message(
                embed=error_embed(
                    translate("dj_only_queue_title", locale=loc),
                    translate("dj_only_queue_body", locale=loc),
                ),
                ephemeral=True,
            )
            return
        try:
            check_blocked_content(f"{station_key} {label}", settings)
        except ValueError as exc:
            await interaction.response.send_message(
                embed=error_embed(translate("disc_moderation_filter_de2be5", locale=loc), str(exc)),
                ephemeral=True,
            )
            return
        registry = getattr(self.bot, "provider_registry", None)
        if registry is not None and not registry.is_source_allowed(
            "radio",
            enabled_sources_csv=settings.enabled_sources,
            disabled_sources_csv=settings.disabled_sources,
        ):
            await interaction.response.send_message(
                embed=error_embed(
                    translate("play_source_disabled_ea7572", locale=loc),
                    translate("source_blocked", locale=loc),
                ),
                ephemeral=True,
            )
            return
        player = self.bot.players.for_voice(interaction.guild.id, vc_channel.id)
        if getattr(player, "is_locked_down", False) and not is_dj:
            mins = max(1, (int(getattr(player, "lockdown_remaining_seconds", 60)) + 59) // 60)
            await interaction.response.send_message(
                embed=error_embed(
                    translate("queue_lockdown_title", locale=loc),
                    translate("queue_lockdown_active", locale=loc, minutes=mins),
                ),
                ephemeral=True,
            )
            return
        if not is_dj and len(player.queue) >= settings.max_queue_size:
            await interaction.response.send_message(
                embed=error_embed(
                    translate("queue_full_title", locale=loc),
                    translate(
                        "disc_the_server_queue_has_reached_3c3fee",
                        locale=loc,
                        v0=settings.max_queue_size,
                    ),
                ),
                ephemeral=True,
            )
            return
        if (
            not is_dj
            and settings.max_user_queue_items > 0
            and player.queue.count_for_requester(interaction.user.id)
            >= settings.max_user_queue_items
        ):
            await interaction.response.send_message(
                embed=error_embed(
                    translate("queue_limit_title", locale=loc),
                    translate(
                        "disc_you_have_reached_your_per_20e373",
                        locale=loc,
                        v0=settings.max_user_queue_items,
                    ),
                ),
                ephemeral=True,
            )
            return
        await interaction.response.defer(ephemeral=True)
        try:
            from szeckbot.audio.queue import QueuedTrack
            from szeckbot.providers.models import TrackMetadata

            resolved = await self.bot.media_resolver.resolve_query(
                f"radio:{station_key}",
                guild_id=interaction.guild.id,
                enabled_sources_csv=getattr(settings, "enabled_sources", "") or "",
                disabled_sources_csv=getattr(settings, "disabled_sources", "") or "",
            )
            if not isinstance(resolved, TrackMetadata):
                await interaction.followup.send(
                    embed=error_embed(
                        translate("disc_unavailable_2c9c1f", locale=loc),
                        translate(
                            "util_could_not_load_the_station_2a13c0", locale=loc, label=label
                        ),
                    ),
                    ephemeral=True,
                )
                return
            queued = QueuedTrack(
                metadata=resolved,
                requester_id=interaction.user.id,
                requester_name=interaction.user.display_name,
                request_channel_id=interaction.channel_id or 0,
            )
            started_now, positions = await player.enqueue_and_play([queued], vc_channel)
            await self.bot.refresh_now_playing_panel(
                interaction.guild.id, bot_index=player.bot_index
            )
            if started_now:
                await interaction.followup.send(
                    embed=success_embed(
                        translate("util_started_playing_2409bb", locale=loc),
                        translate("util_now_tuning_into_45e025", locale=loc, v0=resolved.title),
                    ),
                    ephemeral=True,
                )
            else:
                pos = positions[0] if positions else len(player.queue)
                await interaction.followup.send(
                    embed=success_embed(
                        translate("util_queued_starter_station_4218ac", locale=loc),
                        translate(
                            "util_queued_at_position_d82699", locale=loc, v0=resolved.title, pos=pos
                        ),
                    ),
                    ephemeral=True,
                )
        except Exception as exc:
            await interaction.followup.send(
                embed=error_embed(
                    translate("util_could_not_start_radio_d82343", locale=loc), str(exc)[:200]
                ),
                ephemeral=True,
            )

    @discord.ui.button(label="Lo-Fi Beats", emoji="☕", style=discord.ButtonStyle.primary)
    async def lofi_btn(
        self, interaction: discord.Interaction, button: discord.ui.Button[StartOnboardingView]
    ) -> None:
        del button
        await self._start_station(interaction, "lofi", "Lo-Fi Beats")

    @discord.ui.button(label="Synthwave", emoji="🌆", style=discord.ButtonStyle.secondary)
    async def synth_btn(
        self, interaction: discord.Interaction, button: discord.ui.Button[StartOnboardingView]
    ) -> None:
        del button
        await self._start_station(interaction, "synthwave", "Synthwave")

    @discord.ui.button(label="Nu-Jazz", emoji="🎷", style=discord.ButtonStyle.secondary)
    async def jazz_btn(
        self, interaction: discord.Interaction, button: discord.ui.Button[StartOnboardingView]
    ) -> None:
        del button
        await self._start_station(interaction, "jazz", "Nu-Jazz")

    @discord.ui.button(label="Deep Focus", emoji="🎧", style=discord.ButtonStyle.secondary)
    async def focus_btn(
        self, interaction: discord.Interaction, button: discord.ui.Button[StartOnboardingView]
    ) -> None:
        del button
        await self._start_station(interaction, "focus", "Deep Focus")


def _get_peak_rss_mb() -> float | None:
    """Return process peak resident memory (MiB) across Linux, macOS, and Windows."""
    if resource is not None:
        raw_rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        return raw_rss / (1024.0 * 1024.0) if sys.platform == "darwin" else raw_rss / 1024.0

    if sys.platform == "win32":
        try:
            from ctypes import wintypes

            class _ProcessMemoryCounters(ctypes.Structure):
                _fields_ = [
                    ("cb", wintypes.DWORD),
                    ("PageFaultCount", wintypes.DWORD),
                    ("PeakWorkingSetSize", ctypes.c_size_t),
                    ("WorkingSetSize", ctypes.c_size_t),
                    ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                    ("PagefileUsage", ctypes.c_size_t),
                    ("PeakPagefileUsage", ctypes.c_size_t),
                ]

            windll: Any = getattr(ctypes, "windll", None)
            if windll is None:
                return None
            get_process = windll.kernel32.GetCurrentProcess
            get_process.restype = wintypes.HANDLE
            handle = get_process()
            counters = _ProcessMemoryCounters()
            counters.cb = ctypes.sizeof(_ProcessMemoryCounters)
            get_mem_info = windll.psapi.GetProcessMemoryInfo
            get_mem_info.argtypes = [
                wintypes.HANDLE,
                ctypes.POINTER(_ProcessMemoryCounters),
                wintypes.DWORD,
            ]
            get_mem_info.restype = wintypes.BOOL
            if get_mem_info(handle, ctypes.byref(counters), counters.cb):
                return counters.PeakWorkingSetSize / (1024.0 * 1024.0)
        except Exception:
            return None
    return None


def build_onboarding_summary(
    guild: discord.Guild,
    settings: Any,
    *,
    channel: Any = None,
    youtube_enabled: bool = True,
) -> tuple[str, list[str]]:
    """Build concise setup check lines for /start without mutating server state."""
    me = getattr(guild, "me", None)
    checks: list[str] = []
    if me is not None and channel is not None and hasattr(channel, "permissions_for"):
        t_perms = channel.permissions_for(me)
        can_send = bool(getattr(t_perms, "send_messages", False))
        can_embed = bool(getattr(t_perms, "embed_links", False))
        checks.append(
            f"{'OK' if (can_send and can_embed) else 'WARN'} · Text channel: "
            f"{'Send & Embed ready' if (can_send and can_embed) else 'Missing Send Messages or Embed Links'}"
        )
    else:
        checks.append("INFO · Text channel: Run inside your music channel to check permissions")

    voice_ok = False
    if me is not None:
        v_perms = getattr(me, "guild_permissions", None)
        voice_ok = bool(
            v_perms and getattr(v_perms, "connect", False) and getattr(v_perms, "speak", False)
        )
    checks.append(
        f"{'OK' if voice_ok else 'WARN'} · Voice: "
        f"{'Connect & Speak granted' if voice_ok else 'Grant Connect and Speak in your voice channel'}"
    )
    dj_role_id = getattr(settings, "dj_role_id", None)
    checks.append(
        f"OK · DJ role: <@&{dj_role_id}>"
        if dj_role_id
        else "INFO · DJ role: Anyone can control (set with `/settings dj_role`)"
    )
    stay_24_7 = bool(getattr(settings, "stay_24_7", False))
    fb_type = str(getattr(settings, "idle_fallback_type", "") or "").strip()
    fb_val = str(getattr(settings, "idle_fallback_value", "") or "").strip()
    checks.append(
        f"INFO · 24/7: {'On' if stay_24_7 else 'Off'} · Idle fallback: "
        f"{f'{fb_type}: {fb_val}' if fb_type and fb_val else 'Off'}"
    )
    checks.append(
        f"INFO · Sources: {'YouTube, SoundCloud, Radio, Direct + metadata links' if youtube_enabled else 'SoundCloud, Radio, Direct + metadata links (YouTube disabled by operator)'}"
    )
    intro = (
        "Welcome to **Szeckbot** — every feature is free with no vote locks or paywalls.\n"
        "Use `/play <song or link>`, customize buttons with `/setup controls`, "
        "or click a starter station below to begin listening right away."
    )
    return intro, checks


class UtilityCog(commands.Cog):
    def __init__(self, bot: Szeckbot) -> None:
        self.bot = bot

    @app_commands.command(
        name="start",
        description="Quick setup check and one-click starter stations to get listening fast",
    )
    async def start_cmd(self, interaction: discord.Interaction) -> None:
        loc = await resolve_interaction_locale(self.bot, interaction)
        if interaction.guild is None:
            await interaction.response.send_message(
                embed=error_embed(
                    translate("server_only_title", locale=loc),
                    translate("util_run_start_inside_a_discord_c4fdb1", locale=loc),
                ),
                ephemeral=True,
            )
            return
        settings = await self.bot.settings_repo.get_settings(interaction.guild.id)
        yt_enabled = not bool(getattr(getattr(self.bot, "config", None), "disable_youtube", False))
        intro, checks = build_onboarding_summary(
            interaction.guild,
            settings,
            channel=interaction.channel,
            youtube_enabled=yt_enabled,
        )
        loc = await resolve_user_locale(self.bot, interaction.user.id, settings.locale)
        embed = info_embed(translate("start_title", locale=loc), intro)
        embed.add_field(name="Server Setup Check", value="\n".join(checks), inline=False)
        embed.add_field(
            name="Useful Commands",
            value=(
                "`/play` · `/search` · `/queue view` · `/lyrics`\n"
                "`/notforme` · `/setup idlefallback` · `/setup controls` · `/setup tts`"
            ),
            inline=False,
        )
        view = StartOnboardingView(self.bot)
        await interaction.response.send_message(embed=embed, view=view, ephemeral=True)

    @app_commands.command(name="help", description="Browse Szeckbot commands by category")
    async def help_cmd(self, interaction: discord.Interaction) -> None:
        view = HelpView()
        await interaction.response.send_message(
            embed=view.build_embed("playback"), view=view, ephemeral=True
        )

    @app_commands.command(name="about", description="About Szeckbot and its audio architecture")
    async def about_cmd(self, interaction: discord.Interaction) -> None:
        loc = await resolve_interaction_locale(self.bot, interaction)
        embed = info_embed(
            translate("util_szeckbot_v_2c797b", locale=loc, __version__=__version__),
            (
                translate(
                    "util_a_multi_server_discord_music_536e8f",
                    locale=loc,
                    v0=self.bot.config.repo_url,
                )
            ),
        )
        await interaction.response.send_message(embed=embed)

    @app_commands.command(name="ping", description="Check gateway latency and active voice players")
    async def ping_cmd(self, interaction: discord.Interaction) -> None:
        loc = await resolve_interaction_locale(self.bot, interaction)
        latency_ms = round(self.bot.latency * 1000)
        dot = "🟢" if latency_ms < 120 else ("🟡" if latency_ms <= 260 else "🔴")
        ll = getattr(self.bot, "lavalink", None)
        audio_line = f"Backend **{self.bot.config.audio_backend.upper()}**"
        if ll is not None and ll.configured:
            ll_h = ll.health()
            best = ll.best_node() if callable(getattr(ll, "best_node", None)) else None
            ping_ms = getattr(best, "ping_ms", None) if best is not None else None
            ll_bit = f"{ll_h.healthy_nodes}/{ll_h.node_count} nodes"
            if ping_ms is not None:
                ll_bit += f" · `{ping_ms}ms`"
            audio_line = f"Lavalink **{ll_bit}**"
        embed = info_embed(
            translate("util_pong_f62cc4", locale=loc),
            (
                translate(
                    "util_gateway_latency_ms_servers_players_647501",
                    locale=loc,
                    dot=dot,
                    latency_ms=latency_ms,
                    audio_line=audio_line,
                    v3=len(self.bot.guilds),
                    v4=self.bot.players.active_count(),
                    v5=self.bot.players.total_queued_count(),
                )
            ),
        )
        await interaction.response.send_message(embed=embed)

    @app_commands.command(
        name="diagnostics",
        description="Run Szeckbot voice, FFmpeg, Deno, and storage diagnostics (Manage Server)",
    )
    @app_commands.default_permissions(manage_guild=True)
    async def diagnostics_cmd(self, interaction: discord.Interaction) -> None:
        loc = await resolve_interaction_locale(self.bot, interaction)
        if interaction.guild is None or not isinstance(interaction.user, discord.Member):
            return
        if not (
            interaction.user.guild_permissions.administrator
            or interaction.user.guild_permissions.manage_guild
        ):
            await interaction.response.send_message(
                embed=error_embed(
                    translate("sett_permission_denied_244fbf", locale=loc),
                    translate("util_manage_server_permission_required_4ca627", locale=loc),
                ),
                ephemeral=True,
            )
            return

        report = run_preflight(self.bot.config, require_token=True)
        db_ms = await self.bot.db.measure_latency_ms()
        metrics = getattr(self.bot, "metrics", None)
        if metrics is not None:
            metrics.record_db_latency(db_ms)

        lines = []
        for check in report.checks:
            icon = {"ok": "OK", "warn": "WARN", "fail": "FAIL"}[check.status]
            lines.append(f"**[{icon}] {check.name}:** {check.detail}")
        lines.append(f"**[OK] SQLite Round-Trip:** {db_ms:.2f}ms")
        lines.append(f"**[OK] Audio Backend:** `{self.bot.config.audio_backend}`")
        lines.append(f"**[OK] FFmpeg Slots:** `{active_ffmpeg_count()}/{get_ffmpeg_cap()}` active")
        hints: list[str] = []
        ll = getattr(self.bot, "lavalink", None)
        if ll is not None and ll.configured:
            ll_h = ll.health()
            tag = "OK" if ll_h.healthy else "WARN"
            lines.append(f"**[{tag}] Lavalink Pool:** {ll_h.detail}")
            cds = ll.provider_cooldowns()
            if cds:
                cd_str = ", ".join(f"`{k}` ({secs}s)" for k, secs in cds.items())
                lines.append(f"**[WARN] Source Cooldowns:** {cd_str}")
                hints.append(
                    "Run `/lavalink clearcooldown` after fixing upstream source errors (or enable `remoteCipher` / `yt-cipher` for YouTube)."
                )
        if metrics is not None:
            total_failures = (
                metrics.ffmpeg_failures + metrics.extraction_failures + metrics.playback_failures
            )
            lines.append(
                f"**[INFO] Operational Metrics:** played=`{metrics.tracks_played}` "
                f"recoveries=`{metrics.stream_recoveries}` cache_hit=`{metrics.cache_hit_rate * 100:.1f}%` "
                f"failures=`{total_failures}`"
            )
            if total_failures > 0 and metrics.tracks_played > 0:
                hints.append(
                    "High recovery/failure count usually indicates upstream YouTube throttles or expired streams — try `/lavalink nodes` to check frame deficit/nulled."
                )
        if hints:
            lines.append("\n-# " + "  ·  ".join(hints))
        await interaction.response.send_message(
            embed=info_embed(
                translate("util_szeckbot_system_diagnostics_705c47", locale=loc), "\n".join(lines)
            ),
            ephemeral=True,
        )

    @app_commands.command(
        name="instances",
        description="View active orchestra bot instances and invite worker bots for extra voice channels",
    )
    async def instances_cmd(self, interaction: discord.Interaction) -> None:
        loc = await resolve_interaction_locale(self.bot, interaction)
        if interaction.guild is None:
            return
        statuses = self.bot.orchestrator.status_list(guild_id=interaction.guild.id)
        lines: list[str] = []
        for st in statuses:
            vc_txt = f" | VC: <#{st.voice_channel_id}>" if st.voice_channel_id else ""
            inv_txt = f" | [Invite]({st.invite_url})" if st.invite_url else ""
            err_txt = f" (`{st.error}`)" if st.error else ""
            lines.append(
                f"**#{st.bot_index} {st.role}** — `{st.status}` | Players: `{st.active_players}`{vc_txt}{inv_txt}{err_txt}"
            )
        embed = info_embed(
            translate("util_bot_orchestra_instance_s_3898b3", locale=loc, v0=len(statuses)),
            "\n".join(lines) if lines else "Single primary instance configured.",
        )
        await interaction.response.send_message(embed=embed, ephemeral=True)

    @app_commands.command(
        name="activity",
        description="Launch the Szeckbot Discord Activity listen-together experience",
    )
    async def activity_cmd(self, interaction: discord.Interaction) -> None:
        loc = await resolve_interaction_locale(self.bot, interaction)
        activity_url = f"{self.bot.config.public_url}/activity"
        try:
            await interaction.response.launch_activity()
            return
        except Exception:
            if interaction.response.is_done():
                return
            embed = info_embed(
                translate("util_szeckbot_companion_activity_96e23c", locale=loc),
                (
                    translate(
                        "util_open_the_szeckbot_activity_directly_d9ab29",
                        locale=loc,
                        activity_url=activity_url,
                    )
                ),
            )
            await interaction.response.send_message(embed=embed, ephemeral=True)


class StatsCog(
    commands.GroupCog, name="stats", description="Bot runtime metrics and listening analytics"
):
    def __init__(self, bot: Szeckbot) -> None:
        self.bot = bot
        super().__init__()

    @app_commands.command(
        name="bot", description="Show Szeckbot uptime, memory, latency, and component versions"
    )
    async def runtime_stats_cmd(self, interaction: discord.Interaction) -> None:
        loc = await resolve_interaction_locale(self.bot, interaction)
        uptime_secs = int(max(0.0, time.monotonic() - self.bot.started_at))
        rss_mb = _get_peak_rss_mb()
        rss_text = f"{rss_mb:.1f} MiB" if rss_mb is not None else "n/a"
        latency_ms = round(self.bot.latency * 1000)
        db_ms = await self.bot.db.measure_latency_ms()
        metrics = getattr(self.bot, "metrics", None)

        ll = getattr(self.bot, "lavalink", None)
        ll_summary = "Disabled"
        if ll is not None and ll.configured:
            ll_h = ll.health()
            ll_summary = f"{ll_h.healthy_nodes}/{ll_h.node_count} ready"

        embed = info_embed(
            translate("util_szeckbot_runtime_stats_e5c58d", locale=loc),
            translate(
                "util_uptime_gateway_latency_ms_sqlite_06c35d",
                locale=loc,
                v0=format_duration(uptime_secs),
                latency_ms=latency_ms,
                v2=f"{db_ms:.2f}",
                v3=len(self.bot.guilds),
                v4=self.bot.players.active_count(),
                v5=self.bot.config.audio_backend,
                ll_summary=ll_summary,
                v7=active_ffmpeg_count(),
                v8=get_ffmpeg_cap(),
                v9=self.bot.players.total_queued_count(),
                rss_text=rss_text,
            ),
        )
        if metrics is not None:
            embed.add_field(
                name="Operational Metrics",
                value=(
                    f"Tracks Played: `{metrics.tracks_played}` | "
                    f"Stream Recoveries: `{metrics.stream_recoveries}`\n"
                    f"Autoplay Picks: `{metrics.autoplay_selections}` | "
                    f"SponsorBlock Skips: `{metrics.sponsorblock_skips}`\n"
                    f"Cache Hit Rate: `{metrics.cache_hit_rate * 100:.1f}%` | "
                    f"Audio/Ext Failures: `{metrics.ffmpeg_failures + metrics.extraction_failures}`"
                ),
                inline=False,
            )
        embed.add_field(
            name="Runtime Versions",
            value=(
                f"Python `{platform.python_version()}`\n"
                f"discord.py `{discord.__version__}`\n"
                f"yt-dlp `{yt_dlp.version.__version__}`"
            ),
            inline=False,
        )
        await interaction.response.send_message(embed=embed)

    @app_commands.command(
        name="server",
        description="Show top tracks, top artists, and total playtime for this server",
    )
    async def server_stats_cmd(self, interaction: discord.Interaction) -> None:
        loc = await resolve_interaction_locale(self.bot, interaction)
        if interaction.guild is None:
            return
        summary = await self.bot.history_repo.get_guild_stats(interaction.guild.id)
        if summary.total_plays == 0:
            await interaction.response.send_message(
                embed=info_embed(
                    translate("util_server_listening_stats_791a84", locale=loc),
                    translate("util_no_tracks_played_in_this_9b614b", locale=loc),
                )
            )
            return
        medals = ("🥇", "🥈", "🥉")
        top_tracks = (
            "\n".join(
                f"{medals[i - 1] if i <= 3 else f'`{i}.`'} **{e.label}** · `{e.count}` plays"
                for i, e in enumerate(summary.top_tracks, start=1)
            )
            or "None"
        )
        top_artists = (
            "\n".join(
                f"{medals[i - 1] if i <= 3 else f'`{i}.`'} **{e.label}** · `{e.count}` plays"
                for i, e in enumerate(summary.top_artists, start=1)
            )
            or "None"
        )

        embed = info_embed(
            translate("util_listening_analytics_199846", locale=loc, v0=interaction.guild.name),
            translate(
                "util_plays_total_listen_time_7bdd1d",
                locale=loc,
                v0=summary.total_plays,
                v1=format_duration(summary.total_duration_seconds),
            ),
        )
        if interaction.guild.icon:
            embed.set_thumbnail(url=interaction.guild.icon.url)
        embed.add_field(name="Top Tracks", value=top_tracks, inline=False)
        embed.add_field(name="Top Artists", value=top_artists, inline=False)
        await interaction.response.send_message(embed=embed)

    @app_commands.command(
        name="me", description="Show your personal top tracks, top artists, and playtime"
    )
    async def me_stats_cmd(self, interaction: discord.Interaction) -> None:
        loc = await resolve_interaction_locale(self.bot, interaction)
        guild_id = interaction.guild.id if interaction.guild else None
        summary = await self.bot.history_repo.get_user_stats(interaction.user.id, guild_id=guild_id)
        if summary.total_plays == 0:
            await interaction.response.send_message(
                embed=info_embed(
                    translate("util_your_listening_stats_343173", locale=loc),
                    translate("util_you_have_not_queued_any_1b2823", locale=loc),
                ),
                ephemeral=True,
            )
            return
        medals = ("🥇", "🥈", "🥉")
        top_tracks = (
            "\n".join(
                f"{medals[i - 1] if i <= 3 else f'`{i}.`'} **{e.label}** · `{e.count}` plays"
                for i, e in enumerate(summary.top_tracks, start=1)
            )
            or "None"
        )
        top_artists = (
            "\n".join(
                f"{medals[i - 1] if i <= 3 else f'`{i}.`'} **{e.label}** · `{e.count}` plays"
                for i, e in enumerate(summary.top_artists, start=1)
            )
            or "None"
        )

        streak = await self.bot.history_repo.get_user_streak_days(
            interaction.user.id, guild_id=guild_id
        )
        embed = info_embed(
            translate(
                "util_listening_analytics_199846", locale=loc, v0=interaction.user.display_name
            ),
            (
                translate(
                    "util_plays_listen_time_d_streak_021249",
                    locale=loc,
                    v0=summary.total_plays,
                    v1=format_duration(summary.total_duration_seconds),
                    streak=streak,
                )
            ),
        )
        embed.set_thumbnail(url=interaction.user.display_avatar.url)
        embed.add_field(name="Top Tracks", value=top_tracks, inline=False)
        embed.add_field(name="Top Artists", value=top_artists, inline=False)
        await interaction.response.send_message(embed=embed, ephemeral=True)


class LavalinkCog(
    commands.GroupCog,
    name="lavalink",
    description="Inspect and manage Lavalink v4.2+ node pool status and health",
):
    def __init__(self, bot: Szeckbot) -> None:
        self.bot = bot
        super().__init__()

    async def _require_owner(self, interaction: discord.Interaction) -> bool:
        loc = await resolve_interaction_locale(self.bot, interaction)
        if await is_bot_owner_async(self.bot, interaction.user.id):
            return True
        await interaction.response.send_message(
            embed=error_embed(
                translate("util_owner_only_f6f3fe", locale=loc),
                translate("util_only_the_bot_application_owner_a1fc72", locale=loc),
            ),
            ephemeral=True,
        )
        return False

    async def _node_name_autocomplete(
        self, _interaction: discord.Interaction, current: str
    ) -> list[app_commands.Choice[str]]:
        ll = getattr(self.bot, "lavalink", None)
        if ll is None or not getattr(ll, "nodes", None):
            return []
        needle = current.strip().lower()
        return [
            app_commands.Choice(name=n.name, value=n.name)
            for n in ll.nodes
            if not needle or needle in n.name.lower()
        ][:25]

    async def _cooldown_provider_autocomplete(
        self, _interaction: discord.Interaction, current: str
    ) -> list[app_commands.Choice[str]]:
        ll = getattr(self.bot, "lavalink", None)
        if ll is None:
            return []
        cooldowns = ll.provider_cooldowns()
        needle = current.strip().lower()
        return [
            app_commands.Choice(name=f"{k} ({secs}s)", value=k)
            for k, secs in cooldowns.items()
            if not needle or needle in k.lower()
        ][:25]

    @app_commands.command(
        name="status", description="Show active audio backend and Lavalink pool summary"
    )
    async def status_cmd(self, interaction: discord.Interaction) -> None:
        loc = await resolve_interaction_locale(self.bot, interaction)
        ll = getattr(self.bot, "lavalink", None)
        backend_mode = self.bot.config.audio_backend
        player = self.bot.players.for_interaction(interaction) if interaction.guild else None
        active_here = getattr(player, "active_backend", "ffmpeg") if player else "idle"

        if ll is None or not ll.configured:
            embed = info_embed(
                translate("util_lavalink_status_4f54c9", locale=loc),
                (
                    translate(
                        "util_configured_mode_active_backend_here_c2b5ba",
                        locale=loc,
                        backend_mode=backend_mode,
                        active_here=active_here,
                    )
                ),
            )
            await interaction.response.send_message(embed=embed, ephemeral=True)
            return

        h = ll.health()
        st = ll.stats()
        draining_count = sum(1 for n in getattr(ll, "nodes", ()) if getattr(n, "draining", False))
        cooldowns = ll.provider_cooldowns()
        cd_text = (
            ", ".join(f"`{k}` ({secs}s)" for k, secs in cooldowns.items()) if cooldowns else "none"
        )
        health_dot = "🟢" if h.healthy else "🟡"
        body = (
            f"### {health_dot} {'Healthy' if h.healthy else 'Degraded'} — {h.detail}\n"
            f"-# Configured **`{backend_mode}`**  ·  Active here **`{active_here}`**  ·  "
            f"Playing **`{st.active_players}`**\n\n"
            f"**Draining Nodes:** `{draining_count}`  ·  **Failovers:** `{st.failover_events}`\n"
            f"**Avg CPU Load:** `{f'{st.cpu_load * 100:.1f}%' if st.cpu_load is not None else 'n/a'}`  ·  "
            f"**Total RAM Used:** `{f'{st.memory_mb:.1f} MiB' if st.memory_mb is not None else 'n/a'}`\n"
            f"**Cooldowns:** {cd_text}"
        )
        if cooldowns:
            body += (
                "\n\n-# Tip: Use `/lavalink clearcooldown` to reset cooldowns, "
                "or enable `remoteCipher` (`yt-cipher`) if YouTube deciphering fails."
            )
        embed = info_embed(translate("util_lavalink_pool_status_4b17b0", locale=loc), body)
        await interaction.response.send_message(embed=embed, ephemeral=True)

    @app_commands.command(
        name="nodes", description="List every configured Lavalink node with load, ping, and plugins"
    )
    async def nodes_cmd(self, interaction: discord.Interaction) -> None:
        loc = await resolve_interaction_locale(self.bot, interaction)
        ll = getattr(self.bot, "lavalink", None)
        if ll is None or not ll.configured:
            await interaction.response.send_message(
                embed=info_embed(
                    translate("util_lavalink_nodes_9e2de8", locale=loc),
                    translate("util_no_lavalink_nodes_are_configured_85b9af", locale=loc),
                ),
                ephemeral=True,
            )
            return
        snap = ll.snapshot()
        lines: list[str] = []
        for node in snap.get("nodes", []):
            if not node.get("connected"):
                state = "OFFLINE"
                dot = "🔴"
            elif node.get("draining"):
                state = "DRAINING"
                dot = "🟡"
            else:
                state = "READY"
                dot = "🟢"
            ver = node.get("version") or "unknown"
            ping = f"{node['pingMs']}ms" if node.get("pingMs") is not None else "n/a"
            plugins = ", ".join(node.get("plugins") or []) or "none"
            assigned = node.get("assignedGuilds", 0)
            sent = node.get("framesSent", 0)
            deficit = node.get("framesDeficit", 0)
            nulled = node.get("framesNulled", 0)
            lines.append(
                f"{dot} **[{state}] {node.get('name')}** (`{node.get('uri')}`)\n"
                f"Version: `{ver}` · Ping: `{ping}` · Players: `{node.get('playingPlayers', 0)}/{node.get('players', 0)}` "
                f"· Pinned: `{assigned}` · Penalty: `{node.get('penalty', 0)}`\n"
                f"Frames: `{sent}` sent (`{deficit}` deficit / `{nulled}` nulled) · "
                f"CPU: `{node.get('lavalinkLoad', 0) * 100:.1f}%` · RAM: `{node.get('memoryUsedMb', 0)} MiB`\n"
                f"-# Plugins: `{plugins}`"
            )
            if node.get("lastError"):
                lines.append(f"-# Last Error: `{str(node['lastError'])[:140]}`")
        await interaction.response.send_message(
            embed=info_embed(
                translate("util_lavalink_nodes_9e2de8", locale=loc),
                "\n\n".join(lines) or "No nodes.",
            ),
            ephemeral=True,
        )

    @app_commands.command(
        name="drain",
        description="Toggle draining mode on a Lavalink node (bot owner only)",
    )
    @app_commands.describe(
        node="Target Lavalink node name",
        draining="True to drain new guilds away, False to resume accepting guilds",
        migrate="Also migrate currently pinned guilds to healthy peers",
    )
    @app_commands.autocomplete(node=_node_name_autocomplete)
    async def drain_cmd(
        self,
        interaction: discord.Interaction,
        node: str,
        draining: bool = True,
        migrate: bool = False,
    ) -> None:
        loc = await resolve_interaction_locale(self.bot, interaction)
        if not await self._require_owner(interaction):
            return
        ll = getattr(self.bot, "lavalink", None)
        if ll is None or not ll.configured:
            await interaction.response.send_message(
                embed=error_embed(
                    translate("util_lavalink_unavailable_648789", locale=loc),
                    translate("util_no_lavalink_nodes_are_configured_85b9af", locale=loc),
                ),
                ephemeral=True,
            )
            return
        if not ll.set_draining(node, draining=draining):
            await interaction.response.send_message(
                embed=error_embed(
                    translate("util_node_not_found_5011db", locale=loc),
                    translate("util_unknown_lavalink_node_97cb6d", locale=loc, node=node),
                ),
                ephemeral=True,
            )
            return
        details = [f"**Node `{node}`:** {'`DRAINING`' if draining else '`READY`'}"]
        if draining and migrate:
            result = await ll.migrate_node_guilds(node, mark_draining=True)
            targets = ", ".join(result["targets"]) or "none"
            details.append(
                f"**Migration:** `{result['migrated']}` moved, `{result['skipped']}` skipped, "
                f"`{result['failed']}` failed (targets: `{targets}`)"
            )
        await interaction.response.send_message(
            embed=info_embed(
                translate("util_lavalink_node_updated_03603f", locale=loc), "\n".join(details)
            ),
            ephemeral=True,
        )

    @app_commands.command(
        name="migrate",
        description="Move pinned guilds off a Lavalink node onto healthy peers (bot owner only)",
    )
    @app_commands.describe(node="Source Lavalink node name")
    @app_commands.autocomplete(node=_node_name_autocomplete)
    async def migrate_cmd(self, interaction: discord.Interaction, node: str) -> None:
        loc = await resolve_interaction_locale(self.bot, interaction)
        if not await self._require_owner(interaction):
            return
        ll = getattr(self.bot, "lavalink", None)
        if ll is None or not ll.configured:
            await interaction.response.send_message(
                embed=error_embed(
                    translate("util_lavalink_unavailable_648789", locale=loc),
                    translate("util_no_lavalink_nodes_are_configured_85b9af", locale=loc),
                ),
                ephemeral=True,
            )
            return
        result = await ll.migrate_node_guilds(node, mark_draining=False)
        if result.get("error") == "node_not_found":
            await interaction.response.send_message(
                embed=error_embed(
                    translate("util_node_not_found_5011db", locale=loc),
                    translate("util_unknown_lavalink_node_97cb6d", locale=loc, node=node),
                ),
                ephemeral=True,
            )
            return
        targets = ", ".join(result["targets"]) or "none"
        msg = (
            f"**Source:** `{result['node']}`\n"
            f"**Migrated:** `{result['migrated']}` | **Skipped:** `{result['skipped']}` | "
            f"**Failed:** `{result['failed']}`\n"
            f"**Targets:** `{targets}`"
        )
        embed = (
            info_embed(translate("util_lavalink_migration_complete_2e819d", locale=loc), msg)
            if result["ok"]
            else error_embed(translate("util_lavalink_migration_partial_05efb8", locale=loc), msg)
        )
        await interaction.response.send_message(embed=embed, ephemeral=True)

    @app_commands.command(
        name="reconnect",
        description="Force an immediate WebSocket reconnect for a Lavalink node (bot owner only)",
    )
    @app_commands.describe(node="Target Lavalink node name")
    @app_commands.autocomplete(node=_node_name_autocomplete)
    async def reconnect_cmd(self, interaction: discord.Interaction, node: str) -> None:
        loc = await resolve_interaction_locale(self.bot, interaction)
        if not await self._require_owner(interaction):
            return
        ll = getattr(self.bot, "lavalink", None)
        if ll is None or not ll.configured:
            await interaction.response.send_message(
                embed=error_embed(
                    translate("util_lavalink_unavailable_648789", locale=loc),
                    translate("util_no_lavalink_nodes_are_configured_85b9af", locale=loc),
                ),
                ephemeral=True,
            )
            return
        if not await ll.reconnect_node(node):
            await interaction.response.send_message(
                embed=error_embed(
                    translate("util_node_not_found_5011db", locale=loc),
                    translate("util_unknown_lavalink_node_97cb6d", locale=loc, node=node),
                ),
                ephemeral=True,
            )
            return
        await interaction.response.send_message(
            embed=info_embed(
                translate("util_lavalink_reconnect_triggered_845763", locale=loc),
                translate(
                    "util_backoff_reset_and_websocket_reconnect_f7056c", locale=loc, node=node
                ),
            ),
            ephemeral=True,
        )

    @app_commands.command(
        name="clearcooldown",
        description="Clear native Lavalink source cooldown(s) (bot owner only)",
    )
    @app_commands.describe(provider="Optional provider key (leave blank to clear all)")
    @app_commands.autocomplete(provider=_cooldown_provider_autocomplete)
    async def clearcooldown_cmd(
        self, interaction: discord.Interaction, provider: str | None = None
    ) -> None:
        loc = await resolve_interaction_locale(self.bot, interaction)
        if not await self._require_owner(interaction):
            return
        ll = getattr(self.bot, "lavalink", None)
        if ll is None or not ll.configured:
            await interaction.response.send_message(
                embed=error_embed(
                    translate("util_lavalink_unavailable_648789", locale=loc),
                    translate("util_no_lavalink_nodes_are_configured_85b9af", locale=loc),
                ),
                ephemeral=True,
            )
            return
        cleared = ll.clear_provider_cooldown(provider)
        summary = (
            f"Cleared cooldown(s): {', '.join(f'`{k}`' for k in cleared)}"
            if cleared
            else "No matching active provider cooldowns."
        )
        await interaction.response.send_message(
            embed=info_embed(translate("util_lavalink_cooldowns_0e6948", locale=loc), summary),
            ephemeral=True,
        )


async def setup(bot: Szeckbot) -> None:
    await bot.add_cog(UtilityCog(bot))
    await bot.add_cog(StatsCog(bot))
    await bot.add_cog(LavalinkCog(bot))
