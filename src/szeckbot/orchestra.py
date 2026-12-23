"""Multi-instance Bot Orchestra for concurrent multi-channel voice playback."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, cast

import discord

if TYPE_CHECKING:
    from szeckbot.bot import Szeckbot

logger = logging.getLogger(__name__)

# Voice permissions integer: Connect (1<<20) | Speak (1<<21) | Use VAD (1<<25) | View Channel (1<<10)
DEFAULT_VOICE_PERMISSIONS = 36701184


class OrchestraBusyError(RuntimeError):
    """Raised when every invited bot instance in the guild is already busy in another channel."""


@dataclass(frozen=True, slots=True)
class BotInstanceStatus:
    bot_index: int
    role: str
    name: str
    user_id: int | None
    status: str
    ready: bool
    guild_count: int
    active_players: int
    voice_channel_id: int | None
    invite_url: str | None
    error: str | None = None


class WorkerClient(discord.Client):
    """Lightweight voice-only Discord worker managed by BotOrchestrator."""

    def __init__(self, *, orchestrator: BotOrchestrator, bot_index: int, token: str) -> None:
        intents = discord.Intents.none()
        intents.guilds = True
        intents.voice_states = True
        super().__init__(intents=intents)
        self._orchestrator = orchestrator
        self.bot_index = bot_index
        self._token = token
        self.status_text: str = "offline"
        self.failed_reason: str | None = None
        self.started_at: float = time.monotonic()

    async def on_ready(self) -> None:
        self.status_text = "online"
        self.failed_reason = None
        logger.info(
            "Worker #%d (%s) connected across %d guild(s)",
            self.bot_index,
            self.user,
            len(self.guilds),
        )

    async def on_guild_remove(self, guild: discord.Guild) -> None:
        logger.info("Worker #%d removed from guild %s", self.bot_index, guild.id)
        await self._orchestrator.primary.players.cleanup_guild(guild.id, bot_index=self.bot_index)

    async def on_voice_state_update(
        self,
        member: discord.Member,
        before: discord.VoiceState,
        after: discord.VoiceState,
    ) -> None:
        if self.user is None:
            return
        guild = member.guild
        player = self._orchestrator.primary.players.get_existing(guild.id, bot_index=self.bot_index)
        if player is None:
            return

        if member.id == self.user.id:
            if before.channel and not after.channel:
                await player.handle_bot_disconnected()
            elif before.channel and after.channel and before.channel != after.channel:
                settings = await self._orchestrator.primary.settings_repo.get_settings(guild.id)
                await player.evaluate_voice_presence(settings)
            return

        vc = player.get_voice_client() or guild.voice_client
        if (
            vc is not None
            and getattr(vc, "is_connected", lambda: False)()
            and getattr(vc, "channel", None) is not None
            and (before.channel == vc.channel or after.channel == vc.channel)
        ):
            settings = await self._orchestrator.primary.settings_repo.get_settings(guild.id)
            await player.evaluate_voice_presence(settings)

    async def on_guild_channel_delete(self, channel: discord.abc.GuildChannel) -> None:
        if not isinstance(channel, (discord.VoiceChannel, discord.StageChannel)):
            return
        player = self._orchestrator.primary.players.get_existing(
            channel.guild.id, bot_index=self.bot_index
        )
        if player is None:
            return
        vc = player.get_voice_client()
        vc_channel = getattr(vc, "channel", None) if vc is not None else None
        if vc_channel is not None and getattr(vc_channel, "id", None) == channel.id:
            await player.handle_bot_disconnected()


class BotOrchestrator:
    """Coordinates primary control bot (index 0) and optional voice-only workers (indices 1..N)."""

    def __init__(self, primary: Szeckbot, *, worker_tokens: tuple[str, ...] = ()) -> None:
        self.primary = primary
        self.workers: list[WorkerClient] = [
            WorkerClient(orchestrator=self, bot_index=idx, token=tok)
            for idx, tok in enumerate(worker_tokens, start=1)
        ]
        self._worker_tasks: list[asyncio.Task[None]] = []
        self._started: bool = False

    @property
    def instance_count(self) -> int:
        return 1 + len(self.workers)

    def start_workers(self) -> None:
        if self._started or not self.workers:
            return
        self._started = True
        for worker in self.workers:
            task = self.primary.track_task(
                self._run_worker(worker),
                name=f"orchestra:worker:{worker.bot_index}",
            )
            self._worker_tasks.append(task)

    async def _run_worker(self, worker: WorkerClient) -> None:
        max_attempts = 5
        for attempt in range(1, max_attempts + 1):
            worker.status_text = "connecting"
            try:
                async with worker:
                    await worker.start(worker._token, reconnect=True)
                return
            except asyncio.CancelledError:
                worker.status_text = "stopped"
                return
            except discord.LoginFailure:
                worker.status_text = "failed"
                worker.failed_reason = "Invalid Discord token"
                logger.error("Worker #%d failed login: invalid Discord token.", worker.bot_index)
                return
            except Exception as exc:
                worker.failed_reason = str(exc)[:160]
                if attempt >= max_attempts:
                    worker.status_text = "failed"
                    logger.error(
                        "Worker #%d crashed after %d attempts: %s",
                        worker.bot_index,
                        attempt,
                        exc,
                        exc_info=exc,
                    )
                    return
                delay = min(60.0, 5.0 * (2 ** (attempt - 1)))
                worker.status_text = "reconnecting"
                logger.warning(
                    "Worker #%d transient crash (attempt %d/%d): %s; retrying in %.0fs",
                    worker.bot_index,
                    attempt,
                    max_attempts,
                    exc,
                    delay,
                )
                try:
                    await asyncio.sleep(delay)
                except asyncio.CancelledError:
                    worker.status_text = "stopped"
                    return

    async def close_workers(self) -> None:
        for worker in self.workers:
            with contextlib.suppress(Exception):
                if not worker.is_closed():
                    await worker.close()
        for task in self._worker_tasks:
            if not task.done():
                task.cancel()
        if self._worker_tasks:
            await asyncio.gather(*self._worker_tasks, return_exceptions=True)
        self._worker_tasks.clear()

    def get_instance(self, bot_index: int) -> Any:
        if bot_index <= 0 or bot_index > len(self.workers):
            return self.primary
        return self.workers[bot_index - 1]

    def get_guild(self, guild_id: int, bot_index: int = 0) -> Any:
        inst = self.get_instance(bot_index)
        return inst.get_guild(guild_id)

    def voice_client_for(self, guild_id: int, bot_index: int = 0) -> discord.VoiceClient | None:
        guild = self.get_guild(guild_id, bot_index)
        if guild is None:
            return None
        vc = getattr(guild, "voice_client", None)
        if vc is not None and callable(getattr(vc, "is_connected", None)):
            return cast(discord.VoiceClient, vc)
        return None

    def active_voice_channels(self, guild_id: int) -> dict[int, int]:
        """Return mapping of bot_index -> voice_channel_id currently connected in guild_id."""
        mapping: dict[int, int] = {}
        for idx in range(self.instance_count):
            vc = self.voice_client_for(guild_id, idx)
            chan = getattr(vc, "channel", None) if vc is not None else None
            if (
                vc is not None
                and vc.is_connected()
                and chan is not None
                and getattr(chan, "id", None) is not None
            ):
                mapping[idx] = int(chan.id)
        return mapping

    def bot_index_in_channel(self, guild_id: int, channel_id: int) -> int | None:
        for idx, vc_id in self.active_voice_channels(guild_id).items():
            if vc_id == channel_id:
                return idx
        return None

    def _instance_ready(self, bot_index: int) -> bool:
        if bot_index == 0:
            return not self.primary.is_closed()
        worker = self.workers[bot_index - 1]
        return worker.status_text == "online" and worker.is_ready() and not worker.is_closed()

    def _is_bot_busy_elsewhere(self, guild_id: int, bot_index: int, target_channel_id: int) -> bool:
        vc = self.voice_client_for(guild_id, bot_index)
        if vc is not None and vc.is_connected():
            chan = getattr(vc, "channel", None)
            if chan is not None and getattr(chan, "id", None) != target_channel_id:
                return True
        existing = self.primary.players.get_existing(guild_id, bot_index=bot_index)
        if existing is not None and existing.current is not None:
            vc_p = existing._get_voice_client()
            chan_p = getattr(vc_p, "channel", None) if vc_p is not None else None
            if chan_p is not None and getattr(chan_p, "id", None) != target_channel_id:
                return True
        return False

    def select_bot_for_voice(
        self,
        guild_id: int,
        voice_channel_id: int,
        *,
        preferred_bot_index: int | None = None,
    ) -> int:
        """Pick the optimal bot instance in guild_id for voice_channel_id."""
        # 1. Reuse whichever bot is already connected in this exact voice channel.
        existing_idx = self.bot_index_in_channel(guild_id, voice_channel_id)
        if existing_idx is not None:
            return existing_idx

        # 2. If only primary exists (no workers), route cleanly to primary unless busy elsewhere.
        if not self.workers:
            if self._is_bot_busy_elsewhere(guild_id, 0, voice_channel_id):
                vc_active = self.active_voice_channels(guild_id).get(0)
                raise OrchestraBusyError(
                    f"Szeckbot is already active in <#{vc_active}>. "
                    "Add worker tokens (`SZECKBOT_WORKER_TOKENS`) and run `/instances` to support "
                    "multiple voice channels at once."
                    if vc_active
                    else "Szeckbot is already active in another voice channel."
                )
            return 0

        # 3. Honor preferred index if it is present in the guild, ready, and free.
        if (
            preferred_bot_index is not None
            and 0 <= preferred_bot_index < self.instance_count
            and self._instance_ready(preferred_bot_index)
            and self.get_guild(guild_id, preferred_bot_index) is not None
            and not self._is_bot_busy_elsewhere(guild_id, preferred_bot_index, voice_channel_id)
        ):
            return preferred_bot_index

        # 4. Prefer idle ready workers present in this guild, keeping primary free when possible.
        for idx in range(1, self.instance_count):
            if (
                self._instance_ready(idx)
                and self.get_guild(guild_id, idx) is not None
                and not self._is_bot_busy_elsewhere(guild_id, idx, voice_channel_id)
            ):
                return idx

        # 5. Fallback to primary (index 0) if present and free.
        if self.get_guild(guild_id, 0) is not None and not self._is_bot_busy_elsewhere(
            guild_id, 0, voice_channel_id
        ):
            return 0

        # 6. Otherwise all invited instances in this guild are busy.
        active = self.active_voice_channels(guild_id)
        channel_mentions = ", ".join(f"<#{cid}>" for cid in active.values())
        raise OrchestraBusyError(
            f"All invited Szeckbot instances are busy ({channel_mentions or 'other channels'}). "
            "Run `/instances` to invite another worker bot to this server."
        )

    def status_list(self, *, guild_id: int | None = None) -> list[BotInstanceStatus]:
        statuses: list[BotInstanceStatus] = []
        active_map = self.active_voice_channels(guild_id) if guild_id is not None else {}

        for idx in range(self.instance_count):
            inst = self.get_instance(idx)
            user = getattr(inst, "user", None)
            uid = int(user.id) if user is not None and getattr(user, "id", None) else None
            name = str(user) if user is not None else ("Primary" if idx == 0 else f"Worker #{idx}")
            role = "Primary (Commands + Audio)" if idx == 0 else f"Worker #{idx} (Audio)"

            if idx == 0:
                ready = self.primary.is_ready()
                status = "online" if ready else "starting"
                err = None
            else:
                w = self.workers[idx - 1]
                ready = self._instance_ready(idx)
                status = w.status_text
                err = w.failed_reason

            invite_url: str | None = None
            if uid is not None:
                scopes = "bot%20applications.commands" if idx == 0 else "bot"
                invite_url = (
                    f"https://discord.com/oauth2/authorize?client_id={uid}"
                    f"&permissions={DEFAULT_VOICE_PERMISSIONS}&scope={scopes}"
                )

            guilds = getattr(inst, "guilds", [])
            in_target = self.get_guild(guild_id, idx) is not None if guild_id is not None else True
            if guild_id is not None and not in_target and status == "online":
                status = "not invited"

            active_players = sum(
                1
                for _, b_idx, player in self.primary.players.all_entries()
                if b_idx == idx and player.current is not None
            )

            statuses.append(
                BotInstanceStatus(
                    bot_index=idx,
                    role=role,
                    name=name,
                    user_id=uid,
                    status=status,
                    ready=ready,
                    guild_count=len(guilds),
                    active_players=active_players,
                    voice_channel_id=active_map.get(idx),
                    invite_url=invite_url,
                    error=err,
                )
            )
        return statuses
