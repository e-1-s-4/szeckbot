"""Shared request parsing and client-IP helpers for the REST API router."""

from __future__ import annotations

import ipaddress
import json
import math
import re
from typing import Any

from aiohttp import web

from szeckbot.web.auth import SESSION_COOKIE_NAME

_TRUSTED_PROXY_NETS = (
    ipaddress.ip_network("127.0.0.0/8"),
    ipaddress.ip_network("10.0.0.0/8"),
    ipaddress.ip_network("172.16.0.0/12"),
    ipaddress.ip_network("192.168.0.0/16"),
    ipaddress.ip_network("::1/128"),
    ipaddress.ip_network("fc00::/7"),
)


def _is_trusted_proxy_ip(raw_ip: str | None) -> bool:
    if not raw_ip:
        return False
    try:
        addr = ipaddress.ip_address(raw_ip.split("%", 1)[0].strip())
    except ValueError:
        return False
    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped is not None:
        addr = addr.ipv4_mapped
    return any(addr in net for net in _TRUSTED_PROXY_NETS)


def _client_ip(request: web.Request) -> str:
    peer = str(request.remote or "").strip()
    if _is_trusted_proxy_ip(peer):
        forwarded_raw = request.headers.get("X-Forwarded-For", "").strip()
        if forwarded_raw:
            hops = [h.strip() for h in forwarded_raw.split(",") if h.strip()]
            for hop in reversed(hops):
                if not _is_trusted_proxy_ip(hop):
                    return hop[:64]
            if hops:
                return hops[0][:64]
    return (peer or "unknown")[:64]


def _extract_token(request: web.Request) -> tuple[str | None, bool]:
    auth_hdr = request.headers.get("Authorization", "")
    if auth_hdr.lower().startswith("bearer "):
        return auth_hdr[7:].strip(), True
    cookie_tok = request.cookies.get(SESSION_COOKIE_NAME)
    return cookie_tok, False


def _parse_int_param(raw: str, name: str) -> int:
    if not raw or not raw.isdigit():
        raise web.HTTPBadRequest(
            text=json.dumps({"error": f"Invalid {name}."}),
            content_type="application/json",
        )
    return int(raw)


def _safe_float(value: Any, name: str, *, default: float | None = None) -> float:
    if value is None and default is not None:
        return default
    if isinstance(value, bool):
        raise web.HTTPBadRequest(
            text=json.dumps({"error": f"Invalid {name}."}),
            content_type="application/json",
        )
    try:
        parsed = float(value)
    except (TypeError, ValueError) as exc:
        raise web.HTTPBadRequest(
            text=json.dumps({"error": f"Invalid {name}."}),
            content_type="application/json",
        ) from exc
    if not math.isfinite(parsed):
        raise web.HTTPBadRequest(
            text=json.dumps({"error": f"{name} must be a finite number."}),
            content_type="application/json",
        )
    return parsed


def _safe_int(value: Any, name: str, *, default: int | None = None) -> int:
    if value is None and default is not None:
        return default
    if isinstance(value, (bool, float)):
        raise web.HTTPBadRequest(
            text=json.dumps({"error": f"Invalid {name}."}),
            content_type="application/json",
        )
    if isinstance(value, str):
        stripped = value.strip()
        if not re.fullmatch(r"-?\d+", stripped):
            raise web.HTTPBadRequest(
                text=json.dumps({"error": f"Invalid {name}."}),
                content_type="application/json",
            )
        return int(stripped)
    try:
        parsed = int(value)
    except (TypeError, ValueError) as exc:
        raise web.HTTPBadRequest(
            text=json.dumps({"error": f"Invalid {name}."}),
            content_type="application/json",
        ) from exc
    return parsed


async def _json_body(request: web.Request) -> dict[str, Any]:
    if not request.can_read_body:
        return {}
    try:
        raw = await request.json()
    except Exception as exc:
        raise web.HTTPBadRequest(
            text=json.dumps({"error": "Invalid JSON body."}),
            content_type="application/json",
        ) from exc
    if not isinstance(raw, dict):
        raise web.HTTPBadRequest(
            text=json.dumps({"error": "JSON body must be an object."}),
            content_type="application/json",
        )
    return raw
