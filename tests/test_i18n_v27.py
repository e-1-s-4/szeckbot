"""Offline unit tests for v2.7.0 JSON-backed 8-locale i18n loader and validator."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from szeckbot.i18n import (
    LOCALE_META,
    SUPPORTED_LOCALES,
    resolve_locale,
    translate,
    unreviewed_locales,
)


def test_eight_locales_loaded_and_review_flags() -> None:
    assert SUPPORTED_LOCALES == ("en", "de", "es", "fr", "pt-BR", "tr", "ja", "ru")
    assert LOCALE_META["en"]["reviewed"] is True
    pending = set(unreviewed_locales())
    assert pending == {"de", "es", "fr", "pt-BR", "tr", "ja", "ru"}


def test_fallback_to_english_on_missing_key() -> None:
    assert translate("nonexistent_key_xyz", locale="ja") == "nonexistent_key_xyz"
    assert resolve_locale("tr-TR") == "tr"
    assert resolve_locale("ja_JP") == "ja"
    assert resolve_locale("ru-RU") == "ru"


def test_validate_i18n_script_passes() -> None:
    script = Path(__file__).resolve().parent.parent / "scripts" / "validate_i18n.py"
    proc = subprocess.run(  # noqa: S603
        [sys.executable, str(script)], capture_output=True, text=True, check=False
    )
    assert proc.returncode == 0, proc.stderr or proc.stdout
