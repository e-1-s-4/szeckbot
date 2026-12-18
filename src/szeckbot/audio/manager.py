"""Centralized multi-guild PlayerManager."""

from __future__ import annotations

from typing import TYPE_CHECKING

from szeckbot.audio.player import GuildPlayer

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

    @property
    def players(self) -> dict[int, GuildPlayer]:
        return dict(self._players)

    async def shutdown_all(self) -> None:
        for player in list(self._players.values()):
            await player.stop(disconnect=True)
        self._players.clear()
