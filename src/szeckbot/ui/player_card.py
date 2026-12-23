"""Sleek Discord Components V2 Now-Playing card, More menu, and Effects/Volume modals."""

from __future__ import annotations

import contextlib
import time
from typing import TYPE_CHECKING, Any

import discord

from szeckbot.audio.filters import FILTER_PRESETS
from szeckbot.audio.queue import LoopMode
from szeckbot.audio.state import PlayerState
from szeckbot.db.models import GuildSettings
from szeckbot.db.repositories import TrackInput
from szeckbot.providers.models import LyricsResult
from szeckbot.ui.assets import get_ui_emojis
from szeckbot.ui.embeds import (
    build_queue_embed,
    error_embed,
    info_embed,
    success_embed,
)
from szeckbot.ui.views import QueuePaginationView
from szeckbot.utils.formatting import format_compact_duration, format_sleek_progress_bar
from szeckbot.utils.permissions import (
    can_control_track,
    compute_vote_skip_threshold,
    ensure_same_voice,
    is_dj_or_admin,
)

if TYPE_CHECKING:
    from szeckbot.audio.player import GuildPlayer
    from szeckbot.bot import Szeckbot

# Ordered curated presets shown in the sleek Effects modal (max 25 options per Discord Select).
EFFECT_MODAL_OPTIONS: tuple[tuple[str, str, str], ...] = (
    ("off", "Off (Clean)", "Disable all audio effects"),
    ("bassboost", "Bass boost", "Punchy warm low-end boost"),
    ("bassboost_high", "Heavy bass", "Sub-heavy club bass boost"),
    ("slowed_reverb", "Slowed + reverb", "Dreamy slowed tempo with hall reverb"),
    ("nightcore", "Nightcore", "Faster tempo with higher pitch"),
    ("daycore", "Daycore", "Relaxed slower tempo and lower pitch"),
    ("vaporwave", "Vaporwave", "Lo-fi slowed stereo aesthetic"),
    ("8d", "8D audio", "Rotating spatial surround pan"),
    ("vocal_boost", "Vocal boost", "Crisp forward lead vocals"),
    ("karaoke", "Karaoke", "Reduce center-panned vocals"),
    ("lofi", "Lo-fi radio", "Warm vintage filtered texture"),
    ("echo", "Concert echo", "Spacious stereo hall echo"),
    ("wide", "Stereo wide", "Expanded soundstage width"),
    ("party", "Party mode", "Energetic punch + wide stereo"),
    ("electronic", "Electronic punch", "Tight highs and deep lows"),
    ("soft", "Soft / warm", "Gentle smooth easy listening"),
    ("treble", "Treble boost", "Bright sparkling high frequencies"),
    ("chipmunk", "Chipmunk", "Playful high-pitched vocals"),
    ("tremolo", "Tremolo", "Rhythmic volume pulsing"),
    ("vibrato", "Vibrato", "Subtle pitch modulation"),
    ("loudnorm", "Loudness norm", "EBU R128 balanced volume"),
    ("pop", "Pop EQ", "Crisp modern pop curve"),
    ("rock", "Rock EQ", "Punchy guitars and drums"),
    ("jazz", "Jazz EQ", "Warm acoustic midrange"),
    ("classical", "Classical EQ", "Natural orchestral clarity"),
)


def supports_components_v2() -> bool:
    """Return True if the installed discord.py supports Components V2 LayoutView."""
    return all(
        hasattr(discord.ui, attr)
        for attr in ("LayoutView", "Container", "Section", "TextDisplay", "ActionRow", "Thumbnail")
    )


def supports_modal_select() -> bool:
    """Return True if the installed discord.py supports Label + Select inside Modals."""
    return hasattr(discord.ui, "Label") and hasattr(discord.ui, "Select")


def _escape_md_link(text: str) -> str:
    return text.replace("[", "\\[").replace("]", "\\]")


def _format_title_link(title: str, url: str) -> str:
    safe_title = _escape_md_link(title.strip() or "Untitled Track")
    if url.startswith(("http://", "https://")):
        return f"[{safe_title}]({url})"
    return safe_title


def _format_requester(requester_id: int, requester_name: str) -> str:
    if requester_id > 0:
        return f"<@{requester_id}>"
    return requester_name or "Auto-DJ"


