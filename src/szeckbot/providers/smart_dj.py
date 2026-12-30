"""Natural-language Smart DJ prompt parser with optional off-by-default LLM enhancer."""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass

import aiohttp

from szeckbot.audio.filters import FILTER_PRESETS
from szeckbot.security.ssrf import (
    SSRFError,
    _verify_response_peer_ip,
    sanitize_input_text,
    validate_http_url_async,
)

logger = logging.getLogger(__name__)

_ERA_RE = re.compile(r"\b((?:19[5-9]0|20[0-2]0)s|[5-9]0s|00s)\b", re.IGNORECASE)

_MOOD_PRESETS: tuple[tuple[tuple[str, ...], str, str, str], ...] = (
    (
        (
            "lofi",
            "lo-fi",
            "study",
            "homework",
            "coding",
            "focus",
            "rain",
            "chill",
            "relaxing",
            "relax",
        ),
        "lofi",
        "Focus / Lo-Fi",
        "chill",
    ),
    (
        ("workout", "gym", "hype", "running", "cardio", "pump", "beast"),
        "bassboost",
        "High-Energy Workout",
        "high",
    ),
    (
        ("party", "dance", "turn up", "festival", "pregame", "house party"),
        "party",
        "Party / Dance",
        "high",
    ),
    (
        ("nightcore", "anime", "speed up", "sped up", "hyperpop"),
        "nightcore",
        "Fast / Nightcore",
        "high",
    ),
    (
        (
            "vaporwave",
            "retrowave",
            "synthwave",
            "80s synth",
            "aesthetic",
            "nostalgia",
            "night drive",
        ),
        "vaporwave",
        "Synth / Vaporwave",
        "medium",
    ),
    (
        ("slowed", "reverb", "sad", "heartbreak", "late night", "midnight", "melancholy"),
        "slowed_reverb",
        "Late-Night Slowed",
        "low",
    ),
    (
        ("hip-hop", "hip hop", "rap", "trap", "boom bap", "drill"),
        "bassboost",
        "Hip-Hop & Rap",
        "high",
    ),
    (
        ("rock", "metal", "punk", "grunge", "alt rock", "guitar"),
        "rock",
        "Rock / Guitar",
        "high",
    ),
    (
        ("classical", "symphony", "baroque", "strings", "cello", "violin", "opera"),
        "classical",
        "Classical",
        "low",
    ),
    (
        ("club", "edm", "electronic", "house", "techno", "rave", "dubstep", "dnb"),
        "electronic",
        "Electronic / Club",
        "high",
    ),
    (
        ("acoustic", "folk", "unplugged", "indie", "coffeehouse", "jazz", "sleep", "ambient"),
        "soft",
        "Warm / Acoustic",
        "low",
    ),
    (
        ("vocal", "ballad", "singer", "piano", "karaoke", "acapella"),
        "vocal_boost",
        "Vocal Spotlight",
        "medium",
    ),
    (
        ("cinematic", "orchestra", "epic", "soundtrack", "spatial", "8d"),
        "wide",
        "Wide Cinematic",
        "medium",
    ),
)


def _keyword_matches(text: str, keyword: str) -> bool:
    escaped = re.escape(keyword)
    return re.search(rf"(?<![a-z0-9]){escaped}(?![a-z0-9])", text) is not None


_FILLER_WORDS = frozenset(
    {
        "play",
        "queue",
        "some",
        "music",
        "songs",
        "tracks",
        "vibes",
        "vibe",
        "please",
        "something",
        "make",
        "me",
        "a",
        "an",
        "the",
        "for",
        "with",
        "and",
        "like",
        "that",
        "mood",
    }
)


@dataclass(frozen=True, slots=True)
class SmartDJPlan:
    prompt: str
    search_queries: tuple[str, ...]
    suggested_filter: str
    mood_label: str
    energy_level: str
    era_hint: str | None = None
    used_llm: bool = False


def _normalize_era(raw: str) -> str:
    lowered = raw.lower()
    if len(lowered) == 3 and lowered[0] in {"5", "6", "7", "8", "9"}:
        return f"19{lowered}"
    if lowered == "00s":
        return "2000s"
    return lowered


