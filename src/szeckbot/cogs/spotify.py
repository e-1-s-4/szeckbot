"""Optional Spotify account linking and metadata-only playlist browsing."""

from __future__ import annotations

import logging
import time
from typing import TYPE_CHECKING

import discord
from discord import app_commands
from discord.ext import commands

from szeckbot.audio.queue import QueuedTrack
from szeckbot.i18n import resolve_locale, translate
from szeckbot.providers.models import TrackMetadata
from szeckbot.providers.spotify import (
    MAX_PLAYLIST_ITEMS,
    SpotifyAPIError,
    SpotifyPlaylist,
)
from szeckbot.security.moderation import (
    check_blocked_content,
    is_text_channel_allowed,
    log_audit_event,
)
from szeckbot.security.oauth_state import build_oauth_state
from szeckbot.ui.embeds import error_embed, info_embed, success_embed
from szeckbot.utils.formatting import format_compact_duration
from szeckbot.utils.permissions import ensure_same_voice, is_dj_or_admin

if TYPE_CHECKING:
    from szeckbot.bot import Szeckbot

logger = logging.getLogger(__name__)

_SPOTIFY_LIMITS_NOTE = (
    "Spotify currently requires a Spotify **Premium** account to register a developer app, "
    "and development-mode apps are limited to a small number of test users unless approved "
    "for extended quota. Szeckbot only reads your own playlist metadata and matches tracks "
    "to open playable sources — it never downloads or streams Spotify audio."
)


def _spotify_state_secret(bot: Szeckbot) -> str:
    return bot.config.session_secret or bot.config.discord_token


class SpotifyPlaylistSelectView(discord.ui.View):
    """Owner-only select menu to queue one of the linked user's Spotify playlists."""

    def __init__(
        self,
        cog: SpotifyCog,
        *,
        user_id: int,
        guild_id: int,
        channel_id: int,
        playlists: list[SpotifyPlaylist],
    ) -> None:
        super().__init__(timeout=180)
        self.cog = cog
        self.user_id = user_id
        self.guild_id = guild_id
        self.channel_id = channel_id
        self.playlists = playlists
        options = [
            discord.SelectOption(
                label=pl.name[:100],
                description=f"{pl.track_count} track(s) • {pl.owner_name or 'Spotify'}"[:100],
                value=str(idx),
            )
            for idx, pl in enumerate(playlists[:25])
        ]
        if options:
            self.add_item(_SpotifyPlaylistSelect(options=options))

    async def handle_selection(self, interaction: discord.Interaction, values: list[str]) -> None:
        if interaction.user.id != self.user_id:
            await interaction.response.send_message(
                embed=error_embed(
                    "Not Your Playlist List",
                    "Only the user who ran `/spotify playlists` can pick from this list.",
                ),
                ephemeral=True,
            )
            return
        if not values or not values[0].isdigit():
            return
        idx = int(values[0])
        if idx < 0 or idx >= len(self.playlists):
            await interaction.response.send_message(
                embed=error_embed("Playlist Not Found", "That playlist is no longer in the list."),
                ephemeral=True,
            )
            return
        await self.cog.queue_playlist_interaction(
            interaction,
            self.playlists[idx],
            replace_original=True,
        )
        self.stop()

    @discord.ui.button(label="Cancel", style=discord.ButtonStyle.danger, row=1)
    async def cancel_btn(
        self, interaction: discord.Interaction, button: discord.ui.Button[SpotifyPlaylistSelectView]
    ) -> None:
        if interaction.user.id != self.user_id:
            await interaction.response.send_message(
                embed=error_embed("Not Your Playlist List", "Only the requester can cancel."),
                ephemeral=True,
            )
            return
        await interaction.response.edit_message(
            embed=info_embed("Spotify Playlists", "Selection cancelled."), view=None
        )
        self.stop()


class _SpotifyPlaylistSelect(discord.ui.Select[SpotifyPlaylistSelectView]):
    def __init__(self, *, options: list[discord.SelectOption]) -> None:
        super().__init__(
            placeholder="Choose a Spotify playlist to queue...",
            min_values=1,
            max_values=1,
            options=options,
        )

    async def callback(self, interaction: discord.Interaction) -> None:
        if self.view is not None:
            await self.view.handle_selection(interaction, list(self.values))


