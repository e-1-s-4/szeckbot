"""Regression tests for launch overhaul fixes (FFmpeg whitelist, finite seek, Lavalink VC guard, HelpView sync)."""

from __future__ import annotations

import math
from types import SimpleNamespace

import pytest

from szeckbot.audio.ffmpeg import build_ffmpeg_options
from szeckbot.audio.filters import FILTER_PRESETS, build_ffmpeg_filtergraph
from szeckbot.db.models import GuildSettings
from szeckbot.ui.views import HelpView
from szeckbot.utils.permissions import _is_connected_voice_client, can_control_track
from szeckbot.web.auth import MAX_OAUTH_STATES, SessionManager


def test_build_ffmpeg_options_sets_protocol_whitelist_for_http_only() -> None:
    opts_http = build_ffmpeg_options("https://stream.example.com/track.mp3")
    assert "-protocol_whitelist http,https,tcp,tls,crypto" in opts_http["before_options"]

    opts_plain_http = build_ffmpeg_options("http://stream.example.com/live.aac")
    assert "-protocol_whitelist http,https,tcp,tls,crypto" in opts_plain_http["before_options"]

    opts_local = build_ffmpeg_options("/tmp/local_clip.wav")
    assert "-protocol_whitelist" not in opts_local["before_options"]


@pytest.mark.parametrize("bad_start", [math.nan, math.inf, -math.inf, -5.0, 0.0])
def test_build_ffmpeg_options_ignores_non_finite_or_non_positive_start(bad_start: float) -> None:
    opts = build_ffmpeg_options("https://stream.example.com/track.mp3", start_seconds=bad_start)
    assert "-ss " not in opts["before_options"]


def test_is_connected_voice_client_supports_voice_protocol_duck_typing() -> None:
    assert _is_connected_voice_client(None) is False
    assert _is_connected_voice_client(SimpleNamespace(is_connected=lambda: True)) is True
    assert _is_connected_voice_client(SimpleNamespace(is_connected=lambda: False)) is False


def test_can_control_track_recognizes_connected_lavalink_voice_protocol() -> None:
    solo_member = SimpleNamespace(
        id=42,
        bot=False,
        roles=[],
        guild_permissions=SimpleNamespace(administrator=False, manage_guild=False),
    )
    other_member = SimpleNamespace(id=99, bot=False)
    chan = SimpleNamespace(id=101, members=[solo_member])
    lavalink_vc = SimpleNamespace(is_connected=lambda: True, channel=chan)
    solo_member.guild = SimpleNamespace(voice_client=lavalink_vc)

    player = SimpleNamespace(
        current=SimpleNamespace(requester_id=999),
        get_voice_client=lambda: None,
    )
    settings = GuildSettings(guild_id=1)

    assert can_control_track(solo_member, player, settings) is True  # type: ignore[arg-type]

    # When a second human is present, non-requester non-DJ must be denied.
    chan.members.append(other_member)
    assert can_control_track(solo_member, player, settings) is False  # type: ignore[arg-type]


def test_help_view_matches_registered_commands_and_presets() -> None:
    admin_body = HelpView.CATEGORIES["admin"][1]
    assert "request-channel" in admin_body
    assert "request_channel" not in admin_body
    assert "drain|migrate|reconnect|clearcooldown" in admin_body

    playback_body = HelpView.CATEGORIES["playback"][1]
    assert "/autoplay" in playback_body

    audio_body = HelpView.CATEGORIES["audio"][1]
    assert "Radio" in audio_body
    assert f"All {len(FILTER_PRESETS)} presets" in audio_body
    assert "compressor" in audio_body.lower()
    assert "mono" in audio_body.lower()


def test_heavy_boost_presets_disable_alimiter_auto_level() -> None:
    party_fg = build_ffmpeg_filtergraph(FILTER_PRESETS["party"])
    assert party_fg is not None
    assert "alimiter=limit=0.95:attack=5:release=50:level=disabled" in party_fg

    bb_fg = build_ffmpeg_filtergraph(FILTER_PRESETS["bassboost"])
    assert bb_fg is not None
    assert "alimiter=limit=0.95:attack=5:release=50:level=disabled" in bb_fg

    loudnorm_fg = build_ffmpeg_filtergraph(FILTER_PRESETS["loudnorm"])
    assert loudnorm_fg is not None
    assert "alimiter=" not in loudnorm_fg

    comp_fg = build_ffmpeg_filtergraph(FILTER_PRESETS["compressor"])
    assert comp_fg is not None
    assert "alimiter=" not in comp_fg


def test_wide_preset_matches_filter_matrix() -> None:
    wide_fg = build_ffmpeg_filtergraph(FILTER_PRESETS["wide"])
    assert wide_fg is not None
    assert "extrastereo=m=1.75" in wide_fg


def test_session_manager_caps_unconsumed_oauth_states() -> None:
    mgr = SessionManager("test-secret")
    first = mgr.issue_oauth_state()
    for _ in range(MAX_OAUTH_STATES):
        mgr.issue_oauth_state()
    assert len(mgr._oauth_states) <= MAX_OAUTH_STATES
    assert first not in mgr._oauth_states

