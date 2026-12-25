"""Tests for Discord interaction guards, NowPlayingView state checks, MediaResolver, and cog setup."""

from __future__ import annotations

from typing import Any

import discord
import pytest

from szeckbot.bot import COGS, Szeckbot
from szeckbot.config import BotConfig
from szeckbot.providers import (
    DirectStreamProvider,
    MediaResolver,
    MetadataResolver,
    TrackMetadata,
    YtDlpProvider,
)
from szeckbot.ui.views import NowPlayingView
from szeckbot.utils.permissions import ensure_same_voice


class _FakeResponse:
    def __init__(self) -> None:
        self.sent: list[tuple[Any, bool]] = []
        self._done = False

    def is_done(self) -> bool:
        return self._done

    async def send_message(
        self, *, embed: Any = None, ephemeral: bool = False, **kwargs: Any
    ) -> None:
        self._done = True
        self.sent.append((embed, ephemeral))

    async def defer(self, *, ephemeral: bool = False) -> None:
        self._done = True


class _FakeFollowup:
    def __init__(self) -> None:
        self.sent: list[tuple[Any, bool]] = []

    async def send(self, *, embed: Any = None, ephemeral: bool = False, **kwargs: Any) -> None:
        self.sent.append((embed, ephemeral))


async def test_ensure_same_voice_guards_missing_and_mismatched_vc() -> None:
    resp1 = _FakeResponse()
    guild = type("G", (), {"voice_client": None})()

    class _DummyMember(discord.Member):
        def __init__(self, uid: int, voice_channel: Any, guild_obj: Any) -> None:
            self._uid = uid
            self._vc = voice_channel
            self._guild = guild_obj

        @property
        def id(self) -> int:
            return self._uid

        @property
        def voice(self) -> Any:
            return type("VS", (), {"channel": self._vc})() if self._vc else None

        @property
        def guild(self) -> Any:
            return self._guild

        @property
        def guild_permissions(self) -> Any:
            return type("P", (), {"administrator": False, "manage_guild": False})()

        @property
        def roles(self) -> list[Any]:
            return []

    m_none = _DummyMember(1, None, guild)
    inter1 = type(
        "I", (), {"guild": guild, "user": m_none, "response": resp1, "followup": _FakeFollowup()}
    )()
    assert await ensure_same_voice(inter1) is None  # type: ignore[arg-type]
    assert resp1.sent[0][1] is True

    # Mismatched VC
    chan_bot = type("C", (), {"mention": "#music-1"})()
    chan_user = type("C", (), {"mention": "#music-2"})()

    class _ConnectedVC(discord.VoiceClient):
        def __init__(self, ch: Any) -> None:
            self._ch = ch

        @property
        def channel(self) -> Any:
            return self._ch

        def is_connected(self) -> bool:
            return True

    guild.voice_client = _ConnectedVC(chan_bot)
    resp2 = _FakeResponse()
    m_other = _DummyMember(2, chan_user, guild)
    inter2 = type(
        "I", (), {"guild": guild, "user": m_other, "response": resp2, "followup": _FakeFollowup()}
    )()
    assert await ensure_same_voice(inter2) is None  # type: ignore[arg-type]
    assert "#music-1" in resp2.sent[0][0].description

    # Same VC passes
    resp3 = _FakeResponse()
    m_same = _DummyMember(3, chan_bot, guild)
    inter3 = type(
        "I", (), {"guild": guild, "user": m_same, "response": resp3, "followup": _FakeFollowup()}
    )()
    assert await ensure_same_voice(inter3) is chan_bot  # type: ignore[arg-type]


async def test_all_cogs_load_and_persistent_view_registers(bot_config: BotConfig) -> None:
    bot = Szeckbot(bot_config)
    await bot.db.connect()
    try:
        for ext in COGS:
            await bot.load_extension(ext)
        assert len(bot.cogs) >= 7
        commands_list = bot.tree.get_commands()
        cmd_names = {c.name for c in commands_list}
        assert {
            "play",
            "playnext",
            "pause",
            "resume",
            "skip",
            "forceskip",
            "previous",
            "stop",
            "leave",
            "volume",
            "loop",
            "autoplay",
            "seek",
            "restart",
            "nowplaying",
            "session",
            "chapters",
            "sleeptimer",
            "queue",
            "playlist",
            "favorites",
            "history",
            "search",
            "lyrics",
            "filter",
            "discover",
            "settings",
            "stats",
            "help",
            "about",
            "ping",
            "diagnostics",
        }.issubset(cmd_names)

        view = NowPlayingView(bot)
        assert len(view.children) == 17
        row_counts: dict[int, int] = {}
        for item in view.children:
            row = item.row if item.row is not None else 0
            assert 0 <= row <= 4
            row_counts[row] = row_counts.get(row, 0) + 1
        assert all(count <= 5 for count in row_counts.values())
        filter_select = next(
            item
            for item in view.children
            if getattr(item, "custom_id", None) == "szeckbot:np:filter_select"
        )
        assert len(getattr(filter_select, "options", [])) == 25
    finally:
        await bot.close()


async def test_media_resolver_routes_search_and_metadata(monkeypatch: pytest.MonkeyPatch) -> None:
    yt = YtDlpProvider()
    direct = DirectStreamProvider(user_agent="Szeckbot/2.0.0")
    meta = MetadataResolver(user_agent="Szeckbot/2.0.0")

    sample = TrackMetadata(
        track_id="abc",
        title="Resolved Song",
        artist="Artist",
        webpage_url="https://www.youtube.com/watch?v=abc12345678",
        provider="youtube",
        stream_url="https://stream.example.com/1.opus",
        needs_stream_refresh=False,
    )

    async def fake_search_best_match(
        *,
        title: str,
        artist: str = "",
        target_duration: int | None = None,
        fallback_to_soundcloud: bool = True,
    ) -> TrackMetadata:
        return sample

    async def fake_resolve_stream(track: TrackMetadata) -> TrackMetadata:
        return sample

    monkeypatch.setattr(yt, "search_best_match", fake_search_best_match)
    monkeypatch.setattr(yt, "resolve_stream", fake_resolve_stream)

    resolver = MediaResolver(ytdlp=yt, direct=direct, metadata=meta, http_session=None)  # type: ignore[arg-type]
    res = await resolver.resolve_query("midnight city")
    assert isinstance(res, TrackMetadata)
    assert res.title == "Resolved Song"
