"""Tests for Smart DJ, skip-signal Autoplay, moderation guards, i18n, and queue JSON import."""

from __future__ import annotations

import json
from typing import Any

import pytest

from szeckbot.audio.player import GuildPlayer
from szeckbot.audio.queue import QueuedTrack
from szeckbot.bot import COGS, Szeckbot
from szeckbot.cogs.queue import parse_queue_import_payload
from szeckbot.config import BotConfig
from szeckbot.db.database import DatabaseManager
from szeckbot.db.models import GuildSettings
from szeckbot.db.repositories import HistoryRepository, SettingsRepository, SkipSignalRepository
from szeckbot.i18n import SUPPORTED_LOCALES, resolve_locale, translate
from szeckbot.providers.models import TrackMetadata
from szeckbot.providers.smart_dj import plan_smart_dj, plan_smart_dj_deterministic
from szeckbot.security.moderation import (
    check_blocked_content,
    find_blocked_term,
    is_text_channel_allowed,
    parse_allowed_channel_ids,
    parse_blocked_words,
)


def test_smart_dj_deterministic_mood_era_and_filter() -> None:
    plan = plan_smart_dj_deterministic("play 90s rainy lofi study beats please")
    assert plan.suggested_filter == "lofi"
    assert plan.era_hint == "1990s"
    assert plan.energy_level == "chill"
    assert any("1990s" in q for q in plan.search_queries)
    assert plan.used_llm is False

    hype = plan_smart_dj_deterministic("gym bass hype workout mix")
    assert hype.suggested_filter == "bassboost"
    assert hype.energy_level == "high"

    empty = plan_smart_dj_deterministic("   ")
    assert len(empty.search_queries) >= 2


async def test_smart_dj_llm_enhancer_and_ssrf_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    # Private IP endpoint must be rejected by SSRF validation and fall back gracefully
    plan_private = await plan_smart_dj(
        "nightcore anime opening",
        session=object(),  # type: ignore[arg-type]
        endpoint="http://127.0.0.1:8080/v1/chat/completions",
    )
    assert plan_private.used_llm is False
    assert plan_private.suggested_filter == "nightcore"

    # Mocked valid HTTPS LLM JSON response
    class _FakeContent:
        def __init__(self, data: bytes) -> None:
            self._data = data

        async def iter_chunked(self, size: int) -> Any:
            for i in range(0, len(self._data), size):
                yield self._data[i : i + size]

    class _FakeResp:
        def __init__(self, body: bytes, headers: dict[str, str] | None = None) -> None:
            self.status = 200
            self.headers = headers or {}
            self.content = _FakeContent(body)

        async def __aenter__(self) -> _FakeResp:
            return self

        async def __aexit__(self, *args: Any) -> None:
            return None

    payload_bytes = json.dumps(
        {
            "choices": [
                {
                    "message": {
                        "content": json.dumps(
                            {
                                "queries": ["Daft Punk Veridis Quo", "Kavinsky Nightcall"],
                                "suggested_filter": "vaporwave",
                                "mood_label": "Neon Night Drive",
                                "energy_level": "medium",
                            }
                        )
                    }
                }
            ]
        }
    ).encode("utf-8")

    class _FakeSession:
        def __init__(self, body: bytes, headers: dict[str, str] | None = None) -> None:
            self._body = body
            self._headers = headers

        def post(self, *args: Any, **kwargs: Any) -> _FakeResp:
            return _FakeResp(self._body, self._headers)

    async def fake_validate(url: str) -> str:
        return url

    monkeypatch.setattr("szeckbot.providers.smart_dj.validate_http_url_async", fake_validate)
    plan_ok = await plan_smart_dj(
        "midnight synth drive",
        session=_FakeSession(payload_bytes),  # type: ignore[arg-type]
        endpoint="https://llm.example.com/v1/chat/completions",
        api_key="test-key",
    )
    assert plan_ok.used_llm is True
    assert plan_ok.suggested_filter == "vaporwave"
    assert plan_ok.mood_label == "Neon Night Drive"
    assert plan_ok.search_queries == ("Daft Punk Veridis Quo", "Kavinsky Nightcall")

    # Oversized LLM response body (>64 KiB) must fall back to deterministic planning
    plan_oversized = await plan_smart_dj(
        "midnight synth drive",
        session=_FakeSession(b"x" * 70000),  # type: ignore[arg-type]
        endpoint="https://llm.example.com/v1/chat/completions",
        api_key="test-key",
    )
    assert plan_oversized.used_llm is False


