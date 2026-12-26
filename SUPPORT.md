# Support

Need help running or troubleshooting **Szeckbot**? Use the resources below before opening a new issue.

## Self-Service First

1. **Run startup diagnostics:**
   ```bash
   szeckbot --check
   ```
   This verifies Python, FFmpeg, `libopus`, `davey` (DAVE E2EE), Deno, SQLite storage, `yt-dlp`, emojis, and locale parity.
2. **Check the README Troubleshooting FAQ:**
   See [README.md#troubleshooting--faq](README.md#troubleshooting--faq) for silent audio, session resets, YouTube JS solver errors, and Next.js build notes.
3. **Read the targeted guides:**
   - Setup & Discord Activity OAuth: [docs/ACTIVITY_SETUP.md](docs/ACTIVITY_SETUP.md)
   - Operations, Lavalink & Backups: [docs/RUNBOOK.md](docs/RUNBOOK.md)
   - Live Verification Checklist: [docs/MANUAL_TEST_PLAN.md](docs/MANUAL_TEST_PLAN.md)

## Where to Ask Questions

- **Bugs:** Open a [Bug Report](https://github.com/e-1-s-4/szeckbot/issues/new?template=bug_report.yml).
- **Accessibility barriers:** Open an [Accessibility Report](https://github.com/e-1-s-4/szeckbot/issues/new?template=accessibility.yml).
- **Feature ideas:** Open a [Feature Request](https://github.com/e-1-s-4/szeckbot/issues/new?template=feature_request.yml).
- **Security issues:** **Never post publicly.** Use [GitHub Security Advisories](https://github.com/e-1-s-4/szeckbot/security/advisories/new) — see [SECURITY.md](SECURITY.md).

## Safety Reminder

When sharing logs or diagnostics, **always remove**:
- `DISCORD_TOKEN` and `SZECKBOT_WORKER_TOKENS`
- `DISCORD_CLIENT_SECRET`, `SPOTIFY_CLIENT_SECRET`, `SZECKBOT_LASTFM_API_SECRET`
- `SZECKBOT_SESSION_SECRET`, `LAVALINK_SERVER_PASSWORD`, `YT_CIPHER_PASSWORD`
- Cookies, session tokens, and SQLite database files

## Support Scope

Szeckbot is a free, MIT-licensed open-source project maintained on a best-effort basis. No paid support tiers, paywalls, or DRM-bypass assistance are provided.
