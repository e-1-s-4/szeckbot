# Szeckbot Engineering Plan (`docs/PLAN.md`)

**Repository:** https://github.com/e-1-s-4/szeckbot  
**Updated:** 2026-12-19

## Phase Status

| Phase | Scope | Status |
| --- | --- | --- |
| Phase 0 | Audit & stabilize core player, security, SQLite WAL migrations (`v1 → v5`), repo hygiene | Completed in prior run; migration version drift (`v6`/`v3` → `v5`) and repo URL drift (`qylen` → `e-1-s-4`) fixed in 2.3.0 |
| Phase 1 | Off-loop executors, FFmpeg pipeline management, resilience & circuit breakers, optional sharding | Present in `src/szeckbot/`; live voice/load tests pending staging server |
| Phase 2A–2H | Multi-Bot Orchestra, Web Console, Discord Activity, Source Registry, Social/Quiz/Wrapped, Smart DJ, Moderation/i18n | Present in `src/szeckbot/`, `app/`, `components/`, `lib/`; live Discord tests pending staging server |
| Phase 3 | `AudioBackend` abstraction, Lavalink v4.2+ DAVE research, filter parity matrix, opt-in Compose profile | Core interface, filter/voice mapping contract (`backend.py`), unit tests, and research docs added; live Lavalink adapter wiring & N-guild benchmarks deferred until a JVM/Docker staging host is available |
| Phase 4 | Security review, concurrency/soak plan, docs drift audit, repo URL standardization | Static audit & docs drift fixes completed (`docs/HARDENING_REPORT.md`); live fuzz/soak & `pip-audit` require Python 3.12 dev environment |
| Phase 5 | Dual-runtime CI (`.github/workflows/ci.yml`), `docs/RUNBOOK.md`, `docs/PRIVACY.md`, `docs/TERMS.md` | Completed; Discord webhook alerting env var (`SZECKBOT_ALERT_WEBHOOK_URL`) wired into `config.py` and `.env.example` |
