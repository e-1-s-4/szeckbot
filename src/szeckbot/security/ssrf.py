"""SSRF validation, safe HTTP fetching with redirect verification, and input sanitization."""

from __future__ import annotations

import asyncio
import ipaddress
import socket
from collections.abc import Awaitable, Callable
from typing import Any
from urllib.parse import urljoin, urlparse

import aiohttp

_CGNAT_NETWORK = ipaddress.ip_network("100.64.0.0/10")
_BLOCKED_HOSTNAMES = {"localhost", "localhost.localdomain", "metadata.google.internal"}
_BLOCKED_SUFFIXES = (".localhost", ".local", ".internal", ".arpa")

ResolverFn = Callable[[str, int], Awaitable[list[str]]]


class SSRFError(ValueError):
    """Raised when a URL fails scheme, host, or resolved IP safety checks."""


def sanitize_input_text(value: str, *, max_length: int = 512) -> str:
    """Strip control characters and enforce maximum length on user input."""
    cleaned = "".join(ch for ch in value if ord(ch) >= 32 and ch != "\x7f").strip()
    if len(cleaned) > max_length:
        cleaned = cleaned[:max_length].strip()
    return cleaned


def sanitize_header_value(value: str, *, max_length: int = 512) -> str:
    """Strip control chars, quotes, and backslashes from HTTP header strings."""
    cleaned = sanitize_input_text(value, max_length=max_length)
    for ch in ('"', "'", "\\", ";"):
        cleaned = cleaned.replace(ch, "")
    return cleaned.strip()


def validate_thumbnail_url(url: str | None) -> str | None:
    """Validate that an external thumbnail URL uses public http/https syntax."""
    if not url:
        return None
    try:
        cleaned, hostname, _ = _validate_url_syntax(url)
        host_bare = hostname.split("%", 1)[0]
        try:
            ipaddress.ip_address(host_bare)
        except ValueError:
            try:
                packed = socket.inet_aton(host_bare)
            except OSError:
                return cleaned
            canonical = socket.inet_ntoa(packed)
            return None if is_disallowed_ip(canonical) else cleaned
        if is_disallowed_ip(hostname):
            return None
        return cleaned
    except SSRFError:
        return None


def is_disallowed_ip(raw_ip: str) -> bool:
    """Return True if an IP address belongs to loopback, private, link-local, or reserved space."""
    # Strip IPv6 zone index if present (e.g. fe80::1%eth0)
    host_ip = raw_ip.split("%", 1)[0]
    try:
        addr = ipaddress.ip_address(host_ip)
    except ValueError:
        return True

    if isinstance(addr, ipaddress.IPv6Address):
        if addr.ipv4_mapped is not None:
            addr = addr.ipv4_mapped
        elif addr.sixtofour is not None and is_disallowed_ip(str(addr.sixtofour)):
            return True
        elif addr.teredo is not None:
            server_ip, client_ip = addr.teredo
            if is_disallowed_ip(str(server_ip)) or is_disallowed_ip(str(client_ip)):
                return True

    if (
        addr.is_private
        or addr.is_loopback
        or addr.is_link_local
        or addr.is_multicast
        or addr.is_reserved
        or addr.is_unspecified
    ):
        return True

    return isinstance(addr, ipaddress.IPv4Address) and addr in _CGNAT_NETWORK


