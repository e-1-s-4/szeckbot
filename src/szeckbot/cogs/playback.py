"""Playback, seek, chapters, sleep timer, and request-channel listener cog."""

from __future__ import annotations

import contextlib
import logging
import re
import time
from typing import TYPE_CHECKING, Any

import discord
from discord import app_commands
from discord.ext import commands

from szeckbot.audio.queue import LoopMode, QueuedTrack
from szeckbot.i18n import resolve_interaction_locale, resolve_locale, resolve_user_locale, translate
from szeckbot.providers.models import (
    AgeRestrictedError,
    BotCheckError,
    PlaylistResolution,
    ProviderError,
    ProviderRateLimitError,
    TrackMetadata,
    TrackNotFoundError,
    TrackUnavailableError,
)
from szeckbot.security.moderation import (
    check_blocked_content,
    is_text_channel_allowed,
    log_audit_event,
)
from szeckbot.security.ssrf import SSRFError
from szeckbot.ui.embeds import build_session_embed, error_embed, info_embed, success_embed
from szeckbot.utils.formatting import (
    escape_discord_md,
    format_compact_duration,
    format_duration,
    parse_seek_timestamp,
)
from szeckbot.utils.permissions import (
    can_control_track,
    ensure_same_voice,
    is_dj_or_admin,
)

if TYPE_CHECKING:
    from szeckbot.bot import Szeckbot
    from szeckbot.db.models import GuildSettings

logger = logging.getLogger(__name__)
_AUTOCOMPLETE_TTL_SECONDS = 20.0
_HISTORY_TOKEN_RE = re.compile(r"^#?([1-9]\d{0,9})$")


def _parse_history_id_query(query: str) -> list[int]:
    """Parse explicit history replay queries like '#45', '#45 #16', or '45 16 15'."""
    cleaned = query.strip()
    if not cleaned:
        return []
    tokens = [t for t in re.split(r"[\s,]+", cleaned) if t]
    if not tokens or len(tokens) > 25:
        return []
    has_hash = any(t.startswith("#") for t in tokens)
    if len(tokens) == 1 and not has_hash:
        # Avoid hijacking song title searches like "1999" or "22" without a '#' prefix.
        return []
    ids: list[int] = []
    for tok in tokens:
        match = _HISTORY_TOKEN_RE.match(tok)
        if match is None:
            return []
        ids.append(int(match.group(1)))
    return ids


