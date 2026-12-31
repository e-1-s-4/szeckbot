"""Search, LRCLIB synced lyrics, discovery radio, and real-time FFmpeg audio filters cog."""

from __future__ import annotations

import json
import math
from typing import TYPE_CHECKING

import discord
from discord import app_commands
from discord.ext import commands

from szeckbot.audio.filters import (
    EQ_BAND_LABELS,
    FILTER_PRESETS,
    FilterProfile,
    clamp_extended_values,
    clamp_filter_values,
    finite_float,
    normalize_eq_bands,
)
from szeckbot.audio.queue import QueuedTrack
from szeckbot.i18n import resolve_locale, resolve_user_locale, translate
from szeckbot.providers.models import ProviderError, TrackMetadata
from szeckbot.providers.radio_provider import CURATED_STATIONS
from szeckbot.providers.smart_dj import plan_smart_dj
from szeckbot.security.moderation import check_blocked_content, is_text_channel_allowed
from szeckbot.ui.embeds import build_lyrics_embed, error_embed, info_embed, success_embed
from szeckbot.ui.views import LyricsView, SearchSelectView
from szeckbot.utils.formatting import escape_discord_md, format_compact_duration
from szeckbot.utils.permissions import can_control_track, ensure_same_voice, is_dj_or_admin

if TYPE_CHECKING:
    from szeckbot.bot import Szeckbot

_MOOD_QUERIES: dict[str, str] = {
    "lofi": "lofi hip hop chill beats instrumental",
    "workout": "high energy workout electronic hype mix",
    "chill": "late night chill R&B ambient indie",
    "acoustic": "acoustic indie folk unplugged sessions",
    "synth": "synthwave retrowave electronic instrumental",
    "ambient": "ambient classical cinematic instrumental focus",
}

_DECADE_QUERIES: dict[str, str] = {
    "1970s": "best classic hits of the 1970s",
    "1980s": "best 1980s synth pop rock classics",
    "1990s": "best 1990s alternative hip hop pop classics",
    "2000s": "best 2000s hits throwback playlist",
    "2010s": "best 2010s top hits essentials",
    "2020s": "top 2020s popular songs hits",
}


