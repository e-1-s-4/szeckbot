"""Centralized multi-guild and multi-instance PlayerManager."""

from __future__ import annotations

import time
from typing import TYPE_CHECKING, Any

import discord

from szeckbot.audio.player import GuildPlayer
from szeckbot.audio.state import PlayerState

if TYPE_CHECKING:
    from szeckbot.bot import Szeckbot


class PlayerManager:
    """Maps (guild_id, bot_index) pairs to isolated GuildPlayer instances."""

    def __init__(self, bot: Szeckbot) -> None:
        self._bot = bot
        self._players: dict[tuple[int, int], GuildPlayer] = {}

    def get(self, guild_id: int, *, bot_index: int = 0) -> GuildPlayer:
        key = (guild_id, bot_index)
        player = self._players.get(key)
        if player is None:
            player = GuildPlayer(self._bot, guild_id, bot_index=bot_index)
            self._players[key] = player
        return player

    def get_existing(self, guild_id: int, *, bot_index: int = 0) -> GuildPlayer | None:
        return self._players.get((guild_id, bot_index))

    def all_for_guild(self, guild_id: int) -> list[GuildPlayer]:
        return [
            player
            for (gid, _), player in sorted(self._players.items(), key=lambda kv: kv[0][1])
            if gid == guild_id
        ]

    def all_entries(self) -> list[tuple[int, int, GuildPlayer]]:
        return [(gid, b_idx, p) for (gid, b_idx), p in self._players.items()]

    def all_players(self) -> list[GuildPlayer]:
        """Return every existing player instance (one per guild/bot-index pair)."""
        return list(self._players.values())

    def for_voice(self, guild_id: int, voice_channel_id: int) -> GuildPlayer:
        """Return existing player connected to voice_channel_id or route an available bot instance."""
        orchestrator = getattr(self._bot, "orchestrator", None)
        if orchestrator is not None:
            chosen_idx = orchestrator.select_bot_for_voice(guild_id, voice_channel_id)
            return self.get(guild_id, bot_index=chosen_idx)
        return self.get(guild_id, bot_index=0)

    def for_interaction(self, interaction: discord.Interaction) -> GuildPlayer:
        """Resolve the GuildPlayer matching the invoking member's voice channel or fallback."""
        if interaction.guild is None:
            raise ValueError("Interaction is not inside a guild.")
        guild_id = interaction.guild.id
        member = interaction.user if isinstance(interaction.user, discord.Member) else None
        vc_id = (
            int(member.voice.channel.id)
            if member is not None and member.voice is not None and member.voice.channel is not None
            else None
        )
        orchestrator = getattr(self._bot, "orchestrator", None)
        if vc_id is not None and orchestrator is not None:
            matched_idx = orchestrator.bot_index_in_channel(guild_id, vc_id)
            if matched_idx is not None:
                return self.get(guild_id, bot_index=matched_idx)

        existing = self.all_for_guild(guild_id)
        for p in existing:
            if p.current is not None or p.state != PlayerState.IDLE:
                return p
        return existing[0] if existing else self.get(guild_id, bot_index=0)

    def active_count(self) -> int:
        return sum(1 for p in self._players.values() if p.current is not None)

    def total_queued_count(self) -> int:
        return sum(len(p.queue) for p in self._players.values())

    @property
    def players(self) -> dict[int, GuildPlayer]:
        """Compatibility view returning one representative player per guild."""
        result: dict[int, GuildPlayer] = {}
        for (gid, b_idx), player in sorted(self._players.items(), key=lambda kv: kv[0][1]):
            if (
                gid not in result
                or (b_idx == 0)
                or (player.current is not None and result[gid].current is None)
            ):
                result[gid] = player
        return result

    async def cleanup_guild(self, guild_id: int, *, bot_index: int | None = None) -> None:
        if bot_index is not None:
            player = self._players.pop((guild_id, bot_index), None)
            if player is not None:
                await player.stop(disconnect=True)
            return

        keys = [k for k in self._players if k[0] == guild_id]
        for key in keys:
            player = self._players.pop(key, None)
            if player is not None:
                await player.stop(disconnect=True)

    def prune_idle(self, *, max_idle_seconds: float = 0.0) -> int:
        """Remove disconnected idle players with empty queues and no sleep timer."""
        now = time.monotonic()
        to_remove: list[tuple[int, int]] = []
        orchestrator: Any = getattr(self._bot, "orchestrator", None)
        for (guild_id, b_idx), player in self._players.items():
            if orchestrator is not None:
                vc = orchestrator.voice_client_for(guild_id, b_idx)
            else:
                guild = self._bot.get_guild(guild_id)
                vc = guild.voice_client if guild is not None else None
            vc_connected = bool(isinstance(vc, discord.VoiceClient) and vc.is_connected()) or bool(
                vc is not None and getattr(vc, "is_connected", lambda: False)()
            )
            idle_age = now - getattr(player, "last_activity_at", 0.0)
            if (
                not vc_connected
                and player.state == PlayerState.IDLE
                and player.current is None
                and len(player.queue) == 0
                and player.sleep_deadline is None
                and not player.sleep_after_current
                and not player.lock.locked()
                and (max_idle_seconds <= 0.0 or idle_age >= max_idle_seconds)
            ):
                to_remove.append((guild_id, b_idx))

        for key in to_remove:
            self._players.pop(key, None)
        return len(to_remove)

    async def shutdown_all(self) -> None:
        for player in list(self._players.values()):
            await player.stop(disconnect=True, preserve_session=True)
        self._players.clear()