async def test_skip_signal_downweights_autoplay_candidates(bot_config: BotConfig) -> None:
    db = DatabaseManager(bot_config.db_path)
    await db.connect()
    try:
        settings_repo = SettingsRepository(db)
        history_repo = HistoryRepository(db)
        skip_repo = SkipSignalRepository(db)

        await skip_repo.record_early_skip(
            guild_id=1001,
            track_key="https://example.com/disliked",
            artist="Skipped Artist",
            skipped_at_seconds=12.0,
        )
        # Non-early skip (>35s) should NOT be downweighted
        await skip_repo.record_early_skip(
            guild_id=1001,
            track_key="https://example.com/finished-enough",
            artist="Liked Artist",
            skipped_at_seconds=120.0,
        )
        urls, artists = await skip_repo.get_downweighted(1001)
        assert "https://example.com/disliked" in urls
        assert "skipped artist" in artists
        assert "https://example.com/finished-enough" not in urls

        picked: list[str] = []

        class _FakeResolver:
            async def get_related_tracks(
                self,
                seed: TrackMetadata,
                *,
                exclude_urls: set[str],
                limit: int,
                mode: str,
            ) -> list[TrackMetadata]:
                assert "https://example.com/disliked" in exclude_urls
                return [
                    TrackMetadata(
                        track_id="t1",
                        title="Skip Artist Song",
                        artist="Skipped Artist",
                        webpage_url="https://example.com/other-by-skipped-artist",
                        provider="youtube",
                    ),
                    TrackMetadata(
                        track_id="t2",
                        title="Fresh Track",
                        artist="Fresh Artist",
                        webpage_url="https://example.com/fresh",
                        provider="youtube",
                    ),
                ]

        class _FakeBot:
            def __init__(self) -> None:
                self.user = type("U", (), {"id": 99})()
                self.settings_repo = settings_repo
                self.history_repo = history_repo
                self.skip_signal_repo = skip_repo
                self.media_resolver = _FakeResolver()

            def track_task(self, coro: Any, *, name: str | None = None) -> None:
                coro.close()

            def get_guild(self, guild_id: int) -> None:
                return None

            async def refresh_now_playing_panel(self, guild_id: int, *, bot_index: int = 0) -> None:
                return None

        player = GuildPlayer(_FakeBot(), guild_id=1001)  # type: ignore[arg-type]
        await player.sync_defaults()
        player.autoplay = True
        player.current = QueuedTrack(
            metadata=TrackMetadata(
                track_id="seed",
                title="Seed Song",
                artist="Seed Artist",
                webpage_url="https://example.com/seed",
                provider="youtube",
            ),
            requester_id=1,
            requester_name="Tester",
            request_channel_id=1,
        )

        async def fake_start(track: QueuedTrack, **kwargs: Any) -> bool:
            picked.append(track.metadata.webpage_url)
            return True

        player._start_track_locked = fake_start  # type: ignore[method-assign]
        await player._advance_locked(reason="ended")
        assert picked == ["https://example.com/fresh"]
    finally:
        await db.close()


def test_moderation_channel_and_blocklist_guards() -> None:
    s = GuildSettings(
        guild_id=1,
        allowed_text_channel_ids="101, 202",
        blocked_words_json=json.dumps(["badword", "spam link"]),
    )
    assert parse_allowed_channel_ids(s.allowed_text_channel_ids) == {101, 202}
    assert is_text_channel_allowed(101, s) is True
    assert is_text_channel_allowed(999, s) is False

    # Substring with word boundary should not block partial benign tokens
    assert find_blocked_term("unbadworded song", s) is None
    assert find_blocked_term("play badword remix", s) == "badword"
    assert find_blocked_term("check spam link now", s) == "spam link"
    with pytest.raises(ValueError):
        check_blocked_content("badword", s)
    assert parse_blocked_words("not-json") == []


def test_i18n_translations_all_locales() -> None:
    assert set(SUPPORTED_LOCALES) == {"en", "de", "es", "fr", "pt-BR", "tr", "ja", "ru"}
    assert resolve_locale("", "pt_br") == "pt-BR"
    assert resolve_locale("fr-CA", "en") == "fr"
    for loc in SUPPORTED_LOCALES:
        msg = translate("paused", locale=loc)
        assert msg
        if loc != "en":
            assert msg.lower() != "paused"
        skipped = translate("skipped", locale=loc, title="Test Track")
        assert "Test Track" in skipped


def test_queue_import_payload_validation() -> None:
    valid = json.dumps(
        {
            "tracks": [
                {
                    "url": "https://example.com/1",
                    "title": "Song 1",
                    "artist": "Art 1",
                    "duration": 180,
                },
                {"url": "", "title": "Skip empty url"},
            ]
        }
    ).encode("utf-8")
    parsed = parse_queue_import_payload(valid)
    assert len(parsed) == 1
    assert parsed[0]["title"] == "Song 1"
    assert parsed[0]["duration"] == 180

    with pytest.raises(ValueError):
        parse_queue_import_payload(b"{bad json")
    with pytest.raises(ValueError):
        parse_queue_import_payload(json.dumps({"tracks": []}).encode("utf-8"))
    with pytest.raises(ValueError):
        parse_queue_import_payload(b"x" * (600 * 1024))


async def test_new_commands_and_context_menu_load(bot_config: BotConfig) -> None:
    bot = Szeckbot(bot_config)
    await bot.db.connect()
    try:
        for ext in COGS:
            await bot.load_extension(ext)
        cmd_names = {c.name for c in bot.tree.get_commands()}
        assert {
            "dj",
            "radio",
            "wrapped",
            "leaderboard",
            "quiz",
            "privacy",
            "soundboard",
            "instances",
            "activity",
            "Add to Queue",
        }.issubset(cmd_names)
    finally:
        await bot.close()
