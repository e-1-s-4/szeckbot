"""Centralized multi-guild PlayerManager."""

from __future__ import annotations

from typing import TYPE_CHECKING

from szeckbot.audio.player import GuildPlayer
from szeckbot.audio.state import PlayerState

if TYPE_CHECKING:
    from szeckbot.bot import Szeckbot


class PlayerManager:
    """Maps guild_id to isolated GuildPlayer instances."""

    def __init__(self, bot: Szeckbot) -> None:
        self._bot = bot
        self._players: dict[int, GuildPlayer] = {}

    def get(self, guild_id: int) -> GuildPlayer:
        player = self._players.get(guild_id)
        if player is None:
            player = GuildPlayer(self._bot, guild_id)
            self._players[guild_id] = player
        return player

    def active_count(self) -> int:
        return sum(1 for p in self._players.values() if p.current is not None)

    def total_queued_count(self) -> int:
        return sum(len(p.queue) for p in self._players.values())

    @property
    def players(self) -> dict[int, GuildPlayer]:
        return dict(self._players)

    async def cleanup_guild(self, guild_id: int) -> None:
        player = self._players.pop(guild_id, None)
        if player is not None:
            await player.stop(disconnect=True)

    def prune_idle(self) -> int:
        """Remove disconnected idle players with empty queues and no sleep timer."""
        to_remove: list[int] = []
        for guild_id, player in self._players.items():
            guild = self._bot.get_guild(guild_id)
            vc_connected = bool(
                guild is not None
                and guild.voice_client is not None
                and guild.voice_client.is_connected()
            )
            if (
                not vc_connected
                and player.state == PlayerState.IDLE
                and player.current is None
                and len(player.queue) == 0
                and player.sleep_deadline is None
                and not player.sleep_after_current
                and not player.lock.locked()
            ):
                to_remove.append(guild_id)

        for guild_id in to_remove:
            self._players.pop(guild_id, None)
        return len(to_remove)

    async def shutdown_all(self) -> None:
        for player in list(self._players.values()):
            await player.stop(disconnect=True)
        self._players.clear()
