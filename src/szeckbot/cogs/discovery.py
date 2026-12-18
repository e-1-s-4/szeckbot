"""Search, LRCLIB synced lyrics, and real-time FFmpeg audio filters cog."""

from __future__ import annotations

from typing import TYPE_CHECKING

import discord
from discord import app_commands
from discord.ext import commands

from szeckbot.audio.filters import FILTER_PRESETS, FilterProfile, clamp_filter_values
from szeckbot.providers.models import ProviderError
from szeckbot.ui.embeds import build_lyrics_embed, error_embed, info_embed, success_embed
from szeckbot.ui.views import LyricsView, SearchSelectView
from szeckbot.utils.permissions import can_control_track, ensure_same_voice

if TYPE_CHECKING:
    from szeckbot.bot import Szeckbot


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

        await interaction.response.defer()
        provider_source = source.value if source else "youtube"
        try:
            results = await self.bot.media_resolver.search_tracks(
                query, limit=8, source=provider_source
            )
        except ProviderError as exc:
            await interaction.followup.send(
                embed=error_embed("Search Failed", str(exc)),
                ephemeral=True,
            )
            return

        view = SearchSelectView(
            self.bot,
            results=results,
            user_id=interaction.user.id,
            guild_id=interaction.guild.id,
            channel_id=interaction.channel_id or 0,
        )
        lines = [f"`{idx}.` **{r.title}** — {r.artist}" for idx, r in enumerate(results, start=1)]
        embed = info_embed(f"Search Results ({provider_source.title()})", "\n".join(lines))
        embed.set_footer(text="Select one or more tracks from the menu below.")
        msg = await interaction.followup.send(embed=embed, view=view, wait=True)
        view.message = msg

    @app_commands.command(name="lyrics", description="Fetch plain or live-synced lyrics via LRCLIB")
    @app_commands.describe(
        query="Song title (defaults to active track)", artist="Optional artist name"
    )
    async def lyrics_cmd(
        self,
        interaction: discord.Interaction,
        query: str | None = None,
        artist: str | None = None,
    ) -> None:
        if interaction.guild is None:
            return
        player = self.bot.players.get(interaction.guild.id)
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
        result = await self.bot.lyrics_client.get_lyrics(
            self.bot.http_session,
            query=target_query,
            artist=target_artist,
            duration=target_duration,
        )
        if result is None:
            await interaction.followup.send(
                embed=error_embed(
                    "Lyrics Not Found", f"No lyrics found on LRCLIB for **{target_query}**."
                ),
                ephemeral=True,
            )
            return

        synced = use_live_sync and bool(result.synced_lyrics)
        embed, total_pages = build_lyrics_embed(
            result,
            page=0,
            synced=synced,
            position_seconds=player.playback_position() if use_live_sync else 0.0,
        )
        view = LyricsView(
            self.bot,
            guild_id=interaction.guild.id if use_live_sync else None,
            track_id=track_id,
            result=result,
            total_pages=total_pages,
            synced=synced,
        )
        msg = await interaction.followup.send(embed=embed, view=view, wait=True)
        if synced:
            view.start_sync_loop(msg)


class FilterCog(
    commands.GroupCog,
    name="filter",
    description="Real-time FFmpeg audio filters and personal filter presets",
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
        player = self.bot.players.get(interaction.guild.id)
        settings = await self.bot.settings_repo.get_settings(interaction.guild.id)
        if not can_control_track(interaction.user, player, settings):
            await interaction.response.send_message(
                embed=error_embed(
                    "Permission Required", "Only a DJ or requester can change filters."
                ),
                ephemeral=True,
            )
            return
        await interaction.response.defer()
        await player.apply_filter(profile)
        await interaction.followup.send(
            embed=success_embed("Audio Filter Updated", f"Applied **{profile.label}**.")
        )

    @app_commands.command(
        name="custom",
        description="Apply custom speed, pitch, bass, treble, and loudness normalization",
    )
    async def custom_cmd(
        self,
        interaction: discord.Interaction,
        speed: app_commands.Range[float, 0.5, 2.0] = 1.0,
        pitch: app_commands.Range[float, 0.5, 2.0] = 1.0,
        bass: app_commands.Range[float, -12.0, 15.0] = 0.0,
        treble: app_commands.Range[float, -12.0, 15.0] = 0.0,
        loudnorm: bool = False,
    ) -> None:
        vc = await ensure_same_voice(interaction, require_bot_connected=True)
        if (
            vc is None
            or interaction.guild is None
            or not isinstance(interaction.user, discord.Member)
        ):
            return
        player = self.bot.players.get(interaction.guild.id)
        settings = await self.bot.settings_repo.get_settings(interaction.guild.id)
        if not can_control_track(interaction.user, player, settings):
            await interaction.response.send_message(
                embed=error_embed(
                    "Permission Required", "Only a DJ or requester can change filters."
                ),
                ephemeral=True,
            )
            return

        s, p, b, t = clamp_filter_values(speed=speed, pitch=pitch, bass=bass, treble=treble)
        profile = FilterProfile(
            key="custom",
            speed=s,
            pitch=p,
            bass=b,
            treble=t,
            loudnorm=loudnorm,
            label=f"Custom ({s:.2f}x, {p:.2f}p)",
        )
        await interaction.response.defer()
        await player.apply_filter(profile)
        await interaction.followup.send(
            embed=success_embed(
                "Custom Filter Applied",
                f"Speed: `{s:.2f}x` • Pitch: `{p:.2f}x` • Bass: `{b:+.1f}dB` • Treble: `{t:+.1f}dB` • Loudnorm: `{loudnorm}`",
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
        current = self.bot.players.get(interaction.guild.id).filter_profile
        s, p, b, t = clamp_filter_values(
            speed=current.speed if speed is None else speed,
            pitch=current.pitch if pitch is None else pitch,
            bass=current.bass if bass is None else bass,
            treble=current.treble if treble is None else treble,
        )
        ln = current.loudnorm if loudnorm is None else loudnorm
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
        player = self.bot.players.get(interaction.guild.id)
        settings = await self.bot.settings_repo.get_settings(interaction.guild.id)
        if not can_control_track(interaction.user, player, settings):
            await interaction.response.send_message(
                embed=error_embed(
                    "Permission Required", "Only a DJ or requester can change filters."
                ),
                ephemeral=True,
            )
            return
        profile = FilterProfile(
            key=preset.filter_key,
            speed=preset.speed,
            pitch=preset.pitch,
            bass=preset.bass,
            treble=preset.treble,
            loudnorm=preset.loudnorm,
            label=preset.name,
        )
        await interaction.response.defer()
        await player.apply_filter(profile)
        await interaction.followup.send(
            embed=success_embed("Loaded Filter Preset", f"Applied **{preset.name}**.")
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
    await bot.add_cog(FilterCog(bot))
