"""Verify GitHub community health files, templates, security policy, and accessibility invariants."""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_github_community_health_files_exist() -> None:
    required = (
        "SECURITY.md",
        "SUPPORT.md",
        "GOVERNANCE.md",
        "ACCESSIBILITY.md",
        "CONTRIBUTING.md",
        "CODE_OF_CONDUCT.md",
        ".github/CODEOWNERS",
        ".github/pull_request_template.md",
        ".github/ISSUE_TEMPLATE/config.yml",
        ".github/ISSUE_TEMPLATE/bug_report.yml",
        ".github/ISSUE_TEMPLATE/feature_request.yml",
        ".github/ISSUE_TEMPLATE/accessibility.yml",
        ".github/ISSUE_TEMPLATE/documentation.yml",
    )
    for rel in required:
        path = ROOT / rel
        assert path.is_file(), f"Missing community health file: {rel}"
        assert path.read_text(encoding="utf-8").strip(), f"Empty community health file: {rel}"


def test_issue_template_config_links_security_and_accessibility() -> None:
    cfg = (ROOT / ".github/ISSUE_TEMPLATE/config.yml").read_text(encoding="utf-8")
    assert "security/advisories/new" in cfg
    assert "SUPPORT.md" in cfg
    assert "ACCESSIBILITY.md" in cfg
    assert "blank_issues_enabled: false" in cfg


def test_readme_links_community_and_accessibility_docs() -> None:
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    for doc in ("SECURITY.md", "SUPPORT.md", "GOVERNANCE.md", "ACCESSIBILITY.md"):
        assert doc in readme, f"README.md does not link {doc}"


def test_frontend_accessibility_landmarks_and_skip_link() -> None:
    layout = (ROOT / "app/layout.tsx").read_text(encoding="utf-8")
    assert 'href="#main-content"' in layout
    assert "Skip to main content" in layout

    page = (ROOT / "app/page.tsx").read_text(encoding="utf-8")
    assert 'id="main-content"' in page

    activity = (ROOT / "components/activity/ActivityApp.tsx").read_text(encoding="utf-8")
    assert 'id="main-content"' in activity
    assert 'aria-hidden="true"' in activity

    css = (ROOT / "app/globals.css").read_text(encoding="utf-8")
    assert "prefers-reduced-motion: reduce" in css
    assert ":focus-visible" in css
