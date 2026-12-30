"""Voice channel alignment, orchestra routing checks, DJ role, and democratic vote-skip permission guards."""

from __future__ import annotations

import contextlib
import math
from typing import TYPE_CHECKING, Any

import discord

from szeckbot.db.models import GuildSettings

if TYPE_CHECKING:
    from szeckbot.audio.player import GuildPlayer


def _is_connected_voice_client(vc: Any) -> bool:
    """Return True for connected discord.VoiceClient or VoiceProtocol (e.g. LavalinkVoiceClient)."""
    if vc is None:
        return False
    is_conn = getattr(vc, "is_connected", None)
    if callable(is_conn):
        return bool(is_conn())
    return isinstance(vc, discord.VoiceClient)


def is_dj_or_admin(member: discord.Member, settings: GuildSettings) -> bool:
    perms = member.guild_permissions
    if perms.administrator or perms.manage_guild:
        return True
    if settings.dj_role_id is not None:
        return any(role.id == settings.dj_role_id for role in member.roles)
    return False


async def is_bot_owner_async(bot: Any, user_id: int) -> bool:
    """Return True if user_id owns the bot application (single owner or team member)."""
    uid = int(user_id)
    if uid <= 0:
        return False

    owner_id = getattr(bot, "owner_id", None)
    if isinstance(owner_id, int) and owner_id == uid:
        return True

    owner_ids = getattr(bot, "owner_ids", None)
    if owner_ids is not None and uid in owner_ids:
        return True

    if owner_id is not None or (owner_ids is not None and len(owner_ids) > 0):
        return False

    # Lazy fallback for fresh boots before discord.py populates owner_id/owner_ids.
    app_info_fn = getattr(bot, "application_info", None)
    if callable(app_info_fn):
        try:
            app_info = await app_info_fn()
        except Exception:
            return False
        team = getattr(app_info, "team", None)
        if team is not None:
            members = getattr(team, "members", None) or ()
            team_ids = {int(m.id) for m in members if getattr(m, "id", None) is not None}
            if team_ids:
                with contextlib.suppress(Exception):
                    bot.owner_ids = team_ids
                return uid in team_ids
        owner = getattr(app_info, "owner", None)
        raw_oid = getattr(owner, "id", None)
        if isinstance(raw_oid, int):
            with contextlib.suppress(Exception):
                bot.owner_id = raw_oid
            return raw_oid == uid
    return False


def compute_vote_skip_threshold(
    voice_channel: discord.VoiceChannel | discord.StageChannel | None,
    ratio: float,
) -> int:
    if voice_channel is None:
        return 1
    members = getattr(voice_channel, "members", None) or ()
    eligible = [
        m
        for m in members
        if not getattr(m, "bot", False)
        and (
            getattr(m, "voice", None) is None
            or (
                not getattr(m.voice, "deaf", False)
                and not getattr(m.voice, "self_deaf", False)
            )
        )
    ]
    count = max(1, len(eligible))
    clamped_ratio = max(0.1, min(1.0, ratio))
    return max(1, math.ceil(count * clamped_ratio))


def prune_vote_skips(
    player: GuildPlayer,
    voice_channel: discord.VoiceChannel | discord.StageChannel | None,
) -> int:
    """Remove vote-skips from users who left or deafened in the voice channel.

    Returns the remaining valid vote count.
    """
    if not player.vote_skips:
        return 0
    if voice_channel is None:
        player.vote_skips.clear()
        return 0
    members = getattr(voice_channel, "members", None) or ()
    eligible_ids = {
        int(m.id)
        for m in members
        if not getattr(m, "bot", False)
        and (
            getattr(m, "voice", None) is None
            or (
                not getattr(m.voice, "deaf", False)
                and not getattr(m.voice, "self_deaf", False)
            )
        )
    }
    if eligible_ids:
        player.vote_skips.intersection_update(eligible_ids)
    else:
        player.vote_skips.clear()
    return len(player.vote_skips)


def can_control_track(
    member: discord.Member,
    player: GuildPlayer,
    settings: GuildSettings,
) -> bool:
    if is_dj_or_admin(member, settings):
        return True
    if player.current is not None and player.current.requester_id == member.id:
        return True
    vc: discord.VoiceProtocol | None = player.get_voice_client()
    if vc is None:
        raw_vc = member.guild.voice_client
        vc = raw_vc if _is_connected_voice_client(raw_vc) else None
    if vc is not None:
        chan: Any = getattr(vc, "channel", None)
        if chan is not None:
            members = getattr(chan, "members", None) or ()
            human_members = [m for m in members if not getattr(m, "bot", False)]
            if len(human_members) == 1 and human_members[0].id == member.id:
                return True
    return False


async def ensure_same_voice(
    interaction: discord.Interaction,
    *,
    require_bot_connected: bool = False,
) -> discord.VoiceChannel | discord.StageChannel | None:
    """Validate that the user is in a voice channel (and aligned with an orchestra bot when required)."""
    if interaction.guild is None or not isinstance(interaction.user, discord.Member):
        await _send_ephemeral_error(interaction, "This command can only be used inside a server.")
        return None

    user_voice = interaction.user.voice
    if user_voice is None or user_voice.channel is None:
        await _send_ephemeral_error(
            interaction,
            "Join a voice channel first so Szeckbot knows where to play audio.",
        )
        return None

    orchestrator: Any = getattr(getattr(interaction, "client", None), "orchestrator", None)
    if orchestrator is not None:
        user_vc_id = int(user_voice.channel.id)
        matched_idx = orchestrator.bot_index_in_channel(interaction.guild.id, user_vc_id)
        if matched_idx is not None:
            return user_voice.channel

        active_channels = orchestrator.active_voice_channels(interaction.guild.id)
        if require_bot_connected:
            if active_channels:
                first_cid = next(iter(active_channels.values()))
                await _send_ephemeral_error(
                    interaction,
                    f"Join <#{first_cid}> to control Szeckbot's active session.",
                )
            else:
                await _send_ephemeral_error(
                    interaction, "Szeckbot is not connected to a voice channel."
                )
            return None

        # For join/play commands, allow connecting if an idle bot instance is available for this VC.
        try:
            orchestrator.select_bot_for_voice(interaction.guild.id, user_vc_id)
            return user_voice.channel
        except Exception as exc:
            await _send_ephemeral_error(interaction, str(exc))
            return None

    bot_vc = interaction.guild.voice_client
    bot_vc_connected = _is_connected_voice_client(bot_vc)
    if require_bot_connected and not bot_vc_connected:
        await _send_ephemeral_error(interaction, "Szeckbot is not connected to a voice channel.")
        return None

    bot_vc_channel = getattr(bot_vc, "channel", None) if bot_vc is not None else None
    if bot_vc_connected and bot_vc_channel is not None and bot_vc_channel != user_voice.channel:
        await _send_ephemeral_error(
            interaction,
            f"Join {bot_vc_channel.mention} to control Szeckbot's active session.",
        )
        return None

    return user_voice.channel


async def _send_ephemeral_error(interaction: discord.Interaction, message: str) -> None:
    embed = discord.Embed(title="Voice Check", description=message, color=0xFEE75C)
    if interaction.response.is_done():
        await interaction.followup.send(embed=embed, ephemeral=True)
    else:
        await interaction.response.send_message(embed=embed, ephemeral=True)
