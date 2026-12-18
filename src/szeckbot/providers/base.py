"""Provider protocol abstraction."""

from __future__ import annotations

from typing import Protocol

from szeckbot.providers.models import PlaylistResolution, TrackMetadata


class AudioProvider(Protocol):
    """Protocol implemented by media extraction providers."""

    async def search(self, query: str, *, limit: int = 5) -> list[TrackMetadata]: ...

    async def resolve_url(
        self, url: str, *, max_playlist_items: int = 100
    ) -> TrackMetadata | PlaylistResolution: ...

    async def resolve_stream(self, track: TrackMetadata) -> TrackMetadata: ...

    async def get_related(
        self, track: TrackMetadata, *, exclude_urls: set[str], limit: int = 5
    ) -> list[TrackMetadata]: ...
