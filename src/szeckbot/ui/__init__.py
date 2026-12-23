"""Persistent Discord UI views, Components V2 player cards, and embed builders for Szeckbot."""

from szeckbot.ui.assets import (
    UiEmojiRegistry,
    ensure_ui_application_emojis,
    get_ui_emojis,
    reset_ui_emojis,
)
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
from szeckbot.ui.player_card import (
    EFFECT_MODAL_OPTIONS,
    EffectsModal,
    MoreMenuView,
    NowPlayingCardView,
    VolumeModal,
    format_inline_lyrics_snippet,
    supports_components_v2,
    supports_modal_select,
)
from szeckbot.ui.views import (
    HelpView,
    LyricsView,
    NowPlayingView,
    QueuePaginationView,
    SearchSelectView,
)

__all__ = [
    "EFFECT_MODAL_OPTIONS",
    "ERROR_COLOR",
    "PRIMARY_COLOR",
    "SUCCESS_COLOR",
    "WARN_COLOR",
    "EffectsModal",
    "HelpView",
    "LyricsView",
    "MoreMenuView",
    "NowPlayingCardView",
    "NowPlayingView",
    "QueuePaginationView",
    "SearchSelectView",
    "UiEmojiRegistry",
    "VolumeModal",
    "build_lyrics_embed",
    "build_now_playing_embed",
    "build_queue_embed",
    "build_session_embed",
    "ensure_ui_application_emojis",
    "error_embed",
    "format_inline_lyrics_snippet",
    "get_ui_emojis",
    "info_embed",
    "reset_ui_emojis",
    "success_embed",
    "supports_components_v2",
    "supports_modal_select",
]
