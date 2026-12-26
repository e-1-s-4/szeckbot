"""Last.fm account linking (code-confirmed), scrobbling toggle, and status commands."""

from __future__ import annotations

import contextlib
from typing import TYPE_CHECKING

import discord
from discord import app_commands
from discord.ext import commands

from szeckbot.i18n import resolve_user_locale, translate
from szeckbot.security.oauth_state import build_oauth_state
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


class _LastFmLinkView(discord.ui.View):
    """Ephemeral finish-linking control when web callback URL is unavailable."""

    def __init__(
        self,
        bot: Szeckbot,
        *,
        user_id: int,
        token: str,
        expected_username: str,
    ) -> None:
        super().__init__(timeout=600)
        self.bot = bot
        self.user_id = user_id
        self._token = token
        self._expected_username = expected_username.strip().lower()

    @discord.ui.button(label="Finish Linking", style=discord.ButtonStyle.success, emoji="✅")
    async def finish_btn(
        self, interaction: discord.Interaction, button: discord.ui.Button[_LastFmLinkView]
    ) -> None:
        loc = await _loc(self.bot, interaction)
        if interaction.user.id != self.user_id:
            await interaction.response.send_message(
                embed=error_embed(
                    translate("lastfm_not_your_link_title", locale=loc),
                    translate("lastfm_not_your_link_body", locale=loc),
                ),
                ephemeral=True,
            )
            return
        await interaction.response.defer(ephemeral=True)
        result = await self.bot.lastfm_client.get_session(self.bot.http_session, token=self._token)
        if not result.ok:
            await interaction.followup.send(
                embed=error_embed(
                    translate("lastfm_auth_incomplete_title", locale=loc),
                    translate(
                        "lastfm_auth_incomplete_body",
                        locale=loc,
                        message=result.message,
                    ),
                ),
                ephemeral=True,
            )
            return
        if self._expected_username and result.username.strip().lower() != self._expected_username:
            await interaction.followup.send(
                embed=error_embed(
                    translate("lastfm_username_mismatch_title", locale=loc),
                    translate(
                        "lastfm_username_mismatch_body",
                        locale=loc,
                        actual=result.username,
                        expected=self._expected_username,
                    ),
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
                embed=error_embed(translate("lastfm_save_failed_title", locale=loc), str(exc)),
                ephemeral=True,
            )
            return
        for child in self.children:
            if isinstance(child, discord.ui.Button):
                child.disabled = True
        self.stop()
        with contextlib.suppress(discord.NotFound, discord.HTTPException):
            await interaction.edit_original_response(
                embed=success_embed(
                    translate("lastfm_linked_title", locale=loc),
                    translate("lastfm_linked_body", locale=loc, username=result.username),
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

    def _callback_base_url(self) -> str:
        cfg = getattr(self.bot, "config", None)
        if not getattr(cfg, "api_enabled", False):
            return ""
        public_url = (getattr(cfg, "public_url", "") or "").strip().rstrip("/")
        if not public_url:
            return ""
        return f"{public_url}/api/auth/lastfm/callback"

    @app_commands.command(
        name="link",
        description="Link your Last.fm account for listener-aware Now Playing & scrobbling",
    )
    @app_commands.describe(
        code="One-time confirmation code shown after approving Last.fm in your browser",
        username="Your Last.fm username (required only when no public callback URL is configured)",
    )
    async def link_cmd(
        self,
        interaction: discord.Interaction,
        code: str | None = None,
        username: str | None = None,
    ) -> None:
        loc = await _loc(self.bot, interaction)
        if not self._configured():
            await interaction.response.send_message(
                embed=error_embed(
                    translate("lastfm_not_configured_title", locale=loc),
                    translate("lastfm_not_configured_body", locale=loc),
                ),
                ephemeral=True,
            )
            return
        repo = getattr(self.bot, "lastfm_repo", None)
        if repo is None or not getattr(repo, "can_store", False):
            await interaction.response.send_message(
                embed=error_embed(
                    translate("storage_unavailable_title", locale=loc),
                    translate("storage_unavailable_body", locale=loc),
                ),
                ephemeral=True,
            )
            return

        if code is not None and code.strip():
            store = getattr(self.bot, "pending_links", None)
            payload = (
                store.consume(user_id=interaction.user.id, provider="lastfm", code=code)
                if store is not None
                else None
            )
            if not isinstance(payload, dict):
                await interaction.response.send_message(
                    embed=error_embed(
                        translate("lastfm_code_invalid_title", locale=loc),
                        translate("lastfm_code_invalid_body", locale=loc),
                    ),
                    ephemeral=True,
                )
                return
            try:
                await repo.link_account(
                    interaction.user.id,
                    str(payload["username"]),
                    str(payload["session_key"]),
                )
            except ValueError as exc:
                await interaction.response.send_message(
                    embed=error_embed(translate("lastfm_save_failed_title", locale=loc), str(exc)),
                    ephemeral=True,
                )
                return
            await interaction.response.send_message(
                embed=success_embed(
                    translate("lastfm_linked_title", locale=loc),
                    translate(
                        "lastfm_linked_body",
                        locale=loc,
                        username=str(payload["username"]),
                    ),
                ),
                ephemeral=True,
            )
            return

        cb_base = self._callback_base_url()
        if cb_base:
            secret = self.bot.config.session_secret or self.bot.config.discord_token
            state = build_oauth_state(secret, interaction.user.id)
            cb_url = f"{cb_base}?state={state}"
            auth_url = self.bot.lastfm_client.auth_url(callback_url=cb_url)
            await interaction.response.send_message(
                embed=info_embed(
                    translate("lastfm_link_title", locale=loc),
                    translate("lastfm_link_callback_body", locale=loc, auth_url=auth_url),
                ),
                ephemeral=True,
            )
            return

        clean_username = (username or "").strip()
        if not clean_username:
            await interaction.response.send_message(
                embed=error_embed(
                    translate("lastfm_need_username_title", locale=loc),
                    translate("lastfm_need_username_body", locale=loc),
                ),
                ephemeral=True,
            )
            return
        await interaction.response.defer(ephemeral=True)
        token_result = await self.bot.lastfm_client.get_token(self.bot.http_session)
        if not token_result.ok or not token_result.token:
            await interaction.followup.send(
                embed=error_embed(
                    translate("lastfm_auth_unavailable_title", locale=loc),
                    translate(
                        "lastfm_auth_unavailable_body",
                        locale=loc,
                        message=token_result.message,
                    ),
                ),
                ephemeral=True,
            )
            return
        auth_url = self.bot.lastfm_client.auth_url(token_result.token)
        embed = info_embed(
            translate("lastfm_link_title", locale=loc),
            translate(
                "lastfm_link_fallback_body",
                locale=loc,
                auth_url=auth_url,
                username=clean_username,
            ),
        )
        view = _LastFmLinkView(
            self.bot,
            user_id=interaction.user.id,
            token=token_result.token,
            expected_username=clean_username,
        )
        await interaction.followup.send(embed=embed, view=view, ephemeral=True)

    @app_commands.command(name="status", description="Show your Last.fm link & scrobbling status")
    async def status_cmd(self, interaction: discord.Interaction) -> None:
        loc = await _loc(self.bot, interaction)
        repo = getattr(self.bot, "lastfm_repo", None)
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
            scrobble_on = bool(getattr(prefs, "scrobble_enabled", True))
        configured = self._configured()
        state_str = translate(
            "state_configured" if configured else "state_not_configured", locale=loc
        )
        lines = [translate("lastfm_status_configured", locale=loc, state=state_str)]
        if username and relink:
            lines.append(translate("lastfm_status_relink", locale=loc, username=username))
        elif username:
            lines.append(translate("lastfm_status_linked", locale=loc, username=username))
            scrob_state = translate("state_enabled" if scrobble_on else "state_paused", locale=loc)
            lines.append(translate("lastfm_status_scrobbling", locale=loc, state=scrob_state))
        else:
            lines.append(translate("lastfm_status_not_linked", locale=loc))
        if not configured:
            lines.append(translate("lastfm_status_hint_admin", locale=loc))
        elif username is None or relink:
            lines.append(translate("lastfm_status_hint_link", locale=loc))
        else:
            lines.append(translate("lastfm_status_hint_active", locale=loc))
        await interaction.response.send_message(
            embed=info_embed(translate("lastfm_account_title", locale=loc), "\n".join(lines)),
            ephemeral=True,
        )

    @app_commands.command(
        name="scrobbling",
        description="Pause or resume Last.fm scrobbling for your account",
    )
    @app_commands.describe(enabled="Set False to pause scrobbling without unlinking")
    async def scrobbling_cmd(self, interaction: discord.Interaction, enabled: bool) -> None:
        loc = await _loc(self.bot, interaction)
        await self.bot.user_prefs_repo.update_preferences(
            interaction.user.id, scrobble_enabled=enabled
        )
        body_key = "lastfm_scrobbling_on" if enabled else "lastfm_scrobbling_off"
        await interaction.response.send_message(
            embed=success_embed(
                translate("lastfm_scrobbling_updated_title", locale=loc),
                translate(body_key, locale=loc),
            ),
            ephemeral=True,
        )

    @app_commands.command(
        name="unlink", description="Unlink your Last.fm account and delete its key"
    )
    async def unlink_cmd(self, interaction: discord.Interaction) -> None:
        loc = await _loc(self.bot, interaction)
        repo = getattr(self.bot, "lastfm_repo", None)
        if repo is None:
            await interaction.response.send_message(
                embed=info_embed(
                    translate("lastfm_account_title", locale=loc),
                    translate("lastfm_not_linked_body", locale=loc),
                ),
                ephemeral=True,
            )
            return
        removed = await repo.unlink_account(interaction.user.id)
        if removed:
            await interaction.response.send_message(
                embed=success_embed(
                    translate("lastfm_unlinked_title", locale=loc),
                    translate("lastfm_unlinked_body", locale=loc),
                ),
                ephemeral=True,
            )
            return
        await interaction.response.send_message(
            embed=info_embed(
                translate("lastfm_account_title", locale=loc),
                translate("lastfm_not_linked_body", locale=loc),
            ),
            ephemeral=True,
        )


async def setup(bot: Szeckbot) -> None:
    await bot.add_cog(LastFmCog(bot))
