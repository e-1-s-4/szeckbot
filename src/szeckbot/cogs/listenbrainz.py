"""ListenBrainz account linking, status, and scrobbling toggle commands."""

from __future__ import annotations

from typing import TYPE_CHECKING

import discord
from discord import app_commands
from discord.ext import commands

from szeckbot.i18n import resolve_user_locale, translate
from szeckbot.ui.embeds import error_embed, info_embed, success_embed

if TYPE_CHECKING:
    from szeckbot.bot import Szeckbot


async def _loc(bot: Szeckbot, interaction: discord.Interaction) -> str:
    guild = getattr(interaction, "guild", None)
    guild_locale = ""
    if guild is not None and hasattr(bot, "settings_repo"):
        try:
            settings = await bot.settings_repo.get_settings(guild.id)
            guild_locale = settings.locale
        except Exception:
            guild_locale = ""
    return await resolve_user_locale(bot, interaction.user.id, guild_locale)


async def _link_with_token(
    bot: Szeckbot,
    interaction: discord.Interaction,
    *,
    token: str,
    loc: str,
) -> None:
    repo = getattr(bot, "listenbrainz_repo", None)
    client = getattr(bot, "listenbrainz_client", None)
    if repo is None or not getattr(repo, "can_store", False):
        await interaction.response.send_message(
            embed=error_embed(
                translate("storage_unavailable_title", locale=loc),
                translate("storage_unavailable_body", locale=loc),
            ),
            ephemeral=True,
        )
        return
    if client is None:
        await interaction.response.send_message(
            embed=error_embed(
                translate("listenbrainz_link_failed_title", locale=loc),
                translate(
                    "listenbrainz_link_failed_body",
                    locale=loc,
                    message="ListenBrainz client unavailable.",
                ),
            ),
            ephemeral=True,
        )
        return
    clean_token = (token or "").strip()
    if not clean_token:
        await interaction.response.send_message(
            embed=error_embed(
                translate("listenbrainz_link_failed_title", locale=loc),
                translate(
                    "listenbrainz_link_failed_body",
                    locale=loc,
                    message="Missing user token.",
                ),
            ),
            ephemeral=True,
        )
        return
    await interaction.response.defer(ephemeral=True)
    result = await client.validate_token(bot.http_session, token=clean_token)
    if not result.ok or not result.username:
        await interaction.followup.send(
            embed=error_embed(
                translate("listenbrainz_link_failed_title", locale=loc),
                translate(
                    "listenbrainz_link_failed_body",
                    locale=loc,
                    message=result.message or "Token validation failed.",
                ),
            ),
            ephemeral=True,
        )
        return
    try:
        await repo.link_account(interaction.user.id, result.username, clean_token)
    except ValueError as exc:
        await interaction.followup.send(
            embed=error_embed(
                translate("listenbrainz_link_failed_title", locale=loc), str(exc)[:200]
            ),
            ephemeral=True,
        )
        return
    await interaction.followup.send(
        embed=success_embed(
            translate("listenbrainz_linked_title", locale=loc),
            translate("listenbrainz_linked_body", locale=loc, username=result.username),
        ),
        ephemeral=True,
    )


class _ListenBrainzLinkModal(discord.ui.Modal, title="Link ListenBrainz"):
    token_input: discord.ui.TextInput[_ListenBrainzLinkModal] = discord.ui.TextInput(
        label="ListenBrainz user token",
        placeholder="Find your token at listenbrainz.org/settings",
        min_length=8,
        max_length=128,
    )

    def __init__(self, bot: Szeckbot) -> None:
        super().__init__(timeout=180)
        self.bot = bot

    async def on_submit(self, interaction: discord.Interaction) -> None:
        loc = await _loc(self.bot, interaction)
        await _link_with_token(
            self.bot,
            interaction,
            token=str(self.token_input.value),
            loc=loc,
        )