class SpotifyCog(commands.GroupCog, name="spotify", description="Link Spotify playlists"):
    def __init__(self, bot: Szeckbot) -> None:
        self.bot = bot
        super().__init__()

    def _configured(self) -> bool:
        client = getattr(self.bot, "spotify_client", None)
        return bool(getattr(client, "configured", False))

    async def _access_token(self, user_id: int) -> str:
        repo = getattr(self.bot, "spotify_repo", None)
        client = getattr(self.bot, "spotify_client", None)
        if repo is None or client is None or not getattr(client, "configured", False):
            raise SpotifyAPIError("Spotify integration is not configured.")
        account = await repo.get_account(user_id)
        if account is None:
            raise SpotifyAPIError("Your Spotify account is not linked. Run `/spotify link` first.")
        if account.expires_at > time.time() + 60:
            return str(account.access_token)
        refreshed = await client.refresh_token(
            self.bot.http_session, refresh_token=account.refresh_token
        )
        await repo.update_tokens(
            user_id,
            access_token=refreshed.access_token,
            expires_at=refreshed.expires_at,
            refresh_token=refreshed.refresh_token or None,
        )
        return str(refreshed.access_token)

    @app_commands.command(
        name="link",
        description="Get a link to connect your Spotify account for own-playlist browsing",
    )
    async def link_cmd(self, interaction: discord.Interaction) -> None:
        if not self._configured():
            await interaction.response.send_message(
                embed=error_embed(
                    "Spotify Not Configured",
                    "An administrator must set `SPOTIFY_CLIENT_ID`, `SPOTIFY_CLIENT_SECRET`, "
                    "and `SPOTIFY_REDIRECT_URI` (or `SZECKBOT_PUBLIC_URL`) in `.env`, register "
                    "the exact redirect URI in the Spotify developer dashboard, and restart.",
                ),
                ephemeral=True,
            )
            return
        repo = getattr(self.bot, "spotify_repo", None)
        if repo is None or not getattr(repo, "can_store", False):
            await interaction.response.send_message(
                embed=error_embed(
                    "Encrypted Storage Unavailable",
                    "Set `SZECKBOT_SESSION_SECRET` so Spotify tokens can be encrypted at rest, "
                    "then restart Szeckbot.",
                ),
                ephemeral=True,
            )
            return
        state = build_oauth_state(_spotify_state_secret(self.bot), interaction.user.id)
        try:
            url = self.bot.spotify_client.authorization_url(state)
        except ValueError as exc:
            await interaction.response.send_message(
                embed=error_embed("Spotify Not Configured", str(exc)), ephemeral=True
            )
            return
        embed = info_embed(
            "Link Spotify Account",
            f"1. Open [Authorize Spotify]({url}) and approve read access for your playlists.\n"
            "2. Spotify will redirect back to Szeckbot and confirm the link.\n\n"
            f"**Limits & privacy:** {_SPOTIFY_LIMITS_NOTE}\n"
            "Tokens are encrypted at rest; `/spotify unlink` deletes them.",
        )
        await interaction.response.send_message(embed=embed, ephemeral=True)

    @app_commands.command(name="status", description="Show your Spotify link status")
    async def status_cmd(self, interaction: discord.Interaction) -> None:
        repo = getattr(self.bot, "spotify_repo", None)
        name = (
            await repo.get_display_name(interaction.user.id)
            if repo is not None and hasattr(repo, "get_display_name")
            else None
        )
        configured = self._configured()
        lines = [
            f"**Bot integration:** {'Configured' if configured else 'Not configured'}",
            f"**Your account:** {f'Linked as **{name}**' if name else 'Not linked'}",
        ]
        if not configured:
            lines.append(
                "An administrator can configure `SPOTIFY_CLIENT_ID`, `SPOTIFY_CLIENT_SECRET`, "
                "and `SPOTIFY_REDIRECT_URI` in `.env`."
            )
        elif name is None:
            lines.append("Run `/spotify link` to connect your account.")
        else:
            lines.append("Run `/spotify playlists` to browse and queue your own playlists.")
        await interaction.response.send_message(
            embed=info_embed("Spotify Account", "\n".join(lines)), ephemeral=True
        )

    @app_commands.command(
        name="unlink", description="Unlink your Spotify account and delete its tokens"
    )
    async def unlink_cmd(self, interaction: discord.Interaction) -> None:
        repo = getattr(self.bot, "spotify_repo", None)
        if repo is None:
            await interaction.response.send_message(
                embed=info_embed("Spotify Account", "No Spotify account is linked."),
                ephemeral=True,
            )
            return
        removed = await repo.unlink_account(interaction.user.id)
        if removed:
            await interaction.response.send_message(
                embed=success_embed(
                    "Spotify Unlinked",
                    "Your Spotify account was unlinked and its stored tokens were deleted.",
                ),
                ephemeral=True,
            )
            return
        await interaction.response.send_message(
            embed=info_embed("Spotify Account", "No Spotify account is linked."),
            ephemeral=True,
        )

    @app_commands.command(
        name="playlists", description="Browse your linked Spotify playlists and queue one"
    )
    async def playlists_cmd(self, interaction: discord.Interaction) -> None:
        if not self._configured():
            await interaction.response.send_message(
                embed=error_embed(
                    "Spotify Not Configured",
                    "Set `SPOTIFY_CLIENT_ID`, `SPOTIFY_CLIENT_SECRET`, and "
                    "`SPOTIFY_REDIRECT_URI` in `.env` to enable Spotify linking.",
                ),
                ephemeral=True,
            )
            return
        if interaction.guild is None:
            await interaction.response.send_message(
                embed=error_embed("Server Only", "Run this inside a server."), ephemeral=True
            )
            return
        await interaction.response.defer(ephemeral=True)
        try:
            token = await self._access_token(interaction.user.id)
            playlists = await self.bot.spotify_client.list_playlists(
                self.bot.http_session, token, limit=50
            )
        except SpotifyAPIError as exc:
            await interaction.followup.send(
                embed=error_embed(
                    "Spotify Error",
                    f"{exc} If your link expired, run `/spotify link` again.",
                ),
                ephemeral=True,
            )
            return
        if not playlists:
            await interaction.followup.send(
                embed=info_embed(
                    "Your Spotify Playlists",
                    "No playlists found on your Spotify account. Create one in Spotify and try again.",
                ),
                ephemeral=True,
            )
            return
        lines = [
            f"`{idx:02d}` **{pl.name[:80]}** — {pl.track_count} track(s)"
            for idx, pl in enumerate(playlists[:15], start=1)
        ]
        if len(playlists) > 15:
            lines.append(f"-# ...and {len(playlists) - 15} more; use `/spotify play` with a name.")
        embed = info_embed(
            "Your Spotify Playlists",
            "\n".join(lines)
            + "\n\nPick one from the menu below or use `/spotify play playlist:<name or ID>`.",
        )
        view = SpotifyPlaylistSelectView(
            self,
            user_id=interaction.user.id,
            guild_id=interaction.guild.id,
            channel_id=interaction.channel_id or 0,
            playlists=playlists[:25],
        )
        await interaction.followup.send(embed=embed, view=view, ephemeral=True)

    @app_commands.command(
        name="play", description="Queue a playlist from your linked Spotify account"
    )
    @app_commands.describe(playlist="Playlist name or Spotify playlist ID")
    async def play_cmd(self, interaction: discord.Interaction, playlist: str) -> None:
        if not self._configured():
            await interaction.response.send_message(
                embed=error_embed(
                    "Spotify Not Configured",
                    "Set `SPOTIFY_CLIENT_ID`, `SPOTIFY_CLIENT_SECRET`, and "
                    "`SPOTIFY_REDIRECT_URI` in `.env` to enable Spotify linking.",
                ),
                ephemeral=True,
            )
            return
        await self.queue_playlist_interaction(
            interaction, playlist_query=playlist, replace_original=False
        )

    async def queue_playlist_interaction(
        self,
        interaction: discord.Interaction,
        playlist: SpotifyPlaylist | None = None,
        *,
        playlist_query: str | None = None,
        replace_original: bool = False,
    ) -> None:
        vc = await ensure_same_voice(interaction)
        if (
            vc is None
            or interaction.guild is None
            or not isinstance(interaction.user, discord.Member)
        ):
            return
        member = interaction.user
        settings = await self.bot.settings_repo.get_settings(interaction.guild.id)
        prefs = await self.bot.user_prefs_repo.get_preferences(member.id)
        loc = resolve_locale(prefs.locale, settings.locale)
        if not is_text_channel_allowed(interaction.channel_id, settings):
            await interaction.response.send_message(
                embed=error_embed(
                    "Channel Restricted", translate("channel_not_allowed", locale=loc)
                ),
                ephemeral=True,
            )
            return
        is_dj = is_dj_or_admin(member, settings)
        if settings.dj_only_queue and not is_dj:
            await interaction.response.send_message(
                embed=error_embed(
                    "DJ-Only Queue",
                    "This server currently restricts queueing to DJs and server managers.",
                ),
                ephemeral=True,
            )
            return
        registry = getattr(self.bot, "provider_registry", None)
        if registry is not None and not registry.is_source_allowed(
            "spotify",
            enabled_sources_csv=settings.enabled_sources,
            disabled_sources_csv=settings.disabled_sources,
        ):
            await interaction.response.send_message(
                embed=error_embed("Source Disabled", translate("source_blocked", locale=loc)),
                ephemeral=True,
            )
            return
        await interaction.response.defer(ephemeral=replace_original)
        try:
            token = await self._access_token(member.id)
            chosen = playlist
            if chosen is None:
                query = (playlist_query or "").strip()
                if not query:
                    raise SpotifyAPIError("Provide a Spotify playlist name or ID.")
                playlists = await self.bot.spotify_client.list_playlists(
                    self.bot.http_session, token, limit=50
                )
                lowered = query.lower()
                chosen = next(
                    (p for p in playlists if p.id == query or p.name.lower() == lowered),
                    None,
                ) or next((p for p in playlists if lowered in p.name.lower()), None)
                if chosen is None:
                    raise SpotifyAPIError(
                        f"No playlist named or matching `{query}` was found in your Spotify account."
                    )
            loaded_playlist, tracks = await self.bot.spotify_client.get_playlist(
                self.bot.http_session,
                token,
                chosen.id,
                max_items=MAX_PLAYLIST_ITEMS,
            )
        except SpotifyAPIError as exc:
            embed = error_embed(
                "Spotify Playlist Unavailable",
                f"{exc} Note: Spotify only returns full items for playlists you own or "
                "collaborate on; run `/spotify link` again if your session expired.",
            )
            if replace_original:
                await interaction.edit_original_response(embed=embed, view=None)
            else:
                await interaction.followup.send(embed=embed, ephemeral=True)
            return
        if not tracks:
            embed = info_embed(
                "Empty Playlist",
                f"**{loaded_playlist.name}** has no readable tracks (local files are skipped).",
            )
            if replace_original:
                await interaction.edit_original_response(embed=embed, view=None)
            else:
                await interaction.followup.send(embed=embed, ephemeral=True)
            return

        player = self.bot.players.for_voice(interaction.guild.id, vc.id)
        existing_user_count = player.queue.count_for_requester(member.id)
        queued: list[QueuedTrack] = []
        skipped_blocked = 0
        skipped_duration = 0
        for track in tracks:
            try:
                check_blocked_content(f"{track.title} {track.artist}", settings)
            except ValueError:
                skipped_blocked += 1
                continue
            if (
                not is_dj
                and settings.max_track_duration > 0
                and track.duration
                and track.duration > settings.max_track_duration
            ):
                skipped_duration += 1
                continue
            if not is_dj and len(player.queue) + len(queued) >= settings.max_queue_size:
                break
            if (
                not is_dj
                and settings.max_user_queue_items > 0
                and existing_user_count + len(queued) >= settings.max_user_queue_items
            ):
                break
            queued.append(
                QueuedTrack(
                    metadata=TrackMetadata(
                        track_id=f"sp:{track.id}",
                        title=track.title,
                        artist=track.artist,
                        webpage_url=track.url,
                        provider="spotify",
                        duration=track.duration,
                        thumbnail_url=track.thumbnail_url,
                        needs_stream_refresh=True,
                        search_query=f"{track.artist} - {track.title}".strip(" -"),
                    ),
                    requester_id=member.id,
                    requester_name=member.display_name,
                    request_channel_id=interaction.channel_id or 0,
                )
            )
        if not queued:
            embed = error_embed(
                "Cannot Queue Playlist",
                "No tracks from this playlist fit the server queue, duration, or blocklist limits.",
            )
            if replace_original:
                await interaction.edit_original_response(embed=embed, view=None)
            else:
                await interaction.followup.send(embed=embed, ephemeral=True)
            return
        started_now, _ = await player.enqueue_and_play(queued, vc)
        await self.bot.refresh_now_playing_panel(interaction.guild.id, bot_index=player.bot_index)
        await log_audit_event(
            self.bot,
            interaction.guild.id,
            "Spotify Playlist Queued",
            f"Queued **{len(queued)}** metadata-matched track(s) from Spotify playlist "
            f"**{loaded_playlist.name}**.",
            actor_id=member.id,
        )
        notes: list[str] = []
        if skipped_blocked:
            notes.append(f"{skipped_blocked} blocked")
        if skipped_duration:
            notes.append(f"{skipped_duration} over duration limit")
        note_line = f"\n-# Skipped: {' · '.join(notes)}" if notes else ""
        verb = "Started" if started_now else "Queued"
        total_dur = sum(t.duration or 0 for t in tracks if t.duration)
        embed = success_embed(
            "Spotify Playlist Queued",
            f"{verb} **{len(queued)}** metadata-matched track(s) from **{loaded_playlist.name}**"
            f" (`{format_compact_duration(total_dur)}`).\n"
            f"-# Tracks are matched to open playable sources; Spotify audio is never downloaded."
            + note_line,
        )
        if replace_original:
            await interaction.edit_original_response(embed=embed, view=None)
        else:
            await interaction.followup.send(embed=embed)


async def setup(bot: Szeckbot) -> None:
    await bot.add_cog(SpotifyCog(bot))