def plan_smart_dj_deterministic(
    prompt: str,
    *,
    energy_override: str | None = None,
    era_override: str | None = None,
) -> SmartDJPlan:
    """Parse a natural-language request into structured queries and filter profile offline."""
    clean = sanitize_input_text(prompt, max_length=300)
    norm_energy_override = (
        energy_override.strip().lower()
        if isinstance(energy_override, str)
        and energy_override.strip().lower() in {"low", "medium", "high"}
        else None
    )
    norm_era_override = (
        _normalize_era(era_override.strip())
        if isinstance(era_override, str) and _ERA_RE.fullmatch(era_override.strip())
        else None
    )
    if not clean:
        energy = norm_energy_override or "medium"
        era = norm_era_override
        base_queries = (
            ("chill indie electronic mix", "lofi chill beats", "late night grooves")
            if energy == "low"
            else ("high energy workout mix", "electronic club bangers", "upbeat pop hits")
            if energy == "high"
            else ("chill indie electronic mix", "lofi chill beats", "late night grooves")
        )
        queries = tuple(f"{q} {era}".strip() if era else q for q in base_queries)
        return SmartDJPlan(
            prompt="chill mix",
            search_queries=queries,
            suggested_filter="soft"
            if energy == "low"
            else ("bassboost" if energy == "high" else "off"),
            mood_label="Balanced Mix",
            energy_level=energy,
            era_hint=era,
            used_llm=False,
        )

    lowered = clean.lower()
    era_match = _ERA_RE.search(lowered)
    era_hint = norm_era_override or (_normalize_era(era_match.group(1)) if era_match else None)

    suggested_filter = "off"
    mood_label = "Custom Mix"
    energy_level = "medium"
    for keywords, preset_key, label, energy in _MOOD_PRESETS:
        if any(_keyword_matches(lowered, kw) for kw in keywords):
            suggested_filter = preset_key
            mood_label = label
            energy_level = energy
            break

    if norm_energy_override is not None:
        energy_level = norm_energy_override

    tokens = [
        tok
        for tok in re.findall(r"[a-z0-9'+-]+", lowered)
        if tok not in _FILLER_WORDS and len(tok) > 1
    ]
    core_phrase = " ".join(tokens[:8]) if tokens else clean
    era_suffix = f" {era_hint}" if era_hint and era_hint not in core_phrase else ""

    candidates = [
        f"{core_phrase}{era_suffix} best tracks".strip(),
        f"{core_phrase}{era_suffix} essential mix".strip(),
        f"{core_phrase}{era_suffix} official audio".strip(),
        f"{mood_label.lower()} {core_phrase}".strip(),
    ]
    unique_queries: list[str] = []
    seen: set[str] = set()
    for q in candidates:
        norm = q.lower()
        if norm and norm not in seen:
            seen.add(norm)
            unique_queries.append(q[:140])

    return SmartDJPlan(
        prompt=clean,
        search_queries=tuple(unique_queries[:4]),
        suggested_filter=suggested_filter if suggested_filter in FILTER_PRESETS else "off",
        mood_label=mood_label,
        energy_level=energy_level,
        era_hint=era_hint,
        used_llm=False,
    )


async def plan_smart_dj(
    prompt: str,
    *,
    session: aiohttp.ClientSession | None = None,
    endpoint: str = "",
    api_key: str = "",
    model: str = "",
    energy_override: str | None = None,
    era_override: str | None = None,
) -> SmartDJPlan:
    """Build a Smart DJ plan, optionally enhanced via an OpenAI-compatible JSON endpoint."""
    fallback = plan_smart_dj_deterministic(
        prompt, energy_override=energy_override, era_override=era_override
    )
    clean_endpoint = endpoint.strip()
    if not clean_endpoint or session is None:
        return fallback

    try:
        validated = await validate_http_url_async(clean_endpoint)
    except SSRFError:
        return fallback

    headers = {"Content-Type": "application/json"}
    if api_key.strip():
        headers["Authorization"] = f"Bearer {api_key.strip()}"

    system_prompt = (
        "Convert the music request into strict JSON with keys: "
        '{"queries": ["..."], "suggested_filter": "off|lofi|bassboost|nightcore|vaporwave|slowed_reverb|electronic|soft|vocal_boost|wide", '
        '"mood_label": "...", "energy_level": "low|medium|high"}. '
        "Return JSON only, 3-5 specific song/artist search queries, never include URLs."
    )
    payload = {
        "model": model.strip() or "gpt-4o-mini",
        "temperature": 0.4,
        "max_tokens": 260,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": fallback.prompt},
        ],
    }

    try:
        timeout = aiohttp.ClientTimeout(total=6.0)
        async with session.post(
            validated, json=payload, headers=headers, timeout=timeout, allow_redirects=False
        ) as resp:
            _verify_response_peer_ip(resp)
            if resp.status >= 400:
                return fallback
            max_bytes = 65536
            raw_cl = resp.headers.get("Content-Length")
            if raw_cl:
                try:
                    if int(raw_cl) > max_bytes:
                        return fallback
                except (TypeError, ValueError):
                    pass
            chunks: list[bytes] = []
            total = 0
            async for chunk in resp.content.iter_chunked(8192):
                total += len(chunk)
                if total > max_bytes:
                    return fallback
                chunks.append(chunk)
            raw = json.loads(b"".join(chunks).decode("utf-8", errors="replace"))
        choices = raw.get("choices") if isinstance(raw, dict) else None
        if not isinstance(choices, list) or not choices:
            return fallback
        content = choices[0].get("message", {}).get("content", "")
        parsed = json.loads(content) if isinstance(content, str) else content
        if not isinstance(parsed, dict):
            return fallback

        raw_queries = parsed.get("queries")
        if not isinstance(raw_queries, list):
            return fallback
        queries = tuple(
            sanitize_input_text(str(q), max_length=140)
            for q in raw_queries[:5]
            if isinstance(q, str) and q.strip() and "://" not in q
        )
        if not queries:
            return fallback

        filt = str(parsed.get("suggested_filter") or fallback.suggested_filter).strip().lower()
        if filt not in FILTER_PRESETS:
            filt = fallback.suggested_filter
        mood = sanitize_input_text(
            str(parsed.get("mood_label") or fallback.mood_label), max_length=48
        )
        energy = str(parsed.get("energy_level") or fallback.energy_level).strip().lower()
        if energy not in {"low", "medium", "high"}:
            energy = fallback.energy_level

        return SmartDJPlan(
            prompt=fallback.prompt,
            search_queries=queries,
            suggested_filter=filt,
            mood_label=mood or fallback.mood_label,
            energy_level=energy,
            era_hint=fallback.era_hint,
            used_llm=True,
        )
    except Exception as exc:
        logger.debug("Smart DJ LLM enhancement skipped; using deterministic parser: %s", exc)
        return fallback