class ListenBrainzCog(
    commands.GroupCog, name="listenbrainz", description="Link ListenBrainz for scrobbling"
):
    def __init__(self, bot: Szeckbot) -> None:
        self.bot = bot
        super().__init__()

    @app_commands.command(
        name="link",
        description="Link your ListenBrainz account with a user token for Now Playing & scrobbles",
    )
    async def link_cmd(self, interaction: discord.Interaction) -> None:
        loc = await _loc(self.bot, interaction)
        repo = getattr(self.bot, "listenbrainz_repo", None)
        if repo is None or not getattr(repo, "can_store", False):
            await interaction.response.send_message(
                embed=error_embed(
                    translate("storage_unavailable_title", locale=loc),
                    translate("storage_unavailable_body", locale=loc),
                ),
                ephemeral=True,
            )
            return
        await interaction.response.send_modal(_ListenBrainzLinkModal(self.bot))

    @app_commands.command(
        name="status", description="Show your ListenBrainz link and scrobbling status"
    )
    async def status_cmd(self, interaction: discord.Interaction) -> None:
        loc = await _loc(self.bot, interaction)
        repo = getattr(self.bot, "listenbrainz_repo", None)
        username = (
            await repo.get_username(interaction.user.id)
            if repo is not None and hasattr(repo, "get_username")
            else None
        )
        relink = (
            await repo.needs_relink(interaction.user.id)
            if repo is not None and hasattr(repo, "needs_relink") and username
            else False
        )
        prefs_repo = getattr(self.bot, "user_prefs_repo", None)
        scrobble_on = True
        if prefs_repo is not None and hasattr(prefs_repo, "get_preferences"):
            prefs = await prefs_repo.get_preferences(interaction.user.id)
            scrobble_on = bool(getattr(prefs, "listenbrainz_enabled", True))
        lines: list[str] = []
        if username and relink:
            lines.append(translate("listenbrainz_status_relink", locale=loc, username=username))
        elif username:
            lines.append(translate("listenbrainz_status_linked", locale=loc, username=username))
            state = translate("state_enabled" if scrobble_on else "state_paused", locale=loc)
            lines.append(translate("listenbrainz_status_scrobbling", locale=loc, state=state))
            lines.append(translate("listenbrainz_status_hint_active", locale=loc))
        else:
            lines.append(translate("listenbrainz_status_not_linked", locale=loc))
            lines.append(translate("listenbrainz_status_hint_link", locale=loc))
        await interaction.response.send_message(
            embed=info_embed(translate("listenbrainz_account_title", locale=loc), "\n".join(lines)),
            ephemeral=True,
        )

    @app_commands.command(
        name="scrobbling", description="Pause or resume ListenBrainz scrobbling for your account"
    )
    @app_commands.describe(enabled="Set False to pause scrobbling without unlinking")
    async def scrobbling_cmd(self, interaction: discord.Interaction, enabled: bool) -> None:
        loc = await _loc(self.bot, interaction)
        await self.bot.user_prefs_repo.update_preferences(
            interaction.user.id, listenbrainz_enabled=enabled
        )
        body_key = "listenbrainz_scrobbling_on" if enabled else "listenbrainz_scrobbling_off"
        await interaction.response.send_message(
            embed=success_embed(
                translate("listenbrainz_scrobbling_updated_title", locale=loc),
                translate(body_key, locale=loc),
            ),
            ephemeral=True,
        )

    @app_commands.command(
        name="unlink", description="Unlink your ListenBrainz account and delete its stored token"
    )
    async def unlink_cmd(self, interaction: discord.Interaction) -> None:
        loc = await _loc(self.bot, interaction)
        repo = getattr(self.bot, "listenbrainz_repo", None)
        if repo is None:
            await interaction.response.send_message(
                embed=info_embed(
                    translate("listenbrainz_account_title", locale=loc),
                    translate("listenbrainz_not_linked_body", locale=loc),
                ),
                ephemeral=True,
            )
            return
        removed = await repo.unlink_account(interaction.user.id)
        if removed:
            await interaction.response.send_message(
                embed=success_embed(
                    translate("listenbrainz_unlinked_title", locale=loc),
                    translate("listenbrainz_unlinked_body", locale=loc),
                ),
                ephemeral=True,
            )
            return
        await interaction.response.send_message(
            embed=info_embed(
                translate("listenbrainz_account_title", locale=loc),
                translate("listenbrainz_not_linked_body", locale=loc),
            ),
            ephemeral=True,
        )


async def setup(bot: Szeckbot) -> None:
    await bot.add_cog(ListenBrainzCog(bot))