def format_inline_lyrics_snippet(
    result: LyricsResult | None,
    position_seconds: float,
    *,
    is_paused: bool = False,
    offset_seconds: float = 0.0,
    max_lines: int = 4,
) -> str | None:
    """Format a sleek 4-line lyric preview rendered directly inside the player card."""
    if result is None:
        return None
    if result.synced_lyrics:
        lines = [line for line in result.synced_lyrics if line.text.strip()]
        if not lines:
            return None
        effective_pos = max(0.0, position_seconds + offset_seconds)
        active_idx = 0
        for idx, line in enumerate(lines):
            if line.timestamp_seconds <= effective_pos + 0.4:
                active_idx = idx
            else:
                break
        half_before = 1
        start = max(0, active_idx - half_before)
        if start + max_lines > len(lines):
            start = max(0, len(lines) - max_lines)
        window = lines[start : start + max_lines]
        rendered: list[str] = []
        for offset, line in enumerate(window):
            abs_idx = start + offset
            text = line.text.strip()[:92]
            if not is_paused and abs_idx == active_idx:
                rendered.append(f"**{text}**")
            else:
                rendered.append(f"-# {text}")
        return "\n".join(rendered)

    if result.plain_lyrics:
        plain = [ln.strip()[:92] for ln in result.plain_lyrics.splitlines() if ln.strip()]
        if not plain:
            return None
        return "\n".join(f"-# {ln}" for ln in plain[:max_lines])
    return None


def _build_status_line(player: GuildPlayer, settings: GuildSettings | None = None) -> str:
    """Keep status ultra-minimal: only state + active non-default tweaks."""
    del settings
    parts: list[str] = []
    if player.state == PlayerState.PAUSED:
        parts.append("Paused")
    elif player.state == PlayerState.PLAYING:
        if player.current and player.current.metadata.is_live:
            parts.append("Live")
        else:
            parts.append("Playing")
    else:
        parts.append("Idle")

    if player.filter_profile.is_active:
        parts.append(player.filter_profile.label)
    if player.loop_mode == LoopMode.TRACK:
        parts.append("Repeat: Track")
    elif player.loop_mode == LoopMode.QUEUE:
        parts.append("Repeat: Queue")
    if player.sleep_after_current:
        parts.append("Sleep after track")
    elif player.sleep_deadline is not None:
        rem = max(0, int(player.sleep_deadline - time.monotonic()))
        parts.append(f"Sleep {format_compact_duration(rem)}")
    return "-# " + "  ·  ".join(parts)


async def _guard_same_voice(interaction: discord.Interaction) -> tuple[discord.Member, int] | None:
    vc = await ensure_same_voice(interaction, require_bot_connected=True)
    if vc is None or interaction.guild is None or not isinstance(interaction.user, discord.Member):
        return None
    return interaction.user, interaction.guild.id


def _resolve_player(bot: Szeckbot, interaction: discord.Interaction, guild_id: int) -> GuildPlayer:
    if interaction.guild is not None:
        return bot.players.for_interaction(interaction)
    return bot.players.get(guild_id)


class EffectsModal(discord.ui.Modal):
    """Sleek Effects selector modal matching Discord's native Label + Select design."""

    def __init__(self, bot: Szeckbot, guild_id: int, *, bot_index: int = 0) -> None:
        super().__init__(title="Effects", timeout=120)
        self.bot = bot
        self.guild_id = guild_id
        self.bot_index = bot_index
        player = bot.players.get(guild_id, bot_index=bot_index)
        active_key = player.filter_profile.key

        options = [
            discord.SelectOption(
                label=label,
                value=key,
                description=desc,
                default=(key == active_key),
            )
            for key, label, desc in EFFECT_MODAL_OPTIONS
        ]
        if not any(o.default for o in options):
            options[0].default = True

        self._use_label_select = supports_modal_select()
        self._select: Any = None
        self._fallback_input: discord.ui.TextInput[Any] | None = None

        if self._use_label_select:
            select: discord.ui.Select[Any] = discord.ui.Select(
                custom_id="szeckbot:effects:select",
                placeholder="Choose an audio effect...",
                min_values=1,
                max_values=1,
                options=options,
            )
            self._select = select
            label_cls = discord.ui.Label
            self.add_item(label_cls(text="Effects", component=select))
        else:
            txt: discord.ui.TextInput[Any] = discord.ui.TextInput(
                label="Effect preset name",
                placeholder="e.g. slowed_reverb, bassboost, nightcore, off",
                default=active_key,
                max_length=40,
            )
            self._fallback_input = txt
            self.add_item(txt)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        guarded = await _guard_same_voice(interaction)
        if guarded is None:
            return
        member, guild_id = guarded
        player = self.bot.players.get(guild_id, bot_index=self.bot_index)
        settings = await self.bot.settings_repo.get_settings(guild_id)
        if not can_control_track(member, player, settings):
            await interaction.response.send_message(
                embed=error_embed(
                    "Permission Required", "Only a DJ or track requester can change effects."
                ),
                ephemeral=True,
            )
            return

        if self._use_label_select and self._select is not None:
            values = getattr(self._select, "values", []) or ["off"]
            chosen_key = str(values[0]).strip().lower()
        else:
            raw = self._fallback_input.value if self._fallback_input is not None else "off"
            chosen_key = raw.strip().lower().replace(" ", "_").replace("+", "_")

        profile = FILTER_PRESETS.get(chosen_key)
        if profile is None:
            await interaction.response.send_message(
                embed=error_embed("Unknown Effect", f"No audio effect named `{chosen_key}`."),
                ephemeral=True,
            )
            return

        await interaction.response.defer(ephemeral=True)
        await player.apply_filter(profile)
        await self.bot.refresh_now_playing_panel(guild_id, bot_index=self.bot_index)
        msg = (
            f"Applied **{profile.label}**."
            if profile.is_active
            else "Cleared all audio effects (**Off**)."
        )
        await interaction.followup.send(embed=success_embed("Effects Updated", msg), ephemeral=True)


