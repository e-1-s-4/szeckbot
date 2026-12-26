# Governance

## Project Principles

**Szeckbot** is an open-source, MIT-licensed Discord music bot and companion web platform guided by four core principles:

1. **Free forever, zero paywalls:** Core playback, filters, playlists, lyrics, web console, and Discord Activity features remain free and MIT licensed.
2. **Legal & privacy-respecting:** Subscription streaming services remain metadata-only. No DRM or paywall circumvention is accepted.
3. **Security & reliability by default:** Changes must respect the invariants in [docs/CONVENTIONS.md](docs/CONVENTIONS.md) (lock ordering, SSRF validation, secret redaction, uniform queue rules, and offline-runnable tests).
4. **Accessible & internationalized:** User-facing changes should remain keyboard/screen-reader usable and support all 5 project locales (`en`, `es`, `pt-BR`, `fr`, `de`).

## Roles & Decision Making

- **Maintainers (`@e-1-s-4`):** Hold final merge, release, security advisory, and repository administration authority. Maintain CI health and review pull requests on a best-effort basis.
- **Contributors:** Anyone submitting bug reports, accessibility feedback, documentation updates, translations, or pull requests.
- **Consensus & Review:** Routine fixes and features are evaluated via pull requests against automated CI checks and project conventions. Larger architectural changes or breaking configuration changes should be discussed in an issue before implementation.

## Code of Conduct

All community spaces are governed by [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md).

## Licensing

All contributions are accepted under the [MIT License](LICENSE). Do not submit code copied from GPL, AGPL, FSL, or proprietary repositories.
