## Summary

<!-- What changed and why? -->

## Verification

- [ ] `pytest --cov=szeckbot` (or targeted regression tests added for bug fixes)
- [ ] `ruff check . && ruff format --check . && mypy src/szeckbot`
- [ ] `python scripts/generate_command_registry.py --check && python scripts/check_sync.py`
- [ ] `npm test && npx tsc --noEmit && npm run lint && NODE_ENV=production npm run build`
- [ ] Live Discord voice/Activity verification (or explicitly noted as unverified)

## Checklist

- [ ] Follows `docs/CONVENTIONS.md` (locking order, stale-callback guards, SSRF checks, secret redaction)
- [ ] All user-facing strings localized across all 5 locales (`en`, `es`, `pt-BR`, `fr`, `de`) where applicable
- [ ] UI changes preserve keyboard focus, ARIA labels, contrast, and `prefers-reduced-motion` (see `ACCESSIBILITY.md`)
- [ ] No secrets, tokens, or `.env` values committed