class PlaybackCog(commands.Cog):
    def __init__(self, bot: Szeckbot) -> None:
        self.bot = bot
        self._ac_cache: dict[tuple[int, int], tuple[float, list[Any], list[Any]]] = {}

    async def _play_query_autocomplete(
        self, interaction: discord.Interaction, current: str
    ) -> list[app_commands.Choice[str]]:
        if interaction.guild is None:
            return []
        needle = current.strip().lower()
        choices: list[app_commands.Choice[str]] = []
        seen_values: set[str] = set()

        cache_key = (interaction.guild.id, interaction.user.id)
        now = time.monotonic()
        cached = self._ac_cache.get(cache_key)
        if cached is not None and (now - cached[0]) <= _AUTOCOMPLETE_TTL_SECONDS:
            history, favs = cached[1], cached[2]
        else:
            history = await self.bot.history_repo.get_guild_history(interaction.guild.id, limit=12)
            favs = await self.bot.favorites_repo.list_favorites(interaction.user.id, limit=12)
            if len(self._ac_cache) > 250:
                self._ac_cache.clear()
            self._ac_cache[cache_key] = (now, history, favs)

        # Recent guild history
        for h in history:
            if h.url in seen_values:
                continue
            if needle and needle not in h.title.lower() and needle not in h.artist.lower():
                continue
            seen_values.add(h.url)
            label = f"History: {h.title}"[:100]
            choices.append(app_commands.Choice(name=label, value=h.url[:100]))
            if len(choices) >= 10:
                return choices

        # User favorites
        for f in favs:
            if f.url in seen_values:
                continue
            if needle and needle not in f.title.lower() and needle not in f.artist.lower():
                continue
            seen_values.add(f.url)
            label = f"Favorite: {f.title}"[:100]
            choices.append(app_commands.Choice(name=label, value=f.url[:100]))
            if len(choices) >= 20:
                return choices

        return choices[:25]

    async def _seek_autocomplete(
        self, interaction: discord.Interaction, current: str
    ) -> list[app_commands.Choice[str]]:
        if interaction.guild is None:
            return []
        player = self.bot.players.for_interaction(interaction)
        if player.current is None or not player.current.metadata.chapters:
            return []
        needle = current.strip().lower()
        choices: list[app_commands.Choice[str]] = []
        for ch in player.current.metadata.chapters:
            if needle and needle not in ch.title.lower():
                continue
            ts = format_duration(ch.start_time)
            choices.append(
                app_commands.Choice(
                    name=f"{ts} — {ch.title}"[:100],
                    value=str(int(ch.start_time)),
                )
            )
            if len(choices) >= 25:
                break
        return choices

    async def _queue_int_autocomplete(
        self, interaction: discord.Interaction, current: str
    ) -> list[app_commands.Choice[int]]:
        if interaction.guild is None:
            return []
        player = self.bot.players.for_interaction(interaction)
        needle = current.strip().lower()
        choices: list[app_commands.Choice[int]] = []
        for idx, track in enumerate(player.queue.items, start=1):
            label = f"{idx}. {track.metadata.title}"
            if needle and needle not in label.lower():
                continue
            choices.append(app_commands.Choice(name=label[:100], value=idx))
            if len(choices) >= 25:
                break
        return choices

    @staticmethod
    def _queue_failure_embed(exc: Exception) -> discord.Embed:
        """Build an actionable queue failure embed with next-step guidance."""
        detail = str(exc).strip()[:300]
        if isinstance(exc, TrackNotFoundError):
            hint = (
                "Check the spelling, include the artist name, paste a direct song URL, "
                "or try `/search`."
            )
            title = "Track Not Found"
        elif isinstance(exc, BotCheckError):
            hint = (
                "The host IP is being challenged by the provider. Try another source, "
                "or ask the bot operator to configure `SZECKBOT_YTDLP_COOKIES_FILE`."
            )
            title = "Provider Blocked"
        elif isinstance(exc, AgeRestrictedError):
            hint = "Try an alternate upload or another source such as SoundCloud."
            title = "Track Age-Restricted"
        elif isinstance(exc, ProviderRateLimitError):
            hint = "Wait a few seconds and try again."
            title = "Rate Limited"
        elif isinstance(exc, TrackUnavailableError):
            hint = (
                "Try `/search` for an alternate upload, another source like SoundCloud, "
                "or a direct audio URL/attachment."
            )
            title = "Track Unavailable"
        elif isinstance(exc, ProviderError):
            hint = (
                "Try again shortly, or use `/search`, a direct audio URL, or upload an "
                "audio attachment with `/play`."
            )
            title = "Could Not Queue Track"
        elif isinstance(exc, ValueError):
            hint = (
                "Make sure the link is a public song or playlist URL, or search by "
                "song name with `/play`."
            )
            title = "Could Not Queue Track"
        else:
            hint = (
                "Try again in a moment. If it keeps failing, run `/diagnostics` or ask "
                "the bot operator to check `szeckbot --check`."
            )
            title = "Could Not Queue Track"
        body = f"{detail}\n\n**Try:** {hint}" if detail else f"**Try:** {hint}"
        return error_embed(title, body)

    async def _enqueue_from_source(
        self,
        *,
        guild: discord.Guild,
        member: discord.Member,
        voice_channel: discord.VoiceChannel | discord.StageChannel,
        channel_id: int,
        query: str | None,
        attachment: discord.Attachment | None,
        play_next: bool = False,
    ) -> discord.Embed:
        embed, _ = await self._enqueue_from_source_with_state(
            guild=guild,
            member=member,
            voice_channel=voice_channel,
            channel_id=channel_id,
            query=query,
            attachment=attachment,
            play_next=play_next,
        )
        return embed

    async def _enqueue_from_source_with_state(
        self,
        *,
        guild: discord.Guild,
        member: discord.Member,
        voice_channel: discord.VoiceChannel | discord.StageChannel,
        channel_id: int,
        query: str | None,
        attachment: discord.Attachment | None,
        play_next: bool = False,
    ) -> tuple[discord.Embed, bool]:
        player = self.bot.players.for_voice(guild.id, voice_channel.id)
        settings = await self.bot.settings_repo.get_settings(guild.id)
        prefs = await self.bot.user_prefs_repo.get_preferences(member.id)
        loc = resolve_locale(prefs.locale, settings.locale)
        is_dj = is_dj_or_admin(member, settings)

        if (
            channel_id
            and settings.request_channel_id != channel_id
            and not is_text_channel_allowed(channel_id, settings)
        ):
            return error_embed(
                translate("disc_channel_restricted_f69032", locale=loc),
                translate("channel_not_allowed", locale=loc),
            ), False

        if settings.dj_only_queue and not is_dj:
            return error_embed(
                translate("dj_only_queue_title", locale=loc),
                translate("dj_only_queue_body", locale=loc),
            ), False
        if getattr(player, "is_locked_down", False) and not is_dj:
            mins = max(1, (int(getattr(player, "lockdown_remaining_seconds", 60)) + 59) // 60)
            return error_embed(
                translate("queue_lockdown_title", locale=loc),
                translate("queue_lockdown_active", locale=loc, minutes=mins),
            ), False

        if query:
            check_blocked_content(query, settings)
        if attachment is not None and attachment.filename:
            check_blocked_content(attachment.filename, settings)

        if not is_dj and len(player.queue) >= settings.max_queue_size:
            return error_embed(
                translate("queue_full_title", locale=loc),
                translate(
                    "play_the_queue_has_reached_the_c6eff2", locale=loc, v0=settings.max_queue_size
                ),
            ), False

        user_queued = player.queue.count_for_requester(member.id)
        if (
            not is_dj
            and settings.max_user_queue_items > 0
            and user_queued >= settings.max_user_queue_items
        ):
            return error_embed(
                translate("play_personal_queue_limit_68a19a", locale=loc),
                translate(
                    "play_you_already_have_tracks_queued_d19d21",
                    locale=loc,
                    user_queued=user_queued,
                    v1=settings.max_user_queue_items,
                ),
            ), False

        tracks_meta: list[TrackMetadata] = []
        playlist_title: str | None = None
        truncated = False

        if attachment is not None:
            meta = await self.bot.direct_provider.from_attachment(
                attachment_id=attachment.id,
                filename=attachment.filename,
                url=attachment.url,
                content_type=attachment.content_type,
            )
            tracks_meta.append(meta)
        elif query:
            history_ids = _parse_history_id_query(query)
            if history_ids and callable(getattr(self.bot.history_repo, "get_by_ids", None)):
                hist_records = await self.bot.history_repo.get_by_ids(guild.id, history_ids)
                if not hist_records:
                    return error_embed(
                        translate("play_history_track_not_found_7b20fd", locale=loc),
                        translate(
                            "play_no_saved_history_entries_matched_5f48b0",
                            locale=loc,
                            v0=", ".join(f"#{i}" for i in history_ids),
                        ),
                    ), False
                registry = getattr(self.bot, "provider_registry", None)
                allowed_records = []
                for rec in hist_records:
                    if registry is not None and not registry.is_source_allowed(
                        rec.provider,
                        enabled_sources_csv=settings.enabled_sources,
                        disabled_sources_csv=settings.disabled_sources,
                    ):
                        continue
                    allowed_records.append(rec)
                if not allowed_records:
                    return error_embed(
                        translate("play_source_disabled_ea7572", locale=loc),
                        translate("play_none_of_the_selected_history_5fd99b", locale=loc),
                    ), False
                for rec in allowed_records:
                    tracks_meta.append(
                        TrackMetadata(
                            track_id=rec.track_key or rec.url,
                            title=rec.title,
                            artist=rec.artist,
                            webpage_url=rec.url,
                            provider=rec.provider,
                            duration=rec.duration,
                            needs_stream_refresh=True,
                        )
                    )
                if len(tracks_meta) > 1:
                    playlist_title = f"History Replay ({len(tracks_meta)} tracks)"
            else:
                remaining_slots = (
                    100 if is_dj else max(1, settings.max_queue_size - len(player.queue))
                )
                if not is_dj and settings.max_user_queue_items > 0:
                    remaining_slots = min(
                        remaining_slots, max(1, settings.max_user_queue_items - user_queued)
                    )
                resolved = await self.bot.media_resolver.resolve_query(
                    query,
                    max_playlist_items=min(100, remaining_slots),
                    guild_id=guild.id,
                    enabled_sources_csv=settings.enabled_sources,
                    disabled_sources_csv=settings.disabled_sources,
                )
                if isinstance(resolved, PlaylistResolution):
                    playlist_title = resolved.title
                    truncated = resolved.truncated
                    tracks_meta.extend(resolved.tracks)
                else:
                    tracks_meta.append(resolved)
        else:
            return error_embed(
                translate("play_missing_input_c7a058", locale=loc),
                translate("play_provide_a_song_name_url_c31645", locale=loc),
            ), False

        accepted: list[QueuedTrack] = []
        rejected_count = 0
        blocked_count = 0
        user_limit_capped = 0
        queue_full_capped = 0
        max_add_for_user = (
            settings.max_user_queue_items - user_queued
            if (not is_dj and settings.max_user_queue_items > 0)
            else None
        )
        max_add_for_queue = (
            settings.max_queue_size - len(player.queue)
            if (not is_dj and settings.max_queue_size > 0)
            else None
        )
        for meta in tracks_meta:
            candidate_text = f"{meta.title} {meta.artist} {meta.webpage_url}".strip()
            if len(tracks_meta) == 1:
                check_blocked_content(candidate_text, settings)
            else:
                try:
                    check_blocked_content(candidate_text, settings)
                except ValueError:
                    blocked_count += 1
                    continue
            if (
                not is_dj
                and settings.max_track_duration > 0
                and meta.duration
                and meta.duration > settings.max_track_duration
            ):
                rejected_count += 1
                continue
            if max_add_for_queue is not None and len(accepted) >= max_add_for_queue:
                queue_full_capped += 1
                continue
            if max_add_for_user is not None and len(accepted) >= max_add_for_user:
                user_limit_capped += 1
                continue
            accepted.append(
                QueuedTrack(
                    metadata=meta,
                    requester_id=member.id,
                    requester_name=member.display_name,
                    request_channel_id=channel_id,
                )
            )

        if not accepted:
            if blocked_count > 0 and rejected_count == 0 and user_limit_capped == 0:
                return error_embed(
                    translate("play_blocked_content_7ca2d5", locale=loc),
                    translate("play_all_matching_tracks_contained_blocked_0698cb", locale=loc),
                ), False
            if queue_full_capped > 0 and rejected_count == 0 and user_limit_capped == 0:
                return error_embed(
                    translate("queue_full_title", locale=loc),
                    translate(
                        "disc_the_server_queue_has_reached_3c3fee",
                        locale=loc,
                        v0=settings.max_queue_size,
                    ),
                ), False
            if user_limit_capped > 0 and rejected_count == 0:
                return error_embed(
                    translate("queue_limit_title", locale=loc),
                    translate(
                        "disc_you_have_reached_your_per_20e373",
                        locale=loc,
                        v0=settings.max_user_queue_items,
                    ),
                ), False
            max_mins = settings.max_track_duration // 60
            return error_embed(
                translate("play_track_duration_limit_defc0d", locale=loc),
                translate("play_track_exceeds_the_server_s_a7862f", locale=loc, max_mins=max_mins),
            ), False

        started_now, positions = await player.enqueue_and_play(
            accepted, voice_channel, play_next=play_next
        )
        await self.bot.refresh_now_playing_panel(guild.id, bot_index=player.bot_index)

        if playlist_title is not None:
            notes: list[str] = []
            if truncated or user_limit_capped or queue_full_capped:
                notes.append("capped by queue limits")
            if rejected_count:
                notes.append(f"{rejected_count} exceeded max duration")
            if blocked_count:
                notes.append(f"{blocked_count} blocked")
            safe_pl = escape_discord_md(playlist_title, fallback="Playlist")
            line = f"✅ <@{member.id}> · Queued **{len(accepted)}** tracks from **{safe_pl}**"
            if notes:
                line += f"\n-# {' · '.join(notes)}"
            embed = discord.Embed(description=line, color=0x57F287)
            embed.title = "Playlist Queued"
            return embed, bool(started_now)

        first = accepted[0].metadata
        dur_label = "LIVE" if first.is_live else format_compact_duration(first.duration)
        safe_title = escape_discord_md(first.title, fallback="Untitled Track")
        safe_artist = escape_discord_md(first.artist, fallback="Unknown Artist")
        title_link = (
            f"[{safe_title}]({first.webpage_url})"
            if first.webpage_url.startswith("http")
            else safe_title
        )
        if started_now:
            embed = success_embed(
                translate("playing_now", locale=loc),
                (
                    translate(
                        "play_added_by_9392c8",
                        locale=loc,
                        title_link=title_link,
                        safe_artist=safe_artist,
                        v2=member.id,
                        dur_label=dur_label,
                    )
                ),
            )
            if first.thumbnail_url:
                embed.set_thumbnail(url=first.thumbnail_url)
            return embed, True
        pos = positions[0] if positions else len(player.queue)
        embed = discord.Embed(
            description=(
                f"✅ <@{member.id}> · Added **{title_link}**\n"
                f"-# {first.artist or 'Unknown Artist'}  ·  `{dur_label}`  ·  Queue **#{pos}**"
            ),
            color=0x57F287,
        )
        return embed, False

    async def _send_enqueue_reply(
        self,
        interaction: discord.Interaction,
        *,
        guild: discord.Guild,
        voice_channel: discord.VoiceChannel | discord.StageChannel,
        embed: discord.Embed,
        started_now: bool,
    ) -> None:
        settings = await self.bot.settings_repo.get_settings(guild.id)
        player = self.bot.players.for_voice(guild.id, voice_channel.id)
        is_pinned_req = (
            settings.request_channel_id is not None
            and settings.request_channel_id == interaction.channel_id
            and settings.now_playing_channel_id == settings.request_channel_id
        )
        if started_now and player.current is not None and not is_pinned_req:
            if embed.title == "Playlist Queued":
                await interaction.followup.send(embed=embed)
                await self.bot.send_now_playing_panel(
                    guild.id,
                    interaction.channel,  # type: ignore[arg-type]
                    bot_index=player.bot_index,
                )
                return
            await self.bot.send_now_playing_panel(
                guild.id,
                interaction.channel,  # type: ignore[arg-type]
                interaction=interaction,
                bot_index=player.bot_index,
            )
            return
        await interaction.followup.send(embed=embed)

    @app_commands.command(
        name="play", description="Play a song, playlist, URL, or uploaded audio file"
    )
    @app_commands.describe(
        query="Song title, YouTube/SoundCloud/Bandcamp/Spotify/Apple Music/direct URL",
        attachment="Optional uploaded audio file (mp3, flac, wav, ogg, m4a, opus)",
    )
    @app_commands.autocomplete(query=_play_query_autocomplete)
    async def play_cmd(
        self,
        interaction: discord.Interaction,
        query: str | None = None,
        attachment: discord.Attachment | None = None,
    ) -> None:
        loc = await resolve_interaction_locale(self.bot, interaction)
        vc = await ensure_same_voice(interaction)
        if (
            vc is None
            or interaction.guild is None
            or not isinstance(interaction.user, discord.Member)
        ):
            return

        cd = self.bot.cooldowns.check(interaction.guild.id, interaction.user.id, "play")
        if not cd.allowed:
            await interaction.response.send_message(
                embed=error_embed(
                    translate("slow_down_title", locale=loc),
                    translate("disc_try_again_in_s_65bd5e", locale=loc, v0=f"{cd.retry_after:.1f}"),
                ),
                ephemeral=True,
            )
            return

        await interaction.response.defer()
        try:
            embed, started_now = await self._enqueue_from_source_with_state(
                guild=interaction.guild,
                member=interaction.user,
                voice_channel=vc,
                channel_id=interaction.channel_id or 0,
                query=query,
                attachment=attachment,
            )
            await self._send_enqueue_reply(
                interaction,
                guild=interaction.guild,
                voice_channel=vc,
                embed=embed,
                started_now=started_now,
            )
        except (ProviderError, SSRFError, ValueError) as exc:
            await interaction.followup.send(
                embed=self._queue_failure_embed(exc),
                ephemeral=True,
            )
        except Exception as exc:
            logger.warning(
                "Unexpected queue command failure for guild %s: %s",
                interaction.guild.id,
                type(exc).__name__,
                exc_info=exc,
            )
            await interaction.followup.send(
                embed=self._queue_failure_embed(exc),
                ephemeral=True,
            )

    @app_commands.command(
        name="playnext", description="Queue a track to play immediately after the current one"
    )
    @app_commands.describe(query="Song title or URL")
    @app_commands.autocomplete(query=_play_query_autocomplete)
    async def playnext_cmd(self, interaction: discord.Interaction, query: str) -> None:
        loc = await resolve_interaction_locale(self.bot, interaction)
        vc = await ensure_same_voice(interaction)
        if (
            vc is None
            or interaction.guild is None
            or not isinstance(interaction.user, discord.Member)
        ):
            return
        cd = self.bot.cooldowns.check(interaction.guild.id, interaction.user.id, "play")
        if not cd.allowed:
            await interaction.response.send_message(
                embed=error_embed(
                    translate("slow_down_title", locale=loc),
                    translate("disc_try_again_in_s_65bd5e", locale=loc, v0=f"{cd.retry_after:.1f}"),
                ),
                ephemeral=True,
            )
            return
        await interaction.response.defer()
        try:
            embed, started_now = await self._enqueue_from_source_with_state(
                guild=interaction.guild,
                member=interaction.user,
                voice_channel=vc,
                channel_id=interaction.channel_id or 0,
                query=query,
                attachment=None,
                play_next=True,
            )
            await self._send_enqueue_reply(
                interaction,
                guild=interaction.guild,
                voice_channel=vc,
                embed=embed,
                started_now=started_now,
            )
        except (ProviderError, SSRFError, ValueError) as exc:
            await interaction.followup.send(
                embed=self._queue_failure_embed(exc),
                ephemeral=True,
            )
        except Exception as exc:
            logger.warning(
                "Unexpected queue command failure for guild %s: %s",
                interaction.guild.id,
                type(exc).__name__,
                exc_info=exc,
            )
            await interaction.followup.send(
                embed=self._queue_failure_embed(exc),
                ephemeral=True,
            )

    @app_commands.command(name="pause", description="Pause the current track")
    async def pause_cmd(self, interaction: discord.Interaction) -> None:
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
        if await player.pause():
            await interaction.response.send_message(
                embed=info_embed(
                    translate("state_paused", locale=loc), translate("paused", locale=loc)
                )
            )
        else:
            await interaction.response.send_message(
                embed=error_embed(
                    translate("play_not_playing_d5496a", locale=loc),
                    translate("play_no_audio_is_currently_playing_4a4e76", locale=loc),
                ),
                ephemeral=True,
            )

    @app_commands.command(name="resume", description="Resume a paused track")
    async def resume_cmd(self, interaction: discord.Interaction) -> None:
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
        if await player.resume():
            await interaction.response.send_message(
                embed=success_embed(
                    translate("play_resumed_1da9d3", locale=loc), translate("resumed", locale=loc)
                )
            )
        else:
            await interaction.response.send_message(
                embed=error_embed(
                    translate("play_not_paused_943a34", locale=loc),
                    translate("play_playback_is_not_paused_b672e0", locale=loc),
                ),
                ephemeral=True,
            )

    @app_commands.command(name="skip", description="Skip or vote-skip the current track")
    async def skip_cmd(self, interaction: discord.Interaction) -> None:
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
                embed=error_embed(
                    translate("play_nothing_playing_a40a00", locale=loc),
                    translate("idle", locale=loc),
                ),
                ephemeral=True,
            )
            return

        if can_control_track(interaction.user, player, settings):
            await interaction.response.defer()
            skipped = await player.skip()
            title = skipped.metadata.title if skipped else "Track"
            await interaction.followup.send(
                embed=info_embed(
                    translate("play_skipped_5a000a", locale=loc),
                    translate(
                        "skipped",
                        locale=loc,
                        title=escape_discord_md(title, fallback="Track"),
                    ),
                )
            )
            return

        await interaction.response.defer()
        passed, votes, threshold, target = await player.vote_skip(
            interaction.user.id, vc, settings.vote_skip_ratio
        )
        title = target.metadata.title if target else "Track"
        if passed:
            await interaction.followup.send(
                embed=info_embed(
                    translate("play_vote_skip_passed_e652b0", locale=loc),
                    translate(
                        "skipped",
                        locale=loc,
                        title=escape_discord_md(title, fallback="Track"),
                    )
                    + f" ({votes}/{threshold})",
                )
            )
        else:
            await self.bot.refresh_now_playing_panel(
                interaction.guild.id, bot_index=player.bot_index
            )
            await interaction.followup.send(
                embed=info_embed(
                    translate("play_vote_skip_recorded_1b84c9", locale=loc),
                    translate(
                        "vote_skip_recorded",
                        locale=loc,
                        votes=votes,
                        threshold=threshold,
                        title=escape_discord_md(title, fallback="Track"),
                    ),
                )
            )

    @app_commands.command(
        name="forceskip", description="Force-skip the current track (DJ / Manage Server)"
    )
    async def forceskip_cmd(self, interaction: discord.Interaction) -> None:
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
        if not is_dj_or_admin(interaction.user, settings):
            await interaction.response.send_message(
                embed=error_embed(
                    translate("permission_required", locale=loc),
                    translate("permission_dj_only", locale=loc),
                ),
                ephemeral=True,
            )
            return
        if player.current is None:
            await interaction.response.send_message(
                embed=error_embed(
                    translate("play_nothing_playing_a40a00", locale=loc),
                    translate("idle", locale=loc),
                ),
                ephemeral=True,
            )
            return
        await interaction.response.defer()
        skipped = await player.skip()
        title = skipped.metadata.title if skipped else "Track"
        await log_audit_event(
            self.bot,
            interaction.guild.id,
            "Force Skip",
            f"Force-skipped **{title}**.",
            actor_id=interaction.user.id,
        )
        await interaction.followup.send(
            embed=info_embed(
                translate("play_force_skipped_218275", locale=loc),
                translate(
                    "skipped",
                    locale=loc,
                    title=escape_discord_md(title, fallback="Track"),
                ),
            )
        )

    @app_commands.command(name="previous", description="Play the previous track from history")
    async def previous_cmd(self, interaction: discord.Interaction) -> None:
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
        await interaction.response.defer()
        prev = await player.previous()
        if prev is None:
            await interaction.followup.send(
                embed=error_embed(
                    translate("play_no_previous_track_f134b5", locale=loc),
                    translate("no_history", locale=loc),
                ),
                ephemeral=True,
            )
            return
        await interaction.followup.send(
            embed=success_embed(
                translate("play_playing_previous_dd08e1", locale=loc),
                translate("play_msg_8cc03b", locale=loc, v0=prev.metadata.title),
            )
        )

    @app_commands.command(name="stop", description="Stop playback and clear the queue")
    async def stop_cmd(self, interaction: discord.Interaction) -> None:
        loc = await resolve_interaction_locale(self.bot, interaction)
        vc = await ensure_same_voice(interaction, require_bot_connected=True)
        if (
            vc is None
            or interaction.guild is None
            or not isinstance(interaction.user, discord.Member)
        ):
            return
        player = self.bot.players.for_interaction(interaction)
        settings = await self.bot.settings_repo.get_settings(interaction.guild.id)
        if not can_control_track(interaction.user, player, settings):
            await interaction.response.send_message(
                embed=error_embed(
                    translate("permission_required", locale=loc),
                    translate("play_only_a_dj_or_solo_448c1b", locale=loc),
                ),
                ephemeral=True,
            )
            return
        await interaction.response.defer()
        prefs = await self.bot.user_prefs_repo.get_preferences(interaction.user.id)
        loc = resolve_locale(prefs.locale, settings.locale)
        await player.stop(disconnect=False)
        await log_audit_event(
            self.bot,
            interaction.guild.id,
            "Playback Stopped",
            "Playback stopped and queue cleared via `/stop`.",
            actor_id=interaction.user.id,
        )
        await interaction.followup.send(
            embed=info_embed(
                translate("play_stopped_51e911", locale=loc), translate("stopped", locale=loc)
            )
        )

    @app_commands.command(
        name="leave", description="Stop playback and disconnect Szeckbot from voice"
    )
    async def leave_cmd(self, interaction: discord.Interaction) -> None:
        loc = await resolve_interaction_locale(self.bot, interaction)
        vc = await ensure_same_voice(interaction, require_bot_connected=True)
        if (
            vc is None
            or interaction.guild is None
            or not isinstance(interaction.user, discord.Member)
        ):
            return
        player = self.bot.players.for_interaction(interaction)
        settings = await self.bot.settings_repo.get_settings(interaction.guild.id)
        if not can_control_track(interaction.user, player, settings):
            await interaction.response.send_message(
                embed=error_embed(
                    translate("permission_required", locale=loc),
                    translate("play_only_a_dj_or_solo_2596c0", locale=loc),
                ),
                ephemeral=True,
            )
            return
        await interaction.response.defer()
        prefs = await self.bot.user_prefs_repo.get_preferences(interaction.user.id)
        loc = resolve_locale(prefs.locale, settings.locale)
        await player.stop(disconnect=True)
        await log_audit_event(
            self.bot,
            interaction.guild.id,
            "Voice Disconnected",
            "Bot disconnected from voice channel via `/leave`.",
            actor_id=interaction.user.id,
        )
        await interaction.followup.send(
            embed=info_embed(
                translate("play_disconnected_771e05", locale=loc),
                translate("disconnected", locale=loc),
            )
        )

    @app_commands.command(name="volume", description="Set playback volume (0 to 200%)")
    @app_commands.describe(level="Volume percentage between 0 and 200")
    async def volume_cmd(
        self, interaction: discord.Interaction, level: app_commands.Range[int, 0, 200]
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
        new_vol = await player.set_volume(level)
        await interaction.response.send_message(
            embed=success_embed(
                translate("play_volume_updated_cd9e3b", locale=loc),
                translate("volume_updated", locale=loc, volume=new_vol),
            )
        )

    @app_commands.command(name="loop", description="Set loop mode (off, track, queue)")
    @app_commands.describe(mode="Loop mode")
    @app_commands.choices(
        mode=[
            app_commands.Choice(name="Off", value="off"),
            app_commands.Choice(name="Current Track", value="track"),
            app_commands.Choice(name="Entire Queue", value="queue"),
        ]
    )
    async def loop_cmd(
        self, interaction: discord.Interaction, mode: app_commands.Choice[str]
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
        chosen = LoopMode(mode.value)
        await player.set_loop_mode(chosen)
        loop_key = {
            LoopMode.OFF: "loop_off",
            LoopMode.TRACK: "loop_track",
            LoopMode.QUEUE: "loop_queue",
        }[chosen]
        await interaction.response.send_message(
            embed=success_embed(
                translate("play_loop_mode_updated_482943", locale=loc),
                translate(loop_key, locale=loc),
            )
        )

    @app_commands.command(
        name="autoplay", description="Toggle smart related-track autoplay when the queue ends"
    )
    @app_commands.describe(enabled="Optional explicit on/off state")
    async def autoplay_cmd(
        self, interaction: discord.Interaction, enabled: bool | None = None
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
        target_state = (not player.autoplay) if enabled is None else enabled
        state = await player.set_autoplay(target_state)
        await interaction.response.send_message(
            embed=success_embed(
                translate("play_autoplay_radio_572224", locale=loc),
                translate("autoplay_on" if state else "autoplay_off", locale=loc),
            )
        )

    @app_commands.command(
        name="seek", description="Seek to a timestamp (mm:ss, seconds, +15/-15) or chapter"
    )
    @app_commands.describe(position="Target timestamp (e.g. 1:30, 90, +15, -15) or chapter")
    @app_commands.autocomplete(position=_seek_autocomplete)
    async def seek_cmd(self, interaction: discord.Interaction, position: str) -> None:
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
                embed=error_embed(
                    translate("play_nothing_playing_a40a00", locale=loc),
                    translate("idle", locale=loc),
                ),
                ephemeral=True,
            )
            return
        if not can_control_track(interaction.user, player, settings):
            await interaction.response.send_message(
                embed=error_embed(
                    translate("permission_required", locale=loc),
                    translate("permission_dj_or_requester", locale=loc),
                ),
                ephemeral=True,
            )
            return

        # Match chapter name if non-numeric
        target_seconds: float | None = None
        for ch in player.current.metadata.chapters:
            if ch.title.lower() == position.strip().lower():
                target_seconds = ch.start_time
                break
        if target_seconds is None:
            try:
                target_seconds = parse_seek_timestamp(
                    position, player.playback_position(), player.current.metadata.duration
                )
            except ValueError as exc:
                await interaction.response.send_message(
                    embed=error_embed(
                        translate("play_invalid_timestamp_fa9c02", locale=loc),
                        translate("seek_invalid", locale=loc) + f" ({exc})",
                    ),
                    ephemeral=True,
                )
                return

        await interaction.response.defer()
        try:
            landed = await player.seek(target_seconds)
            await interaction.followup.send(
                embed=success_embed(
                    translate("play_seeked_3c9d1b", locale=loc),
                    translate(
                        "seeked",
                        locale=loc,
                        position=f"`{format_duration(landed)}`",
                    ),
                )
            )
        except Exception as exc:
            message = str(exc)
            key = "seek_live_unavailable" if "live" in message.lower() else None
            await interaction.followup.send(
                embed=error_embed(
                    translate("play_seek_failed_976c3f", locale=loc),
                    translate(key, locale=loc) if key else message,
                ),
                ephemeral=True,
            )

    async def _run_restart(self, interaction: discord.Interaction) -> None:
        loc = await resolve_interaction_locale(self.bot, interaction)
        vc = await ensure_same_voice(interaction, require_bot_connected=True)
        if (
            vc is None
            or interaction.guild is None
            or not isinstance(interaction.user, discord.Member)
        ):
            return
        player = self.bot.players.for_interaction(interaction)
        settings = await self.bot.settings_repo.get_settings(interaction.guild.id)
        if not can_control_track(interaction.user, player, settings):
            await interaction.response.send_message(
                embed=error_embed(
                    translate("permission_required", locale=loc),
                    translate("play_only_a_dj_or_requester_9af2ae", locale=loc),
                ),
                ephemeral=True,
            )
            return
        await interaction.response.defer()
        if await player.restart():
            await interaction.followup.send(
                embed=success_embed(
                    translate("play_restarted_80801e", locale=loc),
                    translate("play_restarted_current_track_from_00_ec749f", locale=loc),
                )
            )
        else:
            await interaction.followup.send(
                embed=error_embed(
                    translate("play_nothing_playing_a40a00", locale=loc),
                    translate("play_no_track_is_currently_playing_fa26b7", locale=loc),
                ),
                ephemeral=True,
            )

    @app_commands.command(
        name="restart", description="Restart the current track from the beginning"
    )
    async def restart_cmd(self, interaction: discord.Interaction) -> None:
        await self._run_restart(interaction)

    @app_commands.command(
        name="replay", description="Replay the current track from the very beginning"
    )
    async def replay_cmd(self, interaction: discord.Interaction) -> None:
        await self._run_restart(interaction)

    @app_commands.command(
        name="join", description="Summon Szeckbot into your current voice channel"
    )
    async def join_cmd(self, interaction: discord.Interaction) -> None:
        loc = await resolve_interaction_locale(self.bot, interaction)
        vc_chan = await ensure_same_voice(interaction)
        if vc_chan is None or interaction.guild is None:
            return
        player = self.bot.players.for_voice(interaction.guild.id, vc_chan.id)
        await interaction.response.defer(ephemeral=True)
        try:
            async with player.lock:
                await player.ensure_voice_connected(vc_chan)
            await interaction.followup.send(
                embed=success_embed(
                    translate("play_connected_c2f9b7", locale=loc),
                    translate(
                        "play_joined_backend_9c9099",
                        locale=loc,
                        v0=vc_chan.name,
                        v1=player.active_backend,
                    ),
                ),
                ephemeral=True,
            )
        except Exception as exc:
            await interaction.followup.send(
                embed=error_embed(translate("play_join_failed_b12761", locale=loc), str(exc)),
                ephemeral=True,
            )

    @app_commands.command(
        name="grab", description="Save the currently playing track details privately"
    )
    async def grab_cmd(self, interaction: discord.Interaction) -> None:
        loc = await resolve_interaction_locale(self.bot, interaction)
        if interaction.guild is None:
            return
        player = self.bot.players.for_interaction(interaction)
        if player.current is None:
            await interaction.response.send_message(
                embed=error_embed(
                    translate("play_nothing_playing_a40a00", locale=loc),
                    translate("play_no_track_is_currently_playing_fa26b7", locale=loc),
                ),
                ephemeral=True,
            )
            return
        meta = player.current.metadata
        pos = format_compact_duration(player.playback_position())
        dur = "LIVE" if meta.is_live else format_compact_duration(meta.duration)
        safe_title = escape_discord_md(meta.title, fallback="Untitled Track")
        safe_artist = escape_discord_md(meta.artist, fallback="Unknown Artist")
        title_link = (
            f"[{safe_title}]({meta.webpage_url})"
            if meta.webpage_url.startswith("http")
            else safe_title
        )
        embed = info_embed(
            translate("play_track_saved_70a2e8", locale=loc),
            (
                translate(
                    "play_source_backend_f49c6d",
                    locale=loc,
                    title_link=title_link,
                    safe_artist=safe_artist,
                    pos=pos,
                    dur=dur,
                    v4=meta.provider,
                    v5=player.active_backend,
                )
            ),
        )
        if meta.thumbnail_url:
            embed.set_thumbnail(url=meta.thumbnail_url)
        await interaction.response.send_message(embed=embed, ephemeral=True)

    @app_commands.command(
        name="skipto", description="Jump directly to a specific track position in the queue"
    )
    @app_commands.describe(position="1-based queue position to jump to")
    @app_commands.autocomplete(position=_queue_int_autocomplete)
    async def skipto_cmd(
        self,
        interaction: discord.Interaction,
        position: app_commands.Range[int, 1, 500],
    ) -> None:
        loc = await resolve_interaction_locale(self.bot, interaction)
        vc = await ensure_same_voice(interaction, require_bot_connected=True)
        if (
            vc is None
            or interaction.guild is None
            or not isinstance(interaction.user, discord.Member)
        ):
            return
        player = self.bot.players.for_interaction(interaction)
        settings = await self.bot.settings_repo.get_settings(interaction.guild.id)
        if not can_control_track(interaction.user, player, settings):
            await interaction.response.send_message(
                embed=error_embed(
                    translate("permission_required", locale=loc),
                    translate("play_only_a_dj_or_requester_cff16d", locale=loc),
                ),
                ephemeral=True,
            )
            return
        await interaction.response.defer()
        try:
            target = await player.jump(position)
            await interaction.followup.send(
                embed=success_embed(
                    translate("play_jumped_158850", locale=loc),
                    translate(
                        "play_now_playing_from_queue_position_87d146",
                        locale=loc,
                        v0=target.metadata.title,
                        position=position,
                    ),
                )
            )
        except Exception as exc:
            await interaction.followup.send(
                embed=error_embed(translate("play_skip_to_failed_5b9ebe", locale=loc), str(exc)),
                ephemeral=True,
            )

    @app_commands.command(
        name="nowplaying", description="Display the interactive Now-Playing control panel"
    )
    async def nowplaying_cmd(self, interaction: discord.Interaction) -> None:
        if interaction.guild is None:
            return
        await interaction.response.defer()
        player = self.bot.players.for_interaction(interaction)
        await self.bot.send_now_playing_panel(
            interaction.guild.id,
            interaction.channel,  # type: ignore[arg-type]
            interaction=interaction,
            bot_index=player.bot_index,
        )

    @app_commands.command(
        name="session", description="View live listening session summary and active configuration"
    )
    async def session_cmd(self, interaction: discord.Interaction) -> None:
        if interaction.guild is None:
            return
        player = self.bot.players.for_interaction(interaction)
        settings = await self.bot.settings_repo.get_settings(interaction.guild.id)
        await interaction.response.send_message(embed=build_session_embed(player, settings))

    @app_commands.command(
        name="chapters", description="View chapters for the currently playing track"
    )
    async def chapters_cmd(self, interaction: discord.Interaction) -> None:
        loc = await resolve_interaction_locale(self.bot, interaction)
        if interaction.guild is None:
            return
        player = self.bot.players.for_interaction(interaction)
        if player.current is None:
            await interaction.response.send_message(
                embed=error_embed(
                    translate("play_nothing_playing_a40a00", locale=loc),
                    translate("play_no_track_is_currently_playing_fa26b7", locale=loc),
                ),
                ephemeral=True,
            )
            return
        chapters = player.current.metadata.chapters
        if not chapters:
            await interaction.response.send_message(
                embed=info_embed(
                    translate("play_no_chapters_d19c5e", locale=loc),
                    translate(
                        "play_has_no_chapter_markers_f78ce9",
                        locale=loc,
                        v0=player.current.metadata.title,
                    ),
                ),
                ephemeral=True,
            )
            return
        lines = [
            f"`{idx}.` `{format_duration(ch.start_time)}` — **{ch.title}**"
            for idx, ch in enumerate(chapters[:25], start=1)
        ]
        await interaction.response.send_message(
            embed=info_embed(
                translate("play_chapters_2cf26e", locale=loc, v0=player.current.metadata.title),
                "\n".join(lines) + "\n\nUse `/seek` to jump directly to a chapter.",
            )
        )

    @app_commands.command(
        name="sleeptimer",
        description="Automatically stop playback and leave after N minutes or track end",
    )
    @app_commands.describe(
        minutes="Minutes until disconnect (1-480, or 0 to cancel)",
        end_of_track="Disconnect right after the current track finishes",
    )
    async def sleeptimer_cmd(
        self,
        interaction: discord.Interaction,
        minutes: app_commands.Range[int, 0, 480] | None = None,
        end_of_track: bool = False,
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

        if end_of_track:
            await player.set_sleep_timer(end_of_track=True)
            await interaction.response.send_message(
                embed=success_embed(
                    translate("play_sleep_timer_set_84925a", locale=loc),
                    translate("sleep_after_track", locale=loc),
                )
            )
            return

        if minutes is None or minutes == 0:
            await player.set_sleep_timer(minutes=0)
            await interaction.response.send_message(
                embed=info_embed(
                    translate("play_sleep_timer_cancelled_de19a6", locale=loc),
                    translate("sleep_off", locale=loc),
                )
            )
            return

        await player.set_sleep_timer(minutes=minutes)
        await interaction.response.send_message(
            embed=success_embed(
                translate("play_sleep_timer_set_84925a", locale=loc),
                translate("sleep_minutes", locale=loc, minutes=minutes),
            )
        )

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message) -> None:
        """Support Dedicated Request Channel mode when configured."""
        if message.author.bot or message.guild is None:
            return
        if not getattr(self.bot.intents, "message_content", False):
            return
        if message.type not in {discord.MessageType.default, discord.MessageType.reply}:
            return
        if message.content.startswith("/") and len(message.content) < 30:
            return

        settings = await self.bot.settings_repo.get_settings(message.guild.id)
        if settings.request_channel_id != message.channel.id:
            return
        loc = await resolve_user_locale(self.bot, message.author.id, settings.locale)

        cooldown = self.bot.cooldowns.check(message.guild.id, message.author.id, "play")
        if not cooldown.allowed:
            notice = await message.channel.send(
                embed=error_embed(
                    translate("slow_down_title", locale=loc),
                    translate(
                        "disc_try_again_in_s_65bd5e", locale=loc, v0=f"{cooldown.retry_after:.1f}"
                    ),
                )
            )
            with contextlib.suppress(Exception):
                await message.delete()
                await notice.delete(delay=6)
            return

        query = message.content.strip()
        audio_att = message.attachments[0] if message.attachments else None
        if not query and audio_att is None:
            return

        member = message.author
        if not isinstance(member, discord.Member) or not member.voice or not member.voice.channel:
            notice = await message.channel.send(
                embed=error_embed(
                    translate("play_join_voice_bf4a5e", locale=loc),
                    translate("play_join_a_voice_channel_to_679ec9", locale=loc, v0=member.mention),
                )
            )
            with contextlib.suppress(Exception):
                await message.delete()
                await notice.delete(delay=6)
            return

        try:
            embed = await self._enqueue_from_source(
                guild=message.guild,
                member=member,
                voice_channel=member.voice.channel,
                channel_id=message.channel.id,
                query=query or None,
                attachment=audio_att,
            )
            reply = await message.channel.send(embed=embed)
            with contextlib.suppress(Exception):
                await reply.delete(delay=8)
        except Exception as exc:
            err_msg = await message.channel.send(
                embed=error_embed(translate("play_request_failed_f01a81", locale=loc), str(exc))
            )
            with contextlib.suppress(Exception):
                await err_msg.delete(delay=8)
        finally:
            with contextlib.suppress(Exception):
                await message.delete()

    def _guild_players(self, guild_id: int) -> list[Any]:
        all_fn = getattr(self.bot.players, "all_for_guild", None)
        if callable(all_fn):
            res = all_fn(guild_id)
            if isinstance(res, (list, tuple)) and res:
                return list(res)
        existing = self.bot.players.get_existing(guild_id)
        return [existing] if existing is not None else []

    @app_commands.command(
        name="tts",
        description="Speak a short message in voice (pauses music, resumes after; off by default)",
    )
    @app_commands.describe(text="Message to speak (up to 200 characters)")
    async def tts_cmd(self, interaction: discord.Interaction, text: str) -> None:
        loc = await resolve_interaction_locale(self.bot, interaction)
        vc = await ensure_same_voice(interaction, require_bot_connected=False)
        if (
            vc is None
            or interaction.guild is None
            or not isinstance(interaction.user, discord.Member)
        ):
            return
        settings = await self.bot.settings_repo.get_settings(interaction.guild.id)
        if not getattr(settings, "tts_enabled", False):
            loc = await resolve_user_locale(self.bot, interaction.user.id, settings.locale)
            await interaction.response.send_message(
                embed=error_embed(
                    translate("play_tts_disabled_b2f6d2", locale=loc),
                    translate("tts_disabled", locale=loc)
                    + " Use `/setup tts enabled:True` to enable it.",
                ),
                ephemeral=True,
            )
            return
        clean = " ".join((text or "").split())
        if not clean:
            await interaction.response.send_message(
                embed=error_embed(
                    translate("play_empty_message_6de188", locale=loc),
                    translate("play_enter_a_short_message_to_d0e846", locale=loc),
                ),
                ephemeral=True,
            )
            return
        if len(clean) > 200:
            await interaction.response.send_message(
                embed=error_embed(
                    translate("play_message_too_long_ff23b7", locale=loc),
                    translate("play_tts_messages_are_limited_to_7b6c2e", locale=loc),
                ),
                ephemeral=True,
            )
            return
        try:
            check_blocked_content(clean, settings)
        except ValueError as exc:
            await interaction.response.send_message(
                embed=error_embed(translate("play_message_blocked_6e20cb", locale=loc), str(exc)),
                ephemeral=True,
            )
            return

        player = self.bot.players.for_interaction(interaction)
        if not can_control_track(interaction.user, player, settings):
            await interaction.response.send_message(
                embed=error_embed(
                    translate("permission_required", locale=loc),
                    translate("play_only_a_dj_server_admin_17578e", locale=loc),
                ),
                ephemeral=True,
            )
            return

        import asyncio
        import os
        import shutil
        import tempfile
        from pathlib import Path as _Path

        synth_bin: str | None = None
        synth_name = ""
        for candidate in ("espeak-ng", "espeak", "pico2wave", "say"):
            found = shutil.which(candidate)
            if found:
                synth_bin = found
                synth_name = candidate
                break
        if synth_bin is None:
            await interaction.response.send_message(
                embed=error_embed(
                    translate("play_tts_engine_missing_029099", locale=loc),
                    translate("play_no_local_speech_synthesizer_is_9ba355", locale=loc),
                ),
                ephemeral=True,
            )
            return

        await interaction.response.defer(ephemeral=True)
        disk_cache = getattr(self.bot, "disk_cache", None)
        cache_key = f"tts:{synth_name}:{clean}"
        cached_audio = None
        if disk_cache is not None:
            with contextlib.suppress(Exception):
                cached_audio = await asyncio.to_thread(disk_cache.get, cache_key, suffix=".wav")
        if cached_audio is not None:
            await player.play_soundboard_clip(str(cached_audio), vc)
            await interaction.followup.send(
                embed=success_embed(
                    translate("play_tts_played_ceed3b", locale=loc),
                    translate(
                        "play_spoke_ad91b8", locale=loc, v0=escape_discord_md(clean, max_len=140)
                    ),
                ),
                ephemeral=True,
            )
            return
        fd, tmp_path = tempfile.mkstemp(prefix="szeckbot_tts_", suffix=".wav")
        os.close(fd)
        play_path = tmp_path
        try:
            if synth_name == "pico2wave":
                cmd = [synth_bin, "-w", tmp_path, "--", clean]
            elif synth_name == "say":
                cmd = [synth_bin, "-o", tmp_path, "--data-format=LEI16@22050", "--", clean]
            else:
                cmd = [synth_bin, "-w", tmp_path, "--", clean]

            proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.PIPE,
            )
            try:
                _, stderr_bytes = await asyncio.wait_for(proc.communicate(), timeout=10.0)
            except TimeoutError:
                proc.kill()
                with contextlib.suppress(Exception):
                    await proc.wait()
                await interaction.followup.send(
                    embed=error_embed(
                        translate("play_tts_timeout_62b246", locale=loc),
                        translate("play_speech_synthesis_took_too_long_fd4d8d", locale=loc),
                    ),
                    ephemeral=True,
                )
                return
            file_size = await asyncio.to_thread(
                lambda p: os.path.getsize(p) if os.path.exists(p) else 0, tmp_path
            )
            if proc.returncode != 0 or file_size == 0:
                detail = stderr_bytes.decode("utf-8", errors="ignore").strip()[:140]
                await interaction.followup.send(
                    embed=error_embed(
                        translate("play_tts_failed_cb0080", locale=loc),
                        translate(
                            "play_could_not_synthesize_speech_3d0b9b",
                            locale=loc,
                            v0=f": {detail}" if detail else ".",
                        ),
                    ),
                    ephemeral=True,
                )
                return

            if disk_cache is not None:
                with contextlib.suppress(Exception):
                    stored = await asyncio.to_thread(
                        disk_cache.put_file, cache_key, _Path(tmp_path), suffix=".wav"
                    )
                    if stored is not None:
                        play_path = str(stored)
            await player.play_soundboard_clip(play_path, vc)
            await interaction.followup.send(
                embed=success_embed(
                    translate("play_tts_played_ceed3b", locale=loc),
                    translate(
                        "play_spoke_ad91b8", locale=loc, v0=escape_discord_md(clean, max_len=140)
                    ),
                ),
                ephemeral=True,
            )
        except Exception as exc:
            await interaction.followup.send(
                embed=error_embed(translate("play_tts_failed_cb0080", locale=loc), str(exc)[:180]),
                ephemeral=True,
            )
        finally:
            with contextlib.suppress(OSError):
                await asyncio.to_thread(
                    lambda p: os.unlink(p) if os.path.exists(p) else None, tmp_path
                )

    @commands.Cog.listener()
    async def on_voice_state_update(
        self,
        member: discord.Member,
        before: discord.VoiceState,
        after: discord.VoiceState,
    ) -> None:
        if self.bot.user is None:
            return
        guild = member.guild

        if member.id == self.bot.user.id:
            existing_fn = getattr(self.bot.players, "get_existing", None)
            player = (
                existing_fn(guild.id) if callable(existing_fn) else self.bot.players.get(guild.id)
            )
            if player is None:
                return
            if before.channel and not after.channel:
                await player.handle_bot_disconnected()
            elif before.channel and after.channel and before.channel != after.channel:
                logger.info(
                    "Moved voice channel %s -> %s",
                    before.channel.id,
                    after.channel.id,
                    extra={"guild_id": guild.id, "event": "voice_move"},
                )
                settings = await self.bot.settings_repo.get_settings(guild.id)
                await player.evaluate_voice_presence(settings)
            return

        cached_settings: GuildSettings | None = None
        for p in self._guild_players(guild.id):
            vc = p.get_voice_client()
            vc_channel = getattr(vc, "channel", None) if vc is not None else None
            if (
                vc is not None
                and vc.is_connected()
                and vc_channel is not None
                and (before.channel == vc_channel or after.channel == vc_channel)
            ):
                if cached_settings is None:
                    cached_settings = await self.bot.settings_repo.get_settings(guild.id)
                await p.evaluate_voice_presence(cached_settings)

    @commands.Cog.listener()
    async def on_guild_channel_delete(self, channel: discord.abc.GuildChannel) -> None:
        if not isinstance(channel, (discord.VoiceChannel, discord.StageChannel)):
            return
        for player in self._guild_players(channel.guild.id):
            vc = player.get_voice_client()
            vc_channel = getattr(vc, "channel", None) if vc is not None else None
            if vc_channel is not None and getattr(vc_channel, "id", None) == channel.id:
                await player.handle_bot_disconnected()


@app_commands.context_menu(name="Add to Queue")
async def add_to_queue_context_menu(
    interaction: discord.Interaction, message: discord.Message
) -> None:
    """Right-click a Discord message containing a song title, link, or audio file to queue it."""
    bot: Szeckbot = interaction.client  # type: ignore[assignment]
    loc = await resolve_interaction_locale(bot, interaction)
    vc = await ensure_same_voice(interaction)
    if vc is None or interaction.guild is None or not isinstance(interaction.user, discord.Member):
        return
    cog = bot.get_cog("PlaybackCog")
    if not isinstance(cog, PlaybackCog):
        await interaction.response.send_message(
            embed=error_embed(
                translate("disc_unavailable_2c9c1f", locale=loc),
                translate("play_playback_cog_is_not_loaded_3d022b", locale=loc),
            ),
            ephemeral=True,
        )
        return

    audio_att = message.attachments[0] if message.attachments else None
    query = message.content.strip() if message.content else ""
    if not query and audio_att is None and message.embeds:
        first_embed = message.embeds[0]
        query = (first_embed.url or first_embed.title or "").strip()

    if not query and audio_att is None:
        await interaction.response.send_message(
            embed=error_embed(
                translate("play_no_media_found_b260c7", locale=loc),
                translate("play_this_message_does_not_contain_ff53b5", locale=loc),
            ),
            ephemeral=True,
        )
        return

    await interaction.response.defer()
    try:
        embed, started_now = await cog._enqueue_from_source_with_state(
            guild=interaction.guild,
            member=interaction.user,
            voice_channel=vc,
            channel_id=interaction.channel_id or 0,
            query=query or None,
            attachment=audio_att,
        )
        await cog._send_enqueue_reply(
            interaction,
            guild=interaction.guild,
            voice_channel=vc,
            embed=embed,
            started_now=started_now,
        )
    except (ProviderError, SSRFError, ValueError) as exc:
        await interaction.followup.send(
            embed=cog._queue_failure_embed(exc),
            ephemeral=True,
        )
    except Exception as exc:
        logger.warning(
            "Unexpected Add to Queue failure for guild %s: %s",
            interaction.guild.id,
            type(exc).__name__,
            exc_info=exc,
        )
        await interaction.followup.send(
            embed=cog._queue_failure_embed(exc),
            ephemeral=True,
        )


async def setup(bot: Szeckbot) -> None:
    await bot.add_cog(PlaybackCog(bot))
    bot.tree.add_command(add_to_queue_context_menu, override=True)
