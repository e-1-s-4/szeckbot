"""Multi-guild audio playback engine for Szeckbot."""

from szeckbot.audio.ffmpeg import ManagedFFmpegAudio, build_ffmpeg_options
from szeckbot.audio.filters import FILTER_PRESETS, FilterProfile, build_ffmpeg_filtergraph
from szeckbot.audio.manager import PlayerManager
from szeckbot.audio.player import GuildPlayer
from szeckbot.audio.queue import GuildQueue, LoopMode, QueuedTrack
from szeckbot.audio.state import ALLOWED_TRANSITIONS, PlayerState, PlayerStateError

__all__ = [
    "ALLOWED_TRANSITIONS",
    "FILTER_PRESETS",
    "FilterProfile",
    "GuildPlayer",
    "GuildQueue",
    "LoopMode",
    "ManagedFFmpegAudio",
    "PlayerManager",
    "PlayerState",
    "PlayerStateError",
    "QueuedTrack",
    "build_ffmpeg_filtergraph",
    "build_ffmpeg_options",
]
