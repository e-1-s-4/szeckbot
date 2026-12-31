"""Interactive Discord UI views including persistent NowPlayingView."""

from __future__ import annotations

import asyncio
import contextlib
from typing import TYPE_CHECKING, Any, ClassVar, cast

import discord

from szeckbot.audio.filters import FILTER_PRESETS
from szeckbot.audio.queue import LoopMode, QueuedTrack
from szeckbot.audio.state import PlayerState
from szeckbot.db.models import GuildSettings
from szeckbot.db.repositories import TrackInput
from szeckbot.i18n import resolve_interaction_locale, resolve_locale, translate
from szeckbot.providers.models import LyricsResult, TrackMetadata
from szeckbot.security.moderation import check_blocked_content, is_text_channel_allowed
from szeckbot.ui.embeds import (
    PRIMARY_COLOR,
    build_lyrics_embed,
    build_now_playing_embed,
    build_queue_embed,
    error_embed,
    info_embed,
    success_embed,
)
from szeckbot.utils.formatting import format_duration
from szeckbot.utils.permissions import (
    can_control_track,
    ensure_same_voice,
    is_dj_or_admin,
)

if TYPE_CHECKING:
    from szeckbot.audio.player import GuildPlayer
    from szeckbot.bot import Szeckbot


DEFAULT_NP_CONTROLS: tuple[str, ...] = (
    "prev",
    "pause_resume",
    "skip",
    "stop",
    "loop",
    "shuffle",
    "vol_down",
    "vol_up",
    "autoplay",
    "seek_back",
    "seek_fwd",
    "queue",
    "favorite",
    "lyrics",
    "filters",
    "all_fx",
    "dislike",
)
VALID_NP_CONTROLS: frozenset[str] = frozenset(DEFAULT_NP_CONTROLS)
NP_CONTROL_ALIASES: dict[str, str] = {
    "play": "pause_resume",
    "pause": "pause_resume",
    "play_pause": "pause_resume",
    "previous": "prev",
    "next": "skip",
    "volume_down": "vol_down",
    "volume_up": "vol_up",
    "vol-": "vol_down",
    "vol+": "vol_up",
    "rewind": "seek_back",
    "forward": "seek_fwd",
    "fav": "favorite",
    "save": "favorite",
    "filter": "filters",
    "effects": "all_fx",
    "fx": "all_fx",
    "less": "dislike",
    "thumbs_down": "dislike",
    "not_for_me": "dislike",
}


def parse_np_controls(raw: str) -> list[str]:
    """Parse and validate a comma-separated Now-Playing control key list.

    Returns the default ordered controls list when input is empty or invalid.
    """
    if not raw or not raw.strip():
        return list(DEFAULT_NP_CONTROLS)
    selected: list[str] = []
    seen: set[str] = set()
    for token in raw.split(","):
        key = token.strip().lower().replace("-", "_").replace(" ", "_")
        key = NP_CONTROL_ALIASES.get(key, key)
        if key in VALID_NP_CONTROLS and key not in seen:
            seen.add(key)
            selected.append(key)
    return selected if selected else list(DEFAULT_NP_CONTROLS)


