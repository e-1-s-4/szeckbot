"""Multi-guild audio playback engine for Szeckbot."""

from typing import Any

from szeckbot.audio.backend import (
    FFMPEG_ONLY_PRESETS,
    AudioBackend,
    BackendHealth,
    BackendKind,
    BackendStats,
    FFmpegAudioBackend,
    FilterRoutingDecision,
    LavalinkNodeSpec,
    build_lavalink_voice_state_payload,
    map_filter_to_lavalink,
    normalize_lavalink_query,
    parse_lavalink_nodes,
    select_backend_for_profile,
)
from szeckbot.audio.ffmpeg import ManagedFFmpegAudio, build_ffmpeg_options
from szeckbot.audio.filters import FILTER_PRESETS, FilterProfile, build_ffmpeg_filtergraph
from szeckbot.audio.manager import PlayerManager
from szeckbot.audio.player import GuildPlayer
from szeckbot.audio.queue import GuildQueue, LoopMode, QueuedTrack
from szeckbot.audio.state import ALLOWED_TRANSITIONS, PlayerState, PlayerStateError

__all__ = [
    "ALLOWED_TRANSITIONS",
    "FFMPEG_ONLY_PRESETS",
    "FILTER_PRESETS",
    "AudioBackend",
    "BackendHealth",
    "BackendKind",
    "BackendStats",
    "FFmpegAudioBackend",
    "FilterProfile",
    "FilterRoutingDecision",
    "GuildPlayer",
    "GuildQueue",
    "LavalinkLoadResult",
    "LavalinkManager",
    "LavalinkNode",
    "LavalinkNodeSpec",
    "LavalinkVoiceClient",
    "LoopMode",
    "ManagedFFmpegAudio",
    "PlayerManager",
    "PlayerState",
    "PlayerStateError",
    "QueuedTrack",
    "build_ffmpeg_filtergraph",
    "build_ffmpeg_options",
    "build_lavalink_voice_state_payload",
    "map_filter_to_lavalink",
    "normalize_lavalink_query",
    "parse_lavalink_nodes",
    "select_backend_for_profile",
]


def __getattr__(name: str) -> Any:
    if name in {"LavalinkLoadResult", "LavalinkManager", "LavalinkNode", "LavalinkVoiceClient"}:
        from szeckbot.audio import lavalink as _ll

        return getattr(_ll, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
