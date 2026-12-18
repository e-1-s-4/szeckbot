"""SQLite persistence layer for Szeckbot."""

from szeckbot.db.database import DatabaseManager
from szeckbot.db.models import (
    AnalyticsSummary,
    FavoriteRecord,
    FilterPresetRecord,
    GuildSettings,
    HistoryRecord,
    PlaylistItemRecord,
    PlaylistRecord,
    RankedEntry,
)
from szeckbot.db.repositories import (
    FavoritesRepository,
    FilterPresetRepository,
    HistoryRepository,
    PlaylistRepository,
    SettingsRepository,
)

__all__ = [
    "AnalyticsSummary",
    "DatabaseManager",
    "FavoriteRecord",
    "FavoritesRepository",
    "FilterPresetRecord",
    "FilterPresetRepository",
    "GuildSettings",
    "HistoryRecord",
    "HistoryRepository",
    "PlaylistItemRecord",
    "PlaylistRecord",
    "PlaylistRepository",
    "RankedEntry",
    "SettingsRepository",
]
