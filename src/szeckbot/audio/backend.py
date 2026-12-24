"""AudioBackend abstraction, Lavalink v4.2+ DAVE filter/voice mapping, and FFmpeg routing."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol, runtime_checkable
from urllib.parse import urlsplit

from szeckbot.audio.filters import EQ_BAND_FREQUENCIES, FilterProfile, normalize_eq_bands

BackendKind = Literal["ffmpeg", "lavalink", "auto"]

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

# Standard Lavalink / plugin search prefixes
LAVALINK_SEARCH_PREFIXES: dict[str, str] = {
    "youtube": "ytsearch:",
    "yt": "ytsearch:",
    "ytmusic": "ytmsearch:",
    "ytm": "ytmsearch:",
    "soundcloud": "scsearch:",
    "sc": "scsearch:",
    "spotify": "spsearch:",
    "sp": "spsearch:",
    "deezer": "dzsearch:",
    "dz": "dzsearch:",
    "applemusic": "amsearch:",
    "am": "amsearch:",
    "bandcamp": "bcsearch:",
}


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

    @property
    def secure(self) -> bool:
        return self.uri.lower().startswith("https://")

    @property
    def ws_uri(self) -> str:
        base = self.uri.rstrip("/")
        if base.startswith("https://"):
            return "wss://" + base[len("https://") :] + "/v4/websocket"
        if base.startswith("http://"):
            return "ws://" + base[len("http://") :] + "/v4/websocket"
        return base + "/v4/websocket"


def _normalize_node_uri(scheme: str, host: str, port: int) -> str:
    clean_scheme = scheme.strip().lower()
    if clean_scheme == "ws":
        clean_scheme = "http"
    elif clean_scheme == "wss":
        clean_scheme = "https"
    formatted_host = f"[{host}]" if ":" in host and not host.startswith("[") else host
    return f"{clean_scheme}://{formatted_host}:{port}"


def _parse_single_node_entry(entry: str, idx: int) -> LavalinkNodeSpec | None:
    cleaned = entry.strip()
    if not cleaned or "://" not in cleaned:
        return None
    scheme, rest = cleaned.split("://", 1)
    scheme_low = scheme.strip().lower()
    if scheme_low not in {"http", "https", "ws", "wss"}:
        return None

    # Handle IPv6 bracket notation: [::1]:2333:password or [::1]:password
    rest = rest.strip().rstrip("/")
    default_port = 443 if scheme_low in {"https", "wss"} else 80
    if rest.startswith("["):
        close_idx = rest.find("]")
        if close_idx == -1:
            return None
        host = rest[1:close_idx].strip()
        tail = rest[close_idx + 1 :]
        if not tail.startswith(":"):
            return None
        tail_parts = tail[1:].split(":")
        if len(tail_parts) >= 2 and tail_parts[0].strip().isdigit():
            port = int(tail_parts[0].strip())
            password = ":".join(tail_parts[1:]).strip()
        elif len(tail_parts) >= 1 and tail_parts[0].strip():
            port = default_port
            password = ":".join(tail_parts).strip()
        else:
            return None
    else:
        # Handle optional trailing path before password by splitting host/port
        parts = rest.split(":")
        if len(parts) < 2:
            return None
        host = parts[0].strip()
        if not host:
            return None
        if len(parts) >= 3:
            if not parts[1].strip().isdigit():
                return None
            port = int(parts[1].strip())
            password = ":".join(parts[2:]).strip()
        else:
            # Support http://host:password with default port
            port = default_port
            password = parts[1].strip()

    if not host or not (1 <= port <= 65535) or not password:
        return None

    return LavalinkNodeSpec(
        uri=_normalize_node_uri(scheme_low, host, port),
        password=password,
        name=f"lavalink-{idx}",
    )


def _parse_json_node_object(obj: dict[str, Any], idx: int) -> LavalinkNodeSpec | None:
    raw_uri = str(obj.get("uri") or obj.get("url") or "").strip()
    host = str(obj.get("host") or "").strip()
    password = str(obj.get("password") or "").strip()
    name = str(obj.get("name") or f"lavalink-{idx}").strip() or f"lavalink-{idx}"
    if not password:
        return None

    if raw_uri:
        parsed = urlsplit(raw_uri)
        scheme_low = parsed.scheme.lower()
        if scheme_low not in {"http", "https", "ws", "wss"} or not parsed.hostname:
            return None
        default_port = 443 if scheme_low in {"https", "wss"} else 80
        port = parsed.port or default_port
        return LavalinkNodeSpec(
            uri=_normalize_node_uri(scheme_low, parsed.hostname, port),
            password=password,
            name=name,
        )

    if not host:
        return None
    secure = bool(obj.get("secure", False))
    port_raw = obj.get("port", 443 if secure else 2333)
    try:
        port = int(port_raw)
    except (TypeError, ValueError):
        return None
    if not (1 <= port <= 65535):
        return None
    return LavalinkNodeSpec(
        uri=_normalize_node_uri("https" if secure else "http", host, port),
        password=password,
        name=name,
    )


def parse_lavalink_nodes(
    raw_entries: tuple[str, ...] | list[str] | str,
) -> tuple[LavalinkNodeSpec, ...]:
    """Parse Lavalink node entries from URI strings or a JSON array.

    Supported formats:
    - ``http(s)://host:port:password``
    - ``ws(s)://host:port:password`` (normalized to http/https)
    - ``http(s)://[::1]:port:password`` (IPv6)
    - ``http(s)://host:password`` (default port 80/443)
    - JSON array: ``[{"uri": "http://localhost:2333", "password": "secret", "name": "main"}]``
      or ``[{"host": "localhost", "port": 2333, "password": "secret", "secure": false}]``
    """
    if isinstance(raw_entries, str):
        stripped = raw_entries.strip()
        if not stripped:
            return ()
        if stripped.startswith("["):
            try:
                loaded = json.loads(stripped)
            except json.JSONDecodeError:
                return ()
            if not isinstance(loaded, list):
                return ()
            parsed_json: list[LavalinkNodeSpec] = []
            for idx, item in enumerate(loaded, start=1):
                if isinstance(item, dict):
                    spec = _parse_json_node_object(item, idx)
                    if spec is not None:
                        parsed_json.append(spec)
            return tuple(parsed_json)
        entries: list[str] = [e.strip() for e in stripped.split(",") if e.strip()]
    else:
        joined = ",".join(raw_entries).strip()
        if joined.startswith("["):
            return parse_lavalink_nodes(joined)
        entries = [str(e).strip() for e in raw_entries if str(e).strip()]

    parsed: list[LavalinkNodeSpec] = []
    for idx, entry in enumerate(entries, start=1):
        spec = _parse_single_node_entry(entry, idx)
        if spec is not None:
            parsed.append(spec)
    return tuple(parsed)


def normalize_lavalink_query(query: str, *, default_source: str = "youtube") -> str:
    """Format a URL or plain search query into a Lavalink v4 /v4/loadtracks identifier."""
    cleaned = query.strip()
    if not cleaned:
        return ""
    lowered = cleaned.lower()
    if lowered.startswith(("http://", "https://")):
        return cleaned
    if any(lowered.startswith(prefix) for prefix in LAVALINK_SEARCH_PREFIXES.values()):
        return cleaned
    if ":" in cleaned and lowered.split(":", 1)[0] in {
        "ytsearch",
        "ytmsearch",
        "scsearch",
        "spsearch",
        "dzsearch",
        "amsearch",
        "bcsearch",
        "local",
        "ftts",
    }:
        return cleaned
    prefix = LAVALINK_SEARCH_PREFIXES.get(default_source.strip().lower(), "ytsearch:")
    return f"{prefix}{cleaned}"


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


# Lavalink's 15-band equalizer uses ISO 1/3-octave centers:
# 0:25, 1:40, 2:63, 3:100, 4:160, 5:250, 6:400, 7:630,
# 8:1k, 9:1.6k, 10:2.5k, 11:4k, 12:6.3k, 13:10k, 14:16k Hz.
EQ_TO_LAVALINK_BAND: tuple[int, ...] = (0, 2, 3, 5, 6, 8, 10, 11, 13, 14)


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
            _add_eq(EQ_TO_LAVALINK_BAND[idx], gain / 12.0)

    if profile.key == "bassboost":
        _add_eq(0, 0.25)
        _add_eq(1, 0.20)
    elif profile.key == "bassboost_high":
        _add_eq(0, 0.45)
        _add_eq(1, 0.35)
        _add_eq(2, 0.20)
    elif profile.key == "treble":
        _add_eq(13, 0.22)
        _add_eq(14, 0.18)
    elif profile.key == "soft":
        filters["lowPass"] = {"smoothing": 16.0}
    elif profile.key == "nightcore":
        filters["timescale"] = {"speed": 1.25, "pitch": 1.25, "rate": 1.0}
    elif profile.key == "vaporwave":
        filters["timescale"] = {"speed": 0.80, "pitch": 0.80, "rate": 1.0}
    elif profile.key == "daycore":
        filters["timescale"] = {"speed": 0.85, "pitch": 0.85, "rate": 1.0}
    elif profile.key == "chipmunk":
        filters["timescale"] = {"speed": 1.40, "pitch": 1.40, "rate": 1.0}
    elif profile.key == "8d":
        filters["rotation"] = {"rotationHz": 0.125}
    elif profile.key == "tremolo":
        filters["tremolo"] = {"frequency": 4.0, "depth": 0.6}
    elif profile.key == "vibrato":
        filters["vibrato"] = {"frequency": 6.0, "depth": 0.5}
    elif profile.key == "party":
        _add_eq(0, 0.20)
        _add_eq(1, 0.15)
        _add_eq(13, 0.18)
        filters["vibrato"] = {"frequency": 4.0, "depth": 0.15}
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
        _add_eq(13, profile.treble / 12.0)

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
    wants_lavalink = preferred in {"lavalink", "auto"}
    if not wants_lavalink or not lavalink_available:
        reasons: tuple[str, ...] = ()
        if wants_lavalink and not lavalink_available:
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

    async def seek(
        self, guild_id: int, position_seconds: float, *, bot_index: int = 0
    ) -> float: ...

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

    def health_snapshot(
        self, *, healthy: bool = True, detail: str = "FFmpeg ready"
    ) -> BackendHealth:
        return BackendHealth(
            backend="ffmpeg",
            healthy=healthy,
            detail=detail,
            node_count=1,
            healthy_nodes=1 if healthy else 0,
        )

    def stats_snapshot(self, *, active_players: int = 0) -> BackendStats:
        return BackendStats(
            backend="ffmpeg",
            active_players=active_players,
            total_nodes=1,
            players_per_node={"local-ffmpeg": active_players},
        )