class VolumeModal(discord.ui.Modal):
    """Compact modal for setting exact guild playback volume (0-200%)."""

    def __init__(self, bot: Szeckbot, guild_id: int, *, bot_index: int = 0) -> None:
        super().__init__(title="Volume", timeout=90)
        self.bot = bot
        self.guild_id = guild_id
        self.bot_index = bot_index
        current_vol = bot.players.get(guild_id, bot_index=bot_index).volume
        self.volume_input: discord.ui.TextInput[Any] = discord.ui.TextInput(
            label="Playback volume (0-200%)",
            default=str(current_vol),
            placeholder="80",
            min_length=1,
            max_length=3,
        )
        self.add_item(self.volume_input)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        guarded = await _guard_same_voice(interaction)
        if guarded is None:
            return
        member, guild_id = guarded
        player = self.bot.players.get(guild_id, bot_index=self.bot_index)
        settings = await self.bot.settings_repo.get_settings(guild_id)
        if not can_control_track(member, player, settings):
            await interaction.response.send_message(
                embed=error_embed(
                    "Permission Required", "Only a DJ or track requester can adjust volume."
                ),
                ephemeral=True,
            )
            return
        raw = self.volume_input.value.strip().rstrip("%")
        if not raw.isdigit():
            await interaction.response.send_message(
                embed=error_embed("Invalid Volume", "Enter a number between `0` and `200`."),
                ephemeral=True,
            )
            return
        new_vol = max(0, min(200, int(raw)))
        await player.set_volume(new_vol)
        await self.bot.refresh_now_playing_panel(guild_id, bot_index=self.bot_index)
        await interaction.response.send_message(
            embed=success_embed("Volume Updated", f"Volume set to **{new_vol}%**."),
            ephemeral=True,
        )


def _create_action_button(
    *,
    label: str | None = None,
    emoji: str | None = None,
    style: discord.ButtonStyle = discord.ButtonStyle.secondary,
    custom_id: str | None = None,
    disabled: bool = False,
    handler: Any,
) -> discord.ui.Button[Any]:
    class _BoundButton(discord.ui.Button[Any]):
        async def callback(self, interaction: discord.Interaction) -> None:
            await handler(interaction)

    return _BoundButton(
        label=label,
        emoji=emoji,
        style=style,
        custom_id=custom_id,
        disabled=disabled,
    )


