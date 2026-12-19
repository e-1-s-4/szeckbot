"""AudioBackend abstraction, Lavalink v4.2+ DAVE filter/voice mapping, and FFmpeg routing."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal, Protocol, runtime_checkable

from szeckbot.audio.filters import EQ_BAND_FREQUENCIES, FilterProfile, normalize_eq_bands

BackendKind = Literal["ffmpeg", "lavalink"]

# Filters and playback capabilities that cannot be faithfully represented by
# stock Lavalink v4.2 filters without custom plugins and must route to FFmpeg.
FFMPEG_ONLY_PRESETS: frozenset[str] = frozenset(
    {
        "loudnorm",
        "lofi",
        "compressor",
        "slowed_reverb",
        "echo",
        "wide",
        "mono",
        "vocal_boost",
    }
)


@dataclass(frozen=True, slots=True)
class BackendHealth:
    """Point-in-time health snapshot reported by an AudioBackend."""

    backend: BackendKind
    healthy: bool
    detail: str
    node_count: int = 1
    healthy_nodes: int = 1


@dataclass(frozen=True, slots=True)
class BackendStats:
    """Runtime statistics exposed to /stats bot, /diagnostics, and the dashboard."""

    backend: BackendKind
    active_players: int
    total_nodes: int = 1
    players_per_node: dict[str, int] = field(default_factory=dict)
    failover_events: int = 0
    memory_mb: float | None = None
    cpu_load: float | None = None


@dataclass(frozen=True, slots=True)
class FilterRoutingDecision:
    """Result of mapping a FilterProfile onto a target backend."""

    target_backend: BackendKind
    lavalink_filters: dict[str, Any] | None
    fallback_reasons: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class LavalinkNodeSpec:
    """Parsed connection specification for a Lavalink v4.2+ node."""

    uri: str
    password: str
    name: str = "node"


def parse_lavalink_nodes(raw_entries: tuple[str, ...] | list[str]) -> tuple[LavalinkNodeSpec, ...]:
    """Parse ``http(s)://host:port:password`` entries into typed node specs."""
    parsed: list[LavalinkNodeSpec] = []
    for idx, entry in enumerate(raw_entries, start=1):
        cleaned = entry.strip()
        if not cleaned or "://" not in cleaned:
            continue
        scheme, rest = cleaned.split("://", 1)
        parts = rest.split(":")
        if len(parts) < 3:
            continue
        host = parts[0].strip()
        port = parts[1].strip()
        password = ":".join(parts[2:]).strip()
        if not host or not port.isdigit() or not password:
            continue
        parsed.append(
            LavalinkNodeSpec(
                uri=f"{scheme}://{host}:{port}",
                password=password,
                name=f"lavalink-{idx}",
            )
        )
    return tuple(parsed)


def build_lavalink_voice_state_payload(
    *,
    token: str,
    endpoint: str,
    session_id: str,
    channel_id: str | int,
) -> dict[str, str]:
    """Build a Lavalink v4.2.0+ DAVE-compatible voice state update payload.

    Lavalink v4.2.0 requires ``channelId`` in the voice payload to establish
    Discord DAVE E2EE voice sessions.
    """
    chan_str = str(channel_id).strip()
    if not token.strip() or not endpoint.strip() or not session_id.strip() or not chan_str:
        raise ValueError("token, endpoint, session_id, and channel_id must all be non-empty.")
    return {
        "token": token.strip(),
        "endpoint": endpoint.strip(),
        "sessionId": session_id.strip(),
        "channelId": chan_str,
    }


