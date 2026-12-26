"""Shared pytest fixtures for offline Szeckbot testing."""

from __future__ import annotations

import ipaddress
import socket
from pathlib import Path
from typing import Any

import pytest

from szeckbot.config import BotConfig
from szeckbot.db import DatabaseManager

_LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "::1", ""})
_STUB_PUBLIC_IPV4 = "93.184.216.34"


def _is_loopback_host(host: Any) -> bool:
    if host is None:
        return True
    if isinstance(host, bytes):
        host = host.decode("ascii", errors="ignore")
    text = str(host).strip().lower()
    if text in _LOOPBACK_HOSTS:
        return True
    try:
        return ipaddress.ip_address(text).is_loopback
    except ValueError:
        return False


@pytest.fixture(autouse=True)
def _block_live_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """Prevent accidental live DNS lookups or outbound sockets during tests."""
    real_getaddrinfo = socket.getaddrinfo
    real_connect = socket.socket.connect
    real_create_connection = socket.create_connection

    def _guarded_getaddrinfo(
        host: Any,
        port: Any,
        family: int = 0,
        type: int = 0,
        proto: int = 0,
        flags: int = 0,
    ) -> Any:
        if _is_loopback_host(host):
            return real_getaddrinfo(host, port, family, type, proto, flags)
        # If host is already a literal IP address, preserve real parsing without DNS.
        if isinstance(host, (str, bytes)):
            host_str = host.decode("ascii", errors="ignore") if isinstance(host, bytes) else host
            try:
                ip = ipaddress.ip_address(host_str)
                af = socket.AF_INET6 if ip.version == 6 else socket.AF_INET
                socktype = type or socket.SOCK_STREAM
                p = int(port) if isinstance(port, (int, str)) and str(port).isdigit() else 0
                return [(af, socktype, proto, "", (str(ip), p))]
            except ValueError:
                pass
        # Deterministic offline stub resolving public hostnames to RFC 2606 example IP.
        socktype = type or socket.SOCK_STREAM
        p = int(port) if isinstance(port, (int, str)) and str(port).isdigit() else 0
        return [(socket.AF_INET, socktype, proto, "", (_STUB_PUBLIC_IPV4, p))]

    def _guarded_connect(self: socket.socket, address: Any) -> Any:
        if isinstance(address, tuple) and address and _is_loopback_host(address[0]):
            return real_connect(self, address)
        if isinstance(address, (str, bytes)):
            return real_connect(self, address)
        raise OSError(f"Outbound network connection blocked in offline test suite: {address!r}")

    def _guarded_create_connection(
        address: tuple[str, int],
        timeout: Any = socket._GLOBAL_DEFAULT_TIMEOUT,  # type: ignore[attr-defined]
        source_address: Any = None,
        all_errors: bool = False,
    ) -> socket.socket:
        host = address[0] if address else ""
        if _is_loopback_host(host):
            return real_create_connection(
                address,
                timeout=timeout,
                source_address=source_address,
                all_errors=all_errors,
            )
        raise OSError(f"Outbound network connection blocked in offline test suite: {address!r}")

    monkeypatch.setattr(socket, "getaddrinfo", _guarded_getaddrinfo)
    monkeypatch.setattr(socket.socket, "connect", _guarded_connect)
    monkeypatch.setattr(socket, "create_connection", _guarded_create_connection)


@pytest.fixture
def bot_config(tmp_path: Path) -> BotConfig:
    return BotConfig(
        discord_token="test-token-not-real-1234567890",
        dev_guild_id=None,
        db_path=tmp_path / "szeckbot_test.db",
        log_level="INFO",
        log_dir=None,
        health_file=tmp_path / "szeckbot.health",
        user_agent="Szeckbot/2.0.0-test (https://github.com/e-1-s-4/szeckbot)",
        sponsorblock_enabled=True,
        api_enabled=False,
    )


@pytest.fixture
async def db_manager(tmp_path: Path) -> DatabaseManager:
    db = DatabaseManager(tmp_path / "test_db.sqlite")
    await db.connect()
    try:
        yield db
    finally:
        await db.close()
