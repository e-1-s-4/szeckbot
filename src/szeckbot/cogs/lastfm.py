"""Last.fm account linking, now-playing, and scrobbling slash-command cog."""

from __future__ import annotations

import contextlib
from typing import TYPE_CHECKING

import discord
from discord import app_commands
from discord.ext import commands

from szeckbot.ui.embeds import error_embed, info_embed, success_embed

if TYPE_CHECKING:
    from szeckbot.bot import Szeckbot


class _LastFmLinkView(discord.ui.View):
    """Ephemeral finish-linking control for Last.fm's browser authorization step."""

    def __init__(self, bot: Szeckbot, *, user_id: int, token: str) -> None:
        super().__init__(timeout=600)
        self.bot = bot
        self.user_id = user_id
        self._token = token

    @discord.ui.button(label="Finish Linking", style=discord.ButtonStyle.success, emoji="✅")
    async def finish_btn(
        self, interaction: discord.Interaction, button: discord.ui.Button[_LastFmLinkView]
    ) -> None:
        if interaction.user.id != self.user_id:
            await interaction.response.send_message(
                embed=error_embed(
                    "Not Your Link", "Only the user who started linking can finish this flow."
                ),
                ephemeral=True,
            )
            return
        await interaction.response.defer(ephemeral=True)
        result = await self.bot.lastfm_client.get_session(self.bot.http_session, token=self._token)
        if not result.ok:
            await interaction.followup.send(
                embed=error_embed(
                    "Authorization Not Complete",
                    "Last.fm has not approved this request token yet. Open the authorization "
                    f"link in a browser, click **Allow**, then press **Finish Linking** again. "
                    f"({result.message})",
                ),
                ephemeral=True,
            )
            return
        try:
            await self.bot.lastfm_repo.link_account(
                self.user_id, result.username, result.session_key
            )
        except ValueError as exc:
            await interaction.followup.send(
                embed=error_embed("Could Not Save Link", str(exc)), ephemeral=True
            )
            return
        for child in self.children:
            if isinstance(child, discord.ui.Button):
                child.disabled = True
        self.stop()
        with contextlib.suppress(discord.NotFound, discord.HTTPException):
            await interaction.edit_original_response(
                embed=success_embed(
                    "Last.fm Linked",
                    f"Linked to **{result.username}**. Tracks you request now send Last.fm "
                    "Now Playing updates and scrobble once played for at least half their "
                    "duration (or 4 minutes for long tracks).",
                ),
                view=None,
            )


class LastFmCog(commands.GroupCog, name="lastfm", description="Link Last.fm for scrobbling"):
    def __init__(self, bot: Szeckbot) -> None:
        self.bot = bot
        super().__init__()

    def _configured(self) -> bool:
        client = getattr(self.bot, "lastfm_client", None)
        return bool(getattr(client, "configured", False))

    @app_commands.command(
        name="link",
        description="Link your Last.fm account for Now Playing updates and scrobbling",
    )
    async def link_cmd(self, interaction: discord.Interaction) -> None:
        if not self._configured():
            await interaction.response.send_message(
                embed=error_embed(
                    "Last.fm Not Configured",
                    "A bot administrator must set `SZECKBOT_LASTFM_API_KEY` and "
                    "`SZECKBOT_LASTFM_API_SECRET` in `.env` and restart Szeckbot.",
                ),
                ephemeral=True,
            )
            return
        repo = getattr(self.bot, "lastfm_repo", None)
        if repo is None or not getattr(repo, "can_store", False):
            await interaction.response.send_message(
                embed=error_embed(
                    "Encrypted Storage Unavailable",
                    "Set `SZECKBOT_SESSION_SECRET` in `.env` so Last.fm session keys can be "
                    "encrypted before storage, then restart Szeckbot.",
                ),
                ephemeral=True,
            )
            return
        await interaction.response.defer(ephemeral=True)
        token_result = await self.bot.lastfm_client.get_token(self.bot.http_session)
        if not token_result.ok or not token_result.token:
            await interaction.followup.send(
                embed=error_embed(
                    "Last.fm Authorization Unavailable",
                    f"Could not request a Last.fm authorization token: {token_result.message}. "
                    "Check the API key/secret and try again shortly.",
                ),
                ephemeral=True,
            )
            return
        auth_url = self.bot.lastfm_client.auth_url(token_result.token)
        embed = info_embed(
            "Link Last.fm Account",
            f"1. Open [Authorize Szeckbot on Last.fm]({auth_url}) and click **Allow**.\n"
            "2. Return here and press **Finish Linking** (within 10 minutes).\n\n"
            "Tracks you request will appear as your Last.fm **Now Playing** and scrobble after "
            "playing at least half their duration (or 4 minutes for tracks longer than 8 minutes).",
        )
        view = _LastFmLinkView(self.bot, user_id=interaction.user.id, token=token_result.token)
        await interaction.followup.send(embed=embed, view=view, ephemeral=True)

    @app_commands.command(name="status", description="Show your Last.fm link status")
    async def status_cmd(self, interaction: discord.Interaction) -> None:
        repo = getattr(self.bot, "lastfm_repo", None)
        username = (
            await repo.get_username(interaction.user.id)
            if repo is not None and hasattr(repo, "get_username")
            else None
        )
        configured = self._configured()
        lines = [
            f"**Bot integration:** {'Configured' if configured else 'Not configured'}",
            f"**Your account:** {f'Linked as **{username}**' if username else 'Not linked'}",
        ]
        if not configured:
            lines.append(
                "An administrator can enable Last.fm with `SZECKBOT_LASTFM_API_KEY` and "
                "`SZECKBOT_LASTFM_API_SECRET`."
            )
        elif username is None:
            lines.append("Run `/lastfm link` to connect your account.")
        else:
            lines.append(
                "Tracks you request send Now Playing updates and scrobble according to Last.fm's rules."
            )
        await interaction.response.send_message(
            embed=info_embed("Last.fm Account", "\n".join(lines)), ephemeral=True
        )

    @app_commands.command(
        name="unlink", description="Unlink your Last.fm account and delete its key"
    )
    async def unlink_cmd(self, interaction: discord.Interaction) -> None:
        repo = getattr(self.bot, "lastfm_repo", None)
        if repo is None:
            await interaction.response.send_message(
                embed=info_embed("Last.fm Account", "No Last.fm account is linked."),
                ephemeral=True,
            )
            return
        removed = await repo.unlink_account(interaction.user.id)
        if removed:
            await interaction.response.send_message(
                embed=success_embed(
                    "Last.fm Unlinked",
                    "Your Last.fm account was unlinked and its stored session key was deleted.",
                ),
                ephemeral=True,
            )
            return
        await interaction.response.send_message(
            embed=info_embed("Last.fm Account", "No Last.fm account is linked."),
            ephemeral=True,
        )


async def setup(bot: Szeckbot) -> None:
    await bot.add_cog(LastFmCog(bot))
