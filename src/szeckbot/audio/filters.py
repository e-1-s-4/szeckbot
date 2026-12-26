"""FFmpeg audio filter presets, 10-band EQ, and seek/pause-safe filtergraph builder."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass

EQ_BAND_FREQUENCIES: tuple[int, ...] = (31, 62, 125, 250, 500, 1000, 2000, 4000, 8000, 16000)
EQ_BAND_LABELS: tuple[str, ...] = (
    "31Hz",
    "62Hz",
    "125Hz",
    "250Hz",
    "500Hz",
    "1kHz",
    "2kHz",
    "4kHz",
    "8kHz",
    "16kHz",
)
_ZERO_EQ: tuple[float, ...] = (0.0,) * 10
_SAFE_FILTERGRAPH_PATTERN = re.compile(r"^[A-Za-z0-9_=:.,/*+\-|() ]+$")


def finite_float(value: object, default: float) -> float:
    """Coerce a possibly-corrupt stored value to a finite float, or return default."""
    if isinstance(value, bool):
        return default
    try:
        parsed = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return default
    return parsed if math.isfinite(parsed) else default


def _finite_float(value: float, default: float) -> float:
    return finite_float(value, default)


def normalize_eq_bands(bands: tuple[float, ...] | list[float] | None) -> tuple[float, ...]:
    """Clamp and normalize a 10-band graphic EQ tuple to [-12.0, +12.0] dB."""
    if not bands:
        return _ZERO_EQ
    padded = list(bands[:10]) + [0.0] * max(0, 10 - len(bands))
    return tuple(round(max(-12.0, min(12.0, _finite_float(v, 0.0))), 2) for v in padded)


@dataclass(frozen=True, slots=True)
class FilterProfile:
    key: str = "off"
    speed: float = 1.0
    pitch: float = 1.0
    bass: float = 0.0
    treble: float = 0.0
    loudnorm: bool = False
    label: str = "Off"
    compressor: bool = False
    stereo_width: float = 1.0
    mono: bool = False
    vocal_boost: bool = False
    reverb: float = 0.0
    echo: bool = False
    eq_bands: tuple[float, ...] = _ZERO_EQ

    @property
    def is_active(self) -> bool:
        return (
            self.key != "off"
            or abs(self.speed - 1.0) > 0.01
            or abs(self.pitch - 1.0) > 0.01
            or abs(self.bass) > 0.1
            or abs(self.treble) > 0.1
            or self.loudnorm
            or self.compressor
            or abs(self.stereo_width - 1.0) > 0.05
            or self.mono
            or self.vocal_boost
            or self.reverb > 0.02
            or self.echo
            or any(abs(v) > 0.1 for v in self.eq_bands)
        )

    @property
    def effective_speed(self) -> float:
        base_rate = 1.0
        if self.key == "nightcore":
            base_rate = 1.25
        elif self.key == "vaporwave":
            base_rate = 0.80
        elif self.key in {"slowed_reverb", "daycore"}:
            base_rate = 0.85
        elif self.key == "chipmunk":
            base_rate = 1.40
        elif self.key == "lofi":
            base_rate = 0.96
        return max(0.5, min(4.0, base_rate * self.speed))

    def with_loudnorm(self, enabled: bool) -> FilterProfile:
        return FilterProfile(
            key=self.key,
            speed=self.speed,
            pitch=self.pitch,
            bass=self.bass,
            treble=self.treble,
            loudnorm=enabled,
            label=self.label,
            compressor=self.compressor,
            stereo_width=self.stereo_width,
            mono=self.mono,
            vocal_boost=self.vocal_boost,
            reverb=self.reverb,
            echo=self.echo,
            eq_bands=self.eq_bands,
        )


FILTER_PRESETS: dict[str, FilterProfile] = {
    "off": FilterProfile(key="off", label="Off"),
    "bassboost": FilterProfile(key="bassboost", label="Bass Boost"),
    "bassboost_high": FilterProfile(key="bassboost_high", label="Heavy Bass"),
    "nightcore": FilterProfile(key="nightcore", label="Nightcore"),
    "vaporwave": FilterProfile(key="vaporwave", label="Vaporwave"),
    "daycore": FilterProfile(key="daycore", label="Daycore"),
    "chipmunk": FilterProfile(key="chipmunk", label="Chipmunk"),
    "8d": FilterProfile(key="8d", label="8D Audio"),
    "tremolo": FilterProfile(key="tremolo", label="Tremolo"),
    "vibrato": FilterProfile(key="vibrato", label="Vibrato"),
    "party": FilterProfile(key="party", label="Party Mode"),
    "karaoke": FilterProfile(key="karaoke", label="Karaoke"),
    "treble": FilterProfile(key="treble", label="Treble Boost"),
    "soft": FilterProfile(key="soft", label="Soft / Warm"),
    "slowed_reverb": FilterProfile(key="slowed_reverb", label="Slowed + Reverb"),
    "loudnorm": FilterProfile(key="loudnorm", loudnorm=True, label="Loudness Norm"),
    "vocal_boost": FilterProfile(key="vocal_boost", vocal_boost=True, label="Vocal Boost"),
    "compressor": FilterProfile(key="compressor", compressor=True, label="Dynamic Compressor"),
    "wide": FilterProfile(key="wide", stereo_width=1.75, label="Stereo Widener"),
    "mono": FilterProfile(key="mono", mono=True, label="Mono Mode"),
    "echo": FilterProfile(key="echo", echo=True, label="Concert Echo"),
    "lofi": FilterProfile(key="lofi", label="Lo-Fi Tape"),
    "electronic": FilterProfile(
        key="electronic",
        eq_bands=(5.0, 4.0, 2.0, 0.0, -1.5, 0.0, 1.5, 3.0, 4.0, 3.0),
        compressor=True,
        label="Electronic / Club",
    ),
    "pop": FilterProfile(
        key="pop",
        eq_bands=(-1.0, 1.5, 3.0, 2.5, 0.5, -1.0, 1.0, 2.5, 2.5, 1.0),
        label="Pop",
    ),
    "rock": FilterProfile(
        key="rock",
        eq_bands=(4.0, 3.0, 1.5, -1.0, -1.5, 0.5, 2.0, 3.5, 3.5, 2.5),
        label="Rock",
    ),
    "jazz": FilterProfile(
        key="jazz",
        eq_bands=(2.5, 1.5, 0.5, 1.5, 0.0, -0.5, 1.0, 1.5, 2.5, 2.0),
        label="Jazz",
    ),
    "classical": FilterProfile(
        key="classical",
        eq_bands=(3.0, 2.0, 1.0, 0.0, -1.0, -1.0, 0.0, 1.5, 2.5, 3.0),
        label="Classical",
    ),
}


def clamp_filter_values(
    *,
    speed: float = 1.0,
    pitch: float = 1.0,
    bass: float = 0.0,
    treble: float = 0.0,
    stereo_width: float = 1.0,
    reverb: float = 0.0,
) -> tuple[float, float, float, float]:
    return (
        max(0.5, min(2.0, _finite_float(speed, 1.0))),
        max(0.5, min(2.0, _finite_float(pitch, 1.0))),
        max(-12.0, min(15.0, _finite_float(bass, 0.0))),
        max(-12.0, min(15.0, _finite_float(treble, 0.0))),
    )


def clamp_extended_values(
    *,
    stereo_width: float = 1.0,
    reverb: float = 0.0,
) -> tuple[float, float]:
    return (
        max(0.0, min(2.5, _finite_float(stereo_width, 1.0))),
        max(0.0, min(1.0, _finite_float(reverb, 0.0))),
    )


def _atempo_chain(factor: float) -> list[str]:
    """Decompose any playback speed factor into valid FFmpeg atempo stages [0.5..2.0]."""
    stages: list[str] = []
    remaining = factor
    while remaining > 2.0:
        stages.append("atempo=2.0")
        remaining /= 2.0
    while remaining < 0.5:
        stages.append("atempo=0.5")
        remaining /= 0.5
    if abs(remaining - 1.0) > 0.005:
        stages.append(f"atempo={remaining:.4f}")
    return stages


def validate_filtergraph_string(filtergraph: str) -> str:
    """Strictly validate FFmpeg -af filtergraph characters to prevent option injection."""
    cleaned = filtergraph.strip()
    if not cleaned:
        raise ValueError("Filtergraph cannot be empty.")
    if not _SAFE_FILTERGRAPH_PATTERN.fullmatch(cleaned):
        raise ValueError("Filtergraph contains disallowed characters.")
    return cleaned


def build_ffmpeg_filtergraph(
    profile: FilterProfile,
    *,
    fade_in_seconds: float = 0.0,
) -> str | None:
    """Build a deterministic FFmpeg -af filtergraph string for a FilterProfile."""
    filters: list[str] = []

    preset_filters: dict[str, list[str]] = {
        "off": [],
        "bassboost": [
            "equalizer=f=60:width_type=h:width=50:g=9",
            "equalizer=f=120:width_type=h:width=80:g=5",
        ],
        "bassboost_high": [
            "equalizer=f=50:width_type=h:width=45:g=13",
            "equalizer=f=100:width_type=h:width=70:g=9",
            "equalizer=f=200:width_type=h:width=100:g=4",
        ],
        "nightcore": ["asetrate=48000*1.25", "aresample=48000"],
        "vaporwave": ["asetrate=48000*0.80", "aresample=48000"],
        "daycore": ["asetrate=48000*0.85", "aresample=48000"],
        "chipmunk": ["asetrate=48000*1.40", "aresample=48000"],
        "8d": ["apulsator=hz=0.125"],
        "tremolo": ["tremolo=f=4.0:d=0.6"],
        "vibrato": ["vibrato=f=6.0:d=0.5"],
        "party": [
            "equalizer=f=60:width_type=h:width=50:g=6",
            "equalizer=f=120:width_type=h:width=80:g=4",
            "equalizer=f=8000:width_type=h:width=2500:g=4",
            "vibrato=f=4.0:d=0.15",
        ],
        "karaoke": ["stereotools=mlev=0.03"],
        "treble": [
            "equalizer=f=8000:width_type=h:width=2000:g=7",
            "equalizer=f=12000:width_type=h:width=2000:g=5",
        ],
        "soft": [
            "lowpass=f=4500",
            "equalizer=f=300:width_type=h:width=200:g=2",
        ],
        "slowed_reverb": [
            "asetrate=48000*0.85",
            "aresample=48000",
            "aecho=0.8:0.88:60:0.4",
        ],
        "lofi": [
            "asetrate=48000*0.96",
            "aresample=48000",
            "highpass=f=140",
            "lowpass=f=3600",
        ],
        "loudnorm": [],
        "vocal_boost": [],
        "compressor": [],
        "wide": [],
        "mono": [],
        "echo": [],
        "electronic": [],
        "pop": [],
        "rock": [],
        "jazz": [],
        "classical": [],
    }

    filters.extend(preset_filters.get(profile.key, []))

    speed, pitch, bass, treble = clamp_filter_values(
        speed=profile.speed,
        pitch=profile.pitch,
        bass=profile.bass,
        treble=profile.treble,
    )
    stereo_width, reverb = clamp_extended_values(
        stereo_width=profile.stereo_width,
        reverb=profile.reverb,
    )

    if abs(pitch - 1.0) > 0.01:
        filters.append(f"asetrate=48000*{pitch:.4f}")
        filters.append("aresample=48000")
        filters.extend(_atempo_chain(speed / pitch))
    elif abs(speed - 1.0) > 0.01:
        filters.extend(_atempo_chain(speed))

    if abs(bass) > 0.1:
        filters.append(f"equalizer=f=75:width_type=h:width=60:g={bass:.1f}")
    if abs(treble) > 0.1:
        filters.append(f"equalizer=f=8000:width_type=h:width=2500:g={treble:.1f}")

    eq_bands = normalize_eq_bands(profile.eq_bands)
    for freq, gain in zip(EQ_BAND_FREQUENCIES, eq_bands, strict=True):
        if abs(gain) > 0.1:
            width = max(24, int(freq * 0.7))
            filters.append(f"equalizer=f={freq}:width_type=h:width={width}:g={gain:.1f}")

    if profile.vocal_boost:
        filters.append("equalizer=f=300:width_type=h:width=200:g=-2.0")
        filters.append("equalizer=f=2800:width_type=h:width=1600:g=4.5")

    if profile.mono:
        filters.append("pan=mono|c0=0.5*c0+0.5*c1")
    elif abs(stereo_width - 1.0) > 0.05:
        filters.append(f"extrastereo=m={stereo_width:.2f}")

    if profile.echo:
        filters.append("aecho=0.8:0.75:260:0.35")
    elif reverb > 0.02:
        decay = round(0.15 + reverb * 0.45, 2)
        filters.append(f"aecho=0.8:0.88:45|90:{decay}|{decay * 0.7:.2f}")

    if profile.compressor:
        filters.append("acompressor=threshold=-18dB:ratio=3:attack=10:release=120:makeup=2")

    safe_fade = _finite_float(fade_in_seconds, 0.0)
    if safe_fade > 0.05:
        clamped_fade = max(0.1, min(5.0, safe_fade))
        filters.append(f"afade=t=in:st=0:d={clamped_fade:.2f}")

    if profile.loudnorm or profile.key == "loudnorm":
        filters.append("loudnorm=I=-16:TP=-1.5:LRA=11")
    elif not profile.compressor:
        max_eq = max(eq_bands) if eq_bands else 0.0
        vocal_gain = 4.5 if profile.vocal_boost else 0.0
        combined_peak = max(bass, 0.0) + max(max_eq, 0.0)
        combined_high = max(treble, 0.0) + max(max_eq, 0.0)
        combined_vocal = vocal_gain + max(max_eq, 0.0)
        has_heavy_boost = (
            profile.key in {"bassboost", "bassboost_high", "party", "treble"}
            or bass >= 5.0
            or treble >= 5.0
            or max_eq >= 5.0
            or combined_peak >= 5.0
            or combined_high >= 5.0
            or combined_vocal >= 5.0
        )
        if has_heavy_boost:
            filters.append("alimiter=limit=0.95:attack=5:release=50:level=disabled")

    if not filters:
        return None
    return validate_filtergraph_string(",".join(filters))
