"""Offline unit tests for v2.7.0 playlist JSON/TXT import/export helpers."""

from __future__ import annotations

import json

import pytest

from szeckbot.playlists_io import format_playlist_export_text, parse_playlist_import_payload


def test_parse_lossless_json_export() -> None:
    raw = json.dumps(
        {
            "name": "Late Night",
            "items": [
                {
                    "title": "Track One",
                    "artist": "Artist A",
                    "url": "https://example.com/1",
                    "duration": 215,
                    "provider": "direct",
                },
                {
                    "title": "Bad Scheme",
                    "url": "file:///etc/passwd",
                },
            ],
        }
    ).encode("utf-8")
    name, items = parse_playlist_import_payload(raw, max_items=10)
    assert name == "Late Night"
    assert len(items) == 1
    assert items[0]["title"] == "Track One"
    assert items[0]["duration"] == 215


def test_parse_plain_text_url_list_and_format_export() -> None:
    raw = b"# comment\n\nhttps://example.com/a\nftp://invalid.example/b\nhttps://example.com/c\n"
    name, items = parse_playlist_import_payload(raw, max_items=10)
    assert name is None
    assert [i["url"] for i in items] == ["https://example.com/a", "https://example.com/c"]
    exported = format_playlist_export_text(items)
    assert exported == "https://example.com/a\nhttps://example.com/c\n"


def test_parse_invalid_payload_raises() -> None:
    with pytest.raises(ValueError):
        parse_playlist_import_payload(b"   ")
    with pytest.raises(ValueError):
        parse_playlist_import_payload(b"{not valid json")
    with pytest.raises(ValueError):
        parse_playlist_import_payload(b"just words no urls")
