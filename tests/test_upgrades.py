"""Targeted unit tests covering Phase 2-6 upgrades: SponsorBlock, cookies, Opus passthrough,
VoiceStatusController, VoiceDuckingController, Orchestra emoji isolation, Player UI, and i18n."""

from __future__ import annotations

import io
import os
import stat
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import discord
import pytest

from szeckbot.audio.ducking import VoiceDuckingController
from szeckbot.audio.ffmpeg import can_passthrough_opus
from szeckbot.audio.filters import FILTER_PRESETS
from szeckbot.audio.voice_status import VoiceStatusController, format_voice_status_text
from szeckbot.i18n import MESSAGES, SUPPORTED_LOCALES, translate
from szeckbot.providers.sponsorblock import SUPPORTED_CATEGORIES, SponsorBlockClient
from szeckbot.providers.ytdlp_provider import YtDlpProvider
from szeckbot.ui.assets import (
    build_asset_payloads,
    ensure_ui_application_emojis,
    get_ui_emojis,
    reset_ui_emojis,
)
from szeckbot.ui.player_card import (
    ALL_EFFECT_OPTIONS,
    EFFECT_CATEGORY_LABELS,
    SessionRecapView,
    _escape_md_link,
    _sanitize_text,
    cache_accent_color,
    dominant_accent_from_image_bytes,
    get_cached_accent_color,
    get_effect_presets_by_category,
    supports_components_v2,
)


class _DummySession:
    pass


async def test_sponsorblock_lru_404_cache_circuit_breaker_and_bounds() -> None:
    assert len(SUPPORTED_CATEGORIES) == 8
    client = SponsorBlockClient(
        user_agent="SzeckbotTest/1.0", failure_threshold=2, cooldown_seconds=60.0
    )
    session = _DummySession()

    # Valid response with invalid NaN/Inf/negative segments filtered out
    payload = [
        {"segment": [10.0, 20.5], "category": "sponsor"},
        {"segment": [float("nan"), 12.0], "category": "intro"},
        {"segment": [-5.0, 8.0], "category": "outro"},
        {"segment": [30.0, 25.0], "category": "filler"},
        {"segment": [50.0, float("inf")], "category": "preview"},
    ]
    with patch(
        "szeckbot.providers.sponsorblock.safe_fetch_json", new_callable=AsyncMock
    ) as mock_fetch:
        mock_fetch.return_value = (200, payload)
        segs = await client.get_segments(session, "dQw4w9WgXcQ", categories=["sponsor", "intro"])  # type: ignore[arg-type]
        assert len(segs) == 1
        assert segs[0].category == "sponsor"
        assert segs[0].start_time == 10.0 and segs[0].end_time == 20.5
        # Second call hits cache without fetching again
        segs2 = await client.get_segments(session, "dQw4w9WgXcQ", categories=["intro", "sponsor"])  # type: ignore[arg-type]
        assert segs2 == segs
        assert mock_fetch.await_count == 1

    # 404 is cached as empty list
    with patch(
        "szeckbot.providers.sponsorblock.safe_fetch_json", new_callable=AsyncMock
    ) as mock_fetch:
        mock_fetch.return_value = (404, {})
        assert await client.get_segments(session, "abcdefghijk") == []  # type: ignore[arg-type]
        assert await client.get_segments(session, "abcdefghijk") == []  # type: ignore[arg-type]
        assert mock_fetch.await_count == 1

    # Repeated failures open the circuit breaker and fail open immediately
    with patch(
        "szeckbot.providers.sponsorblock.safe_fetch_json", new_callable=AsyncMock
    ) as mock_fetch:
        mock_fetch.side_effect = RuntimeError("timeout")
        assert await client.get_segments(session, "11111111111") == []  # type: ignore[arg-type]
        assert not client.breaker_open
        assert await client.get_segments(session, "22222222222") == []  # type: ignore[arg-type]
        assert client.breaker_open
        assert await client.get_segments(session, "33333333333") == []  # type: ignore[arg-type]
        assert mock_fetch.await_count == 2