def _validate_url_syntax(
    url: str, *, allowed_hosts: set[str] | None = None
) -> tuple[str, str, int]:
    cleaned = sanitize_input_text(url, max_length=2048)
    if not cleaned:
        raise SSRFError("URL must not be empty.")
    if cleaned.startswith("-"):
        raise SSRFError("URL must not start with '-'.")

    parsed = urlparse(cleaned)
    scheme = parsed.scheme.lower()
    if scheme not in {"http", "https"}:
        raise SSRFError(f"Unsupported URL scheme {scheme!r}; only http and https are allowed.")
    if parsed.username or parsed.password:
        raise SSRFError("URLs containing embedded credentials are not allowed.")

    hostname = (parsed.hostname or "").strip().lower().rstrip(".")
    if not hostname:
        raise SSRFError("URL must contain a valid hostname.")
    if hostname in _BLOCKED_HOSTNAMES or any(hostname.endswith(sfx) for sfx in _BLOCKED_SUFFIXES):
        raise SSRFError(f"Blocked internal or local hostname: {hostname!r}")

    if allowed_hosts is not None and not _host_matches_allowlist(hostname, allowed_hosts):
        raise SSRFError(f"Host {hostname!r} is not in the allowed host list.")

    try:
        port = parsed.port or (443 if scheme == "https" else 80)
    except ValueError as exc:
        raise SSRFError("URL contains an invalid port.") from exc

    return cleaned, hostname, port


def _host_matches_allowlist(hostname: str, allowed_hosts: set[str]) -> bool:
    for allowed in allowed_hosts:
        normalized = allowed.lower().strip(".")
        if hostname == normalized or hostname.endswith(f".{normalized}"):
            return True
    return False


def _check_literal_ip_or_raise(hostname: str) -> bool:
    """If hostname is an IP literal, validate it and return True; else return False."""
    host_bare = hostname.split("%", 1)[0]
    try:
        ipaddress.ip_address(host_bare)
        canonical = hostname
    except ValueError:
        try:
            packed = socket.inet_aton(host_bare)
        except OSError:
            return False
        canonical = socket.inet_ntoa(packed)
    if is_disallowed_ip(canonical):
        raise SSRFError(f"Blocked private or non-routable IP address: {hostname}")
    return True