class NowPlayingView(discord.ui.View):
    """Persistent Now-Playing control panel surviving bot restarts."""

    def __init__(self, bot: Szeckbot) -> None:
        super().__init__(timeout=None)
        self.bot = bot

    def _control_item_map(self) -> dict[str, discord.ui.Item[Any]]:
        return {
            "prev": self.previous_btn,
            "pause_resume": self.pause_resume_btn,
            "skip": self.skip_btn,
            "stop": self.stop_btn,
            "loop": self.loop_btn,
            "shuffle": self.shuffle_btn,
            "vol_down": self.vol_down_btn,
            "vol_up": self.vol_up_btn,
            "autoplay": self.autoplay_btn,
            "seek_back": self.seek_back_btn,
            "seek_fwd": self.seek_fwd_btn,
            "queue": self.queue_btn,
            "favorite": self.favorite_btn,
            "lyrics": self.lyrics_btn,
            "filters": self.filter_select,
            "all_fx": self.all_effects_btn,
            "dislike": self.dislike_btn,
        }

    def apply_custom_controls(self, raw_controls: str) -> None:
        """Apply server-configured button selection and ordering within Discord's 5x5 limits."""
        if not raw_controls or not raw_controls.strip():
            return
        keys = parse_np_controls(raw_controls)
        item_map = self._control_item_map()
        buttons = [item_map[k] for k in keys if k != "filters" and k in item_map]
        include_filters = "filters" in keys
        self.clear_items()
        row = 0
        col = 0
        for item in buttons:
            if include_filters and row == 3:
                row = 4
                col = 0
            if row > 4:
                break
            item.row = row
            self.add_item(item)
            col += 1
            if col >= 5:
                row += 1
                col = 0
        if include_filters:
            select_item = cast(discord.ui.Select[Any], self.filter_select)
            select_item.row = 3
            self.add_item(select_item)

    def sync_for_player(
        self,
        player: GuildPlayer,
        settings: GuildSettings | None = None,
        *,
        is_favorited: bool = False,
    ) -> NowPlayingView:
        """Synchronize button labels, styles, and disabled states with live player state."""
        has_track = player.current is not None
        is_live = bool(player.current and player.current.metadata.is_live)

        self.previous_btn.disabled = not has_track or len(player.queue.history) == 0
        self.skip_btn.disabled = not has_track
        self.stop_btn.disabled = not has_track
        self.shuffle_btn.disabled = len(player.queue) < 2
        self.seek_back_btn.disabled = not has_track or is_live
        self.seek_fwd_btn.disabled = not has_track or is_live
        self.favorite_btn.disabled = not has_track
        self.lyrics_btn.disabled = not has_track
        self.dislike_btn.disabled = not has_track

        if player.state == PlayerState.PAUSED:
            self.pause_resume_btn.label = "Resume"
            self.pause_resume_btn.emoji = "▶️"
            self.pause_resume_btn.style = discord.ButtonStyle.success
            self.pause_resume_btn.disabled = False
        elif player.state == PlayerState.PLAYING:
            self.pause_resume_btn.label = "Pause"
            self.pause_resume_btn.emoji = "⏸️"
            self.pause_resume_btn.style = discord.ButtonStyle.primary
            self.pause_resume_btn.disabled = False
        else:
            self.pause_resume_btn.label = "Play / Pause"
            self.pause_resume_btn.emoji = "⏯️"
            self.pause_resume_btn.style = discord.ButtonStyle.secondary
            self.pause_resume_btn.disabled = True

        if player.loop_mode == LoopMode.TRACK:
            self.loop_btn.label = "Loop: Track"
            self.loop_btn.emoji = "🔂"
            self.loop_btn.style = discord.ButtonStyle.primary
        elif player.loop_mode == LoopMode.QUEUE:
            self.loop_btn.label = "Loop: Queue"
            self.loop_btn.emoji = "🔁"
            self.loop_btn.style = discord.ButtonStyle.success
        else:
            self.loop_btn.label = "Loop: Off"
            self.loop_btn.emoji = "🔁"
            self.loop_btn.style = discord.ButtonStyle.secondary

        self.autoplay_btn.label = "Autoplay: On" if player.autoplay else "Autoplay"
        self.autoplay_btn.style = (
            discord.ButtonStyle.success if player.autoplay else discord.ButtonStyle.secondary
        )

        self.favorite_btn.style = (
            discord.ButtonStyle.success if is_favorited else discord.ButtonStyle.secondary
        )

        active_key = player.filter_profile.key
        select = cast(discord.ui.Select[Any], self.filter_select)
        for opt in select.options:
            opt.default = opt.value == active_key
        if player.filter_profile.is_active:
            select.placeholder = f"🎛️ Filter: {player.filter_profile.label}"[:100]
        else:
            select.placeholder = "🎛️ Audio Filter Preset..."
        if settings is not None:
            raw_controls = str(getattr(settings, "np_controls", "") or "")
            if raw_controls.strip():
                self.apply_custom_controls(raw_controls)
        return self

    async def _guard_player(
        self, interaction: discord.Interaction
    ) -> tuple[discord.Member, int] | None:
        vc = await ensure_same_voice(interaction, require_bot_connected=True)
        if (
            vc is None
            or interaction.guild is None
            or not isinstance(interaction.user, discord.Member)
        ):
            return None
        return interaction.user, interaction.guild.id

    def _get_player(self, interaction: discord.Interaction, guild_id: int) -> GuildPlayer:
        if interaction.guild is not None:
            return self.bot.players.for_interaction(interaction)
        return self.bot.players.get(guild_id)

    async def _edit_panel_with_favorite(
        self,
        interaction: discord.Interaction,
        player: GuildPlayer,
        settings: object,
        member_id: int,
    ) -> None:
        is_fav = False
        if player.current is not None and getattr(self.bot, "favorites_repo", None) is not None:
            is_fav = await self.bot.favorites_repo.is_favorite(
                member_id, player.current.metadata.webpage_url
            )
        self.sync_for_player(player, settings, is_favorited=is_fav)  # type: ignore[arg-type]
        await interaction.response.edit_message(
            embed=build_now_playing_embed(player, settings, is_favorited=is_fav),  # type: ignore[arg-type]
            view=self,
        )

    @discord.ui.button(
        label="Prev",
        emoji="⏮️",
        style=discord.ButtonStyle.secondary,
        custom_id="szeckbot:np:prev",
        row=0,
    )
    async def previous_btn(
        self, interaction: discord.Interaction, button: discord.ui.Button[NowPlayingView]
    ) -> None:
        loc = await resolve_interaction_locale(self.bot, interaction)
        guarded = await self._guard_player(interaction)
        if guarded is None:
            return
        member, guild_id = guarded
        player = self._get_player(interaction, guild_id)
        settings = await self.bot.settings_repo.get_settings(guild_id)
        if not can_control_track(member, player, settings):
            await interaction.response.send_message(
                embed=error_embed(
                    translate("permission_required", locale=loc),
                    translate("ui_only_a_dj_or_requester_801e04", locale=loc),
                ),
                ephemeral=True,
            )
            return
        await interaction.response.defer()
        prev = await player.previous()
        if prev is None:
            await interaction.followup.send(
                embed=error_embed(
                    translate("ui_no_history_2dd054", locale=loc),
                    translate("no_history", locale=loc),
                ),
                ephemeral=True,
            )
            return
        await interaction.followup.send(
            embed=success_embed(
                translate("play_playing_previous_dd08e1", locale=loc),
                translate("ui_played_8a33e4", locale=loc, v0=prev.metadata.title),
            ),
            ephemeral=True,
        )

    @discord.ui.button(
        label="Play / Pause",
        emoji="⏯️",
        style=discord.ButtonStyle.primary,
        custom_id="szeckbot:np:pause_resume",
        row=0,
    )
    async def pause_resume_btn(
        self, interaction: discord.Interaction, button: discord.ui.Button[NowPlayingView]
    ) -> None:
        loc = await resolve_interaction_locale(self.bot, interaction)
        guarded = await self._guard_player(interaction)
        if guarded is None:
            return
        member, guild_id = guarded
        player = self._get_player(interaction, guild_id)
        settings = await self.bot.settings_repo.get_settings(guild_id)
        if not can_control_track(member, player, settings):
            await interaction.response.send_message(
                embed=error_embed(
                    translate("permission_required", locale=loc),
                    translate("ui_only_a_dj_or_the_59e34f", locale=loc),
                ),
                ephemeral=True,
            )
            return

        if player.state == PlayerState.PLAYING:
            changed = await player.pause()
            if not changed:
                await interaction.response.send_message(
                    embed=error_embed(
                        translate("play_not_playing_d5496a", locale=loc),
                        translate("ui_could_not_pause_right_now_467523", locale=loc),
                    ),
                    ephemeral=True,
                )
                return
        elif player.state == PlayerState.PAUSED:
            changed = await player.resume()
            if not changed:
                await interaction.response.send_message(
                    embed=error_embed(
                        translate("play_not_paused_943a34", locale=loc),
                        translate("ui_could_not_resume_right_now_b2e4c0", locale=loc),
                    ),
                    ephemeral=True,
                )
                return
        else:
            await interaction.response.send_message(
                embed=error_embed(
                    translate("disc_idle_cc1ebd", locale=loc), translate("idle", locale=loc)
                ),
                ephemeral=True,
            )
            return

        await self._edit_panel_with_favorite(interaction, player, settings, member.id)

    @discord.ui.button(
        label="Skip",
        emoji="⏭️",
        style=discord.ButtonStyle.secondary,
        custom_id="szeckbot:np:skip",
        row=0,
    )
    async def skip_btn(
        self, interaction: discord.Interaction, button: discord.ui.Button[NowPlayingView]
    ) -> None:
        loc = await resolve_interaction_locale(self.bot, interaction)
        guarded = await self._guard_player(interaction)
        if guarded is None:
            return
        member, guild_id = guarded
        player = self._get_player(interaction, guild_id)
        settings = await self.bot.settings_repo.get_settings(guild_id)
        if player.current is None:
            await interaction.response.send_message(
                embed=error_embed(
                    translate("disc_idle_cc1ebd", locale=loc),
                    translate("ui_nothing_is_playing_to_skip_4f0b6b", locale=loc),
                ),
                ephemeral=True,
            )
            return

        if can_control_track(member, player, settings):
            await interaction.response.defer()
            skipped = await player.skip()
            title = skipped.metadata.title if skipped else "Track"
            await interaction.followup.send(
                embed=info_embed(
                    translate("play_skipped_5a000a", locale=loc),
                    translate("skipped", locale=loc, title=title),
                ),
                ephemeral=True,
            )
            return

        vc = player.get_voice_client()
        vc_channel = getattr(vc, "channel", None) if vc is not None else None
        await interaction.response.defer(ephemeral=True)
        passed, votes, threshold, target = await player.vote_skip(
            member.id, vc_channel, settings.vote_skip_ratio
        )
        title = target.metadata.title if target else "Track"
        if passed:
            await interaction.followup.send(
                embed=info_embed(
                    translate("play_vote_skip_passed_e652b0", locale=loc),
                    translate(
                        "ui_skipped_votes_cbaa50",
                        locale=loc,
                        title=title,
                        votes=votes,
                        threshold=threshold,
                    ),
                ),
                ephemeral=True,
            )
        else:
            await interaction.followup.send(
                embed=info_embed(
                    translate("play_vote_skip_recorded_1b84c9", locale=loc),
                    translate(
                        "vote_skip_recorded",
                        locale=loc,
                        votes=votes,
                        threshold=threshold,
                        title=title,
                    ),
                ),
                ephemeral=True,
            )

    @discord.ui.button(
        label="Stop",
        emoji="⏹️",
        style=discord.ButtonStyle.danger,
        custom_id="szeckbot:np:stop",
        row=0,
    )
    async def stop_btn(
        self, interaction: discord.Interaction, button: discord.ui.Button[NowPlayingView]
    ) -> None:
        loc = await resolve_interaction_locale(self.bot, interaction)
        guarded = await self._guard_player(interaction)
        if guarded is None:
            return
        member, guild_id = guarded
        player = self._get_player(interaction, guild_id)
        settings = await self.bot.settings_repo.get_settings(guild_id)
        if not can_control_track(member, player, settings):
            await interaction.response.send_message(
                embed=error_embed(
                    translate("permission_required", locale=loc),
                    translate("ui_only_a_dj_or_active_e89a9f", locale=loc),
                ),
                ephemeral=True,
            )
            return
        await interaction.response.defer()
        await player.stop(disconnect=False)
        await interaction.followup.send(
            embed=info_embed(
                translate("play_stopped_51e911", locale=loc),
                translate("ui_playback_stopped_and_the_queue_0c60aa", locale=loc),
            ),
            ephemeral=True,
        )

    @discord.ui.button(
        label="Loop: Off",
        emoji="🔁",
        style=discord.ButtonStyle.secondary,
        custom_id="szeckbot:np:loop",
        row=1,
    )
    async def loop_btn(
        self, interaction: discord.Interaction, button: discord.ui.Button[NowPlayingView]
    ) -> None:
        loc = await resolve_interaction_locale(self.bot, interaction)
        guarded = await self._guard_player(interaction)
        if guarded is None:
            return
        member, guild_id = guarded
        player = self._get_player(interaction, guild_id)
        settings = await self.bot.settings_repo.get_settings(guild_id)
        if not can_control_track(member, player, settings):
            await interaction.response.send_message(
                embed=error_embed(
                    translate("permission_required", locale=loc),
                    translate("ui_only_a_dj_or_track_460ace", locale=loc),
                ),
                ephemeral=True,
            )
            return
        new_mode = await player.set_loop_mode(player.loop_mode.next_mode())
        await self._edit_panel_with_favorite(interaction, player, settings, member.id)
        await interaction.followup.send(
            embed=info_embed(
                translate("ui_loop_mode_6f53b8", locale=loc),
                translate("ui_loop_set_to_b87707", locale=loc, v0=new_mode.value.title()),
            ),
            ephemeral=True,
        )

    @discord.ui.button(
        label="Shuffle",
        emoji="🔀",
        style=discord.ButtonStyle.secondary,
        custom_id="szeckbot:np:shuffle",
        row=1,
    )
    async def shuffle_btn(
        self, interaction: discord.Interaction, button: discord.ui.Button[NowPlayingView]
    ) -> None:
        loc = await resolve_interaction_locale(self.bot, interaction)
        guarded = await self._guard_player(interaction)
        if guarded is None:
            return
        member, guild_id = guarded
        player = self._get_player(interaction, guild_id)
        settings = await self.bot.settings_repo.get_settings(guild_id)
        if not is_dj_or_admin(member, settings) and not can_control_track(member, player, settings):
            await interaction.response.send_message(
                embed=error_embed(
                    translate("permission_required", locale=loc),
                    translate("ui_dj_role_required_to_shuffle_9cefe2", locale=loc),
                ),
                ephemeral=True,
            )
            return
        async with player.lock:
            if len(player.queue) < 2:
                await interaction.response.send_message(
                    embed=error_embed(
                        translate("queu_nothing_to_shuffle_5bed0a", locale=loc),
                        translate("ui_need_at_least_2_queued_92368b", locale=loc),
                    ),
                    ephemeral=True,
                )
                return
            player.queue.shuffle()
            player.schedule_preresolve()
        await self._edit_panel_with_favorite(interaction, player, settings, member.id)

    @discord.ui.button(
        label="Vol -",
        emoji="🔉",
        style=discord.ButtonStyle.secondary,
        custom_id="szeckbot:np:vol_down",
        row=1,
    )
    async def vol_down_btn(
        self, interaction: discord.Interaction, button: discord.ui.Button[NowPlayingView]
    ) -> None:
        await self._adjust_volume(interaction, -10)

    @discord.ui.button(
        label="Vol +",
        emoji="🔊",
        style=discord.ButtonStyle.secondary,
        custom_id="szeckbot:np:vol_up",
        row=1,
    )
    async def vol_up_btn(
        self, interaction: discord.Interaction, button: discord.ui.Button[NowPlayingView]
    ) -> None:
        await self._adjust_volume(interaction, 10)

    @discord.ui.button(
        label="Autoplay",
        emoji="📻",
        style=discord.ButtonStyle.secondary,
        custom_id="szeckbot:np:autoplay",
        row=1,
    )
    async def autoplay_btn(
        self, interaction: discord.Interaction, button: discord.ui.Button[NowPlayingView]
    ) -> None:
        loc = await resolve_interaction_locale(self.bot, interaction)
        guarded = await self._guard_player(interaction)
        if guarded is None:
            return
        member, guild_id = guarded
        player = self._get_player(interaction, guild_id)
        settings = await self.bot.settings_repo.get_settings(guild_id)
        if not can_control_track(member, player, settings):
            await interaction.response.send_message(
                embed=error_embed(
                    translate("permission_required", locale=loc),
                    translate("ui_only_a_dj_or_requester_5c2d25", locale=loc),
                ),
                ephemeral=True,
            )
            return
        await player.set_autoplay(not player.autoplay)
        await self._edit_panel_with_favorite(interaction, player, settings, member.id)

    async def _adjust_volume(self, interaction: discord.Interaction, delta: int) -> None:
        loc = await resolve_interaction_locale(self.bot, interaction)
        guarded = await self._guard_player(interaction)
        if guarded is None:
            return
        member, guild_id = guarded
        player = self._get_player(interaction, guild_id)
        settings = await self.bot.settings_repo.get_settings(guild_id)
        if not can_control_track(member, player, settings):
            await interaction.response.send_message(
                embed=error_embed(
                    translate("permission_required", locale=loc),
                    translate("ui_only_a_dj_or_requester_278be0", locale=loc),
                ),
                ephemeral=True,
            )
            return
        await player.set_volume(player.volume + delta)
        await self._edit_panel_with_favorite(interaction, player, settings, member.id)

    @discord.ui.button(
        label="-10s",
        emoji="⏪",
        style=discord.ButtonStyle.secondary,
        custom_id="szeckbot:np:seek_back",
        row=2,
    )
    async def seek_back_btn(
        self, interaction: discord.Interaction, button: discord.ui.Button[NowPlayingView]
    ) -> None:
        await self._seek_relative(interaction, -10.0)

    @discord.ui.button(
        label="+10s",
        emoji="⏩",
        style=discord.ButtonStyle.secondary,
        custom_id="szeckbot:np:seek_fwd",
        row=2,
    )
    async def seek_fwd_btn(
        self, interaction: discord.Interaction, button: discord.ui.Button[NowPlayingView]
    ) -> None:
        await self._seek_relative(interaction, 10.0)

    async def _seek_relative(self, interaction: discord.Interaction, delta: float) -> None:
        loc = await resolve_interaction_locale(self.bot, interaction)
        guarded = await self._guard_player(interaction)
        if guarded is None:
            return
        member, guild_id = guarded
        player = self._get_player(interaction, guild_id)
        settings = await self.bot.settings_repo.get_settings(guild_id)
        if player.current is None:
            await interaction.response.send_message(
                embed=error_embed(
                    translate("disc_idle_cc1ebd", locale=loc),
                    translate("play_no_track_is_currently_playing_fa26b7", locale=loc),
                ),
                ephemeral=True,
            )
            return
        if player.current.metadata.is_live:
            await interaction.response.send_message(
                embed=error_embed(
                    translate("ui_live_stream_f57155", locale=loc),
                    translate("ui_cannot_seek_within_a_live_4e25e0", locale=loc),
                ),
                ephemeral=True,
            )
            return
        if not can_control_track(member, player, settings):
            await interaction.response.send_message(
                embed=error_embed(
                    translate("permission_required", locale=loc),
                    translate("ui_only_a_dj_or_requester_43970c", locale=loc),
                ),
                ephemeral=True,
            )
            return
        await interaction.response.defer()
        target = max(0.0, player.playback_position() + delta)
        try:
            landed = await player.seek(target)
        except Exception as exc:
            await interaction.followup.send(
                embed=error_embed(translate("play_seek_failed_976c3f", locale=loc), str(exc)),
                ephemeral=True,
            )
            return
        await interaction.followup.send(
            embed=success_embed(
                translate("play_seeked_3c9d1b", locale=loc),
                translate("ui_jumped_to_452c4c", locale=loc, v0=format_duration(landed)),
            ),
            ephemeral=True,
        )

    @discord.ui.button(
        label="Queue",
        emoji="📜",
        style=discord.ButtonStyle.secondary,
        custom_id="szeckbot:np:queue",
        row=2,
    )
    async def queue_btn(
        self, interaction: discord.Interaction, button: discord.ui.Button[NowPlayingView]
    ) -> None:
        if interaction.guild is None:
            return
        player = self._get_player(interaction, interaction.guild.id)
        settings = await self.bot.settings_repo.get_settings(interaction.guild.id)
        embed, _, total = build_queue_embed(player, settings, page=1)
        view = QueuePaginationView(
            self.bot,
            interaction.guild.id,
            page=1,
            total_pages=total,
            bot_index=player.bot_index,
        )
        await interaction.response.send_message(embed=embed, view=view, ephemeral=True)

    @discord.ui.button(
        label="Favorite",
        emoji="♥️",
        style=discord.ButtonStyle.secondary,
        custom_id="szeckbot:np:favorite",
        row=2,
    )
    async def favorite_btn(
        self, interaction: discord.Interaction, button: discord.ui.Button[NowPlayingView]
    ) -> None:
        loc = await resolve_interaction_locale(self.bot, interaction)
        if interaction.guild is None:
            return
        player = self._get_player(interaction, interaction.guild.id)
        if player.current is None:
            await interaction.response.send_message(
                embed=error_embed(
                    translate("disc_idle_cc1ebd", locale=loc),
                    translate("play_no_track_is_currently_playing_fa26b7", locale=loc),
                ),
                ephemeral=True,
            )
            return
        meta = player.current.metadata
        track_in = TrackInput(
            title=meta.title,
            url=meta.webpage_url,
            artist=meta.artist,
            duration=meta.duration,
            thumbnail_url=meta.thumbnail_url,
            provider=meta.provider,
        )
        added = await self.bot.favorites_repo.add_favorite(interaction.user.id, track_in)
        if not added:
            await self.bot.favorites_repo.remove_favorite(interaction.user.id, meta.webpage_url)
        if added:
            await interaction.response.send_message(
                embed=success_embed(
                    translate("ui_added_to_favorites_b585c8", locale=loc),
                    translate("ui_saved_to_your_favorites_1cdddf", locale=loc, v0=meta.title),
                ),
                ephemeral=True,
            )
        else:
            await interaction.response.send_message(
                embed=info_embed(
                    translate("ui_removed_from_favorites_5d16db", locale=loc),
                    translate("ui_removed_from_your_favorites_5f519c", locale=loc, v0=meta.title),
                ),
                ephemeral=True,
            )

    @discord.ui.button(
        label="Lyrics",
        emoji="🎤",
        style=discord.ButtonStyle.secondary,
        custom_id="szeckbot:np:lyrics",
        row=2,
    )
    async def lyrics_btn(
        self, interaction: discord.Interaction, button: discord.ui.Button[NowPlayingView]
    ) -> None:
        loc = await resolve_interaction_locale(self.bot, interaction)
        if interaction.guild is None:
            return
        player = self._get_player(interaction, interaction.guild.id)
        if player.current is None:
            await interaction.response.send_message(
                embed=error_embed(
                    translate("disc_idle_cc1ebd", locale=loc),
                    translate("play_no_track_is_currently_playing_fa26b7", locale=loc),
                ),
                ephemeral=True,
            )
            return
        await interaction.response.defer(ephemeral=True)
        meta = player.current.metadata
        result = await self.bot.lyrics_client.get_lyrics(
            self.bot.http_session,
            query=meta.title,
            artist=meta.artist,
            duration=meta.duration,
        )
        if result is None:
            await interaction.followup.send(
                embed=error_embed(
                    translate("disc_lyrics_not_found_84364a", locale=loc),
                    translate("ui_no_lrclib_lyrics_found_for_41e9bb", locale=loc, v0=meta.title),
                ),
                ephemeral=True,
            )
            return
        offset_seconds = 0.0
        user_prefs_repo = getattr(self.bot, "user_prefs_repo", None)
        if user_prefs_repo is not None:
            with contextlib.suppress(Exception):
                prefs = await user_prefs_repo.get_preferences(interaction.user.id)
                offset_seconds = float(getattr(prefs, "preferred_lyrics_offset", 0.0) or 0.0)

        candidates: list[LyricsResult] = [result]
        if hasattr(self.bot.lyrics_client, "search_candidates"):
            with contextlib.suppress(Exception):
                found = await self.bot.lyrics_client.search_candidates(
                    self.bot.http_session,
                    query=meta.title,
                    artist=meta.artist,
                    duration=meta.duration,
                    limit=5,
                )
                if found:
                    # Keep the active primary match first for predictable cycling.
                    candidates = [result] + [
                        c
                        for c in found
                        if not (
                            c.track_name == result.track_name
                            and c.artist_name == result.artist_name
                            and c.album_name == result.album_name
                        )
                    ]

        synced = bool(result.synced_lyrics)
        embed, total_pages = build_lyrics_embed(
            result,
            page=0,
            synced=synced,
            position_seconds=player.playback_position(),
            offset_seconds=offset_seconds,
        )
        view = LyricsView(
            self.bot,
            guild_id=interaction.guild.id,
            track_id=meta.track_id,
            result=result,
            total_pages=total_pages,
            synced=synced,
            offset_seconds=offset_seconds,
            candidates=candidates,
            bot_index=player.bot_index,
        )
        msg = await interaction.followup.send(embed=embed, view=view, ephemeral=True, wait=True)
        if synced:
            view.start_sync_loop(msg)

    @discord.ui.select(
        placeholder="🎛️ Filter Preset (all 27 via /filter preset)...",
        custom_id="szeckbot:np:filter_select",
        min_values=1,
        max_values=1,
        row=3,
        options=[
            discord.SelectOption(label="Off (Clean)", value="off"),
            discord.SelectOption(label="Bass Boost", value="bassboost"),
            discord.SelectOption(label="Heavy Bass", value="bassboost_high"),
            discord.SelectOption(label="Vocal Boost", value="vocal_boost"),
            discord.SelectOption(label="Nightcore", value="nightcore"),
            discord.SelectOption(label="Daycore", value="daycore"),
            discord.SelectOption(label="Vaporwave", value="vaporwave"),
            discord.SelectOption(label="Chipmunk", value="chipmunk"),
            discord.SelectOption(label="8D Audio", value="8d"),
            discord.SelectOption(label="Party Mode", value="party"),
            discord.SelectOption(label="Tremolo", value="tremolo"),
            discord.SelectOption(label="Vibrato", value="vibrato"),
            discord.SelectOption(label="Concert Echo", value="echo"),
            discord.SelectOption(label="Stereo Wide", value="wide"),
            discord.SelectOption(label="Karaoke", value="karaoke"),
            discord.SelectOption(label="Treble Boost", value="treble"),
            discord.SelectOption(label="Soft / Warm", value="soft"),
            discord.SelectOption(label="Lo-Fi Radio", value="lofi"),
            discord.SelectOption(label="Electronic Punch", value="electronic"),
            discord.SelectOption(label="Slowed + Reverb", value="slowed_reverb"),
            discord.SelectOption(label="Loudness Norm (EBU R128)", value="loudnorm"),
            discord.SelectOption(label="Pop", value="pop"),
            discord.SelectOption(label="Rock", value="rock"),
            discord.SelectOption(label="Jazz", value="jazz"),
            discord.SelectOption(label="Classical", value="classical"),
        ],
    )
    async def filter_select(
        self, interaction: discord.Interaction, select: discord.ui.Select[NowPlayingView]
    ) -> None:
        loc = await resolve_interaction_locale(self.bot, interaction)
        guarded = await self._guard_player(interaction)
        if guarded is None:
            return
        member, guild_id = guarded
        player = self._get_player(interaction, guild_id)
        settings = await self.bot.settings_repo.get_settings(guild_id)
        if not can_control_track(member, player, settings):
            await interaction.response.send_message(
                embed=error_embed(
                    translate("permission_required", locale=loc),
                    translate("ui_only_a_dj_or_requester_b04acd", locale=loc),
                ),
                ephemeral=True,
            )
            return
        key = select.values[0]
        profile = FILTER_PRESETS.get(key, FILTER_PRESETS["off"])
        await interaction.response.defer()
        await player.apply_filter(profile)
        await interaction.followup.send(
            embed=success_embed(
                translate("disc_audio_filter_updated_39a403", locale=loc),
                f"Applied **{profile.label}**."
                if profile.is_active
                else "Cleared all audio effects (**Off**).",
            ),
            ephemeral=True,
        )

    @discord.ui.button(
        label="All 27 Effects",
        emoji="🎚️",
        style=discord.ButtonStyle.secondary,
        custom_id="szeckbot:np:all_fx",
        row=4,
    )
    async def all_effects_btn(
        self, interaction: discord.Interaction, button: discord.ui.Button[NowPlayingView]
    ) -> None:
        loc = await resolve_interaction_locale(self.bot, interaction)
        if interaction.guild is None:
            return
        player = self._get_player(interaction, interaction.guild.id)
        from szeckbot.ui.player_card import EffectsPickerView, supports_components_v2

        if supports_components_v2():
            picker = EffectsPickerView(
                self.bot,
                interaction.guild.id,
                category="core",
                bot_index=player.bot_index,
            )
            await interaction.response.send_message(view=picker, ephemeral=True)
            return
        names = ", ".join(f"`{k}`" for k in FILTER_PRESETS)
        await interaction.response.send_message(
            embed=info_embed(
                translate("ui_all_audio_effects_63ba77", locale=loc, v0=len(FILTER_PRESETS)),
                translate("ui_apply_any_preset_with_filter_72aaf6", locale=loc, names=names),
            ),
            ephemeral=True,
        )

    @discord.ui.button(
        label="Less like this",
        emoji="👎",
        style=discord.ButtonStyle.secondary,
        custom_id="szeckbot:np:dislike",
        row=4,
    )
    async def dislike_btn(
        self, interaction: discord.Interaction, button: discord.ui.Button[NowPlayingView]
    ) -> None:
        loc = await resolve_interaction_locale(self.bot, interaction)
        guarded = await self._guard_player(interaction)
        if guarded is None:
            return
        member, guild_id = guarded
        player = self._get_player(interaction, guild_id)
        settings = await self.bot.settings_repo.get_settings(guild_id)
        if not can_control_track(member, player, settings):
            await interaction.response.send_message(
                embed=error_embed(
                    translate("permission_required", locale=loc),
                    translate("ui_only_a_dj_or_active_bc000a", locale=loc),
                ),
                ephemeral=True,
            )
            return
        if player.current is None:
            await interaction.response.send_message(
                embed=error_embed(
                    translate("disc_idle_cc1ebd", locale=loc),
                    translate("play_no_track_is_currently_playing_fa26b7", locale=loc),
                ),
                ephemeral=True,
            )
            return
        skip_repo = getattr(self.bot, "skip_signal_repo", None)
        if skip_repo is None:
            await interaction.response.send_message(
                embed=error_embed(
                    translate("disc_unavailable_2c9c1f", locale=loc),
                    translate("ui_autoplay_taste_tracking_is_unavailable_72bb47", locale=loc),
                ),
                ephemeral=True,
            )
            return
        meta = player.current.metadata
        await interaction.response.defer(ephemeral=True)
        await skip_repo.record_dislike(
            guild_id=guild_id, track_key=meta.webpage_url, artist=meta.artist or ""
        )
        await player.skip()
        await interaction.followup.send(
            embed=success_embed(
                translate("ui_autoplay_updated_17b035", locale=loc),
                f"Skipped and downweighted **{meta.title}**"
                + (f" ({meta.artist})" if meta.artist else "")
                + " for future autoplay picks.",
            ),
            ephemeral=True,
        )