def test_ytdlp_prepare_cookie_copy_private_and_cleanup(tmp_path: Path) -> None:
    cookie_file = tmp_path / "cookies.txt"
    cookie_file.write_text("# Netscape HTTP Cookie File\n", encoding="utf-8")
    provider = YtDlpProvider(cookies_file=str(cookie_file))
    copied = provider._prepare_cookie_copy(str(cookie_file))
    assert copied is not None
    copied_path = Path(copied)
    try:
        assert copied_path.is_file()
        assert copied_path != cookie_file
        assert copied_path.read_text(encoding="utf-8") == cookie_file.read_text(encoding="utf-8")
        mode = stat.S_IMODE(copied_path.stat().st_mode)
        assert mode == 0o600
    finally:
        if copied_path.exists():
            os.unlink(copied_path)


def test_can_passthrough_opus_matrix() -> None:
    assert can_passthrough_opus(codec="opus", volume=100)
    assert can_passthrough_opus(codec="libopus", volume=100)
    assert not can_passthrough_opus(codec="aac", volume=100)
    assert not can_passthrough_opus(codec=None, volume=100)
    assert not can_passthrough_opus(codec="opus", volume=80)
    assert not can_passthrough_opus(codec="opus", volume=100, ducking_active=True)
    assert not can_passthrough_opus(codec="opus", volume=100, fade_in_seconds=0.5)
    assert not can_passthrough_opus(codec="opus", volume=100, start_seconds=5.0)
    assert not can_passthrough_opus(
        codec="opus", volume=100, filter_profile=FILTER_PRESETS["bassboost"]
    )
    assert can_passthrough_opus(codec="opus", volume=100, filter_profile=FILTER_PRESETS["off"])


def test_format_voice_status_text() -> None:
    assert format_voice_status_text(title=None) == ""
    assert format_voice_status_text(title="Track", artist="Artist") == "♫ Artist — Track"
    assert format_voice_status_text(title="Track", artist="Unknown") == "♫ Track"
    assert format_voice_status_text(title="Radio", is_live=True).startswith("LIVE • ")
    assert format_voice_status_text(title="Track", paused=True).startswith("Paused • ")
    long_text = format_voice_status_text(title="A" * 600)
    assert len(long_text) <= 500


async def test_voice_status_controller_dedup_throttle_stage_and_clear() -> None:
    ctrl = VoiceStatusController(min_interval_seconds=10.0)

    class _FakeChannel:
        def __init__(self, cid: int, can_set: bool = True, ch_type: str = "voice") -> None:
            self.id = cid
            self.type = ch_type
            self.can_set = can_set
            self.edits: list[str | None] = []
            self.guild = SimpleNamespace(me=object())

        def permissions_for(self, _me: object) -> object:
            return SimpleNamespace(set_voice_channel_status=self.can_set)

        async def edit(self, *, status: str | None = None) -> None:
            self.edits.append(status)

    ch = _FakeChannel(101)
    assert await ctrl.set_status(ch, "♫ Song 1") is True
    # Duplicate skipped
    assert await ctrl.set_status(ch, "♫ Song 1") is False
    # Different text throttled inside min_interval
    assert await ctrl.set_status(ch, "♫ Song 2") is False
    # Clear forces through immediately
    assert await ctrl.clear(ch) is True
    assert ch.edits == ["♫ Song 1", None]

    # Missing permission skipped cleanly
    no_perm = _FakeChannel(102, can_set=False)
    assert await ctrl.set_status(no_perm, "♫ Song 1") is False
    assert no_perm.edits == []

    # Stage channel skipped cleanly
    stage = _FakeChannel(103, ch_type="stage_voice")
    assert await ctrl.set_status(stage, "♫ Song 1") is False
    assert stage.edits == []


def test_voice_ducking_controller_hysteresis_and_clamping() -> None:
    duck = VoiceDuckingController(enabled=True, duck_pct=25, hold_seconds=0.5)
    assert duck.update_speakers(0, now=0.0) == 1.0
    # Attack ramps down toward 0.25
    assert duck.update_speakers(1, now=1.0) == 1.0
    mid = duck.update_speakers(1, now=1.06)
    assert 0.25 < mid < 1.0
    full = duck.update_speakers(1, now=1.2)
    assert full == 0.25
    assert duck.effective_volume(100, now=1.2) == 25
    # Hold keeps ducked level
    assert duck.update_speakers(0, now=1.4) == 0.25
    # Release ramps smoothly back to 1.0
    rel = duck.update_speakers(0, now=1.925)
    assert 0.25 < rel < 1.0
    assert duck.update_speakers(0, now=2.5) == 1.0
    # Clamping bounds
    duck.configure(enabled=True, duck_pct=999)
    assert duck.duck_pct == 100
    duck.configure(enabled=False)
    assert duck.update_speakers(3, now=3.0) == 1.0


