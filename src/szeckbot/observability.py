"""Opt-in, privacy-safe OpenTelemetry wrapper for Szeckbot.

Disabled by default unless ``OTEL_EXPORTER_OTLP_ENDPOINT`` is configured and the
optional ``opentelemetry-*`` packages are installed. Sensitive attributes (tokens,
cookies, authorization headers, and raw user search queries) are stripped before
leaving the process.
"""

from __future__ import annotations

import logging
import os
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

logger = logging.getLogger(__name__)

_BLOCKED_ATTR_SUBSTRINGS = (
    "token",
    "secret",
    "password",
    "cookie",
    "authorization",
    "query",
    "search_term",
    "prompt",
    "api_key",
)


def sanitize_span_attributes(attrs: dict[str, Any] | None) -> dict[str, str | int | float | bool]:
    """Strip sensitive keys so OTEL spans never export tokens or raw search queries."""
    if not attrs:
        return {}
    safe: dict[str, str | int | float | bool] = {}
    for raw_key, raw_val in attrs.items():
        key = str(raw_key)
        lowered = key.lower()
        if any(bad in lowered for bad in _BLOCKED_ATTR_SUBSTRINGS):
            continue
        if isinstance(raw_val, (bool, int, float, str)):
            safe[key] = raw_val
        elif raw_val is not None:
            safe[key] = str(raw_val)[:256]
    return safe


class Telemetry:
    """Lightweight tracer facade that becomes a no-op when OTEL is disabled."""

    def __init__(self, *, service_name: str = "szeckbot") -> None:
        self._endpoint = os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT", "").strip()
        self._tracer: Any = None
        if not self._endpoint:
            return
        try:
            from opentelemetry import trace  # type: ignore[import-not-found]
            from opentelemetry.exporter.otlp.proto.http.trace_exporter import (  # type: ignore[import-not-found]
                OTLPSpanExporter,
            )
            from opentelemetry.sdk.resources import Resource  # type: ignore[import-not-found]
            from opentelemetry.sdk.trace import TracerProvider  # type: ignore[import-not-found]
            from opentelemetry.sdk.trace.export import (  # type: ignore[import-not-found]
                BatchSpanProcessor,
            )

            provider = TracerProvider(resource=Resource.create({"service.name": service_name}))
            provider.add_span_processor(
                BatchSpanProcessor(OTLPSpanExporter(endpoint=self._endpoint))
            )
            trace.set_tracer_provider(provider)
            self._tracer = trace.get_tracer(service_name)
            logger.info("OpenTelemetry tracing enabled (privacy-safe attributes only).")
        except Exception as exc:
            logger.info(
                "OTEL_EXPORTER_OTLP_ENDPOINT is set but optional opentelemetry packages "
                "are unavailable (%s); continuing with tracing disabled.",
                exc,
            )

    @property
    def enabled(self) -> bool:
        return self._tracer is not None

    @contextmanager
    def span(self, name: str, attributes: dict[str, Any] | None = None) -> Iterator[Any]:
        if self._tracer is None:
            yield None
            return
        safe_attrs = sanitize_span_attributes(attributes)
        with self._tracer.start_as_current_span(name) as active:
            for key, val in safe_attrs.items():
                active.set_attribute(key, val)
            yield active
