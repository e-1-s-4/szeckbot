"""FFmpeg audio filter presets and seek/pause-safe filtergraph builder."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class FilterProfile:
    key: str = "off"
    speed: float = 1.0
    pitch: float = 1.0
    bass: float = 0.0
    treble: float = 0.0
    loudnorm: bool = False
    label: str = "Off"

    @property
    def is_active(self) -> bool:
        return (
            self.key != "off"
            or abs(self.speed - 1.0) > 0.01
            or abs(self.pitch - 1.0) > 0.01
            or abs(self.bass) > 0.1
            or abs(self.treble) > 0.1
            or self.loudnorm
        )

    @property
    def effective_speed(self) -> float:
        base_rate = 1.0
        if self.key == "nightcore":
            base_rate = 1.25
        elif self.key == "vaporwave":
            base_rate = 0.80
        elif self.key == "slowed_reverb":
            base_rate = 0.85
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
        )


FILTER_PRESETS: dict[str, FilterProfile] = {
    "off": FilterProfile(key="off", label="Off"),
    "bassboost": FilterProfile(key="bassboost", label="Bass Boost"),
    "nightcore": FilterProfile(key="nightcore", label="Nightcore"),
    "vaporwave": FilterProfile(key="vaporwave", label="Vaporwave"),
    "8d": FilterProfile(key="8d", label="8D Audio"),
    "karaoke": FilterProfile(key="karaoke", label="Karaoke"),
    "treble": FilterProfile(key="treble", label="Treble Boost"),
    "soft": FilterProfile(key="soft", label="Soft / Warm"),
    "slowed_reverb": FilterProfile(key="slowed_reverb", label="Slowed + Reverb"),
    "loudnorm": FilterProfile(key="loudnorm", loudnorm=True, label="Loudness Norm"),
}


def clamp_filter_values(
    *,
    speed: float = 1.0,
    pitch: float = 1.0,
    bass: float = 0.0,
    treble: float = 0.0,
) -> tuple[float, float, float, float]:
    return (
        max(0.5, min(2.0, float(speed))),
        max(0.5, min(2.0, float(pitch))),
        max(-12.0, min(15.0, float(bass))),
        max(-12.0, min(15.0, float(treble))),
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


def build_ffmpeg_filtergraph(profile: FilterProfile) -> str | None:
    """Build a deterministic FFmpeg -af filtergraph string for a FilterProfile."""
    filters: list[str] = []

    preset_filters: dict[str, list[str]] = {
        "off": [],
        "bassboost": [
            "equalizer=f=60:width_type=h:width=50:g=9",
            "equalizer=f=120:width_type=h:width=80:g=5",
        ],
        "nightcore": ["asetrate=48000*1.25", "aresample=48000"],
        "vaporwave": ["asetrate=48000*0.80", "aresample=48000"],
        "8d": ["apulsator=hz=0.125"],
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
        "loudnorm": [],
    }

    filters.extend(preset_filters.get(profile.key, []))

    speed, pitch, bass, treble = clamp_filter_values(
        speed=profile.speed,
        pitch=profile.pitch,
        bass=profile.bass,
        treble=profile.treble,
    )

    if abs(pitch - 1.0) > 0.01:
        filters.append(f"asetrate=48000*{pitch:.4f}")
        filters.append("aresample=48000")
        # Compensate tempo when only pitch was requested unless speed also changed
        filters.extend(_atempo_chain(speed / pitch))
    elif abs(speed - 1.0) > 0.01:
        filters.extend(_atempo_chain(speed))

    if abs(bass) > 0.1:
        filters.append(f"equalizer=f=75:width_type=h:width=60:g={bass:.1f}")
    if abs(treble) > 0.1:
        filters.append(f"equalizer=f=8000:width_type=h:width=2500:g={treble:.1f}")

    if profile.loudnorm or profile.key == "loudnorm":
        filters.append("loudnorm=I=-16:TP=-1.5:LRA=11")

    return ",".join(filters) if filters else None