def validate_http_url(url: str, *, allowed_hosts: set[str] | None = None) -> str:
    """Synchronously validate URL syntax, host policy, and DNS-resolved IPs."""
    cleaned, hostname, port = _validate_url_syntax(url, allowed_hosts=allowed_hosts)
    if _check_literal_ip_or_raise(hostname):
        return cleaned

    try:
        infos = socket.getaddrinfo(hostname, port, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise SSRFError(f"Could not resolve hostname {hostname!r}.") from exc

    ips = [str(info[4][0]) for info in infos if info[4]]
    if not ips:
        raise SSRFError(f"Hostname {hostname!r} resolved to no addresses.")
    for ip_str in ips:
        if is_disallowed_ip(ip_str):
            raise SSRFError(f"Hostname {hostname!r} resolved to disallowed IP {ip_str}.")
    return cleaned


async def _default_async_resolver(hostname: str, port: int) -> list[str]:
    loop = asyncio.get_running_loop()
    infos = await loop.getaddrinfo(hostname, port, type=socket.SOCK_STREAM)
    return [str(info[4][0]) for info in infos if info[4]]


async def validate_http_url_async(
    url: str,
    *,
    allowed_hosts: set[str] | None = None,
    resolver: ResolverFn | None = None,
) -> str:
    """Asynchronously validate URL syntax, host policy, and DNS-resolved IPs."""
    cleaned, hostname, port = _validate_url_syntax(url, allowed_hosts=allowed_hosts)
    if _check_literal_ip_or_raise(hostname):
        return cleaned

    resolve_fn = resolver or _default_async_resolver
    try:
        ips = await resolve_fn(hostname, port)
    except OSError as exc:
        raise SSRFError(f"Could not resolve hostname {hostname!r}.") from exc

    if not ips:
        raise SSRFError(f"Hostname {hostname!r} resolved to no addresses.")
    for ip_str in ips:
        if is_disallowed_ip(ip_str):
            raise SSRFError(f"Hostname {hostname!r} resolved to disallowed IP {ip_str}.")
    return cleaned


def _verify_response_peer_ip(resp: Any) -> None:
    """Verify the actual connected socket peer IP is not disallowed (DNS-rebinding guard)."""
    conn = getattr(resp, "connection", None)
    transport = getattr(conn, "transport", None) if conn is not None else None
    if transport is None or not hasattr(transport, "get_extra_info"):
        return
    peername = transport.get_extra_info("peername")
    if isinstance(peername, tuple) and peername:
        peer_ip = str(peername[0])
        if is_disallowed_ip(peer_ip):
            raise SSRFError(f"Connected peer IP {peer_ip} is disallowed.")


class SafeIPResolver(aiohttp.abc.AbstractResolver):
    """aiohttp resolver that filters out private/reserved IPs before sockets connect."""

    def __init__(self, *, allowed_hosts: set[str] | None = None) -> None:
        self._allowed_hosts = allowed_hosts

    async def resolve(
        self,
        host: str,
        port: int = 0,
        family: socket.AddressFamily = socket.AF_UNSPEC,
    ) -> list[aiohttp.abc.ResolveResult]:
        hostname = host.strip().lower().rstrip(".")
        if not hostname:
            raise SSRFError("URL must contain a valid hostname.")
        if hostname in _BLOCKED_HOSTNAMES or any(
            hostname.endswith(sfx) for sfx in _BLOCKED_SUFFIXES
        ):
            raise SSRFError(f"Blocked internal or local hostname: {hostname!r}")
        if self._allowed_hosts is not None and not _host_matches_allowlist(
            hostname, self._allowed_hosts
        ):
            raise SSRFError(f"Host {hostname!r} is not in the allowed host list.")

        try:
            addr = ipaddress.ip_address(hostname.split("%", 1)[0])
        except ValueError:
            loop = asyncio.get_running_loop()
            infos = await loop.getaddrinfo(hostname, port, family=family, type=socket.SOCK_STREAM)
            results: list[aiohttp.abc.ResolveResult] = []
            for fam, _typ, proto, _canon, sockaddr in infos:
                ip_str = str(sockaddr[0])
                if is_disallowed_ip(ip_str):
                    raise SSRFError(
                        f"Hostname {hostname!r} resolved to disallowed IP {ip_str}."
                    ) from None
                results.append(
                    {
                        "hostname": host,
                        "host": ip_str,
                        "port": port,
                        "family": fam,
                        "proto": proto,
                        "flags": socket.AI_NUMERICHOST,
                    }
                )
            if not results:
                raise SSRFError(f"Hostname {hostname!r} resolved to no addresses.") from None
            return results

        if is_disallowed_ip(str(addr)):
            raise SSRFError(f"Blocked private or non-routable IP address: {hostname}")
        fam = socket.AF_INET6 if isinstance(addr, ipaddress.IPv6Address) else socket.AF_INET
        return [
            {
                "hostname": host,
                "host": str(addr),
                "port": port,
                "family": fam,
                "proto": socket.IPPROTO_TCP,
                "flags": socket.AI_NUMERICHOST,
            }
        ]

    async def close(self) -> None:
        return None


def make_safe_http_session(
    *,
    headers: dict[str, str] | None = None,
    allowed_hosts: set[str] | None = None,
    timeout_seconds: float = 20.0,
) -> aiohttp.ClientSession:
    """Create an aiohttp.ClientSession whose DNS resolver rejects private/reserved IPs pre-connect."""
    connector = aiohttp.TCPConnector(
        resolver=SafeIPResolver(allowed_hosts=allowed_hosts),
        ttl_dns_cache=60,
    )
    return aiohttp.ClientSession(
        connector=connector,
        headers=headers,
        timeout=aiohttp.ClientTimeout(total=timeout_seconds),
    )


async def safe_fetch_bytes(
    session: aiohttp.ClientSession,
    url: str,
    *,
    headers: dict[str, str] | None = None,
    timeout_seconds: float = 10.0,
    max_bytes: int = 2 * 1024 * 1024,
    max_redirects: int = 5,
    allowed_hosts: set[str] | None = None,
    resolver: ResolverFn | None = None,
) -> tuple[int, dict[str, str], bytes]:
    """Fetch an HTTP(S) resource while validating initial and redirect URLs against SSRF."""
    current_url = await validate_http_url_async(url, allowed_hosts=allowed_hosts, resolver=resolver)
    timeout = aiohttp.ClientTimeout(total=timeout_seconds)
    req_headers: dict[str, str] | None = dict(headers) if headers is not None else None

    for _ in range(max_redirects + 1):
        async with session.get(
            current_url,
            headers=req_headers,
            timeout=timeout,
            allow_redirects=False,
        ) as resp:
            _verify_response_peer_ip(resp)
            if resp.status in {301, 302, 303, 307, 308}:
                location = resp.headers.get("Location")
                if not location:
                    raise SSRFError("Redirect response missing Location header.")
                prev_parsed = urlparse(current_url)
                next_url = urljoin(current_url, location)
                current_url = await validate_http_url_async(
                    next_url, allowed_hosts=allowed_hosts, resolver=resolver
                )
                next_parsed = urlparse(current_url)
                if req_headers and (
                    prev_parsed.scheme.lower() != next_parsed.scheme.lower()
                    or (prev_parsed.hostname or "").lower() != (next_parsed.hostname or "").lower()
                    or prev_parsed.port != next_parsed.port
                ):
                    req_headers = {
                        k: v
                        for k, v in req_headers.items()
                        if k.lower()
                        not in {
                            "authorization",
                            "proxy-authorization",
                            "cookie",
                            "x-api-key",
                            "x-csrf-token",
                            "x-szeckbot-proxy-token",
                        }
                    }
                continue

            raw_cl = resp.headers.get("Content-Length")
            if raw_cl:
                try:
                    cl_val = int(raw_cl)
                except (TypeError, ValueError):
                    cl_val = -1
                if cl_val > max_bytes:
                    raise ValueError(f"Response exceeded {max_bytes} bytes limit.")

            chunks: list[bytes] = []
            total = 0
            async for chunk in resp.content.iter_chunked(16384):
                total += len(chunk)
                if total > max_bytes:
                    raise ValueError(f"Response exceeded {max_bytes} bytes limit.")
                chunks.append(chunk)
            resp_headers = {k: v for k, v in resp.headers.items()}
            return resp.status, resp_headers, b"".join(chunks)

    raise SSRFError(f"Exceeded maximum redirects ({max_redirects}).")


async def safe_fetch_json(
    session: aiohttp.ClientSession,
    url: str,
    *,
    headers: dict[str, str] | None = None,
    timeout_seconds: float = 10.0,
    max_bytes: int = 2 * 1024 * 1024,
    max_redirects: int = 5,
    allowed_hosts: set[str] | None = None,
    resolver: ResolverFn | None = None,
) -> tuple[int, Any]:
    """Fetch and parse JSON safely with SSRF and redirect validation."""
    import json

    status, _, body = await safe_fetch_bytes(
        session,
        url,
        headers=headers,
        timeout_seconds=timeout_seconds,
        max_bytes=max_bytes,
        max_redirects=max_redirects,
        allowed_hosts=allowed_hosts,
        resolver=resolver,
    )
    if not body:
        return status, None
    return status, json.loads(body.decode("utf-8"))


_CLOUD_METADATA_HOSTNAMES = frozenset(
    {
        "metadata.google.internal",
        "metadata.goog",
        "instance-data.ec2.internal",
    }
)
_CLOUD_METADATA_IPS = frozenset(
    {
        ipaddress.ip_address("169.254.169.254"),
        ipaddress.ip_address("169.254.170.2"),
        ipaddress.ip_address("100.100.100.200"),
        ipaddress.ip_address("fd00:ec2::254"),
    }
)


def _is_cloud_metadata_ip(raw_ip: str) -> bool:
    host_ip = raw_ip.split("%", 1)[0]
    try:
        addr = ipaddress.ip_address(host_ip)
    except ValueError:
        return True
    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped is not None:
        addr = addr.ipv4_mapped
    return addr in _CLOUD_METADATA_IPS or addr.is_link_local or addr.is_unspecified


def _normalize_exact_allowlist(hosts: tuple[str, ...] | set[str] | list[str]) -> frozenset[str]:
    return frozenset(
        h.strip().lower().strip("[]").rstrip(".") for h in hosts if isinstance(h, str) and h.strip()
    )


def _is_exact_lan_host(hostname: str, allowlisted_lan_hosts: frozenset[str]) -> bool:
    normalized = hostname.strip().lower().strip("[]").rstrip(".")
    return bool(normalized and normalized in allowlisted_lan_hosts)


def _validate_media_server_syntax(
    url: str, *, allowlisted_lan_hosts: frozenset[str]
) -> tuple[str, str, int, bool]:
    cleaned = sanitize_input_text(url, max_length=2048)
    if not cleaned:
        raise SSRFError("Media server URL must not be empty.")
    if cleaned.startswith("-"):
        raise SSRFError("Media server URL must not start with '-'.")

    parsed = urlparse(cleaned)
    scheme = parsed.scheme.lower()
    if scheme not in {"http", "https"}:
        raise SSRFError(f"Unsupported URL scheme {scheme!r}; only http and https are allowed.")
    if parsed.username or parsed.password:
        raise SSRFError("URLs containing embedded credentials are not allowed.")

    hostname = (parsed.hostname or "").strip().lower().strip("[]").rstrip(".")
    if not hostname:
        raise SSRFError("Media server URL must contain a valid hostname.")
    if hostname in _CLOUD_METADATA_HOSTNAMES:
        raise SSRFError(f"Blocked cloud metadata hostname: {hostname!r}")

    is_lan_allowed = _is_exact_lan_host(hostname, allowlisted_lan_hosts)
    if not is_lan_allowed and (
        hostname in _BLOCKED_HOSTNAMES or any(hostname.endswith(sfx) for sfx in _BLOCKED_SUFFIXES)
    ):
        raise SSRFError(
            f"Blocked internal hostname {hostname!r}; add exact host to SZECKBOT_ALLOWLISTED_LAN_HOSTS to allow LAN access."
        )

    try:
        port = parsed.port or (443 if scheme == "https" else 80)
    except ValueError as exc:
        raise SSRFError("Media server URL contains an invalid port.") from exc
    return cleaned, hostname, port, is_lan_allowed


async def validate_media_server_url_async(
    url: str,
    *,
    allowlisted_lan_hosts: tuple[str, ...] | set[str] | list[str] = (),
    resolver: ResolverFn | None = None,
) -> str:
    """Validate a personal media server URL (Navidrome/Subsonic/Jellyfin).

    Global SSRF protections remain intact. Private/LAN/loopback addresses are permitted
    *only* when the exact hostname or IP literal appears in ``allowlisted_lan_hosts``.
    Cloud metadata endpoints and link-local addresses are always blocked.
    """
    allowlist = _normalize_exact_allowlist(allowlisted_lan_hosts)
    cleaned, hostname, port, is_lan_allowed = _validate_media_server_syntax(
        url, allowlisted_lan_hosts=allowlist
    )

    host_bare = hostname.split("%", 1)[0]
    literal_ip: str | None = None
    try:
        literal_ip = str(ipaddress.ip_address(host_bare))
    except ValueError:
        try:
            packed = socket.inet_aton(host_bare)
        except OSError:
            literal_ip = None
        else:
            literal_ip = socket.inet_ntoa(packed)

    if literal_ip is not None:
        if _is_cloud_metadata_ip(literal_ip):
            raise SSRFError(f"Blocked metadata or link-local IP address: {hostname}")
        if not is_lan_allowed and is_disallowed_ip(literal_ip):
            raise SSRFError(
                f"Blocked private IP {hostname}; add exact host to SZECKBOT_ALLOWLISTED_LAN_HOSTS to allow LAN access."
            )
        return cleaned

    resolve_fn = resolver or _default_async_resolver
    try:
        ips = await resolve_fn(hostname, port)
    except OSError as exc:
        raise SSRFError(f"Could not resolve media server hostname {hostname!r}.") from exc

    if not ips:
        raise SSRFError(f"Media server hostname {hostname!r} resolved to no addresses.")
    for ip_str in ips:
        if _is_cloud_metadata_ip(ip_str):
            raise SSRFError(
                f"Media server hostname {hostname!r} resolved to blocked metadata IP {ip_str}."
            )
        if not is_lan_allowed and is_disallowed_ip(ip_str):
            raise SSRFError(
                f"Media server hostname {hostname!r} resolved to private IP {ip_str}; "
                "add exact host to SZECKBOT_ALLOWLISTED_LAN_HOSTS to allow LAN access."
            )
    return cleaned


class MediaServerIPResolver(aiohttp.abc.AbstractResolver):
    """aiohttp resolver permitting private IPs only for exact allowlisted LAN hosts."""

    def __init__(
        self, *, allowlisted_lan_hosts: tuple[str, ...] | set[str] | list[str] = ()
    ) -> None:
        self._allowlist = _normalize_exact_allowlist(allowlisted_lan_hosts)

    async def resolve(
        self,
        host: str,
        port: int = 0,
        family: socket.AddressFamily = socket.AF_UNSPEC,
    ) -> list[aiohttp.abc.ResolveResult]:
        hostname = host.strip().lower().strip("[]").rstrip(".")
        if not hostname:
            raise SSRFError("URL must contain a valid hostname.")
        if hostname in _CLOUD_METADATA_HOSTNAMES:
            raise SSRFError(f"Blocked cloud metadata hostname: {hostname!r}")
        is_lan_allowed = _is_exact_lan_host(hostname, self._allowlist)
        if not is_lan_allowed and (
            hostname in _BLOCKED_HOSTNAMES
            or any(hostname.endswith(sfx) for sfx in _BLOCKED_SUFFIXES)
        ):
            raise SSRFError(f"Blocked internal or local hostname: {hostname!r}")

        try:
            addr = ipaddress.ip_address(hostname.split("%", 1)[0])
        except ValueError:
            loop = asyncio.get_running_loop()
            infos = await loop.getaddrinfo(hostname, port, family=family, type=socket.SOCK_STREAM)
            results: list[aiohttp.abc.ResolveResult] = []
            for fam, _typ, proto, _canon, sockaddr in infos:
                ip_str = str(sockaddr[0])
                if _is_cloud_metadata_ip(ip_str):
                    raise SSRFError(
                        f"Hostname {hostname!r} resolved to blocked metadata IP {ip_str}."
                    ) from None
                if not is_lan_allowed and is_disallowed_ip(ip_str):
                    raise SSRFError(
                        f"Hostname {hostname!r} resolved to disallowed IP {ip_str}."
                    ) from None
                results.append(
                    {
                        "hostname": host,
                        "host": ip_str,
                        "port": port,
                        "family": fam,
                        "proto": proto,
                        "flags": socket.AI_NUMERICHOST,
                    }
                )
            if not results:
                raise SSRFError(f"Hostname {hostname!r} resolved to no addresses.") from None
            return results

        ip_str = str(addr)
        if _is_cloud_metadata_ip(ip_str):
            raise SSRFError(f"Blocked metadata or link-local IP address: {hostname}")
        if not is_lan_allowed and is_disallowed_ip(ip_str):
            raise SSRFError(f"Blocked private or non-routable IP address: {hostname}")
        fam = socket.AF_INET6 if isinstance(addr, ipaddress.IPv6Address) else socket.AF_INET
        return [
            {
                "hostname": host,
                "host": ip_str,
                "port": port,
                "family": fam,
                "proto": socket.IPPROTO_TCP,
                "flags": socket.AI_NUMERICHOST,
            }
        ]

    async def close(self) -> None:
        return None


def make_media_server_session(
    *,
    allowlisted_lan_hosts: tuple[str, ...] | set[str] | list[str] = (),
    headers: dict[str, str] | None = None,
    timeout_seconds: float = 12.0,
) -> aiohttp.ClientSession:
    """Create a short-lived aiohttp session scoped to personal media server requests."""
    connector = aiohttp.TCPConnector(
        resolver=MediaServerIPResolver(allowlisted_lan_hosts=allowlisted_lan_hosts),
        ttl_dns_cache=60,
    )
    return aiohttp.ClientSession(
        connector=connector,
        headers=headers,
        timeout=aiohttp.ClientTimeout(total=timeout_seconds),
    )


async def media_server_fetch_json(
    session: aiohttp.ClientSession,
    url: str,
    *,
    headers: dict[str, str] | None = None,
    timeout_seconds: float = 10.0,
    max_bytes: int = 2 * 1024 * 1024,
    max_redirects: int = 3,
    allowlisted_lan_hosts: tuple[str, ...] | set[str] | list[str] = (),
    resolver: ResolverFn | None = None,
) -> tuple[int, Any]:
    """Fetch JSON from a validated personal media server URL with strict redirect checks."""
    import json

    current_url = await validate_media_server_url_async(
        url, allowlisted_lan_hosts=allowlisted_lan_hosts, resolver=resolver
    )
    timeout = aiohttp.ClientTimeout(total=timeout_seconds)
    req_headers: dict[str, str] | None = dict(headers) if headers is not None else None

    for _ in range(max_redirects + 1):
        async with session.get(
            current_url,
            headers=req_headers,
            timeout=timeout,
            allow_redirects=False,
        ) as resp:
            if resp.status in {301, 302, 303, 307, 308}:
                location = resp.headers.get("Location")
                if not location:
                    raise SSRFError("Redirect response missing Location header.")
                prev_parsed = urlparse(current_url)
                next_url = urljoin(current_url, location)
                current_url = await validate_media_server_url_async(
                    next_url, allowlisted_lan_hosts=allowlisted_lan_hosts, resolver=resolver
                )
                next_parsed = urlparse(current_url)
                if req_headers and (
                    prev_parsed.scheme.lower() != next_parsed.scheme.lower()
                    or (prev_parsed.hostname or "").lower() != (next_parsed.hostname or "").lower()
                    or prev_parsed.port != next_parsed.port
                ):
                    req_headers = {
                        k: v
                        for k, v in req_headers.items()
                        if k.lower()
                        not in {
                            "authorization",
                            "proxy-authorization",
                            "cookie",
                            "x-api-key",
                            "x-emby-token",
                            "x-mediabrowser-token",
                        }
                    }
                continue

            raw_cl = resp.headers.get("Content-Length")
            if raw_cl:
                try:
                    cl_val = int(raw_cl)
                except (TypeError, ValueError):
                    cl_val = -1
                if cl_val > max_bytes:
                    raise ValueError(f"Response exceeded {max_bytes} bytes limit.")

            chunks: list[bytes] = []
            total = 0
            async for chunk in resp.content.iter_chunked(16384):
                total += len(chunk)
                if total > max_bytes:
                    raise ValueError(f"Response exceeded {max_bytes} bytes limit.")
                chunks.append(chunk)
            body = b"".join(chunks)
            if not body:
                return resp.status, None
            return resp.status, json.loads(body.decode("utf-8"))

    raise SSRFError(f"Exceeded maximum redirects ({max_redirects}).")
