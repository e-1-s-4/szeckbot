"""Shared Discord/Szeckbot fakes for behavior-focused cog and API tests."""

from __future__ import annotations

from typing import Any

import discord


class FakeMessage:
    def __init__(self, channel_id: int = 1, message_id: int = 1) -> None:
        self.channel = type("Ch", (), {"id": channel_id})()
        self.id = message_id
        self.edits: list[dict[str, Any]] = []
        self.deleted = False

    async def edit(self, **kwargs: Any) -> None:
        self.edits.append(kwargs)

    async def delete(self, **kwargs: Any) -> None:
        self.deleted = True

    async def pin(self) -> None:
        return None


class FakeResponse:
    """Records interaction responses and fails loudly on duplicate acknowledgements."""

    def __init__(self) -> None:
        self._done = False
        self.sent: list[dict[str, Any]] = []
        self.deferred: list[dict[str, Any]] = []
        self.edited: list[dict[str, Any]] = []
        self.modals: list[Any] = []
        self.launch_calls = 0

    def is_done(self) -> bool:
        return self._done

    async def send_message(self, *args: Any, **kwargs: Any) -> FakeMessage:
        if self._done:
            raise AssertionError("Interaction already acknowledged (send_message)")
        self._done = True
        payload = dict(kwargs)
        if args:
            payload["content"] = args[0]
        self.sent.append(payload)
        return FakeMessage()

    async def defer(self, **kwargs: Any) -> None:
        if self._done:
            raise AssertionError("Interaction already acknowledged (defer)")
        self._done = True
        self.deferred.append(kwargs)

    async def edit_message(self, **kwargs: Any) -> None:
        if self._done:
            raise AssertionError("Interaction already acknowledged (edit_message)")
        self._done = True
        self.edited.append(kwargs)

    async def send_modal(self, modal: Any) -> None:
        if self._done:
            raise AssertionError("Interaction already acknowledged (send_modal)")
        self._done = True
        self.modals.append(modal)

    async def launch_activity(self) -> None:
        self._done = True
        self.launch_calls += 1


class FakeFollowup:
    def __init__(self) -> None:
        self.sent: list[dict[str, Any]] = []

    async def send(self, **kwargs: Any) -> FakeMessage:
        self.sent.append(kwargs)
        return FakeMessage()


class FakeMember(discord.Member):
    def __init__(
        self,
        uid: int,
        name: str = "Member",
        *,
        admin: bool = False,
        manage_guild: bool = False,
        dj_role_id: int | None = None,
        voice_channel: Any = None,
        guild_obj: Any = None,
    ) -> None:
        self._uid = uid
        self._name = name
        self._admin = admin
        self._manage_guild = manage_guild
        self._dj_role_id = dj_role_id
        self._voice_channel = voice_channel
        self._guild = guild_obj
        self._roles = [type("R", (), {"id": dj_role_id})()] if dj_role_id else []

    @property
    def id(self) -> int:
        return self._uid

    @property
    def bot(self) -> bool:
        return False

    @property
    def name(self) -> str:
        return self._name

    @property
    def display_name(self) -> str:
        return self._name

    @property
    def mention(self) -> str:
        return f"<@{self._uid}>"

    @property
    def guild(self) -> Any:
        return self._guild

    @property
    def guild_permissions(self) -> Any:
        return type(
            "P",
            (),
            {
                "administrator": self._admin,
                "manage_guild": self._manage_guild or self._admin,
            },
        )()

    @property
    def roles(self) -> list[Any]:
        return self._roles

    @property
    def voice(self) -> Any:
        if self._voice_channel is None:
            return None
        return type(
            "VS",
            (),
            {"channel": self._voice_channel, "deaf": False, "self_deaf": False},
        )()

    @property
    def display_avatar(self) -> Any:
        return type(
            "Av", (), {"url": f"https://cdn.discordapp.com/embed/avatars/{self._uid % 5}.png"}
        )()


class FakeResponseMessage:
    def __init__(self, channel: Any = None, message_id: int = 1) -> None:
        self.channel = channel or FakeChannel(1)
        self.id = message_id
        self.edits: list[dict[str, Any]] = []
        self.deleted = False

    async def edit(self, **kwargs: Any) -> None:
        self.edits.append(kwargs)

    async def delete(self, **kwargs: Any) -> None:
        self.deleted = True

    async def pin(self) -> None:
        return None


class FakeChannel(discord.abc.Messageable):
    def __init__(
        self,
        cid: int,
        name: str = "music",
        *,
        members: list[Any] | None = None,
    ) -> None:
        self.id = cid
        self.name = name
        self.mention = f"<#{cid}>"
        self.members = members or []
        self.sent: list[dict[str, Any]] = []
        self.deleted_messages: list[Any] = []
        self.pins: list[Any] = []
        self._next_id = 100

    async def send(self, **kwargs: Any) -> FakeResponseMessage:
        self.sent.append(kwargs)
        self._next_id += 1
        return FakeResponseMessage(self, self._next_id)

    async def fetch_message(self, message_id: int) -> FakeResponseMessage:
        return FakeResponseMessage(self, message_id)

    def get_partial_message(self, message_id: int) -> FakeResponseMessage:
        return FakeResponseMessage(self, message_id)

    def permissions_for(self, member: Any) -> Any:
        return type("P", (), {"send_messages": True, "embed_links": True})()


class FakeGuild:
    def __init__(
        self,
        gid: int,
        name: str = "Test Guild",
        *,
        members: dict[int, Any] | None = None,
        voice_client: Any = None,
        me: Any = None,
    ) -> None:
        self.id = gid
        self.name = name
        self.icon = None
        self.voice_client = voice_client
        self.voice_channels: list[Any] = []
        self.text_channels: list[Any] = []
        self._members = members or {}
        self.me = me

    def get_member(self, uid: int) -> Any:
        return self._members.get(uid)

    def get_channel(self, cid: int) -> Any:
        for ch in self.voice_channels + self.text_channels:
            if getattr(ch, "id", None) == cid:
                return ch
        return None


class FakeVoiceClient(discord.VoiceClient):
    def __init__(self, channel: Any) -> None:
        self._channel = channel
        self._connected = True
        self._playing = False
        self._paused = False
        self.moves: list[Any] = []

    @property
    def channel(self) -> Any:
        return self._channel

    def is_connected(self) -> bool:
        return self._connected

    def is_playing(self) -> bool:
        return self._playing and not self._paused

    def is_paused(self) -> bool:
        return self._paused

    def play(self, source: Any, after: Any = None, **kwargs: Any) -> None:
        self._playing = True
        self._paused = False

    def pause(self) -> bool:
        self._paused = True
        return True

    def resume(self) -> bool:
        self._paused = False
        return True

    def stop(self) -> None:
        self._playing = False
        self._paused = False

    async def disconnect(self, *, force: bool = False) -> None:
        self._connected = False
        self._playing = False


class FakeInteraction:
    def __init__(
        self,
        *,
        user: FakeMember,
        guild: FakeGuild | None,
        channel: Any = None,
        client: Any = None,
        message: Any = None,
    ) -> None:
        self.user = user
        self.guild = guild
        self.channel = channel or FakeChannel(1)
        self.channel_id = getattr(self.channel, "id", 1)
        self.client = client
        self.message = message or FakeResponseMessage(self.channel)
        self.response = FakeResponse()
        self.followup = FakeFollowup()
        self.edits: list[dict[str, Any]] = []
        self.original_deleted = False

    async def edit_original_response(self, **kwargs: Any) -> None:
        self.edits.append(kwargs)

    async def delete_original_response(self) -> None:
        self.original_deleted = True