class DiscoveryCog(commands.Cog):
    def __init__(self, bot: Szeckbot) -> None:
        self.bot = bot

    @app_commands.command(
        name="search", description="Search for songs and pick from interactive results"
    )
    @app_commands.describe(query="Search keywords", source="Audio provider")
    @app_commands.choices(
        source=[
            app_commands.Choice(name="YouTube", value="youtube"),
            app_commands.Choice(name="SoundCloud", value="soundcloud"),
            app_commands.Choice(name="Bandcamp", value="bandcamp"),
            app_commands.Choice(name="Radio Stations", value="radio"),
        ]
    )
    async def search_cmd(
        self,
        interaction: discord.Interaction,
        query: str,
        source: app_commands.Choice[str] | None = None,
    ) -> None:
        vc = await ensure_same_voice(interaction)
        if vc is None or interaction.guild is None:
            return
        cd = self.bot.cooldowns.check(interaction.guild.id, interaction.user.id, "search")
        if not cd.allowed:
            await interaction.response.send_message(
                embed=error_embed("Slow Down", f"Try again in {cd.retry_after:.1f}s."),
                ephemeral=True,
            )
            return

        settings = await self.bot.settings_repo.get_settings(interaction.guild.id)
        prefs = await self.bot.user_prefs_repo.get_preferences(interaction.user.id)
        loc = resolve_locale(prefs.locale, settings.locale)
        if not is_text_channel_allowed(interaction.channel_id, settings):
            await interaction.response.send_message(
                embed=error_embed(
                    "Channel Restricted", translate("channel_not_allowed", locale=loc)
                ),
                ephemeral=True,
            )
            return
        try:
            check_blocked_content(query, settings)
        except ValueError as exc:
            await interaction.response.send_message(
                embed=error_embed("Moderation Filter", str(exc)),
                ephemeral=True,
            )
            return

        await interaction.response.defer()

        if source is not None:
            provider_source = source.value
            await self.bot.user_prefs_repo.update_preferences(
                interaction.user.id, preferred_source=provider_source
            )
        else:
            provider_source = prefs.preferred_source or "youtube"

        try:
            results = await self.bot.media_resolver.search_tracks(
                query,
                limit=8,
                source=provider_source,
                guild_id=interaction.guild.id,
                enabled_sources_csv=settings.enabled_sources,
                disabled_sources_csv=settings.disabled_sources,
            )
        except ProviderError as exc:
            await interaction.followup.send(
                embed=error_embed("Search Failed", str(exc)),
                ephemeral=True,
            )
            return

        if not results:
            await interaction.followup.send(
                embed=error_embed(
                    "No Results",
                    f"No **{provider_source.title()}** results found for `{query}`.",
                ),
                ephemeral=True,
            )
            return

        target_player = self.bot.players.for_voice(interaction.guild.id, vc.id)
        view = SearchSelectView(
            self.bot,
            results=results,
            user_id=interaction.user.id,
            guild_id=interaction.guild.id,
            channel_id=interaction.channel_id or 0,
            bot_index=target_player.bot_index,
        )
        lines: list[str] = []
        for idx, r in enumerate(results, start=1):
            dur = "LIVE" if r.is_live else format_compact_duration(r.duration)
            safe_t = escape_discord_md(r.title, fallback="Untitled Track")
            safe_a = escape_discord_md(r.artist, fallback="Unknown Artist")
            link = f"[{safe_t}]({r.webpage_url})" if r.webpage_url.startswith("http") else safe_t
            lines.append(f"`{idx:02d}` **{link}** · {safe_a} · `{dur}`")
        embed = info_embed(f"Search Results ({provider_source.title()})", "\n".join(lines))
        if results and results[0].thumbnail_url:
            embed.set_thumbnail(url=results[0].thumbnail_url)
        embed.set_footer(text="Szeckbot • Select one or more tracks from the menu below")
        msg = await interaction.followup.send(embed=embed, view=view, wait=True)
        view.message = msg

    @app_commands.command(name="lyrics", description="Fetch plain or live-synced lyrics via LRCLIB")
    @app_commands.describe(
        query="Song title (defaults to active track)",
        artist="Optional artist name",
        offset="Optional manual sync offset in seconds (-30 to +30)",
    )
    async def lyrics_cmd(
        self,
        interaction: discord.Interaction,
        query: str | None = None,
        artist: str | None = None,
        offset: app_commands.Range[float, -30.0, 30.0] | None = None,
    ) -> None:
        if interaction.guild is None:
            return
        player = self.bot.players.for_interaction(interaction)
        target_query = query
        target_artist = artist
        target_duration: int | None = None
        track_id: str | None = None
        use_live_sync = False

        if not target_query:
            if player.current is None:
                await interaction.response.send_message(
                    embed=error_embed(
                        "No Track", "Play a track or pass a `query` to search lyrics."
                    ),
                    ephemeral=True,
                )
                return
            target_query = player.current.metadata.title
            target_artist = target_artist or player.current.metadata.artist
            target_duration = player.current.metadata.duration
            track_id = player.current.metadata.track_id
            use_live_sync = True

        await interaction.response.defer()
        if offset is not None:
            if not math.isfinite(float(offset)):
                guild_settings = await self.bot.settings_repo.get_settings(interaction.guild.id)
                loc = await resolve_user_locale(
                    self.bot, interaction.user.id, guild_settings.locale
                )
                await interaction.followup.send(
                    embed=error_embed(
                        translate("invalid_offset_title", locale=loc),
                        translate("finite_number_required", locale=loc),
                    ),
                    ephemeral=True,
                )
                return
            effective_offset = max(-30.0, min(30.0, float(offset)))
            await self.bot.user_prefs_repo.update_preferences(
                interaction.user.id, preferred_lyrics_offset=effective_offset
            )
        else:
            prefs = await self.bot.user_prefs_repo.get_preferences(interaction.user.id)
            effective_offset = prefs.preferred_lyrics_offset

        candidates = await self.bot.lyrics_client.search_candidates(
            self.bot.http_session,
            query=target_query,
            artist=target_artist,
            duration=target_duration,
            limit=4,
        )
        if not candidates:
            fallback = await self.bot.lyrics_client.get_lyrics(
                self.bot.http_session,
                query=target_query,
                artist=target_artist,
                duration=target_duration,
            )
            if fallback is not None:
                candidates = [fallback]

        if not candidates:
            settings = await self.bot.settings_repo.get_settings(interaction.guild.id)
            loc = await resolve_user_locale(self.bot, interaction.user.id, settings.locale)
            await interaction.followup.send(
                embed=error_embed(
                    "Lyrics Not Found",
                    translate(
                        "lyrics_not_found",
                        locale=loc,
                        title=escape_discord_md(target_query, max_len=120),
                    ),
                ),
                ephemeral=True,
            )
            return

        result = candidates[0]
        synced = use_live_sync and bool(result.synced_lyrics)
        embed, total_pages = build_lyrics_embed(
            result,
            page=0,
            synced=synced,
            position_seconds=player.playback_position() if use_live_sync else 0.0,
            offset_seconds=effective_offset,
        )
        view = LyricsView(
            self.bot,
            guild_id=interaction.guild.id if use_live_sync else None,
            track_id=track_id,
            result=result,
            total_pages=total_pages,
            synced=synced,
            offset_seconds=effective_offset,
            candidates=candidates,
            bot_index=player.bot_index,
        )
        msg = await interaction.followup.send(embed=embed, view=view, wait=True)
        if synced:
            view.start_sync_loop(msg)

    async def _radio_station_autocomplete(
        self, interaction: discord.Interaction, current: str
    ) -> list[app_commands.Choice[str]]:
        needle = current.strip().lower()
        choices = [
            app_commands.Choice(name=f"{st.name} ({st.genre})"[:100], value=st.key)
            for st in CURATED_STATIONS.values()
            if not needle
            or needle in st.key
            or needle in st.name.lower()
            or needle in st.genre.lower()
        ]
        return choices[:25]

    @app_commands.command(
        name="radio",
        description="Tune into curated live internet radio or search Radio Browser streams",
    )
    @app_commands.describe(station="Curated station (lofi, synthwave, jazz, etc.) or search query")
    @app_commands.autocomplete(station=_radio_station_autocomplete)
    async def live_radio_cmd(self, interaction: discord.Interaction, station: str = "lofi") -> None:
        vc = await ensure_same_voice(interaction)
        if (
            vc is None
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
                    "Channel Restricted", translate("channel_not_allowed", locale=loc)
                ),
                ephemeral=True,
            )
            return
        is_dj = is_dj_or_admin(interaction.user, settings)
        if settings.dj_only_queue and not is_dj:
            await interaction.response.send_message(
                embed=error_embed("DJ-Only Queue", "Only DJs can start radio streams right now."),
                ephemeral=True,
            )
            return
        player = self.bot.players.for_voice(interaction.guild.id, vc.id)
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
                    "Queue Full",
                    f"The server queue has reached its limit ({settings.max_queue_size} tracks).",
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
                    "Queue Limit Reached",
                    f"You have reached your per-user queue limit ({settings.max_user_queue_items} tracks).",
                ),
                ephemeral=True,
            )
            return
        try:
            check_blocked_content(station, settings)
        except ValueError as exc:
            await interaction.response.send_message(
                embed=error_embed("Moderation Filter", str(exc)),
                ephemeral=True,
            )
            return

        await interaction.response.defer()
        try:
            meta = await self.bot.media_resolver.resolve_query(
                f"radio:{station}",
                guild_id=interaction.guild.id,
                enabled_sources_csv=settings.enabled_sources,
                disabled_sources_csv=settings.disabled_sources,
            )
        except ProviderError as exc:
            await interaction.followup.send(
                embed=error_embed("Radio Unavailable", str(exc)),
                ephemeral=True,
            )
            return

        track_meta = meta.tracks[0] if hasattr(meta, "tracks") else meta  # type: ignore[union-attr]
        queued = QueuedTrack(
            metadata=track_meta,
            requester_id=interaction.user.id,
            requester_name=interaction.user.display_name,
            request_channel_id=interaction.channel_id or 0,
        )
        started, pos = await player.enqueue_and_play([queued], vc)
        status_note = "Streaming Live" if started else f"Queued **#{pos[0] if pos else 1}**"
        safe_title = escape_discord_md(track_meta.title, fallback="Untitled Station")
        safe_artist = escape_discord_md(track_meta.artist, fallback="Internet Radio")
        title_link = (
            f"[{safe_title}]({track_meta.webpage_url})"
            if track_meta.webpage_url.startswith("http")
            else safe_title
        )
        embed = success_embed(
            "Live Radio",
            (
                f"### {title_link}\n"
                f"**{safe_artist}**\n"
                f"-# {status_note}  ·  Added by <@{interaction.user.id}>"
            ),
        )
        if track_meta.thumbnail_url:
            embed.set_thumbnail(url=track_meta.thumbnail_url)
        await interaction.followup.send(embed=embed)

    @app_commands.command(
        name="dj",
        description="Describe a mood, genre, or vibe and let Smart DJ queue a matching mix",
    )
    @app_commands.describe(
        prompt="Natural language vibe (e.g. '90s rainy lofi study beats' or 'gym bass hype')",
        apply_filter="Also apply Smart DJ's recommended FFmpeg audio preset",
    )
    async def smart_dj_cmd(
        self,
        interaction: discord.Interaction,
        prompt: str,
        apply_filter: bool = False,
    ) -> None:
        vc = await ensure_same_voice(interaction)
        if (
            vc is None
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
                    "Channel Restricted", translate("channel_not_allowed", locale=loc)
                ),
                ephemeral=True,
            )
            return
        is_dj = is_dj_or_admin(interaction.user, settings)
        if settings.dj_only_queue and not is_dj:
            await interaction.response.send_message(
                embed=error_embed("DJ-Only Queue", "Only DJs can run Smart DJ right now."),
                ephemeral=True,
            )
            return
        dj_player = self.bot.players.for_voice(interaction.guild.id, vc.id)
        if getattr(dj_player, "is_locked_down", False) and not is_dj:
            mins = max(1, (int(getattr(dj_player, "lockdown_remaining_seconds", 60)) + 59) // 60)
            await interaction.response.send_message(
                embed=error_embed(
                    translate("queue_lockdown_title", locale=loc),
                    translate("queue_lockdown_active", locale=loc, minutes=mins),
                ),
                ephemeral=True,
            )
            return
        try:
            check_blocked_content(prompt, settings)
        except ValueError as exc:
            await interaction.response.send_message(
                embed=error_embed("Moderation Filter", str(exc)),
                ephemeral=True,
            )
            return

        await interaction.response.defer()
        plan = await plan_smart_dj(
            prompt,
            session=self.bot.http_session,
            endpoint=self.bot.config.dj_llm_endpoint,
            api_key=self.bot.config.dj_llm_api_key,
            model=self.bot.config.dj_llm_model,
        )

        player = self.bot.players.for_voice(interaction.guild.id, vc.id)
        user_queued = player.queue.count_for_requester(interaction.user.id)
        chosen: list[QueuedTrack] = []
        seen_urls: set[str] = set()
        preferred_source = str(
            getattr(self.bot.config, "default_search_source", "youtube") or "youtube"
        ).lower()
        if getattr(self.bot.config, "disable_youtube", False) and preferred_source == "youtube":
            preferred_source = "soundcloud"
        registry = getattr(self.bot, "provider_registry", None)
        dj_source = preferred_source
        if registry is not None:
            for cand in (preferred_source, "soundcloud", "youtube", "bandcamp", "radio"):
                if registry.is_source_allowed(
                    cand,
                    enabled_sources_csv=settings.enabled_sources,
                    disabled_sources_csv=settings.disabled_sources,
                ):
                    dj_source = cand
                    break

        for q in plan.search_queries:
            if not is_dj and len(player.queue) + len(chosen) >= settings.max_queue_size:
                break
            if (
                not is_dj
                and settings.max_user_queue_items > 0
                and user_queued + len(chosen) >= settings.max_user_queue_items
            ):
                break
            try:
                hits = await self.bot.media_resolver.search_tracks(
                    q,
                    limit=3,
                    source=dj_source,
                    guild_id=interaction.guild.id,
                    enabled_sources_csv=settings.enabled_sources,
                    disabled_sources_csv=settings.disabled_sources,
                )
            except ProviderError:
                continue
            for meta in hits:
                if meta.webpage_url in seen_urls:
                    continue
                if (
                    not is_dj
                    and settings.max_track_duration > 0
                    and meta.duration
                    and meta.duration > settings.max_track_duration
                ):
                    continue
                try:
                    check_blocked_content(
                        f"{meta.title} {meta.artist} {meta.webpage_url}", settings
                    )
                except ValueError:
                    continue
                seen_urls.add(meta.webpage_url)
                chosen.append(
                    QueuedTrack(
                        metadata=meta,
                        requester_id=interaction.user.id,
                        requester_name=interaction.user.display_name,
                        request_channel_id=interaction.channel_id or 0,
                    )
                )
                break
            if len(chosen) >= 4:
                break

        if not chosen:
            await interaction.followup.send(
                embed=error_embed(
                    "Smart DJ Empty",
                    "Could not find playable tracks matching that prompt within server queue limits.",
                ),
                ephemeral=True,
            )
            return

        await player.enqueue_and_play(chosen, vc)
        if apply_filter and plan.suggested_filter in FILTER_PRESETS:
            await player.apply_filter(FILTER_PRESETS[plan.suggested_filter])

        lines: list[str] = []
        for idx, t in enumerate(chosen, start=1):
            dur = "LIVE" if t.metadata.is_live else format_compact_duration(t.metadata.duration)
            safe_t = escape_discord_md(t.metadata.title, fallback="Untitled Track")
            safe_a = escape_discord_md(t.metadata.artist, fallback="Unknown Artist")
            link = (
                f"[{safe_t}]({t.metadata.webpage_url})"
                if t.metadata.webpage_url.startswith("http")
                else safe_t
            )
            lines.append(f"`{idx:02d}` **{link}** · {safe_a} · `{dur}`")
        filter_note = (
            f"-# Applied preset: **{FILTER_PRESETS[plan.suggested_filter].label}**  ·  Added by <@{interaction.user.id}>"
            if apply_filter
            else f"-# Suggested preset: `{plan.suggested_filter}`  ·  Added by <@{interaction.user.id}>"
        )
        embed = success_embed(
            f"Smart DJ — {plan.mood_label}",
            "\n".join(lines) + "\n\n" + filter_note,
        )
        if chosen[0].metadata.thumbnail_url:
            embed.set_thumbnail(url=chosen[0].metadata.thumbnail_url)
        await interaction.followup.send(embed=embed)

    @app_commands.command(
        name="notforme",
        description="Tell Autoplay to avoid the current track and artist ('Not for me')",
    )
    @app_commands.describe(
        skip="Also skip the current track immediately (default: False)",
        undo="Remove a previous 'Not for me' mark for the current track",
    )
    async def notforme_cmd(
        self,
        interaction: discord.Interaction,
        skip: bool = False,
        undo: bool = False,
    ) -> None:
        vc = await ensure_same_voice(interaction, require_bot_connected=True)
        if (
            vc is None
            or interaction.guild is None
            or not isinstance(interaction.user, discord.Member)
        ):
            return
        player = self.bot.players.for_interaction(interaction)
        settings = await self.bot.settings_repo.get_settings(interaction.guild.id)
        loc = await resolve_user_locale(self.bot, interaction.user.id, settings.locale)
        if player.current is None:
            await interaction.response.send_message(
                embed=error_embed("Idle", translate("idle", locale=loc)),
                ephemeral=True,
            )
            return
        skip_repo = getattr(self.bot, "skip_signal_repo", None)
        if skip_repo is None:
            await interaction.response.send_message(
                embed=error_embed("Unavailable", "Autoplay feedback tracking is unavailable."),
                ephemeral=True,
            )
            return
        meta = player.current.metadata
        if undo:
            removed = await skip_repo.remove_dislike(
                guild_id=interaction.guild.id, track_key=meta.webpage_url
            )
            safe_title = escape_discord_md(meta.title, max_len=80)
            msg = (
                translate("not_for_me_undone", locale=loc, title=safe_title)
                if removed
                else f"**{safe_title}** was not marked as Not for me."
            )
            await interaction.response.send_message(
                embed=info_embed("Feedback Updated", msg), ephemeral=True
            )
            return

        await skip_repo.record_dislike(
            guild_id=interaction.guild.id,
            track_key=meta.webpage_url,
            artist=meta.artist or "",
        )
        if skip and can_control_track(interaction.user, player, settings):
            await interaction.response.defer(ephemeral=True)
            await player.skip()
            await interaction.followup.send(
                embed=success_embed(
                    "Not for Me",
                    f"Marked **{escape_discord_md(meta.title, max_len=80)}** to avoid in Autoplay and skipped it.",
                ),
                ephemeral=True,
            )
            return
        await interaction.response.send_message(
            embed=success_embed(
                "Not for Me",
                translate(
                    "not_for_me",
                    locale=loc,
                    title=escape_discord_md(meta.title, max_len=80),
                ),
            ),
            ephemeral=True,
        )


class DiscoverRadioCog(
    commands.GroupCog,
    name="discover",
    description="History-seeded recommendations, radio stations, mood mixes, and decade charts",
):
    def __init__(self, bot: Szeckbot) -> None:
        self.bot = bot
        super().__init__()

    @app_commands.command(
        name="recommendations",
        description="Discover tracks tailored to your server and personal listening history",
    )
    async def recommendations_cmd(self, interaction: discord.Interaction) -> None:
        vc = await ensure_same_voice(interaction)
        if vc is None or interaction.guild is None:
            return
        settings = await self.bot.settings_repo.get_settings(interaction.guild.id)
        prefs = await self.bot.user_prefs_repo.get_preferences(interaction.user.id)
        loc = resolve_locale(prefs.locale, settings.locale)
        if not is_text_channel_allowed(interaction.channel_id, settings):
            await interaction.response.send_message(
                embed=error_embed(
                    "Channel Restricted",
                    translate("channel_not_allowed", locale=loc),
                ),
                ephemeral=True,
            )
            return
        if (
            settings.dj_only_queue
            and isinstance(interaction.user, discord.Member)
            and not is_dj_or_admin(interaction.user, settings)
        ):
            await interaction.response.send_message(
                embed=error_embed(
                    "DJ Mode Active",
                    translate("permission_dj_only", locale=loc),
                ),
                ephemeral=True,
            )
            return
        player = self.bot.players.for_interaction(interaction)
        if (
            getattr(player, "is_locked_down", False)
            and isinstance(interaction.user, discord.Member)
            and not is_dj_or_admin(interaction.user, settings)
        ):
            mins = max(1, (int(getattr(player, "lockdown_remaining_seconds", 60)) + 59) // 60)
            await interaction.response.send_message(
                embed=error_embed(
                    translate("queue_lockdown_title", locale=loc),
                    translate("queue_lockdown_active", locale=loc, minutes=mins),
                ),
                ephemeral=True,
            )
            return
        await interaction.response.defer()
        seeds = await self.bot.history_repo.get_discovery_seeds(
            guild_id=interaction.guild.id, user_id=interaction.user.id, limit=3
        )
        if not seeds:
            seeds = await self.bot.history_repo.get_discovery_seeds(
                guild_id=interaction.guild.id, user_id=None, limit=3
            )

        if not seeds and player.current is None:
            await interaction.followup.send(
                embed=info_embed(
                    "Not Enough History",
                    "Play a few tracks first or try `/discover mood` or `/discover radio`!",
                ),
                ephemeral=True,
            )
            return

        if seeds:
            seed_track = TrackMetadata(
                track_id=seeds[0].url,
                title=seeds[0].title,
                artist=seeds[0].artist,
                webpage_url=seeds[0].url,
                provider=seeds[0].provider,
                duration=seeds[0].duration,
            )
        else:
            assert player.current is not None
            seed_track = player.current.metadata

        recent_urls = await self.bot.history_repo.get_recent_track_urls(
            interaction.guild.id, limit=25
        )
        raw_candidates = await self.bot.media_resolver.get_related_tracks(
            seed_track,
            exclude_urls=recent_urls,
            limit=8,
            mode="discovery",
        )
        registry = getattr(self.bot, "provider_registry", None)
        candidates = []
        for cand in raw_candidates:
            if registry is not None and not registry.is_source_allowed(
                cand.provider,
                enabled_sources_csv=settings.enabled_sources,
                disabled_sources_csv=settings.disabled_sources,
            ):
                continue
            try:
                check_blocked_content(f"{cand.title} {cand.artist} {cand.webpage_url}", settings)
            except ValueError:
                continue
            candidates.append(cand)
        if not candidates:
            await interaction.followup.send(
                embed=error_embed("No Recommendations", "Could not find related recommendations."),
                ephemeral=True,
            )
            return

        target_player = self.bot.players.for_voice(interaction.guild.id, vc.id)
        view = SearchSelectView(
            self.bot,
            results=candidates,
            user_id=interaction.user.id,
            guild_id=interaction.guild.id,
            channel_id=interaction.channel_id or 0,
            bot_index=target_player.bot_index,
        )
        lines = []
        for idx, r in enumerate(candidates, start=1):
            dur = "LIVE" if r.is_live else format_compact_duration(r.duration)
            safe_t = escape_discord_md(r.title, fallback="Untitled Track")
            safe_a = escape_discord_md(r.artist, fallback="Unknown Artist")
            link = f"[{safe_t}]({r.webpage_url})" if r.webpage_url.startswith("http") else safe_t
            lines.append(f"`{idx:02d}` **{link}** · {safe_a} · `{dur}`")
        embed = info_embed(
            f"Recommended Based on '{seed_track.title}'",
            "\n".join(lines),
        )
        if candidates and candidates[0].thumbnail_url:
            embed.set_thumbnail(url=candidates[0].thumbnail_url)
        embed.set_footer(text="Szeckbot • Select one or more tracks to queue")
        msg = await interaction.followup.send(embed=embed, view=view, wait=True)
        view.message = msg

    @app_commands.command(
        name="radio", description="Start an endless radio mix from a song, artist, or active track"
    )
    @app_commands.describe(seed="Optional song/artist seed (defaults to active track or history)")
    async def radio_cmd(self, interaction: discord.Interaction, seed: str | None = None) -> None:
        vc = await ensure_same_voice(interaction)
        if (
            vc is None
            or interaction.guild is None
            or not isinstance(interaction.user, discord.Member)
        ):
            return
        player = self.bot.players.for_interaction(interaction)
        settings = await self.bot.settings_repo.get_settings(interaction.guild.id)
        if not is_text_channel_allowed(interaction.channel_id, settings):
            prefs = await self.bot.user_prefs_repo.get_preferences(interaction.user.id)
            await interaction.response.send_message(
                embed=error_embed(
                    "Channel Restricted",
                    translate(
                        "channel_not_allowed",
                        locale=resolve_locale(prefs.locale, settings.locale),
                    ),
                ),
                ephemeral=True,
            )
            return
        is_dj = is_dj_or_admin(interaction.user, settings)
        if settings.dj_only_queue and not is_dj:
            await interaction.response.send_message(
                embed=error_embed("DJ-Only Queue", "Only DJs can queue radio tracks right now."),
                ephemeral=True,
            )
            return
        if getattr(player, "is_locked_down", False) and not is_dj:
            prefs = await self.bot.user_prefs_repo.get_preferences(interaction.user.id)
            loc = resolve_locale(prefs.locale, settings.locale)
            mins = max(1, (int(getattr(player, "lockdown_remaining_seconds", 60)) + 59) // 60)
            await interaction.response.send_message(
                embed=error_embed(
                    translate("queue_lockdown_title", locale=loc),
                    translate("queue_lockdown_active", locale=loc, minutes=mins),
                ),
                ephemeral=True,
            )
            return
        if seed:
            try:
                check_blocked_content(seed, settings)
            except ValueError as exc:
                await interaction.response.send_message(
                    embed=error_embed("Moderation Filter", str(exc)),
                    ephemeral=True,
                )
                return

        await interaction.response.defer()
        recent_urls = await self.bot.history_repo.get_recent_track_urls(
            interaction.guild.id, limit=25
        )
        tracks_to_queue: list[QueuedTrack] = []

        seed_track: TrackMetadata
        if seed:
            try:
                resolved = await self.bot.media_resolver.resolve_query(
                    seed,
                    max_playlist_items=1,
                    guild_id=interaction.guild.id,
                    enabled_sources_csv=settings.enabled_sources,
                    disabled_sources_csv=settings.disabled_sources,
                )
                seed_track = resolved.tracks[0] if hasattr(resolved, "tracks") else resolved  # type: ignore[assignment]
            except ProviderError as exc:
                await interaction.followup.send(
                    embed=error_embed("Radio Seed Failed", str(exc)),
                    ephemeral=True,
                )
                return
            tracks_to_queue.append(
                QueuedTrack(
                    metadata=seed_track,
                    requester_id=interaction.user.id,
                    requester_name=interaction.user.display_name,
                    request_channel_id=interaction.channel_id or 0,
                )
            )
        elif player.current is not None:
            seed_track = player.current.metadata
        else:
            seeds = await self.bot.history_repo.get_discovery_seeds(
                guild_id=interaction.guild.id, user_id=None, limit=1
            )
            if not seeds:
                await interaction.followup.send(
                    embed=error_embed(
                        "Radio Seed Needed", "Pass a `seed` song/artist or play a track first."
                    ),
                    ephemeral=True,
                )
                return
            seed_track = TrackMetadata(
                track_id=seeds[0].url,
                title=seeds[0].title,
                artist=seeds[0].artist,
                webpage_url=seeds[0].url,
                provider=seeds[0].provider,
                duration=seeds[0].duration,
            )

        related = await self.bot.media_resolver.get_related_tracks(
            seed_track,
            exclude_urls=recent_urls | {seed_track.webpage_url},
            limit=5,
            mode=settings.autoplay_mode,
        )
        for meta in related:
            tracks_to_queue.append(
                QueuedTrack(
                    metadata=meta,
                    requester_id=interaction.user.id,
                    requester_name=interaction.user.display_name,
                    request_channel_id=interaction.channel_id or 0,
                )
            )

        if not tracks_to_queue:
            await interaction.followup.send(
                embed=error_embed("Radio Unavailable", "Could not build radio station tracks."),
                ephemeral=True,
            )
            return

        target_player = (
            player
            if (not seed and player.current is not None)
            else self.bot.players.for_voice(interaction.guild.id, vc.id)
        )
        user_queued = target_player.queue.count_for_requester(interaction.user.id)
        allowed_tracks: list[QueuedTrack] = []
        registry = getattr(self.bot, "provider_registry", None)
        for qt in tracks_to_queue[:8]:
            if registry is not None and not registry.is_source_allowed(
                qt.metadata.provider,
                enabled_sources_csv=settings.enabled_sources,
                disabled_sources_csv=settings.disabled_sources,
            ):
                continue
            if (
                not is_dj
                and len(target_player.queue) + len(allowed_tracks) >= settings.max_queue_size
            ):
                break
            if (
                not is_dj
                and settings.max_user_queue_items > 0
                and user_queued + len(allowed_tracks) >= settings.max_user_queue_items
            ):
                break
            if (
                not is_dj
                and settings.max_track_duration > 0
                and qt.metadata.duration
                and qt.metadata.duration > settings.max_track_duration
            ):
                continue
            try:
                check_blocked_content(
                    f"{qt.metadata.title} {qt.metadata.artist} {qt.metadata.webpage_url}", settings
                )
            except ValueError:
                continue
            allowed_tracks.append(qt)

        if not allowed_tracks:
            await interaction.followup.send(
                embed=error_embed(
                    "Radio Limit Reached",
                    "No radio tracks could be added within server queue limits.",
                ),
                ephemeral=True,
            )
            return

        async with target_player.lock:
            target_player.autoplay = True
        await target_player.enqueue_and_play(allowed_tracks, vc)
        await interaction.followup.send(
            embed=success_embed(
                "Radio Station Started",
                f"Queued **{len(allowed_tracks)}** tracks inspired by **{seed_track.title}** with Autoplay enabled.",
            )
        )

    @app_commands.command(name="mood", description="Browse curated tracks by listening mood")
    @app_commands.choices(
        mood=[
            app_commands.Choice(name="Focus / Lo-Fi", value="lofi"),
            app_commands.Choice(name="Workout / Hype", value="workout"),
            app_commands.Choice(name="Chill / Late Night", value="chill"),
            app_commands.Choice(name="Acoustic / Indie", value="acoustic"),
            app_commands.Choice(name="Electronic / Synth", value="synth"),
            app_commands.Choice(name="Ambient / Classical", value="ambient"),
        ]
    )
    async def mood_cmd(
        self, interaction: discord.Interaction, mood: app_commands.Choice[str]
    ) -> None:
        vc = await ensure_same_voice(interaction)
        if vc is None or interaction.guild is None:
            return
        settings = await self.bot.settings_repo.get_settings(interaction.guild.id)
        if not is_text_channel_allowed(interaction.channel_id, settings):
            prefs = await self.bot.user_prefs_repo.get_preferences(interaction.user.id)
            await interaction.response.send_message(
                embed=error_embed(
                    "Channel Restricted",
                    translate(
                        "channel_not_allowed",
                        locale=resolve_locale(prefs.locale, settings.locale),
                    ),
                ),
                ephemeral=True,
            )
            return
        await interaction.response.defer()
        query = _MOOD_QUERIES.get(mood.value, mood.name)
        try:
            results = await self.bot.media_resolver.search_tracks(
                query,
                limit=8,
                guild_id=interaction.guild.id,
                enabled_sources_csv=settings.enabled_sources,
                disabled_sources_csv=settings.disabled_sources,
            )
        except ProviderError as exc:
            await interaction.followup.send(
                embed=error_embed("Discovery Failed", str(exc)),
                ephemeral=True,
            )
            return
        if not results:
            await interaction.followup.send(
                embed=error_embed(
                    "No Results",
                    f"No tracks found for the **{mood.name}** mood right now. Try another mood or `/search`.",
                ),
                ephemeral=True,
            )
            return

        target_player = self.bot.players.for_voice(interaction.guild.id, vc.id)
        view = SearchSelectView(
            self.bot,
            results=results,
            user_id=interaction.user.id,
            guild_id=interaction.guild.id,
            channel_id=interaction.channel_id or 0,
            bot_index=target_player.bot_index,
        )
        lines = [f"`{idx}.` **{r.title}** — {r.artist}" for idx, r in enumerate(results, start=1)]
        embed = info_embed(f"Mood Discovery — {mood.name}", "\n".join(lines))
        embed.set_footer(text="Select one or more tracks to queue.")
        msg = await interaction.followup.send(embed=embed, view=view, wait=True)
        view.message = msg

    @app_commands.command(name="decade", description="Browse classic tracks from a chosen decade")
    @app_commands.choices(
        decade=[
            app_commands.Choice(name="1970s", value="1970s"),
            app_commands.Choice(name="1980s", value="1980s"),
            app_commands.Choice(name="1990s", value="1990s"),
            app_commands.Choice(name="2000s", value="2000s"),
            app_commands.Choice(name="2010s", value="2010s"),
            app_commands.Choice(name="2020s", value="2020s"),
        ]
    )
    async def decade_cmd(
        self, interaction: discord.Interaction, decade: app_commands.Choice[str]
    ) -> None:
        vc = await ensure_same_voice(interaction)
        if vc is None or interaction.guild is None:
            return
        settings = await self.bot.settings_repo.get_settings(interaction.guild.id)
        if not is_text_channel_allowed(interaction.channel_id, settings):
            prefs = await self.bot.user_prefs_repo.get_preferences(interaction.user.id)
            await interaction.response.send_message(
                embed=error_embed(
                    "Channel Restricted",
                    translate(
                        "channel_not_allowed",
                        locale=resolve_locale(prefs.locale, settings.locale),
                    ),
                ),
                ephemeral=True,
            )
            return
        await interaction.response.defer()
        query = _DECADE_QUERIES.get(decade.value, f"best {decade.value} hits")
        try:
            results = await self.bot.media_resolver.search_tracks(
                query,
                limit=8,
                guild_id=interaction.guild.id,
                enabled_sources_csv=settings.enabled_sources,
                disabled_sources_csv=settings.disabled_sources,
            )
        except ProviderError as exc:
            await interaction.followup.send(
                embed=error_embed("Discovery Failed", str(exc)),
                ephemeral=True,
            )
            return
        if not results:
            await interaction.followup.send(
                embed=error_embed(
                    "No Results",
                    f"No tracks found for the **{decade.name}** decade right now. Try another decade or `/search`.",
                ),
                ephemeral=True,
            )
            return

        target_player = self.bot.players.for_voice(interaction.guild.id, vc.id)
        view = SearchSelectView(
            self.bot,
            results=results,
            user_id=interaction.user.id,
            guild_id=interaction.guild.id,
            channel_id=interaction.channel_id or 0,
            bot_index=target_player.bot_index,
        )
        lines = [f"`{idx}.` **{r.title}** — {r.artist}" for idx, r in enumerate(results, start=1)]
        embed = info_embed(f"Decade Discovery — {decade.name}", "\n".join(lines))
        embed.set_footer(text="Select one or more tracks to queue.")
        msg = await interaction.followup.send(embed=embed, view=view, wait=True)
        view.message = msg


class FilterCog(
    commands.GroupCog,
    name="filter",
    description="Real-time FFmpeg audio filters, 10-band EQ, and personal presets",
):
    def __init__(self, bot: Szeckbot) -> None:
        self.bot = bot
        super().__init__()

    async def _preset_name_autocomplete(
        self, interaction: discord.Interaction, current: str
    ) -> list[app_commands.Choice[str]]:
        needle = current.strip().lower()
        return [
            app_commands.Choice(name=profile.label, value=key)
            for key, profile in FILTER_PRESETS.items()
            if not needle or needle in key or needle in profile.label.lower()
        ][:25]

    async def _saved_preset_autocomplete(
        self, interaction: discord.Interaction, current: str
    ) -> list[app_commands.Choice[str]]:
        presets = await self.bot.filter_repo.list_presets(interaction.user.id)
        needle = current.strip().lower()
        return [
            app_commands.Choice(name=p.name, value=p.name)
            for p in presets
            if not needle or needle in p.name.lower()
        ][:25]

    @app_commands.command(
        name="preset", description="Apply a built-in real-time audio filter preset"
    )
    @app_commands.autocomplete(name=_preset_name_autocomplete)
    async def preset_cmd(self, interaction: discord.Interaction, name: str) -> None:
        vc = await ensure_same_voice(interaction, require_bot_connected=True)
        if (
            vc is None
            or interaction.guild is None
            or not isinstance(interaction.user, discord.Member)
        ):
            return
        profile = FILTER_PRESETS.get(name.strip().lower())
        if profile is None:
            await interaction.response.send_message(
                embed=error_embed(
                    "Unknown Preset", f"Available presets: {', '.join(FILTER_PRESETS)}"
                ),
                ephemeral=True,
            )
            return
        player = self.bot.players.for_interaction(interaction)
        settings = await self.bot.settings_repo.get_settings(interaction.guild.id)
        loc = await resolve_user_locale(self.bot, interaction.user.id, settings.locale)
        if not can_control_track(interaction.user, player, settings):
            await interaction.response.send_message(
                embed=error_embed(
                    translate("permission_required", locale=loc),
                    translate("permission_dj_or_requester", locale=loc),
                ),
                ephemeral=True,
            )
            return
        await interaction.response.defer()
        await player.apply_filter(profile)
        await interaction.followup.send(
            embed=success_embed(
                "Audio Filter Updated",
                translate("filter_applied", locale=loc, label=profile.label),
            )
        )

    @app_commands.command(
        name="eq",
        description="Apply a custom 10-band graphic equalizer (31Hz to 16kHz, -12 to +12 dB)",
    )
    async def eq_cmd(
        self,
        interaction: discord.Interaction,
        b31: app_commands.Range[float, -12.0, 12.0] = 0.0,
        b62: app_commands.Range[float, -12.0, 12.0] = 0.0,
        b125: app_commands.Range[float, -12.0, 12.0] = 0.0,
        b250: app_commands.Range[float, -12.0, 12.0] = 0.0,
        b500: app_commands.Range[float, -12.0, 12.0] = 0.0,
        b1k: app_commands.Range[float, -12.0, 12.0] = 0.0,
        b2k: app_commands.Range[float, -12.0, 12.0] = 0.0,
        b4k: app_commands.Range[float, -12.0, 12.0] = 0.0,
        b8k: app_commands.Range[float, -12.0, 12.0] = 0.0,
        b16k: app_commands.Range[float, -12.0, 12.0] = 0.0,
    ) -> None:
        vc = await ensure_same_voice(interaction, require_bot_connected=True)
        if (
            vc is None
            or interaction.guild is None
            or not isinstance(interaction.user, discord.Member)
        ):
            return
        player = self.bot.players.for_interaction(interaction)
        settings = await self.bot.settings_repo.get_settings(interaction.guild.id)
        loc = await resolve_user_locale(self.bot, interaction.user.id, settings.locale)
        if not can_control_track(interaction.user, player, settings):
            await interaction.response.send_message(
                embed=error_embed(
                    translate("permission_required", locale=loc),
                    translate("permission_dj_or_requester", locale=loc),
                ),
                ephemeral=True,
            )
            return

        bands = normalize_eq_bands((b31, b62, b125, b250, b500, b1k, b2k, b4k, b8k, b16k))
        current = player.filter_profile
        profile = FilterProfile(
            key="eq" if any(abs(v) > 0.1 for v in bands) else "off",
            speed=current.speed,
            pitch=current.pitch,
            bass=current.bass,
            treble=current.treble,
            loudnorm=current.loudnorm,
            compressor=current.compressor,
            stereo_width=current.stereo_width,
            mono=current.mono,
            vocal_boost=current.vocal_boost,
            reverb=current.reverb,
            echo=current.echo,
            eq_bands=bands,
            label="10-Band Graphic EQ" if any(abs(v) > 0.1 for v in bands) else "Off",
        )
        await interaction.response.defer()
        await player.apply_filter(profile)
        band_summary = " ".join(
            f"`{lbl}:{val:+.0f}`" for lbl, val in zip(EQ_BAND_LABELS, bands, strict=True)
        )
        await interaction.followup.send(embed=success_embed("10-Band EQ Applied", band_summary))

    @app_commands.command(
        name="custom",
        description="Apply custom speed, pitch, bass, treble, vocal boost, stereo width, and dynamics",
    )
    async def custom_cmd(
        self,
        interaction: discord.Interaction,
        speed: app_commands.Range[float, 0.5, 2.0] = 1.0,
        pitch: app_commands.Range[float, 0.5, 2.0] = 1.0,
        bass: app_commands.Range[float, -12.0, 15.0] = 0.0,
        treble: app_commands.Range[float, -12.0, 15.0] = 0.0,
        loudnorm: bool = False,
        vocal_boost: bool = False,
        compressor: bool = False,
        stereo_width: app_commands.Range[float, 0.0, 2.5] = 1.0,
        mono: bool = False,
        reverb: app_commands.Range[float, 0.0, 1.0] = 0.0,
        echo: bool = False,
    ) -> None:
        vc = await ensure_same_voice(interaction, require_bot_connected=True)
        if (
            vc is None
            or interaction.guild is None
            or not isinstance(interaction.user, discord.Member)
        ):
            return
        player = self.bot.players.for_interaction(interaction)
        settings = await self.bot.settings_repo.get_settings(interaction.guild.id)
        loc = await resolve_user_locale(self.bot, interaction.user.id, settings.locale)
        if not can_control_track(interaction.user, player, settings):
            await interaction.response.send_message(
                embed=error_embed(
                    translate("permission_required", locale=loc),
                    translate("permission_dj_or_requester", locale=loc),
                ),
                ephemeral=True,
            )
            return

        s, p, b, t = clamp_filter_values(speed=speed, pitch=pitch, bass=bass, treble=treble)
        sw, rev = clamp_extended_values(stereo_width=stereo_width, reverb=reverb)
        profile = FilterProfile(
            key="custom",
            speed=s,
            pitch=p,
            bass=b,
            treble=t,
            loudnorm=loudnorm,
            vocal_boost=vocal_boost,
            compressor=compressor,
            stereo_width=sw,
            mono=mono,
            reverb=rev,
            echo=echo,
            label=f"Custom ({s:.2f}x, {p:.2f}p)",
        )
        await interaction.response.defer()
        await player.apply_filter(profile)
        await interaction.followup.send(
            embed=success_embed(
                "Custom Filter Applied",
                f"Speed: `{s:.2f}x` • Pitch: `{p:.2f}x` • Bass: `{b:+.1f}dB` • Treble: `{t:+.1f}dB`\n"
                f"Vocal: `{vocal_boost}` • Compressor: `{compressor}` • Width: `{sw:.2f}` • "
                f"Mono: `{mono}` • Reverb: `{rev:.2f}` • Echo: `{echo}` • Loudnorm: `{loudnorm}`",
            )
        )

    @app_commands.command(
        name="save", description="Save your current or specified custom filter as a personal preset"
    )
    async def save_cmd(
        self,
        interaction: discord.Interaction,
        name: str,
        speed: app_commands.Range[float, 0.5, 2.0] | None = None,
        pitch: app_commands.Range[float, 0.5, 2.0] | None = None,
        bass: app_commands.Range[float, -12.0, 15.0] | None = None,
        treble: app_commands.Range[float, -12.0, 15.0] | None = None,
        loudnorm: bool | None = None,
    ) -> None:
        if interaction.guild is None:
            return
        current = self.bot.players.for_interaction(interaction).filter_profile
        s, p, b, t = clamp_filter_values(
            speed=current.speed if speed is None else speed,
            pitch=current.pitch if pitch is None else pitch,
            bass=current.bass if bass is None else bass,
            treble=current.treble if treble is None else treble,
        )
        ln = current.loudnorm if loudnorm is None else loudnorm
        extra = json.dumps(
            {
                "compressor": current.compressor,
                "stereo_width": current.stereo_width,
                "mono": current.mono,
                "vocal_boost": current.vocal_boost,
                "reverb": current.reverb,
                "echo": current.echo,
                "eq_bands": list(current.eq_bands),
            }
        )
        try:
            saved = await self.bot.filter_repo.save_preset(
                user_id=interaction.user.id,
                name=name,
                filter_key=current.key
                if speed is None and pitch is None and bass is None and treble is None
                else "custom",
                speed=s,
                pitch=p,
                bass=b,
                treble=t,
                loudnorm=ln,
                extra_json=extra,
            )
            await interaction.response.send_message(
                embed=success_embed("Filter Preset Saved", f"Saved **{saved.name}**."),
                ephemeral=True,
            )
        except ValueError as exc:
            await interaction.response.send_message(
                embed=error_embed("Save Failed", str(exc)),
                ephemeral=True,
            )

    @app_commands.command(name="load", description="Load one of your saved custom filter presets")
    @app_commands.autocomplete(name=_saved_preset_autocomplete)
    async def load_cmd(self, interaction: discord.Interaction, name: str) -> None:
        vc = await ensure_same_voice(interaction, require_bot_connected=True)
        if (
            vc is None
            or interaction.guild is None
            or not isinstance(interaction.user, discord.Member)
        ):
            return
        preset = await self.bot.filter_repo.get_preset(interaction.user.id, name)
        if preset is None:
            await interaction.response.send_message(
                embed=error_embed("Not Found", f"No saved filter preset named **{name}**."),
                ephemeral=True,
            )
            return
        player = self.bot.players.for_interaction(interaction)
        settings = await self.bot.settings_repo.get_settings(interaction.guild.id)
        loc = await resolve_user_locale(self.bot, interaction.user.id, settings.locale)
        if not can_control_track(interaction.user, player, settings):
            await interaction.response.send_message(
                embed=error_embed(
                    translate("permission_required", locale=loc),
                    translate("permission_dj_or_requester", locale=loc),
                ),
                ephemeral=True,
            )
            return
        extra: dict[str, object] = {}
        try:
            parsed = json.loads(preset.extra_json or "{}")
            if isinstance(parsed, dict):
                extra = parsed
        except json.JSONDecodeError:
            extra = {}

        sw, rev = clamp_extended_values(
            stereo_width=finite_float(extra.get("stereo_width"), 1.0),
            reverb=finite_float(extra.get("reverb"), 0.0),
        )
        raw_eq = extra.get("eq_bands")
        eq = normalize_eq_bands(raw_eq if isinstance(raw_eq, list) else None)
        profile = FilterProfile(
            key=preset.filter_key,
            speed=preset.speed,
            pitch=preset.pitch,
            bass=preset.bass,
            treble=preset.treble,
            loudnorm=preset.loudnorm,
            compressor=bool(extra.get("compressor", False)),
            stereo_width=sw,
            mono=bool(extra.get("mono", False)),
            vocal_boost=bool(extra.get("vocal_boost", False)),
            reverb=rev,
            echo=bool(extra.get("echo", False)),
            eq_bands=eq,
            label=preset.name,
        )
        await interaction.response.defer()
        await player.apply_filter(profile)
        await interaction.followup.send(
            embed=success_embed(
                "Loaded Filter Preset",
                translate("filter_applied", locale=loc, label=preset.name),
            )
        )

    @app_commands.command(name="list", description="List your saved personal filter presets")
    async def list_cmd(self, interaction: discord.Interaction) -> None:
        presets = await self.bot.filter_repo.list_presets(interaction.user.id)
        if not presets:
            await interaction.response.send_message(
                embed=info_embed(
                    "Saved Filter Presets", "No saved presets yet. Use `/filter save`."
                ),
                ephemeral=True,
            )
            return
        lines = [
            f"• **{p.name}** — key=`{p.filter_key}` speed=`{p.speed:.2f}` pitch=`{p.pitch:.2f}` bass=`{p.bass:+.1f}` treble=`{p.treble:+.1f}`"
            for p in presets
        ]
        await interaction.response.send_message(
            embed=info_embed("Your Filter Presets", "\n".join(lines)),
            ephemeral=True,
        )

    @app_commands.command(name="delete", description="Delete one of your saved filter presets")
    @app_commands.autocomplete(name=_saved_preset_autocomplete)
    async def delete_cmd(self, interaction: discord.Interaction, name: str) -> None:
        deleted = await self.bot.filter_repo.delete_preset(interaction.user.id, name)
        if deleted:
            await interaction.response.send_message(
                embed=info_embed("Preset Deleted", f"Deleted filter preset **{name}**."),
                ephemeral=True,
            )
        else:
            await interaction.response.send_message(
                embed=error_embed("Not Found", f"No saved filter preset named **{name}**."),
                ephemeral=True,
            )


async def setup(bot: Szeckbot) -> None:
    await bot.add_cog(DiscoveryCog(bot))
    await bot.add_cog(DiscoverRadioCog(bot))
    await bot.add_cog(FilterCog(bot))