class _QueueJumpModal(discord.ui.Modal, title="Jump / Move Track"):
    position_input: discord.ui.TextInput[discord.ui.Modal] = discord.ui.TextInput(
        label="Track # in queue",
        placeholder="e.g. 3",
        max_length=4,
    )
    target_input: discord.ui.TextInput[discord.ui.Modal] = discord.ui.TextInput(
        label="Move to # (leave blank to play now)",
        placeholder="e.g. 1 (optional)",
        required=False,
        max_length=4,
    )

    def __init__(self, queue_view: QueuePaginationView) -> None:
        super().__init__()
        self._queue_view = queue_view

    async def on_submit(self, interaction: discord.Interaction) -> None:
        loc = await resolve_interaction_locale(self._queue_view.bot, interaction)
        vc = await ensure_same_voice(interaction, require_bot_connected=True)
        if vc is None or not isinstance(interaction.user, discord.Member):
            return
        player = self._queue_view.bot.players.get(
            self._queue_view.guild_id, bot_index=self._queue_view.bot_index
        )
        settings = await self._queue_view.bot.settings_repo.get_settings(self._queue_view.guild_id)
        if not can_control_track(interaction.user, player, settings):
            await interaction.response.send_message(
                embed=error_embed(
                    translate("permission_required", locale=loc),
                    translate("ui_only_a_dj_or_requester_f2f884", locale=loc),
                ),
                ephemeral=True,
            )
            return
        try:
            pos = int(self.position_input.value.strip())
        except ValueError:
            await interaction.response.send_message(
                embed=error_embed(
                    translate("play_invalid_position_e07bfe", locale=loc),
                    translate("ui_enter_a_valid_queue_track_2fd85b", locale=loc),
                ),
                ephemeral=True,
            )
            return
        raw_target = self.target_input.value.strip()
        if raw_target:
            try:
                to_pos = int(raw_target)
            except ValueError:
                await interaction.response.send_message(
                    embed=error_embed(
                        translate("ui_invalid_destination_44bbb8", locale=loc),
                        translate("ui_enter_a_valid_destination_number_9e7dfc", locale=loc),
                    ),
                    ephemeral=True,
                )
                return
            async with player.lock:
                try:
                    moved = player.queue.move(pos, to_pos)
                    player.schedule_preresolve()
                except IndexError as exc:
                    await interaction.response.send_message(
                        embed=error_embed(
                            translate("ui_out_of_range_856614", locale=loc), str(exc)
                        ),
                        ephemeral=True,
                    )
                    return
            await self._queue_view.bot.refresh_now_playing_panel(
                self._queue_view.guild_id, bot_index=self._queue_view.bot_index
            )
            await interaction.response.send_message(
                embed=success_embed(
                    translate("play_track_moved_60f0db", locale=loc),
                    translate(
                        "ui_moved_to_position_f0dade",
                        locale=loc,
                        v0=moved.metadata.title,
                        to_pos=to_pos,
                    ),
                ),
                ephemeral=True,
            )
            return

        async with player.lock:
            q_len = len(player.queue)
            if pos < 1 or pos > q_len:
                await interaction.response.send_message(
                    embed=error_embed(
                        translate("ui_out_of_range_856614", locale=loc),
                        f"Queue position #{pos} is out of range (1-{q_len})."
                        if q_len
                        else "The queue is currently empty.",
                    ),
                    ephemeral=True,
                )
                return
        await interaction.response.defer(ephemeral=True)
        try:
            jumped = await player.jump(pos)
        except IndexError as exc:
            await interaction.followup.send(
                embed=error_embed(translate("ui_out_of_range_856614", locale=loc), str(exc)),
                ephemeral=True,
            )
            return
        await self._queue_view.bot.refresh_now_playing_panel(
            self._queue_view.guild_id, bot_index=self._queue_view.bot_index
        )
        await interaction.followup.send(
            embed=success_embed(
                translate("queu_jumped_to_track_9266df", locale=loc),
                translate("queu_now_playing_6074ac", locale=loc, v0=jumped.metadata.title),
            ),
            ephemeral=True,
        )