if supports_components_v2():

    class NowPlayingCardView(discord.ui.LayoutView):
        """Ultra-clean Discord Components V2 Now-Playing player card."""

        def __init__(
            self,
            bot: Szeckbot,
            player: GuildPlayer | None = None,
            settings: GuildSettings | None = None,
            *,
            is_favorited: bool = False,
        ) -> None:
            super().__init__(timeout=None)
            self.bot = bot
            self._build_layout(player, settings, is_favorited=is_favorited)

        def _build_layout(
            self,
            player: GuildPlayer | None,
            settings: GuildSettings | None,
            *,
            is_favorited: bool = False,
        ) -> None:
            self.clear_items()
            emojis = get_ui_emojis()
            container_items: list[Any] = []

            has_track = player is not None and player.current is not None
            is_paused = player is not None and player.state == PlayerState.PAUSED
            is_playing = player is not None and player.state == PlayerState.PLAYING

            if player is not None and player.current is not None:
                cur = player.current
                meta = cur.metadata
                fav_mark = "  ♥" if is_favorited else ""
                header_md = (
                    f"### {_format_title_link(meta.title, meta.webpage_url)}{fav_mark}\n"
                    f"**{meta.artist or 'Unknown Artist'}**\n"
                    f"-# Added by {_format_requester(cur.requester_id, cur.requester_name)}"
                )

                lyrics_snippet = None
                if getattr(player, "inline_lyrics_enabled", False):
                    cached_lyrics = getattr(player, "inline_lyrics_result", None)
                    lyrics_snippet = format_inline_lyrics_snippet(
                        cached_lyrics,
                        player.playback_position(),
                        is_paused=is_paused,
                    )

                body_md = f"{header_md}\n\n{lyrics_snippet}" if lyrics_snippet else header_md

                if meta.thumbnail_url:
                    container_items.append(
                        discord.ui.Section(
                            discord.ui.TextDisplay(body_md),
                            accessory=discord.ui.Thumbnail(media=meta.thumbnail_url),
                        )
                    )
                else:
                    container_items.append(discord.ui.TextDisplay(body_md))

                progress_md = format_sleek_progress_bar(
                    player.playback_position(),
                    None if meta.is_live else meta.duration,
                    width=13,
                    custom_emojis=emojis.as_progress_map(),
                )
                container_items.append(discord.ui.TextDisplay(progress_md))
                container_items.append(discord.ui.TextDisplay(_build_status_line(player, settings)))
            else:
                container_items.append(
                    discord.ui.TextDisplay(
                        "### Nothing playing\n"
                        "-# Use `/play` or type a song name or link here to start listening."
                    )
                )

            # Single sleek 5-button transport row (Shuffle · Prev · Play/Pause · Next · More)
            shuffle_disabled = player is not None and len(player.queue) < 2
            prev_disabled = player is not None and (not has_track or len(player.queue.history) == 0)
            skip_disabled = player is not None and not has_track
            toggle_disabled = player is not None and not (is_playing or is_paused)
            toggle_emoji = emojis.pause if is_playing else emojis.play
            toggle_style = (
                discord.ButtonStyle.primary
                if (is_playing or is_paused or player is None)
                else discord.ButtonStyle.secondary
            )

            action_row = discord.ui.ActionRow(
                _create_action_button(
                    emoji=emojis.shuffle,
                    style=discord.ButtonStyle.secondary,
                    custom_id="szeckbot:cv2:shuffle",
                    disabled=shuffle_disabled,
                    handler=self._on_shuffle,
                ),
                _create_action_button(
                    emoji=emojis.prev,
                    style=discord.ButtonStyle.secondary,
                    custom_id="szeckbot:cv2:prev",
                    disabled=prev_disabled,
                    handler=self._on_prev,
                ),
                _create_action_button(
                    emoji=toggle_emoji,
                    style=toggle_style,
                    custom_id="szeckbot:cv2:pause_resume",
                    disabled=toggle_disabled,
                    handler=self._on_pause_resume,
                ),
                _create_action_button(
                    emoji=emojis.next,
                    style=discord.ButtonStyle.secondary,
                    custom_id="szeckbot:cv2:skip",
                    disabled=skip_disabled,
                    handler=self._on_skip,
                ),
                _create_action_button(
                    emoji=emojis.more,
                    style=discord.ButtonStyle.secondary,
                    custom_id="szeckbot:cv2:more",
                    disabled=False,
                    handler=self._on_more,
                ),
            )
            container_items.append(action_row)
            self.add_item(discord.ui.Container(*container_items))

        async def _on_shuffle(self, interaction: discord.Interaction) -> None:
            guarded = await _guard_same_voice(interaction)
            if guarded is None:
                return
            member, guild_id = guarded
            player = _resolve_player(self.bot, interaction, guild_id)
            settings = await self.bot.settings_repo.get_settings(guild_id)
            if not is_dj_or_admin(member, settings) and not can_control_track(
                member, player, settings
            ):
                await interaction.response.send_message(
                    embed=error_embed("Permission Required", "DJ role required to shuffle."),
                    ephemeral=True,
                )
                return
            async with player.lock:
                if len(player.queue) < 2:
                    await interaction.response.send_message(
                        embed=error_embed(
                            "Nothing to Shuffle", "Need at least 2 queued tracks to shuffle."
                        ),
                        ephemeral=True,
                    )
                    return
                player.queue.shuffle()
                player.schedule_preresolve()
            await self.bot.refresh_now_playing_panel(guild_id, bot_index=player.bot_index)
            await interaction.response.send_message(
                embed=success_embed("Queue Shuffled", f"Shuffled **{len(player.queue)}** tracks."),
                ephemeral=True,
            )

        async def _on_prev(self, interaction: discord.Interaction) -> None:
            guarded = await _guard_same_voice(interaction)
            if guarded is None:
                return
            member, guild_id = guarded
            player = _resolve_player(self.bot, interaction, guild_id)
            settings = await self.bot.settings_repo.get_settings(guild_id)
            if not can_control_track(member, player, settings):
                await interaction.response.send_message(
                    embed=error_embed("Permission Required", "Only a DJ or requester can go back."),
                    ephemeral=True,
                )
                return
            await interaction.response.defer()
            prev = await player.previous()
            if prev is None:
                await interaction.followup.send(
                    embed=error_embed("No History", "No previous track in history."),
                    ephemeral=True,
                )

        async def _on_pause_resume(self, interaction: discord.Interaction) -> None:
            guarded = await _guard_same_voice(interaction)
            if guarded is None:
                return
            member, guild_id = guarded
            player = _resolve_player(self.bot, interaction, guild_id)
            settings = await self.bot.settings_repo.get_settings(guild_id)
            if not can_control_track(member, player, settings):
                await interaction.response.send_message(
                    embed=error_embed(
                        "Permission Required", "Only a DJ or the track requester can pause/resume."
                    ),
                    ephemeral=True,
                )
                return

            if player.state == PlayerState.PLAYING:
                changed = await player.pause()
                if not changed:
                    await interaction.response.send_message(
                        embed=error_embed("Not Playing", "Could not pause right now."),
                        ephemeral=True,
                    )
                    return
            elif player.state == PlayerState.PAUSED:
                changed = await player.resume()
                if not changed:
                    await interaction.response.send_message(
                        embed=error_embed("Not Paused", "Could not resume right now."),
                        ephemeral=True,
                    )
                    return
            else:
                await interaction.response.send_message(
                    embed=error_embed("Idle", "Nothing is currently playing."),
                    ephemeral=True,
                )
                return

            updated_view = NowPlayingCardView(self.bot, player, settings)
            await interaction.response.edit_message(view=updated_view)

        async def _on_skip(self, interaction: discord.Interaction) -> None:
            guarded = await _guard_same_voice(interaction)
            if guarded is None:
                return
            member, guild_id = guarded
            player = _resolve_player(self.bot, interaction, guild_id)
            settings = await self.bot.settings_repo.get_settings(guild_id)
            if player.current is None:
                await interaction.response.send_message(
                    embed=error_embed("Idle", "Nothing is playing to skip."),
                    ephemeral=True,
                )
                return
            if can_control_track(member, player, settings):
                await interaction.response.defer()
                await player.skip()
                return
            vc = player.get_voice_client()
            vc_channel = getattr(vc, "channel", None) if vc is not None else None
            threshold = compute_vote_skip_threshold(vc_channel, settings.vote_skip_ratio)
            player.vote_skips.add(member.id)
            votes = len(player.vote_skips)
            if votes >= threshold:
                await interaction.response.defer()
                await player.skip()
            else:
                await interaction.response.send_message(
                    embed=info_embed(
                        "Vote Skip Recorded",
                        f"{votes}/{threshold} votes to skip **{player.current.metadata.title}**.",
                    ),
                    ephemeral=True,
                )

        async def _on_more(self, interaction: discord.Interaction) -> None:
            if interaction.guild is None:
                return
            player = _resolve_player(self.bot, interaction, interaction.guild.id)
            settings = await self.bot.settings_repo.get_settings(interaction.guild.id)
            is_fav = False
            if player.current is not None and getattr(self.bot, "favorites_repo", None) is not None:
                with contextlib.suppress(Exception):
                    is_fav = await self.bot.favorites_repo.is_favorite(
                        interaction.user.id, player.current.metadata.webpage_url
                    )
            menu = MoreMenuView(
                self.bot,
                interaction.guild.id,
                settings=settings,
                bot_index=player.bot_index,
                is_favorited=is_fav,
            )
            await interaction.response.send_message(view=menu, ephemeral=True)

    class MoreMenuView(discord.ui.LayoutView):
        """Ephemeral sleek Components V2 action menu opened by the ••• button."""

        def __init__(
            self,
            bot: Szeckbot,
            guild_id: int,
            *,
            settings: GuildSettings,
            bot_index: int = 0,
            is_favorited: bool = False,
        ) -> None:
            super().__init__(timeout=120)
            self.bot = bot
            self.guild_id = guild_id
            self.bot_index = bot_index
            self.is_favorited = is_favorited
            self._build_menu(settings)

        def _build_menu(self, settings: GuildSettings) -> None:
            self.clear_items()
            player = self.bot.players.get(self.guild_id, bot_index=self.bot_index)
            has_track = player.current is not None
            upcoming = player.queue.peek_next()
            next_sub = (
                f"Next: {upcoming.metadata.title[:52]}"
                if upcoming is not None
                else (f"{len(player.queue)} queued" if len(player.queue) else "Queue is empty")
            )
            lyrics_on = bool(getattr(player, "inline_lyrics_enabled", False))
            loop_label = {
                LoopMode.OFF: "Off",
                LoopMode.TRACK: "Track",
                LoopMode.QUEUE: "Queue",
            }[player.loop_mode]
            automix_on = settings.crossfade_seconds > 0.0
            autodj_on = bool(player.autoplay)

            top_items: list[Any] = [
                discord.ui.Section(
                    discord.ui.TextDisplay(f"**View queue**\n-# {next_sub}"),
                    accessory=_create_action_button(
                        label="Open",
                        style=discord.ButtonStyle.secondary,
                        handler=self._on_queue,
                    ),
                ),
                discord.ui.Section(
                    discord.ui.TextDisplay(
                        f"**{'Hide lyrics' if lyrics_on else 'Show lyrics'}**\n"
                        "-# Follow along with the song"
                    ),
                    accessory=_create_action_button(
                        label="Hide" if lyrics_on else "Show",
                        style=discord.ButtonStyle.primary
                        if lyrics_on
                        else discord.ButtonStyle.secondary,
                        disabled=not has_track,
                        handler=self._on_toggle_lyrics,
                    ),
                ),
                discord.ui.Section(
                    discord.ui.TextDisplay(f"**Repeat**\n-# {loop_label}"),
                    accessory=_create_action_button(
                        label=loop_label,
                        style=discord.ButtonStyle.primary
                        if player.loop_mode != LoopMode.OFF
                        else discord.ButtonStyle.secondary,
                        handler=self._on_repeat,
                    ),
                ),
            ]

            client_id = str(
                getattr(getattr(self.bot, "config", None), "discord_client_id", "") or ""
            ).strip()
            if client_id:
                top_items.append(
                    discord.ui.Section(
                        discord.ui.TextDisplay(
                            "**Open in Discord**\n-# Start the music activity in your call"
                        ),
                        accessory=_create_action_button(
                            label="Launch",
                            style=discord.ButtonStyle.secondary,
                            handler=self._on_activity,
                        ),
                    )
                )

            bottom_items: list[Any] = [
                discord.ui.Section(
                    discord.ui.TextDisplay(
                        f"**{'Turn off Auto-Mix' if automix_on else 'Turn on Auto-Mix'}**\n"
                        "-# Blends one song into the next"
                    ),
                    accessory=_create_action_button(
                        label="On" if automix_on else "Off",
                        style=discord.ButtonStyle.success
                        if automix_on
                        else discord.ButtonStyle.secondary,
                        handler=self._on_toggle_automix,
                    ),
                ),
                discord.ui.Section(
                    discord.ui.TextDisplay(
                        f"**{'Turn off Auto-DJ' if autodj_on else 'Turn on Auto-DJ'}**\n"
                        "-# Keeps playing when the queue ends"
                    ),
                    accessory=_create_action_button(
                        label="On" if autodj_on else "Off",
                        style=discord.ButtonStyle.success
                        if autodj_on
                        else discord.ButtonStyle.secondary,
                        handler=self._on_toggle_autodj,
                    ),
                ),
                discord.ui.Section(
                    discord.ui.TextDisplay(
                        "**Effects**\n"
                        f"-# {player.filter_profile.label if player.filter_profile.is_active else 'Bass boost, nightcore and more'}"
                    ),
                    accessory=_create_action_button(
                        label="Effects",
                        style=discord.ButtonStyle.primary
                        if player.filter_profile.is_active
                        else discord.ButtonStyle.secondary,
                        handler=self._on_effects,
                    ),
                ),
                discord.ui.Section(
                    discord.ui.TextDisplay(
                        f"**{'Saved to favorites' if self.is_favorited else 'Favorite'}**\n"
                        "-# Save the current track to your library"
                    ),
                    accessory=_create_action_button(
                        label="Saved" if self.is_favorited else "Save",
                        style=discord.ButtonStyle.success
                        if self.is_favorited
                        else discord.ButtonStyle.secondary,
                        disabled=not has_track,
                        handler=self._on_favorite,
                    ),
                ),
                discord.ui.Section(
                    discord.ui.TextDisplay(f"**Volume**\n-# Currently {player.volume}%"),
                    accessory=_create_action_button(
                        label=f"{player.volume}%",
                        style=discord.ButtonStyle.secondary,
                        handler=self._on_volume,
                    ),
                ),
                discord.ui.Section(
                    discord.ui.TextDisplay("**Stop**\n-# Ends the music and leaves the call"),
                    accessory=_create_action_button(
                        label="Stop",
                        style=discord.ButtonStyle.danger,
                        disabled=not has_track,
                        handler=self._on_stop,
                    ),
                ),
            ]

            sep: Any = discord.ui.Separator() if hasattr(discord.ui, "Separator") else None
            children: list[Any] = list(top_items)
            if sep is not None:
                children.append(sep)
            children.extend(bottom_items)
            self.add_item(discord.ui.Container(*children))

        async def _rerender(self, interaction: discord.Interaction) -> None:
            settings = await self.bot.settings_repo.get_settings(self.guild_id)
            self._build_menu(settings)
            await interaction.response.edit_message(view=self)

        async def _on_queue(self, interaction: discord.Interaction) -> None:
            player = self.bot.players.get(self.guild_id, bot_index=self.bot_index)
            settings = await self.bot.settings_repo.get_settings(self.guild_id)
            embed, _, total = build_queue_embed(player, settings, page=1)
            q_view = QueuePaginationView(
                self.bot,
                self.guild_id,
                page=1,
                total_pages=total,
                bot_index=self.bot_index,
            )
            await interaction.response.send_message(embed=embed, view=q_view, ephemeral=True)

        async def _on_toggle_lyrics(self, interaction: discord.Interaction) -> None:
            player = self.bot.players.get(self.guild_id, bot_index=self.bot_index)
            next_state = not bool(getattr(player, "inline_lyrics_enabled", False))
            player.inline_lyrics_enabled = next_state
            if next_state and player.current is not None:
                cached = getattr(player, "inline_lyrics_result", None)
                cached_tid = getattr(player, "inline_lyrics_track_id", None)
                meta = player.current.metadata
                if cached is None or cached_tid != meta.track_id:
                    await interaction.response.defer(ephemeral=True)
                    with contextlib.suppress(Exception):
                        res = await self.bot.lyrics_client.get_lyrics(
                            self.bot.http_session,
                            query=meta.title,
                            artist=meta.artist,
                            duration=meta.duration,
                        )
                        player.inline_lyrics_result = res
                        player.inline_lyrics_track_id = meta.track_id
                    await self.bot.refresh_now_playing_panel(
                        self.guild_id, bot_index=self.bot_index
                    )
                    settings = await self.bot.settings_repo.get_settings(self.guild_id)
                    self._build_menu(settings)
                    await interaction.edit_original_response(view=self)
                    return
            await self.bot.refresh_now_playing_panel(self.guild_id, bot_index=self.bot_index)
            await self._rerender(interaction)

        async def _on_repeat(self, interaction: discord.Interaction) -> None:
            guarded = await _guard_same_voice(interaction)
            if guarded is None:
                return
            member, guild_id = guarded
            player = self.bot.players.get(guild_id, bot_index=self.bot_index)
            settings = await self.bot.settings_repo.get_settings(guild_id)
            if not can_control_track(member, player, settings):
                await interaction.response.send_message(
                    embed=error_embed(
                        "Permission Required", "Only a DJ or track requester can change repeat."
                    ),
                    ephemeral=True,
                )
                return
            await player.set_loop_mode(player.loop_mode.next_mode())
            await self.bot.refresh_now_playing_panel(guild_id, bot_index=self.bot_index)
            await self._rerender(interaction)

        async def _on_activity(self, interaction: discord.Interaction) -> None:
            launch_activity = getattr(interaction.response, "launch_activity", None)
            if callable(launch_activity):
                with contextlib.suppress(Exception):
                    await launch_activity()
                    return
            public_url = str(
                getattr(getattr(self.bot, "config", None), "public_url", "") or ""
            ).rstrip("/")
            target = f"{public_url}/activity" if public_url else "/activity"
            await interaction.response.send_message(
                embed=info_embed(
                    "Open in Discord",
                    f"Launch the **Szeckbot Activity** inside your voice channel, or open [the companion]({target}).",
                ),
                ephemeral=True,
            )

        async def _on_toggle_automix(self, interaction: discord.Interaction) -> None:
            guarded = await _guard_same_voice(interaction)
            if guarded is None:
                return
            member, guild_id = guarded
            player = self.bot.players.get(guild_id, bot_index=self.bot_index)
            settings = await self.bot.settings_repo.get_settings(guild_id)
            if not is_dj_or_admin(member, settings) and not can_control_track(
                member, player, settings
            ):
                await interaction.response.send_message(
                    embed=error_embed(
                        "Permission Required", "DJ role required to toggle Auto-Mix."
                    ),
                    ephemeral=True,
                )
                return
            new_fade = 0.0 if settings.crossfade_seconds > 0.0 else 4.0
            await self.bot.settings_repo.update_settings(guild_id, crossfade_seconds=new_fade)
            await self.bot.refresh_now_playing_panel(guild_id, bot_index=self.bot_index)
            await self._rerender(interaction)

        async def _on_toggle_autodj(self, interaction: discord.Interaction) -> None:
            guarded = await _guard_same_voice(interaction)
            if guarded is None:
                return
            member, guild_id = guarded
            player = self.bot.players.get(guild_id, bot_index=self.bot_index)
            settings = await self.bot.settings_repo.get_settings(guild_id)
            if not can_control_track(member, player, settings):
                await interaction.response.send_message(
                    embed=error_embed(
                        "Permission Required", "Only a DJ or requester can toggle Auto-DJ."
                    ),
                    ephemeral=True,
                )
                return
            await player.set_autoplay(not player.autoplay)
            await self.bot.refresh_now_playing_panel(guild_id, bot_index=self.bot_index)
            await self._rerender(interaction)

        async def _on_effects(self, interaction: discord.Interaction) -> None:
            await interaction.response.send_modal(
                EffectsModal(self.bot, self.guild_id, bot_index=self.bot_index)
            )

        async def _on_volume(self, interaction: discord.Interaction) -> None:
            await interaction.response.send_modal(
                VolumeModal(self.bot, self.guild_id, bot_index=self.bot_index)
            )

        async def _on_favorite(self, interaction: discord.Interaction) -> None:
            player = self.bot.players.get(self.guild_id, bot_index=self.bot_index)
            if player.current is None:
                await interaction.response.send_message(
                    embed=error_embed("Idle", "No track is currently playing."),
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
            if added:
                self.is_favorited = True
            else:
                await self.bot.favorites_repo.remove_favorite(interaction.user.id, meta.webpage_url)
                self.is_favorited = False
            await self._rerender(interaction)

        async def _on_stop(self, interaction: discord.Interaction) -> None:
            guarded = await _guard_same_voice(interaction)
            if guarded is None:
                return
            member, guild_id = guarded
            player = self.bot.players.get(guild_id, bot_index=self.bot_index)
            settings = await self.bot.settings_repo.get_settings(guild_id)
            if not can_control_track(member, player, settings):
                await interaction.response.send_message(
                    embed=error_embed(
                        "Permission Required",
                        "Only a DJ or active solo listener can stop playback.",
                    ),
                    ephemeral=True,
                )
                return
            await interaction.response.defer(ephemeral=True)
            await player.stop(disconnect=True)
            await interaction.followup.send(
                embed=info_embed("Stopped", "Ended playback and left the voice channel."),
                ephemeral=True,
            )

else:  # pragma: no cover - fallback when running older discord.py without Components V2

    class NowPlayingCardView(discord.ui.View):  # type: ignore[no-redef]
        def __init__(self, bot: Szeckbot, *args: Any, **kwargs: Any) -> None:
            super().__init__(timeout=None)
            self.bot = bot

    class MoreMenuView(discord.ui.View):  # type: ignore[no-redef]
        def __init__(self, bot: Szeckbot, guild_id: int, *args: Any, **kwargs: Any) -> None:
            super().__init__(timeout=120)
            self.bot = bot
            self.guild_id = guild_id
