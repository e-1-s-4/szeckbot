"""Podcast RSS/Atom playback with per-user resume positions."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any
from urllib.parse import urlparse

import discord
from discord import app_commands
from discord.ext import commands

from szeckbot.audio.queue import QueuedTrack
from szeckbot.i18n import resolve_locale, resolve_user_locale, translate
from szeckbot.providers.models import ProviderError, TrackMetadata
from szeckbot.providers.podcast_provider import PodcastEpisode, PodcastFeed
from szeckbot.security.moderation import check_blocked_content, is_text_channel_allowed
from szeckbot.security.ssrf import SSRFError, validate_http_url_async
from szeckbot.ui.embeds import error_embed, info_embed, success_embed
from szeckbot.utils.formatting import escape_discord_md, format_compact_duration
from szeckbot.utils.permissions import ensure_same_voice, is_dj_or_admin

if TYPE_CHECKING:
    from szeckbot.bot import Szeckbot

logger = logging.getLogger(__name__)


class PodcastCog(
    commands.GroupCog,
    name="podcast",
    description="Play podcast RSS/Atom feeds with resume positions",
):
    def __init__(self, bot: Szeckbot) -> None:
        self.bot = bot
        super().__init__()

    async def _loc(self, interaction: discord.Interaction, guild_locale: str = "") -> str:
        return await resolve_user_locale(self.bot, interaction.user.id, guild_locale)

    def _podcast_allowed(self, settings: Any) -> bool:
        registry = getattr(self.bot, "provider_registry", None)
        if registry is None:
            return True
        return bool(
            registry.is_source_allowed(
                "podcast",
                enabled_sources_csv=str(getattr(settings, "enabled_sources", "") or ""),
                disabled_sources_csv=str(getattr(settings, "disabled_sources", "") or ""),
            )
        )

    @app_commands.command(
        name="episodes",
        description="List recent episodes from a podcast RSS/Atom feed (newest first)",
    )
    @app_commands.describe(
        feed_url="Public RSS or Atom podcast feed URL",
        limit="How many episodes to show (1-25)",
    )
    async def episodes_cmd(
        self,
        interaction: discord.Interaction,
        feed_url: str,
        limit: app_commands.Range[int, 1, 25] = 10,
    ) -> None:
        if interaction.guild is None:
            loc = await self._loc(interaction, str(getattr(interaction, "locale", "en")))
            await interaction.response.send_message(
                embed=error_embed(
                    translate("server_only_title", locale=loc),
                    translate("server_only_podcast", locale=loc),
                ),
                ephemeral=True,
            )
            return
        settings = await self.bot.settings_repo.get_settings(interaction.guild.id)
        loc = await self._loc(interaction, settings.locale)
        if not is_text_channel_allowed(interaction.channel_id, settings):
            await interaction.response.send_message(
                embed=error_embed(
                    translate("podcast_error_title", locale=loc),
                    translate("channel_not_allowed", locale=loc),
                ),
                ephemeral=True,
            )
            return
        if not self._podcast_allowed(settings):
            await interaction.response.send_message(
                embed=error_embed(
                    translate("podcast_error_title", locale=loc),
                    translate("source_blocked", locale=loc),
                ),
                ephemeral=True,
            )
            return
        await interaction.response.defer(ephemeral=True)
        try:
            validated = await validate_http_url_async(feed_url.strip()[:2048])
            check_blocked_content(validated, settings)
            feed = await self.bot.podcast_provider.fetch_feed(
                self.bot.http_session, validated, max_items=limit
            )
        except (ProviderError, SSRFError, ValueError) as exc:
            await interaction.followup.send(
                embed=error_embed(translate("podcast_error_title", locale=loc), str(exc)[:300]),
                ephemeral=True,
            )
            return
        progress_records = await self.bot.podcast_repo.list_progress(interaction.user.id, limit=100)
        progress_by_key = {rec.episode_key: rec for rec in progress_records}
        podcast_provider = self.bot.podcast_provider
        lines: list[str] = []
        for idx, episode in enumerate(feed.episodes[:limit], start=1):
            dur = format_compact_duration(episode.duration) if episode.duration else "--:--"
            safe_title = escape_discord_md(episode.title, fallback="Untitled Episode", max_len=90)
            key = episode.guid or podcast_provider.episode_track_id(feed.webpage_url, episode)
            resume_note = ""
            rec = progress_by_key.get(key)
            if rec is not None and rec.position_seconds > 0:
                resume_note = f" · ▶ `{format_compact_duration(rec.position_seconds)}`"
            date_note = (
                f" · {escape_discord_md(episode.published, max_len=24)}"
                if episode.published
                else ""
            )
            lines.append(f"`{idx:02d}` **{safe_title}** · `{dur}`{date_note}{resume_note}")
        embed = info_embed(
            translate(
                "podcast_episodes_title",
                locale=loc,
                title=escape_discord_md(feed.title, max_len=100),
            ),
            "\n".join(lines)[:4000]
            + "\n\n"
            + translate(
                "podcast_episodes_footer",
                locale=loc,
                url=validated,
            ),
        )
        if feed.image_url:
            embed.set_thumbnail(url=feed.image_url)
        await interaction.followup.send(embed=embed, ephemeral=True)

    def _select_episode(self, feed: PodcastFeed, selector: str) -> PodcastEpisode | None:
        clean = selector.strip()
        if not clean:
            return feed.episodes[0] if feed.episodes else None
        if clean.isdigit():
            idx = int(clean)
            if 1 <= idx <= len(feed.episodes):
                return feed.episodes[idx - 1]
            return None
        needle = clean.lower()
        for episode in feed.episodes:
            if needle in episode.title.lower():
                return episode
        return None

    async def _play_episode(
        self, interaction: discord.Interaction, feed_url: str, selector: str
    ) -> None:
        vc = await ensure_same_voice(interaction)
        if (
            vc is None
            or interaction.guild is None
            or not isinstance(interaction.user, discord.Member)
        ):
            return
        member = interaction.user
        guild = interaction.guild
        settings = await self.bot.settings_repo.get_settings(guild.id)
        prefs = await self.bot.user_prefs_repo.get_preferences(member.id)
        loc = resolve_locale(prefs.locale, settings.locale)
        if not is_text_channel_allowed(interaction.channel_id, settings):
            await interaction.response.send_message(
                embed=error_embed(
                    translate("podcast_error_title", locale=loc),
                    translate("channel_not_allowed", locale=loc),
                ),
                ephemeral=True,
            )
            return
        is_dj = is_dj_or_admin(member, settings)
        if settings.dj_only_queue and not is_dj:
            await interaction.response.send_message(
                embed=error_embed(
                    translate("dj_only_queue_title", locale=loc),
                    translate("dj_only_queue_body", locale=loc),
                ),
                ephemeral=True,
            )
            return
        if not self._podcast_allowed(settings):
            await interaction.response.send_message(
                embed=error_embed(
                    translate("podcast_error_title", locale=loc),
                    translate("source_blocked", locale=loc),
                ),
                ephemeral=True,
            )
            return
        player = self.bot.players.for_voice(guild.id, vc.id)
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
        cd = self.bot.cooldowns.check(guild.id, member.id, "play")
        if not cd.allowed:
            await interaction.response.send_message(
                embed=error_embed(
                    translate("slow_down_title", locale=loc),
                    translate("podcast_cooldown", locale=loc, seconds=f"{cd.retry_after:.1f}"),
                ),
                ephemeral=True,
            )
            return
        if not is_dj and len(player.queue) >= settings.max_queue_size:
            await interaction.response.send_message(
                embed=error_embed(
                    translate("queue_full_title", locale=loc),
                    translate("queue_full_desc", locale=loc, limit=settings.max_queue_size),
                ),
                ephemeral=True,
            )
            return
        if (
            not is_dj
            and settings.max_user_queue_items > 0
            and player.queue.count_for_requester(member.id) >= settings.max_user_queue_items
        ):
            await interaction.response.send_message(
                embed=error_embed(
                    translate("queue_limit_title", locale=loc),
                    translate("queue_limit_desc", locale=loc, limit=settings.max_user_queue_items),
                ),
                ephemeral=True,
            )
            return

        await interaction.response.defer()
        try:
            validated = await validate_http_url_async(feed_url.strip()[:2048])
            check_blocked_content(validated, settings)
            feed = await self.bot.podcast_provider.fetch_feed(
                self.bot.http_session, validated, max_items=100
            )
            episode = self._select_episode(feed, selector)
            if episode is None:
                await interaction.followup.send(
                    embed=error_embed(
                        translate("podcast_error_title", locale=loc),
                        translate(
                            "podcast_episode_not_found",
                            locale=loc,
                            selector=escape_discord_md(selector, max_len=60),
                            count=len(feed.episodes),
                        ),
                    ),
                    ephemeral=True,
                )
                return
            check_blocked_content(f"{episode.title} {feed.title} {episode.enclosure_url}", settings)
            if (
                not is_dj
                and settings.max_track_duration > 0
                and episode.duration
                and episode.duration > settings.max_track_duration
            ):
                await interaction.followup.send(
                    embed=error_embed(
                        translate("podcast_error_title", locale=loc),
                        translate(
                            "podcast_too_long",
                            locale=loc,
                            minutes=settings.max_track_duration // 60,
                        ),
                    ),
                    ephemeral=True,
                )
                return
            meta: TrackMetadata = await self.bot.podcast_provider.episode_to_track(feed, episode)
        except (ProviderError, SSRFError, ValueError) as exc:
            await interaction.followup.send(
                embed=error_embed(translate("podcast_error_title", locale=loc), str(exc)[:300]),
                ephemeral=True,
            )
            return

        progress = await self.bot.podcast_repo.get_progress(
            member.id, meta.podcast_episode_guid or meta.track_id
        )
        queued = QueuedTrack(
            metadata=meta,
            requester_id=member.id,
            requester_name=member.display_name,
            request_channel_id=interaction.channel_id or 0,
        )
        started_now, positions = await player.enqueue_and_play([queued], vc)
        await self.bot.refresh_now_playing_panel(guild.id, bot_index=player.bot_index)
        safe_title = escape_discord_md(meta.title, fallback="Untitled Episode", max_len=120)
        safe_feed = escape_discord_md(feed.title, fallback="Podcast", max_len=80)
        if started_now:
            body = translate("podcast_queued_started", locale=loc, title=safe_title, feed=safe_feed)
        else:
            pos = positions[0] if positions else len(player.queue)
            body = translate("podcast_queued_queued", locale=loc, title=safe_title, position=pos)
        if progress is not None and progress.position_seconds > 0:
            body += "\n" + translate(
                "podcast_resume_note",
                locale=loc,
                position=format_compact_duration(progress.position_seconds),
            )
        embed = success_embed(translate("podcast_queued_title", locale=loc), body)
        if meta.thumbnail_url:
            embed.set_thumbnail(url=meta.thumbnail_url)
        await interaction.followup.send(embed=embed)

    @app_commands.command(
        name="play",
        description="Queue a podcast episode from an RSS/Atom feed and resume your saved position",
    )
    @app_commands.describe(
        feed_url="Public RSS or Atom podcast feed URL",
        episode="1-based episode number (newest first) or part of the episode title (default 1)",
    )
    async def play_cmd(
        self, interaction: discord.Interaction, feed_url: str, episode: str = "1"
    ) -> None:
        await self._play_episode(interaction, feed_url, episode)

    @app_commands.command(name="latest", description="Play the newest episode from a podcast feed")
    @app_commands.describe(feed_url="Public RSS or Atom podcast feed URL")
    async def latest_cmd(self, interaction: discord.Interaction, feed_url: str) -> None:
        await self._play_episode(interaction, feed_url, "1")

    @app_commands.command(name="progress", description="Show your saved podcast resume positions")
    @app_commands.describe(feed_url="Optional feed URL to filter by")
    async def progress_cmd(
        self, interaction: discord.Interaction, feed_url: str | None = None
    ) -> None:
        loc = await self._loc(
            interaction,
            (
                (await self.bot.settings_repo.get_settings(interaction.guild.id)).locale
                if interaction.guild is not None
                else ""
            ),
        )
        records = await self.bot.podcast_repo.list_progress(interaction.user.id, limit=50)
        feed_filter = (feed_url or "").strip().rstrip("/")
        if feed_filter:
            records = [r for r in records if r.feed_url.rstrip("/") == feed_filter]
        if not records:
            await interaction.response.send_message(
                embed=info_embed(
                    translate("podcast_progress_title", locale=loc),
                    translate("podcast_progress_empty", locale=loc),
                ),
                ephemeral=True,
            )
            return
        lines: list[str] = []
        for rec in records[:15]:
            title = escape_discord_md(rec.episode_title or "Episode", max_len=80)
            dur = f" / {format_compact_duration(rec.duration)}" if rec.duration else ""
            host = urlparse(rec.feed_url).hostname or "podcast"
            lines.append(
                f"• **{title}** — `{format_compact_duration(rec.position_seconds)}{dur}` · `{host}`"
            )
        await interaction.response.send_message(
            embed=info_embed(
                translate("podcast_progress_title", locale=loc),
                "\n".join(lines)[:4000],
            ),
            ephemeral=True,
        )

    @app_commands.command(name="reset", description="Clear your saved podcast resume positions")
    @app_commands.describe(feed_url="Optional feed URL; omit to clear all podcast progress")
    async def reset_cmd(
        self, interaction: discord.Interaction, feed_url: str | None = None
    ) -> None:
        loc = await self._loc(
            interaction,
            (
                (await self.bot.settings_repo.get_settings(interaction.guild.id)).locale
                if interaction.guild is not None
                else ""
            ),
        )
        feed = (feed_url or "").strip().rstrip("/") or None
        cleared = await self.bot.podcast_repo.clear_progress(
            user_id=interaction.user.id, feed_url=feed
        )
        await interaction.response.send_message(
            embed=success_embed(
                translate("podcast_progress_reset_title", locale=loc),
                translate("podcast_progress_cleared", locale=loc, count=cleared),
            ),
            ephemeral=True,
        )


async def setup(bot: Szeckbot) -> None:
    await bot.add_cog(PodcastCog(bot))