class QueuePaginationView(discord.ui.View):
    """Interactive pagination and quick-control view for /queue view."""

    def __init__(
        self,
        bot: Szeckbot,
        guild_id: int,
        *,
        page: int,
        total_pages: int,
        bot_index: int = 0,
    ) -> None:
        super().__init__(timeout=180)
        self.bot = bot
        self.guild_id = guild_id
        self.page = page
        self.total_pages = total_pages
        self.bot_index = bot_index
        self._sync_buttons()

    def _sync_buttons(self) -> None:
        player = self.bot.players.get(self.guild_id, bot_index=self.bot_index)
        q_len = len(player.queue)
        self.prev_page.disabled = self.page <= 1
        self.next_page.disabled = self.page >= self.total_pages
        self.shuffle_btn.disabled = q_len < 2
        self.reverse_btn.disabled = q_len < 2
        self.jump_btn.disabled = q_len == 0
        self.clear_btn.disabled = q_len == 0

    @discord.ui.button(label="Previous", emoji="◀️", style=discord.ButtonStyle.secondary, row=0)
    async def prev_page(
        self, interaction: discord.Interaction, button: discord.ui.Button[QueuePaginationView]
    ) -> None:
        await self._render(interaction, self.page - 1)

    @discord.ui.button(label="Refresh", emoji="🔄", style=discord.ButtonStyle.primary, row=0)
    async def refresh_btn(
        self, interaction: discord.Interaction, button: discord.ui.Button[QueuePaginationView]
    ) -> None:
        await self._render(interaction, self.page)

    @discord.ui.button(label="Next", emoji="▶️", style=discord.ButtonStyle.secondary, row=0)
    async def next_page(
        self, interaction: discord.Interaction, button: discord.ui.Button[QueuePaginationView]
    ) -> None:
        await self._render(interaction, self.page + 1)

    @discord.ui.button(label="Shuffle", emoji="🔀", style=discord.ButtonStyle.secondary, row=1)
    async def shuffle_btn(
        self, interaction: discord.Interaction, button: discord.ui.Button[QueuePaginationView]
    ) -> None:
        loc = await resolve_interaction_locale(self.bot, interaction)
        vc = await ensure_same_voice(interaction, require_bot_connected=True)
        if vc is None or not isinstance(interaction.user, discord.Member):
            return
        player = self.bot.players.get(self.guild_id, bot_index=self.bot_index)
        settings = await self.bot.settings_repo.get_settings(self.guild_id)
        if not is_dj_or_admin(interaction.user, settings) and not can_control_track(
            interaction.user, player, settings
        ):
            await interaction.response.send_message(
                embed=error_embed(
                    translate("permission_required", locale=loc),
                    translate("ui_dj_role_required_to_shuffle_8f815a", locale=loc),
                ),
                ephemeral=True,
            )
            return
        async with player.lock:
            if len(player.queue) < 2:
                await interaction.response.send_message(
                    embed=error_embed(
                        translate("queu_nothing_to_shuffle_5bed0a", locale=loc),
                        translate("ui_need_at_least_2_queued_235520", locale=loc),
                    ),
                    ephemeral=True,
                )
                return
            player.queue.shuffle()
            player.schedule_preresolve()
        await self.bot.refresh_now_playing_panel(self.guild_id, bot_index=self.bot_index)
        await self._render(interaction, 1)

    @discord.ui.button(label="Reverse", emoji="🔁", style=discord.ButtonStyle.secondary, row=1)
    async def reverse_btn(
        self, interaction: discord.Interaction, button: discord.ui.Button[QueuePaginationView]
    ) -> None:
        loc = await resolve_interaction_locale(self.bot, interaction)
        vc = await ensure_same_voice(interaction, require_bot_connected=True)
        if vc is None or not isinstance(interaction.user, discord.Member):
            return
        player = self.bot.players.get(self.guild_id, bot_index=self.bot_index)
        settings = await self.bot.settings_repo.get_settings(self.guild_id)
        if not is_dj_or_admin(interaction.user, settings) and not can_control_track(
            interaction.user, player, settings
        ):
            await interaction.response.send_message(
                embed=error_embed(
                    translate("permission_required", locale=loc),
                    translate("ui_dj_role_required_to_reverse_95110c", locale=loc),
                ),
                ephemeral=True,
            )
            return
        async with player.lock:
            if len(player.queue) < 2:
                await interaction.response.send_message(
                    embed=error_embed(
                        translate("queu_nothing_to_reverse_2f7a3b", locale=loc),
                        translate("ui_need_at_least_2_queued_235520", locale=loc),
                    ),
                    ephemeral=True,
                )
                return
            player.queue.reverse()
            player.schedule_preresolve()
        await self.bot.refresh_now_playing_panel(self.guild_id, bot_index=self.bot_index)
        await self._render(interaction, 1)

    @discord.ui.button(label="Jump / Move", emoji="↗️", style=discord.ButtonStyle.secondary, row=1)
    async def jump_btn(
        self, interaction: discord.Interaction, button: discord.ui.Button[QueuePaginationView]
    ) -> None:
        loc = await resolve_interaction_locale(self.bot, interaction)
        vc = await ensure_same_voice(interaction, require_bot_connected=True)
        if vc is None or not isinstance(interaction.user, discord.Member):
            return
        player = self.bot.players.get(self.guild_id, bot_index=self.bot_index)
        settings = await self.bot.settings_repo.get_settings(self.guild_id)
        if not is_dj_or_admin(interaction.user, settings) and not can_control_track(
            interaction.user, player, settings
        ):
            await interaction.response.send_message(
                embed=error_embed(
                    translate("permission_required", locale=loc),
                    translate("ui_dj_role_required_to_jump_5a3904", locale=loc),
                ),
                ephemeral=True,
            )
            return
        if len(player.queue) == 0:
            await interaction.response.send_message(
                embed=error_embed(
                    translate("ui_queue_empty_6cb1e9", locale=loc),
                    translate("ui_add_a_track_to_the_3de973", locale=loc),
                ),
                ephemeral=True,
            )
            return
        await interaction.response.send_modal(_QueueJumpModal(self))

    @discord.ui.button(label="Clear", emoji="🗑️", style=discord.ButtonStyle.danger, row=1)
    async def clear_btn(
        self, interaction: discord.Interaction, button: discord.ui.Button[QueuePaginationView]
    ) -> None:
        loc = await resolve_interaction_locale(self.bot, interaction)
        vc = await ensure_same_voice(interaction, require_bot_connected=True)
        if vc is None or not isinstance(interaction.user, discord.Member):
            return
        player = self.bot.players.get(self.guild_id, bot_index=self.bot_index)
        settings = await self.bot.settings_repo.get_settings(self.guild_id)
        if not is_dj_or_admin(interaction.user, settings) and not can_control_track(
            interaction.user, player, settings
        ):
            await interaction.response.send_message(
                embed=error_embed(
                    translate("permission_required", locale=loc),
                    translate("ui_dj_role_required_to_clear_962fd5", locale=loc),
                ),
                ephemeral=True,
            )
            return
        async with player.lock:
            cleared = player.queue.clear()
        await self.bot.refresh_now_playing_panel(self.guild_id, bot_index=self.bot_index)
        await self._render(interaction, 1)
        if cleared:
            with contextlib.suppress(discord.NotFound, discord.Forbidden, discord.HTTPException):
                await interaction.followup.send(
                    embed=info_embed(
                        translate("queu_queue_cleared_da8740", locale=loc),
                        translate(
                            "ui_removed_queued_track_s_click_e25acd", locale=loc, cleared=cleared
                        ),
                    ),
                    ephemeral=True,
                )

    @discord.ui.button(label="Undo", emoji="↩️", style=discord.ButtonStyle.secondary, row=1)
    async def undo_btn(
        self, interaction: discord.Interaction, button: discord.ui.Button[QueuePaginationView]
    ) -> None:
        loc = await resolve_interaction_locale(self.bot, interaction)
        vc = await ensure_same_voice(interaction, require_bot_connected=True)
        if vc is None or not isinstance(interaction.user, discord.Member):
            return
        player = self.bot.players.get(self.guild_id, bot_index=self.bot_index)
        settings = await self.bot.settings_repo.get_settings(self.guild_id)
        if not can_control_track(interaction.user, player, settings):
            await interaction.response.send_message(
                embed=error_embed(
                    translate("permission_required", locale=loc),
                    translate("queu_only_a_dj_or_requester_2f1f37", locale=loc),
                ),
                ephemeral=True,
            )
            return
        async with player.lock:
            res = player.queue.undo()
            if res is not None:
                player.schedule_preresolve()
        if res is None:
            await interaction.response.send_message(
                embed=error_embed(
                    translate("queu_nothing_to_undo_8e3167", locale=loc),
                    translate("ui_no_recent_queue_change_to_432003", locale=loc),
                ),
                ephemeral=True,
            )
            return
        label, count = res
        await self.bot.refresh_now_playing_panel(self.guild_id, bot_index=self.bot_index)
        await self._render(interaction, 1)
        with contextlib.suppress(discord.NotFound, discord.Forbidden, discord.HTTPException):
            await interaction.followup.send(
                embed=success_embed(
                    translate("queu_queue_restored_623b57", locale=loc),
                    translate(
                        "ui_undid_track_s_in_queue_79623f", locale=loc, label=label, count=count
                    ),
                ),
                ephemeral=True,
            )

    async def _render(self, interaction: discord.Interaction, target_page: int) -> None:
        player = self.bot.players.get(self.guild_id, bot_index=self.bot_index)
        settings = await self.bot.settings_repo.get_settings(self.guild_id)
        embed, safe_page, total_pages = build_queue_embed(player, settings, page=target_page)
        self.page = safe_page
        self.total_pages = total_pages
        self._sync_buttons()
        await interaction.response.edit_message(embed=embed, view=self)