async def test_emoji_manifest_and_orchestra_app_id_isolation() -> None:
    reset_ui_emojis()
    try:
        payloads = build_asset_payloads()
        assert len(payloads) == 83
        assert "sz_eq_live" in payloads and payloads["sz_eq_live"].startswith(b"GIF")
        assert "sz_loading" in payloads and payloads["sz_loading"].startswith(b"GIF")
        assert "sz_ic_play" not in payloads

        class _FakeBot:
            def __init__(self, app_id: int) -> None:
                self.application_id = app_id

            async def fetch_application_emojis(self) -> list[object]:
                return [
                    SimpleNamespace(
                        name="sz_play", __str__=lambda _s: f"<:sz_play:{self.application_id}1>"
                    ),
                    SimpleNamespace(
                        name="sz_pb_live_lf", __str__=lambda _s: f"<:llf:{self.application_id}>"
                    ),
                    SimpleNamespace(
                        name="sz_pb_live_cf", __str__=lambda _s: f"<:lcf:{self.application_id}>"
                    ),
                    SimpleNamespace(
                        name="sz_pb_live_rf", __str__=lambda _s: f"<:lrf:{self.application_id}>"
                    ),
                ]

            async def create_application_emoji(self, *, name: str, image: bytes) -> object:
                assert image
                return SimpleNamespace(name=name)

        # Verify distinct strings per app_id
        class _FakeEmoji:
            def __init__(self, name: str, eid: int) -> None:
                self.name = name
                self.eid = eid

            def __str__(self) -> str:
                return f"<:{self.name}:{self.eid}>"

        class _IsolatedBot:
            def __init__(self, app_id: int) -> None:
                self.application_id = app_id

            async def fetch_application_emojis(self) -> list[_FakeEmoji]:
                return [
                    _FakeEmoji("sz_play", self.application_id * 10 + 1),
                    _FakeEmoji("sz_pb_live_lf", self.application_id * 10 + 2),
                    _FakeEmoji("sz_pb_live_cf", self.application_id * 10 + 3),
                    _FakeEmoji("sz_pb_live_rf", self.application_id * 10 + 4),
                    _FakeEmoji("sz_src_youtube", self.application_id * 10 + 5),
                ]

            async def create_application_emoji(self, *, name: str, image: bytes) -> _FakeEmoji:
                assert len(image) > 0
                return _FakeEmoji(name, self.application_id * 100 + len(name))

        reg_a = await ensure_ui_application_emojis(_IsolatedBot(111))
        reg_b = await ensure_ui_application_emojis(_IsolatedBot(222))
        assert reg_a is get_ui_emojis(111)
        assert reg_b is get_ui_emojis(222)
        assert reg_a is not reg_b
        assert reg_a.play != reg_b.play
        assert reg_a.source_badge("youtube") != reg_b.source_badge("youtube")
        live_map = reg_a.as_progress_map(live=True)
        assert live_map is not None
        assert "1112" in live_map["left_filled"]
    finally:
        reset_ui_emojis()


def test_player_card_all_27_presets_sanitization_accent_and_recap() -> None:
    all_keys = [k for k, _, _ in ALL_EFFECT_OPTIONS]
    assert len(all_keys) == 27
    assert set(all_keys) == set(FILTER_PRESETS.keys())
    assert "compressor" in all_keys and "mono" in all_keys

    categorized = [
        k for cat in EFFECT_CATEGORY_LABELS for k, _, _ in get_effect_presets_by_category(cat)
    ]
    assert set(categorized) == set(FILTER_PRESETS.keys())

    escaped = _escape_md_link("Song [Remix]\n@everyone @here")
    assert "\\[Remix\\]" in escaped
    assert "\n" not in escaped
    assert "@\u200beveryone" in escaped
    assert "@\u200bhere" in escaped
    assert len(_sanitize_text("X" * 200, max_len=50)) == 50

    pil = pytest.importorskip("PIL.Image")
    buf = io.BytesIO()
    pil.new("RGB", (64, 64), (240, 70, 120)).save(buf, format="PNG")
    color = dominant_accent_from_image_bytes(buf.getvalue())
    assert color is not None and isinstance(color, int)
    cache_accent_color("https://example.com/art.png", color)
    assert get_cached_accent_color("https://example.com/art.png") == color
    assert get_cached_accent_color("https://example.com/art.png", is_live=True) == 0xF43F5E

    if supports_components_v2():
        recap = SessionRecapView(
            SimpleNamespace(application_id=None), tracks_played=7, last_title="Fin"
        )  # type: ignore[arg-type]
        assert isinstance(recap, discord.ui.LayoutView)


