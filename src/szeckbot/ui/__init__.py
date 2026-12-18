"""Persistent Discord UI views and embed builders for Szeckbot."""

from szeckbot.ui.embeds import (
    ERROR_COLOR,
    PRIMARY_COLOR,
    SUCCESS_COLOR,
    WARN_COLOR,
    build_lyrics_embed,
    build_now_playing_embed,
    build_queue_embed,
    build_session_embed,
    error_embed,
    info_embed,
    success_embed,
)
from szeckbot.ui.views import (
    HelpView,
    LyricsView,
    NowPlayingView,
    QueuePaginationView,
    SearchSelectView,
)

__all__ = [
    "ERROR_COLOR",
    "PRIMARY_COLOR",
    "SUCCESS_COLOR",
    "WARN_COLOR",
    "HelpView",
    "LyricsView",
    "NowPlayingView",
    "QueuePaginationView",
    "SearchSelectView",
    "build_lyrics_embed",
    "build_now_playing_embed",
    "build_queue_embed",
    "build_session_embed",
    "error_embed",
    "info_embed",
    "success_embed",
]