def map_filter_to_lavalink(
    profile: FilterProfile,
    *,
    fade_in_seconds: float = 0.0,
    requires_clip_seek: bool = False,
    requires_soundboard_interrupt: bool = False,
) -> FilterRoutingDecision:
    """Map a Szeckbot FilterProfile to Lavalink v4 filters or flag FFmpeg fallback."""
    reasons: list[str] = []

    if fade_in_seconds > 0.05:
        reasons.append("crossfade")
    if requires_clip_seek:
        reasons.append("quiz_clip_seek")
    if requires_soundboard_interrupt:
        reasons.append("soundboard_interrupt")
    if profile.key in FFMPEG_ONLY_PRESETS:
        reasons.append(f"preset:{profile.key}")
    if profile.loudnorm:
        reasons.append("loudnorm")
    if profile.compressor:
        reasons.append("compressor")
    if profile.vocal_boost:
        reasons.append("vocal_boost")
    if profile.mono:
        reasons.append("mono")
    if profile.echo or profile.reverb > 0.02:
        reasons.append("reverb_or_echo")
    if abs(profile.stereo_width - 1.0) > 0.05:
        reasons.append("stereo_width")

    if reasons:
        return FilterRoutingDecision(
            target_backend="ffmpeg",
            lavalink_filters=None,
            fallback_reasons=tuple(dict.fromkeys(reasons)),
        )

    filters: dict[str, Any] = {}
    eq_bands = normalize_eq_bands(profile.eq_bands)
    eq_map: dict[int, float] = {}

    def _add_eq(band: int, gain: float) -> None:
        eq_map[band] = eq_map.get(band, 0.0) + gain

    for idx, (_freq, gain) in enumerate(zip(EQ_BAND_FREQUENCIES, eq_bands, strict=True)):
        if abs(gain) > 0.1:
            # Lavalink equalizer accepts gain in [-0.25, +1.0] (~ -12..+12 dB mapped linearly)
            _add_eq(idx, gain / 12.0)

    if profile.key == "bassboost":
        _add_eq(0, 0.25)
        _add_eq(1, 0.20)
    elif profile.key == "treble":
        _add_eq(8, 0.22)
        _add_eq(9, 0.18)
    elif profile.key == "soft":
        filters["lowPass"] = {"smoothing": 16.0}
    elif profile.key == "nightcore":
        filters["timescale"] = {"speed": 1.25, "pitch": 1.25, "rate": 1.0}
    elif profile.key == "vaporwave":
        filters["timescale"] = {"speed": 0.80, "pitch": 0.80, "rate": 1.0}
    elif profile.key == "8d":
        filters["rotation"] = {"rotationHz": 0.125}
    elif profile.key == "karaoke":
        filters["karaoke"] = {
            "level": 1.0,
            "monoLevel": 1.0,
            "filterBand": 220.0,
            "filterWidth": 100.0,
        }

    if abs(profile.speed - 1.0) > 0.01 or abs(profile.pitch - 1.0) > 0.01:
        ts = dict(filters.get("timescale", {"speed": 1.0, "pitch": 1.0, "rate": 1.0}))
        ts["speed"] = round(max(0.5, min(2.0, ts["speed"] * profile.speed)), 4)
        ts["pitch"] = round(max(0.5, min(2.0, ts["pitch"] * profile.pitch)), 4)
        filters["timescale"] = ts

    if abs(profile.bass) > 0.1:
        _add_eq(0, profile.bass / 12.0)
    if abs(profile.treble) > 0.1:
        _add_eq(8, profile.treble / 12.0)

    if eq_map:
        eq_entries: list[dict[str, float | int]] = [
            {"band": band, "gain": round(max(-0.25, min(1.0, gain)), 4)}
            for band, gain in sorted(eq_map.items())
            if abs(gain) > 0.001
        ]
        if eq_entries:
            filters["equalizer"] = eq_entries

    return FilterRoutingDecision(
        target_backend="lavalink",
        lavalink_filters=filters,
        fallback_reasons=(),
    )


def select_backend_for_profile(
    preferred: BackendKind,
    profile: FilterProfile,
    *,
    lavalink_available: bool = False,
    fade_in_seconds: float = 0.0,
    requires_clip_seek: bool = False,
    requires_soundboard_interrupt: bool = False,
) -> FilterRoutingDecision:
    """Resolve the active backend without ever silently dropping a filter or feature."""
    if preferred != "lavalink" or not lavalink_available:
        reasons: tuple[str, ...] = ()
        if preferred == "lavalink" and not lavalink_available:
            reasons = ("lavalink_unavailable",)
        return FilterRoutingDecision(
            target_backend="ffmpeg",
            lavalink_filters=None,
            fallback_reasons=reasons,
        )
    return map_filter_to_lavalink(
        profile,
        fade_in_seconds=fade_in_seconds,
        requires_clip_seek=requires_clip_seek,
        requires_soundboard_interrupt=requires_soundboard_interrupt,
    )


@runtime_checkable
class AudioBackend(Protocol):
    """Unified audio playback interface implemented by FFmpeg and optional Lavalink backends."""

    @property
    def kind(self) -> BackendKind: ...

    async def connect(self, guild_id: int, channel_id: int, *, bot_index: int = 0) -> None: ...

    async def disconnect(self, guild_id: int, *, bot_index: int = 0) -> None: ...

    async def play(
        self,
        guild_id: int,
        track_uri: str,
        *,
        start_seconds: float = 0.0,
        volume: int = 80,
        filter_profile: FilterProfile | None = None,
        bot_index: int = 0,
    ) -> None: ...

    async def pause(self, guild_id: int, *, bot_index: int = 0) -> bool: ...

    async def resume(self, guild_id: int, *, bot_index: int = 0) -> bool: ...

    async def stop(self, guild_id: int, *, bot_index: int = 0) -> None: ...

    async def seek(self, guild_id: int, position_seconds: float, *, bot_index: int = 0) -> float: ...

    async def set_volume(self, guild_id: int, volume: int, *, bot_index: int = 0) -> int: ...

    async def set_filter(
        self, guild_id: int, profile: FilterProfile, *, bot_index: int = 0
    ) -> FilterRoutingDecision: ...

    def position(self, guild_id: int, *, bot_index: int = 0) -> float: ...

    async def health(self) -> BackendHealth: ...

    async def stats(self) -> BackendStats: ...


class FFmpegAudioBackend:
    """Default in-process FFmpeg/yt-dlp backend metadata & routing descriptor."""

    kind: BackendKind = "ffmpeg"

    def __init__(self, *, max_concurrent_ffmpeg: int = 32) -> None:
        self._max_concurrent_ffmpeg = max_concurrent_ffmpeg

    def route_filter(self, profile: FilterProfile) -> FilterRoutingDecision:
        return FilterRoutingDecision(target_backend="ffmpeg", lavalink_filters=None)

    def health_snapshot(self, *, healthy: bool = True, detail: str = "FFmpeg ready") -> BackendHealth:
        return BackendHealth(backend="ffmpeg", healthy=healthy, detail=detail, node_count=1, healthy_nodes=1 if healthy else 0)

    def stats_snapshot(self, *, active_players: int = 0) -> BackendStats:
        return BackendStats(
            backend="ffmpeg",
            active_players=active_players,
            total_nodes=1,
            players_per_node={"local-ffmpeg": active_players},
        )