def test_python_i18n_complete_5_locale_parity() -> None:
    assert set(MESSAGES.keys()) == set(SUPPORTED_LOCALES)
    en_keys = set(MESSAGES["en"].keys())
    assert len(en_keys) >= 50
    for loc in SUPPORTED_LOCALES:
        assert set(MESSAGES[loc].keys()) == en_keys, f"Parity mismatch for locale {loc}"
    assert translate("queue_shuffled", locale="es", count=4) == "Se mezclaron **4** pistas."
    assert translate("volume_updated", locale="de", volume=75) == "Lautstärke auf **75%** gesetzt."


async def test_ensure_ui_application_emojis_updates_changed_hashes_automatically(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import szeckbot.ui.assets as assets_mod

    monkeypatch.setattr(assets_mod.asyncio, "sleep", AsyncMock())
    assets_state = {
        "sz_src_youtube": b"yt-v1",
        "sz_shuffle": b"shuffle-v1",
        "sz_play": b"play-v1",
    }
    monkeypatch.setattr(assets_mod, "build_asset_payloads", lambda: dict(assets_state))

    deleted: list[tuple[str, int]] = []
    created: list[tuple[str, bytes]] = []
    next_id = 500

    class _DeletableEmoji:
        def __init__(self, name: str, eid: int) -> None:
            self.name = name
            self.eid = eid

        def __str__(self) -> str:
            return f"<:{self.name}:{self.eid}>"

        async def delete(self) -> None:
            deleted.append((self.name, self.eid))

    emojis_on_discord = [
        _DeletableEmoji("sz_shuffle", 101),
        _DeletableEmoji("sz_play", 102),
        _DeletableEmoji("sz_src_youtube", 103),
    ]

    class _Bot:
        application_id = 999001
        config = SimpleNamespace(db_path=tmp_path / "szeckbot.db")

        async def fetch_application_emojis(self) -> list[_DeletableEmoji]:
            return list(emojis_on_discord)

        async def create_application_emoji(self, *, name: str, image: bytes) -> _DeletableEmoji:
            nonlocal next_id
            next_id += 1
            created.append((name, image))
            new_e = _DeletableEmoji(name, next_id)
            emojis_on_discord[:] = [e for e in emojis_on_discord if e.name != name]
            emojis_on_discord.append(new_e)
            return new_e

    reset_ui_emojis()
    try:
        bot = _Bot()
        # First startup with no hash state replaces all existing emojis, primary buttons first.
        reg1 = await ensure_ui_application_emojis(bot)
        assert [name for name, _ in deleted] == ["sz_shuffle", "sz_play", "sz_src_youtube"]
        assert [name for name, _ in created] == ["sz_shuffle", "sz_play", "sz_src_youtube"]
        assert "501" in reg1.shuffle
        assert (tmp_path / ".emoji_synced_hashes.json").is_file()

        first_shuffle = reg1.shuffle
        first_play = reg1.play

        # Second startup with matching hashes performs zero deletes/creates.
        deleted.clear()
        created.clear()
        reg2 = await ensure_ui_application_emojis(bot)
        assert deleted == []
        assert created == []
        assert reg2.shuffle == first_shuffle

        # Updating a single asset replaces ONLY that emoji.
        assets_state["sz_shuffle"] = b"shuffle-v2-outlined"
        reg3 = await ensure_ui_application_emojis(bot)
        assert [name for name, _ in deleted] == ["sz_shuffle"]
        assert created == [("sz_shuffle", b"shuffle-v2-outlined")]
        assert reg3.shuffle != first_shuffle
        assert reg3.play == first_play
    finally:
        reset_ui_emojis()
