# Security Policy

## Supported Versions

| Version | Supported |
| --- | --- |
| `2.7.x` | Yes |
| `2.6.x` | Security fixes only |
| `< 2.6.0` | No (upgrade to latest `2.7.x`) |

## Reporting a Vulnerability

Please **do not** open a public GitHub issue for security vulnerabilities.

Instead, report suspected vulnerabilities privately via GitHub Security Advisories:
https://github.com/e-1-s-4/szeckbot/security/advisories/new

Include as much of the following as you can:
- Affected component (Python bot, embedded `aiohttp` API/WebSocket, Next.js console/Activity, Docker/Lavalink config).
- Steps to reproduce or a minimal proof of concept.
- Impact assessment (auth bypass, SSRF, secret disclosure, DoS, cross-guild access, etc.).

We aim to acknowledge reports within **72 hours** and share a remediation plan or patch timeline shortly after triage.

## Security Architecture Highlights

- **SSRF protection (`src/szeckbot/security/ssrf.py`)**: Blocks private, loopback, link-local, CGNAT, multicast, and non-canonical IPv4/IPv6 literals, validates redirects hop-by-hop, pins peer IPs against DNS rebinding, strips `Authorization`/`Cookie` headers on cross-origin redirects, and enforces streaming byte and `Content-Length` limits.
- **Session & CSRF security (`src/szeckbot/web/auth.py`)**: HMAC-SHA256 signed session tokens with constant-time verification prior to eviction, CSRF protection on state-mutating endpoints, Origin allowlisting (`*.discordsays.com` + configured origins), and bounded per-bucket sliding-window rate limiting.
- **Credential encryption**: Optional Last.fm and Spotify tokens are encrypted at rest with PyNaCl SecretBox using `SZECKBOT_SESSION_SECRET` (decoupled from `DISCORD_TOKEN`), and account links require redeeming a single-use, user-bound confirmation code in Discord.
- **YouTube cookies, PO tokens & proxies**: Never commit cookies or PO tokens (blocked by `.gitignore` and `.dockerignore`). Set `chmod 600` on `SZECKBOT_COOKIES_FILE` (Szeckbot warns if permissions are looser and never logs contents). `SZECKBOT_YOUTUBE_PO_TOKEN` is redacted from logs. Every URL in `SZECKBOT_PROXY_URL` and imported playlists is validated through `ssrf.py`. Managed `yt-dlp` updates verify `SHA2-256SUMS` before atomic swap. Use throwaway accounts for cookies due to account-ban and ToS risk (see `docs/youtube.md`).
- **No DRM/paywall circumvention**: Spotify, Apple Music, Deezer, Tidal, Amazon Music, Qobuz, and JioSaavn links remain strictly metadata-only. Browser `<audio>` listen-along in the Discord Activity is limited to `radio`, `direct`, and `attachment` open sources.
- **Log & error redaction**: Bot tokens, session secrets, PO tokens, and webhook credentials are redacted from logs and Discord error embeds.
