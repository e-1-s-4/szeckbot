# Contributing to Szeckbot

Thank you for helping improve **Szeckbot**! Contributions of all kinds — bug fixes, documentation updates, translations, tests, and MIT-licensed features — are welcome.

By participating in this project, you agree to abide by our [Code of Conduct](CODE_OF_CONDUCT.md).

---

## Table of Contents

- [Reporting Bugs & Requesting Features](#reporting-bugs--requesting-features)
- [Reporting Security Vulnerabilities](#reporting-security-vulnerabilities)
- [Development Setup](#development-setup)
- [Workflow & Pull Requests](#workflow--pull-requests)
- [Checks to Run Before Opening a PR](#checks-to-run-before-opening-a-pr)
- [Engineering & Compliance Rules](#engineering--compliance-rules)
- [License](#license)

---

## Reporting Bugs & Requesting Features

- Search [existing issues](https://github.com/e-1-s-4/szeckbot/issues) before opening a new one.
- For **bugs**, include:
  - Python, Node.js, FFmpeg, Deno, and `yt-dlp` versions (output of `szeckbot --check` is ideal)
  - Audio backend (`ffmpeg`, `lavalink`, or `auto`) and whether you run via Docker or locally
  - Minimal reproduction steps, expected behavior, and actual behavior / redacted logs
  - **Never paste bot tokens, OAuth secrets, session secrets, cookies, or database files.**
- For **feature requests**, describe the problem you want to solve, how it fits Szeckbot's free/MIT self-hosted philosophy, and any edge cases (multi-guild, permissions, localization, mobile/Activity).

## Reporting Security Vulnerabilities

Please **do not** disclose security vulnerabilities in public issues or pull requests. Instead, open a private report via [GitHub Security Advisories](https://github.com/e-1-s-4/szeckbot/security/advisories/new) with reproduction details and impact.

---

## Development Setup

### Prerequisites
- **Python** `3.12`, `3.13`, or `3.14`
- **FFmpeg** and **libopus** (`libopus0`)
- **Deno** `>= 2.3.0` on `PATH`
- **Node.js** `20+` (`22` matches CI) and `npm`

### Install Dependencies

```bash
git clone https://github.com/e-1-s-4/szeckbot.git
cd szeckbot

# Python bot + dev tools (recommended with uv)
uv venv --python 3.12 .venv
source .venv/bin/activate
uv pip install -e ".[dev]"

# Next.js Companion Console & Discord Activity (npm only)
npm ci
```

Copy `.env.example` to `.env` if you are testing live against a private development Discord server (`DISCORD_TOKEN`, `SZECKBOT_DEV_GUILD_ID`, `SZECKBOT_SESSION_SECRET`). All automated tests run **100% offline** without credentials.

---

## Workflow & Pull Requests

1. Fork the repository and create a descriptive branch from `main` (e.g., `fix/queue-sort-ties` or `feat/listenbrainz-scrobble`).
2. Write focused, minimal changes accompanied by regression or unit tests.
3. If you add or change slash commands, update `src/szeckbot/commands_registry.py` and regenerate the frontend catalog:
   ```bash
   python scripts/generate_command_registry.py --write
   ```
4. If you add or change user-facing strings in migrated cogs or the web UI, update **all 5 locales** (`en`, `es`, `pt-BR`, `fr`, `de`) in `src/szeckbot/i18n/__init__.py` and/or `lib/i18n.ts`.
5. Keep commits clear and atomic (Conventional Commits style preferred, e.g., `fix(oauth): ...`, `feat(queue): ...`, `docs: ...`).
6. Open a PR targeting `main` describing **what changed**, **why**, and **how you verified it** (clearly noting anything that could not be live-tested against Discord).

---

## Checks to Run Before Opening a PR

These match `.github/workflows/ci.yml`:

### Python Bot & Audio Core
```bash
szeckbot --check
ruff format --check .
ruff check .
mypy src/szeckbot
python scripts/generate_command_registry.py --check
python scripts/check_sync.py
python scripts/verify_audio_harness.py
pytest --cov=szeckbot --cov-report=term-missing
pip-audit --ignore-vuln CVE-2026-137940
```

### Next.js Console & Discord Activity
```bash
npx tsc --noEmit
npm run lint
npm test
NODE_ENV=production npm run build
npm audit --omit=dev --audit-level=high
```

### Docker Compose (when changing Docker/env files)
```bash
docker compose config -q
LAVALINK_SERVER_PASSWORD=ci-lavalink-password YT_CIPHER_PASSWORD=ci-cipher-password \
  docker compose --profile lavalink config -q
```

### Live Smoke Test (when credentials are available)
Follow [`docs/MANUAL_TEST_PLAN.md`](docs/MANUAL_TEST_PLAN.md) and run:
```bash
python scripts/smoke_test_live.py --check-env
python scripts/smoke_test_live.py --voice-channel-id <VOICE_CHANNEL_ID> --sources "<url1>,<url2>"
```

---

## Engineering & Compliance Rules

Read [`docs/CONVENTIONS.md`](docs/CONVENTIONS.md) for the full list of enforced invariants. In short:

- **Lock ordering:** Mutate `GuildPlayer` state under `player.lock` and run parameterized SQL under `db.lock`. Never hold `db.lock` across network/Discord calls or `player.lock`.
- **No live network in tests:** Automated tests must work offline (`tests/conftest.py` blocks outbound sockets and stubs DNS).
- **Security & SSRF hygiene:** Validate user-supplied HTTP(S) URLs with `validate_http_url_async`; never log tokens, secrets, cookies, or session keys; never persist OAuth links from a callback endpoint without user-bound confirmation.
- **Legal & provider compliance:** Keep Spotify, Apple Music, Deezer, Tidal, Amazon Music, Qobuz, and JioSaavn strictly metadata-only. Never bypass DRM or paywalls.
- **Uniform source policy & quotas:** Enforce allow/blocklists, channel allowlists, DJ-only/lockdown modes, and per-user limits across every queuing entry point (slash commands, pickers, playlists, snapshots, and Web API).
- **Original / MIT-compatible code only:** Do **not** copy code from AGPL, GPL, FSL, or proprietary repositories.
- **Package manager:** Use **npm** only for Node.js dependencies (do not commit `bun.lock` or `deno.lock`).

---

## License

By contributing to Szeckbot, you agree that your contributions will be licensed under the **MIT License** ([LICENSE](LICENSE)).