class SearchSelectView(discord.ui.View):
    """Multi-select StringSelect menu for /search results."""

    def __init__(
        self,
        bot: Szeckbot,
        *,
        results: list[TrackMetadata],
        user_id: int,
        guild_id: int,
        channel_id: int,
        bot_index: int = 0,
    ) -> None:
        super().__init__(timeout=90)
        self.bot = bot
        self.results = results
        self.user_id = user_id
        self.guild_id = guild_id
        self.channel_id = channel_id
        self.bot_index = bot_index
        self.message: discord.Message | None = None

        options: list[discord.SelectOption] = []
        for idx, track in enumerate(results[:10]):
            dur = format_duration(track.duration)
            label = track.title[:95] if len(track.title) > 95 else track.title
            desc = f"{track.artist[:60]} • {dur}"
            options.append(
                discord.SelectOption(
                    label=f"{idx + 1}. {label}"[:100],
                    description=desc[:100],
                    value=str(idx),
                )
            )
        if options:
            select = _SearchSelect(
                options=options,
                max_values=min(5, len(options)),
            )
            self.add_item(select)

    async def handle_selection(self, interaction: discord.Interaction, values: list[str]) -> None:
        loc = await resolve_interaction_locale(self.bot, interaction)
        if interaction.user.id != self.user_id:
            await interaction.response.send_message(
                embed=error_embed(
                    translate("ui_not_your_search_2c80ae", locale=loc),
                    translate("ui_only_the_user_who_ran_40c740", locale=loc),
                ),
                ephemeral=True,
            )
            return
        vc = await ensure_same_voice(interaction)
        if vc is None:
            return
        await interaction.response.defer()

        chosen = [
            self.results[int(v)] for v in values if v.isdigit() and int(v) < len(self.results)
        ]
        if not chosen:
            await interaction.followup.send(
                embed=error_embed(
                    translate("ui_no_selection_e6c314", locale=loc),
                    translate("ui_no_valid_tracks_selected_71f612", locale=loc),
                ),
                ephemeral=True,
            )
            return

        player = self.bot.players.get(self.guild_id, bot_index=self.bot_index)
        settings = await self.bot.settings_repo.get_settings(self.guild_id)
        is_dj = isinstance(interaction.user, discord.Member) and is_dj_or_admin(
            interaction.user, settings
        )
        if not is_text_channel_allowed(self.channel_id, settings):
            prefs = await self.bot.user_prefs_repo.get_preferences(interaction.user.id)
            await interaction.edit_original_response(
                embed=error_embed(
                    translate("disc_channel_restricted_f69032", locale=loc),
                    translate(
                        "channel_not_allowed",
                        locale=resolve_locale(prefs.locale, settings.locale),
                    ),
                ),
                view=None,
            )
            self.stop()
            return

        if settings.dj_only_queue and not is_dj:
            await interaction.edit_original_response(
                embed=error_embed(
                    translate("disc_dj_mode_active_4433cc", locale=loc),
                    translate("ui_this_server_currently_restricts_queueing_ff6e29", locale=loc),
                ),
                view=None,
            )
            self.stop()
            return
        if getattr(player, "is_locked_down", False) and not is_dj:
            mins = max(1, (int(getattr(player, "lockdown_remaining_seconds", 60)) + 59) // 60)
            await interaction.edit_original_response(
                embed=error_embed(
                    translate("ui_queue_locked_down_6fde07", locale=loc),
                    translate(
                        "ui_queueing_is_temporarily_restricted_to_c43938", locale=loc, mins=mins
                    ),
                ),
                view=None,
            )
            self.stop()
            return

        queued: list[QueuedTrack] = []
        skipped_reason: list[str] = []
        existing_user_count = player.queue.count_for_requester(interaction.user.id)
        registry = getattr(self.bot, "provider_registry", None)
        for meta in chosen:
            if registry is not None and not registry.is_source_allowed(
                meta.provider,
                enabled_sources_csv=settings.enabled_sources,
                disabled_sources_csv=settings.disabled_sources,
            ):
                skipped_reason.append(f"{meta.title} (source disabled)")
                continue
            try:
                check_blocked_content(f"{meta.title} {meta.artist}", settings)
            except ValueError:
                skipped_reason.append(f"{meta.title} (blocked by server filter)")
                continue
            if (
                not is_dj
                and settings.max_track_duration > 0
                and meta.duration
                and meta.duration > settings.max_track_duration
            ):
                skipped_reason.append(f"{meta.title} (exceeds max duration)")
                continue
            if not is_dj and len(player.queue) + len(queued) >= settings.max_queue_size:
                skipped_reason.append(f"{meta.title} (queue full)")
                continue
            if (
                not is_dj
                and settings.max_user_queue_items > 0
                and existing_user_count + len(queued) >= settings.max_user_queue_items
            ):
                skipped_reason.append(f"{meta.title} (user queue limit reached)")
                continue
            queued.append(
                QueuedTrack(
                    metadata=meta,
                    requester_id=interaction.user.id,
                    requester_name=interaction.user.display_name,
                    request_channel_id=self.channel_id,
                )
            )

        if not queued:
            await interaction.edit_original_response(
                embed=error_embed(
                    translate("play_cannot_queue_d03763", locale=loc),
                    "\n".join(skipped_reason) or "No tracks allowed.",
                ),
                view=None,
            )
            return

        started_now, positions = await player.enqueue_and_play(queued, vc)
        await self.bot.refresh_now_playing_panel(self.guild_id, bot_index=player.bot_index)
        titles = "\n".join(f"• **{t.metadata.title}**" for t in queued)
        summary = (
            f"Started **{queued[0].metadata.title}**"
            + (f" and queued {len(queued) - 1} more." if len(queued) > 1 else ".")
            if started_now
            else f"Added {len(queued)} track(s) at position(s) {', '.join(map(str, positions))}:\n{titles}"
        )
        if skipped_reason:
            summary += "\n\nSkipped:\n" + "\n".join(skipped_reason)
        await interaction.edit_original_response(
            embed=success_embed(
                translate("ui_queued_search_selection_a5fb3a", locale=loc), summary
            ),
            view=None,
        )
        self.stop()

    @discord.ui.button(label="Cancel", style=discord.ButtonStyle.danger, row=1)
    async def cancel_btn(
        self, interaction: discord.Interaction, button: discord.ui.Button[SearchSelectView]
    ) -> None:
        loc = await resolve_interaction_locale(self.bot, interaction)
        if interaction.user.id != self.user_id:
            await interaction.response.send_message(
                embed=error_embed(
                    translate("ui_not_your_search_2c80ae", locale=loc),
                    translate("ui_only_the_user_who_ran_88ac62", locale=loc),
                ),
                ephemeral=True,
            )
            return
        await interaction.response.edit_message(
            embed=info_embed(
                translate("ui_search_cancelled_46702e", locale=loc),
                translate("ui_no_tracks_were_queued_02901a", locale=loc),
            ),
            view=None,
        )
        self.stop()

    async def on_timeout(self) -> None:
        if self.message is not None:
            with contextlib.suppress(Exception):
                await self.message.edit(view=None)


class LyricsView(discord.ui.View):
    """Interactive plain + live-synced lyrics viewer with manual offset and candidate cycling."""

    def __init__(
        self,
        bot: Szeckbot,
        *,
        guild_id: int | None,
        track_id: str | None,
        result: LyricsResult,
        total_pages: int,
        synced: bool,
        offset_seconds: float = 0.0,
        candidates: list[LyricsResult] | None = None,
        bot_index: int = 0,
    ) -> None:
        super().__init__(timeout=240)
        self.bot = bot
        self.guild_id = guild_id
        self.track_id = track_id
        self.bot_index = bot_index
        self.candidates: list[LyricsResult] = candidates if candidates else [result]
        self.candidate_idx = 0
        self.result = result
        self.page = 0
        self.total_pages = total_pages
        self.synced = synced
        self.offset_seconds = offset_seconds
        self._sync_task: asyncio.Task[None] | None = None
        self._sync_controls()

    def _sync_controls(self) -> None:
        has_synced = bool(self.result.synced_lyrics) and self.guild_id is not None
        self.toggle_mode.disabled = not has_synced
        self.toggle_mode.label = "Plain Lyrics" if self.synced else "Live Synced"
        self.prev_page.disabled = self.synced or self.page <= 0
        self.next_page.disabled = self.synced or self.page >= self.total_pages - 1
        self.offset_back.disabled = not self.synced
        self.offset_fwd.disabled = not self.synced
        self.offset_reset.disabled = not self.synced or abs(self.offset_seconds) < 0.05
        self.alt_match_btn.disabled = len(self.candidates) <= 1

    def start_sync_loop(self, message: discord.Message) -> None:
        if self._sync_task and not self._sync_task.done():
            self._sync_task.cancel()
        if not self.synced or self.guild_id is None:
            return

        async def _worker() -> None:
            try:
                for _ in range(45):
                    await asyncio.sleep(3.5)
                    if not self.synced or self.is_finished() or self.guild_id is None:
                        return
                    player = self.bot.players.get(self.guild_id, bot_index=self.bot_index)
                    if (
                        player.current is None
                        or (self.track_id and player.current.metadata.track_id != self.track_id)
                        or player.state not in {PlayerState.PLAYING, PlayerState.PAUSED}
                    ):
                        return
                    embed, _ = build_lyrics_embed(
                        self.result,
                        synced=True,
                        position_seconds=player.playback_position(),
                        offset_seconds=self.offset_seconds,
                    )
                    await message.edit(embed=embed, view=self)
            except asyncio.CancelledError:
                return
            except Exception:
                return

        self._sync_task = self.bot.track_task(_worker(), name=f"lyrics_sync:{self.guild_id}")

    async def _render_synced_update(self, interaction: discord.Interaction) -> None:
        pos = 0.0
        if self.guild_id is not None:
            pos = self.bot.players.get(self.guild_id, bot_index=self.bot_index).playback_position()
        embed, self.total_pages = build_lyrics_embed(
            self.result,
            page=self.page,
            synced=self.synced,
            position_seconds=pos,
            offset_seconds=self.offset_seconds,
        )
        self._sync_controls()
        await interaction.response.edit_message(embed=embed, view=self)

    @discord.ui.button(label="Previous", style=discord.ButtonStyle.secondary, row=0)
    async def prev_page(
        self, interaction: discord.Interaction, button: discord.ui.Button[LyricsView]
    ) -> None:
        self.page = max(0, self.page - 1)
        embed, self.total_pages = build_lyrics_embed(self.result, page=self.page, synced=False)
        self._sync_controls()
        await interaction.response.edit_message(embed=embed, view=self)

    @discord.ui.button(label="Live Synced", style=discord.ButtonStyle.primary, row=0)
    async def toggle_mode(
        self, interaction: discord.Interaction, button: discord.ui.Button[LyricsView]
    ) -> None:
        self.synced = not self.synced
        await self._render_synced_update(interaction)
        if self.synced and interaction.message is not None:
            self.start_sync_loop(interaction.message)
        elif self._sync_task and not self._sync_task.done():
            self._sync_task.cancel()

    @discord.ui.button(label="Next", style=discord.ButtonStyle.secondary, row=0)
    async def next_page(
        self, interaction: discord.Interaction, button: discord.ui.Button[LyricsView]
    ) -> None:
        self.page = min(self.total_pages - 1, self.page + 1)
        embed, self.total_pages = build_lyrics_embed(self.result, page=self.page, synced=False)
        self._sync_controls()
        await interaction.response.edit_message(embed=embed, view=self)

    @discord.ui.button(label="-1s Sync", style=discord.ButtonStyle.secondary, row=1)
    async def offset_back(
        self, interaction: discord.Interaction, button: discord.ui.Button[LyricsView]
    ) -> None:
        self.offset_seconds = max(-30.0, round(self.offset_seconds - 1.0, 1))
        await self._persist_offset(interaction.user.id)
        await self._render_synced_update(interaction)

    @discord.ui.button(label="+1s Sync", style=discord.ButtonStyle.secondary, row=1)
    async def offset_fwd(
        self, interaction: discord.Interaction, button: discord.ui.Button[LyricsView]
    ) -> None:
        self.offset_seconds = min(30.0, round(self.offset_seconds + 1.0, 1))
        await self._persist_offset(interaction.user.id)
        await self._render_synced_update(interaction)

    @discord.ui.button(label="Reset Sync", style=discord.ButtonStyle.secondary, row=1)
    async def offset_reset(
        self, interaction: discord.Interaction, button: discord.ui.Button[LyricsView]
    ) -> None:
        self.offset_seconds = 0.0
        await self._persist_offset(interaction.user.id)
        await self._render_synced_update(interaction)

    @discord.ui.button(label="Alt Match", style=discord.ButtonStyle.secondary, row=1)
    async def alt_match_btn(
        self, interaction: discord.Interaction, button: discord.ui.Button[LyricsView]
    ) -> None:
        if len(self.candidates) <= 1:
            return
        self.candidate_idx = (self.candidate_idx + 1) % len(self.candidates)
        self.result = self.candidates[self.candidate_idx]
        self.page = 0
        if self.synced and not self.result.synced_lyrics:
            self.synced = False
        await self._render_synced_update(interaction)

    async def _persist_offset(self, user_id: int) -> None:
        repo = getattr(self.bot, "user_prefs_repo", None)
        if repo is not None:
            with contextlib.suppress(Exception):
                await repo.update_preferences(user_id, preferred_lyrics_offset=self.offset_seconds)

    async def on_timeout(self) -> None:
        if self._sync_task and not self._sync_task.done():
            self._sync_task.cancel()


class _SearchSelect(discord.ui.Select[SearchSelectView]):
    def __init__(self, *, options: list[discord.SelectOption], max_values: int) -> None:
        super().__init__(
            placeholder="Choose one or more tracks to queue...",
            min_values=1,
            max_values=max_values,
            options=options,
        )

    async def callback(self, interaction: discord.Interaction) -> None:
        if self.view is not None:
            await self.view.handle_selection(interaction, list(self.values))


class HelpView(discord.ui.View):
    """Categorized interactive /help command browser."""

    CATEGORIES: ClassVar[dict[str, tuple[str, str]]] = {
        "playback": (
            "Playback Controls",
            "`/play <query|attachment>` — Play or queue from YouTube, SoundCloud, "
            "Bandcamp, Vimeo, Mixcloud, Twitch, direct URL, audio file, or Spotify/Apple/Deezer/Tidal/Amazon metadata\n"
            "`/playnext <query>` — Insert a track at the front of the queue\n"
            "`/pause` / `/resume` — Pause or resume playback\n"
            "`/skip` / `/forceskip` — Vote-skip or force-skip the active track\n"
            "`/previous` — Return to the previous track in history\n"
            "`/seek <position>` — Jump to `mm:ss`, seconds, `+15/-15`, or a chapter name\n"
            "`/restart` / `/replay` — Restart the current track from 0:00\n"
            "`/join` / `/grab` / `/skipto <position>` — Summon bot, save track privately, or jump to queue slot\n"
            "`/volume <0-200>` — Adjust playback volume\n"
            "`/loop <off|track|queue>` — Configure loop mode\n"
            "`/autoplay` / `/notforme` — Toggle Autoplay radio or tell Autoplay to avoid the current track\n"
            "`/tts <text>` — Speak a short message in voice (off by default; admin enables via `/setup tts`)\n"
            "`/nowplaying` / `/session` — Active Now-Playing panel & live session summary\n"
            "`/stop` / `/leave` — Stop playback or disconnect from voice\n"
            "`Message → Apps → Add to Queue` — Right-click context menu for links or song names",
        ),
        "queue": (
            "Queue Management",
            "`/queue view [page]` — Paginated queue with remaining duration\n"
            "`/queue search <query>` / `/queue removeuser <member>` — Filter or prune queue\n"
            "`/queue remove <index|start-end>` — Remove a track or range (e.g. `2-5`)\n"
            "`/queue move <from> <to>` / `/queue swap <a> <b>` — Reorder queued tracks\n"
            "`/queue jump <index>` — Jump directly to a queued track\n"
            "**Ordering precedence:** `/playnext` tracks always stay first (newest request first); "
            "manual edits and fair-queue set the base order; upvotes only bubble the voted track "
            "past lower-voted neighbours, preserve equal-vote order and fair-queue balance, and "
            "never cross `/playnext` tracks.\n"
            "`/queue shuffle` / `/queue smartshuffle` / `/queue reverse` — Random, artist-spaced, or reversed order\n"
            "`/queue sort <by>` / `/queue moveuser <member>` — Sort queue or move one member's tracks\n"
            "`/queue lockdown <minutes>` — Temporarily restrict queueing to DJs and managers (`0` lifts)\n"
            "`/queue dedupe` / `/queue leavecleanup` / `/queue clear` / `/queue undo` — Clean or restore queue\n"
            "`/queue snapshot-save|snapshot-load` — Save or restore queue snapshots\n"
            "`/queue export` / `/queue import <file>` — Export or import JSON queues",
        ),
        "library": (
            "Playlists, Discovery, Radio & Games",
            "`/playlist create|delete|rename|visibility|vote|export` — Personal & shared playlists\n"
            "`/playlist list|view|add|remove|move|play|shuffle` — Manage & queue playlists (`play` supports `first`/`last`)\n"
            "`/playlist share|join|save-queue|addqueue|import` — Collaborative share codes & imports\n"
            "`/favorites add|remove|list|play|shuffle` — Personal favorites\n"
            "`/podcast episodes|play|latest|progress|reset` — Play Podcast RSS/Atom feeds with saved per-user resume positions\n"
            "`/history [scope] [page]` — Paginated history with persistent `#ID` replay (`/play #45` or `/play 45 16 15`)\n"
            "`/discover recommendations|radio|mood|decade` — History-seeded discovery & radio\n"
            "`/radio <station>` — Live SomaFM & internet radio stations\n"
            "`/dj <prompt>` — Natural-language Smart DJ playlist builder\n"
            "`/quiz` / `/soundboard` — Guess the Song game & built-in audio cues\n"
            "`/wrapped` / `/leaderboard` — Listening cards & top guild listeners\n"
            "`/lastfm link|unlink|status|scrobbling` — Code-confirmed Last.fm linking & listener-aware scrobbling\n"
            "`/listenbrainz link|unlink|status|scrobbling` — Encrypted-token ListenBrainz linking & listener-aware listens\n"
            "`/spotify link|unlink|status|playlists|play` — Code-confirmed own-Spotify playlist linking (metadata-only)\n"
            "`/library link|status|unlink|search|play|album|playlists|play_playlist` — Connect & play your Navidrome/Subsonic or Jellyfin library",
        ),
        "audio": (
            "Search, Lyrics, EQ & Filters",
            "`/search <query> [source]` — Multi-select search (YouTube, SoundCloud, Bandcamp, Radio)\n"
            "`/lyrics [query] [offset]` — Plain paginated & Live Synced Lyrics with sync controls\n"
            "`/filter preset <name>` — All 27 presets: Off, Bass Boost, Heavy Bass, Nightcore, Vaporwave, "
            "Daycore, Chipmunk, 8D, Tremolo, Vibrato, Party, Karaoke, Treble, Soft, Slowed+Reverb, Loudnorm, "
            "Vocal Boost, Compressor, Wide, Mono, Echo, Lo-Fi, Electronic, Pop, Rock, Jazz, Classical "
            "(25 quick-select in panel dropdown; `compressor` & `mono` via `/filter preset`)\n"
            "`/filter eq` — 10-band graphic equalizer (`31Hz` to `16kHz`)\n"
            "`/filter custom` — Custom speed, pitch, bass, treble, vocal, compression & width\n"
            "`/filter save|load|list|delete` — Saved personal filter presets\n"
            "`/chapters` / `/sleeptimer` — Track chapters & scheduled stop",
        ),
        "admin": (
            "Server Settings, Orchestra & Utility",
            "`/settings view` — Inspect current guild settings\n"
            "`/settings dj_role|request-channel|default_volume|max_queue_size` — "
            "Configure server limits & roles\n"
            "`/settings autoplay_default|autoplay_mode|crossfade|user_queue_limit|dj_only_queue` — "
            "Configure queue policies & transitions\n"
            "`/settings inactivity_timeout|vote_skip_ratio|fair_queue|stay_24_7|sponsorblock|announce_tracks|loudnorm|max_track_duration` — "
            "Fine-tune automation, loudness normalization & track limits\n"
            "`/language` — Switch server default or personal language (8 locales)\n"
            "`/settings sources|blocklist|command_channels|audit_channel|soundboard|language|player_style` — "
            "Provider policy, moderation, audit log, locale & modern/classic player card\n"
            "`/setup idlefallback|controls|tts|botprofile|weeklyrecap` — Idle fallback, custom Now-Playing buttons, optional TTS, per-server bot profile & weekly recap\n"
            "`/schedule create|list|toggle|delete|run` — Persistent timezone-aware scheduled playback\n"
            "`/lavalink status|nodes|drain|migrate|reconnect|clearcooldown` — Lavalink v4.2+ node pool health & owner ops\n"
            "`/instances` / `/activity` — Multi-bot orchestra status & Discord Activity launcher\n"
            "`/privacy optout|export|delete` / `/stats bot|server|me` — Privacy controls, playtime & server stats\n"
            "`/start` / `/ping` / `/about` / `/diagnostics` — Setup check, latency, info & operational health metrics",
        ),
    }

    def __init__(self) -> None:
        super().__init__(timeout=180)
        options = [
            discord.SelectOption(label=title, value=key)
            for key, (title, _) in self.CATEGORIES.items()
        ]
        self.add_item(_HelpSelect(options=options))

    def build_embed(self, category: str = "playback") -> discord.Embed:
        title, body = self.CATEGORIES.get(category, self.CATEGORIES["playback"])
        embed = discord.Embed(
            title=f"Szeckbot Help — {title}",
            description=body,
            color=PRIMARY_COLOR,
        )
        embed.set_footer(text="Szeckbot • Use the dropdown below to switch categories")
        return embed


class _HelpSelect(discord.ui.Select[HelpView]):
    def __init__(self, *, options: list[discord.SelectOption]) -> None:
        super().__init__(placeholder="Select a command category...", options=options)

    async def callback(self, interaction: discord.Interaction) -> None:
        if self.view is not None:
            cat = self.values[0] if self.values else "playback"
            await interaction.response.edit_message(
                embed=self.view.build_embed(cat), view=self.view
            )
