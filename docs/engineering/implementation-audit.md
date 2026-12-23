# Szeckbot Implementation Audit & Engineering Findings

**Audit Date:** December 2026  
**Baseline Repo State:** `e-1-s-4/szeckbot` (v2.0.0)  
**Sync Verification Baseline:** `scripts/check_sync.py` passed (`27` presets across Python/TS/UI/docs, `46` top-level commands, `91` group subcommands, `1` context menu, `46` `.env.example` vars).

---

## 1. Feature-by-Feature Status Matrix

Status legend:
1. Fully implemented & solid  
2. Implemented but unreliable / needs hardening  
3. Partially implemented  
4. Present but disconnected from UI  
5. Present but not registered  
6. Broken  
7. Duplicated  
8. Unnecessary  
9. Missing

| Area | Feature | Status | Notes & Trace |
| --- | --- | --- | --- |
| **Voice & Core** | DAVE E2EE (`discord.py>=2.7.1`, `davey`, `pynacl`) | 1 | Configured in `pyproject.toml`, diagnosed in `diagnostics.py` & `audio/dave_compat.py` |
| **Voice & Core** | FFmpeg audio engine + crossfade + pacing patch | 1 | `audio/player.py`, `audio/ffmpeg.py`, `audio/crossfade.py` |
| **Voice & Core** | Opt-in Lavalink v4.2+/v4.3+ pool + draining | 1 | `audio/lavalink.py`, `audio/backend.py`, `lavalink/application.docker.yml` |
| **Orchestra** | Multi-Bot Orchestra routing & isolation | 2 | `WorkerClient` exited permanently on non-`LoginFailure` transient errors (`orchestra.py:155`) -> **Fixed with bounded backoff reconnect** |
| **Orchestra** | Web API `guild_play` explicit `botIndex` | 2 | Could select a worker already active in another voice channel (`web/routes.py:1031`) -> **Fixed with busy-channel check** |
| **Queue** | Fair-play queue, move, swap, range remove, export/import | 1 | `audio/queue.py` operated under `GuildPlayer.lock` |
| **Queue** | Smart shuffle artist distribution | 2 | Linear greedy picker clustered duplicate-heavy artists at tail (`audio/queue.py:182`) -> **Upgraded to max-frequency non-repeating spread** |
| **Providers** | YouTube/SoundCloud/Bandcamp/Vimeo/Mixcloud/Twitch/Radio/Direct | 1 | `providers/resolver.py`, `providers/registry.py`, `providers/ytdlp_provider.py`, `providers/radio_provider.py` |
| **Providers** | Metadata-only (Spotify, Apple Music, Deezer, Tidal) | 1 | Strictly metadata extraction + scored playable match (`providers/metadata_resolver.py`) |
| **Providers** | Smart DJ (deterministic + optional LLM) | 2 | LLM POST lacked post-connect `_verify_response_peer_ip` DNS-rebinding guard (`providers/smart_dj.py:226`) -> **Fixed** |
| **Providers** | LRCLIB synced/plain lyrics | 2 | Ignored HTTP `429` `Retry-After` header and skipped placeholder-artist cleanup in `search_candidates` (`providers/lyrics.py`) -> **Fixed** |
| **Filters** | 27 FFmpeg presets, 10-band EQ, custom DSP, `alimiter` | 1 (minor cleanup) | Synced across Python/TS/UI; `clamp_filter_values` had unused kwargs (kept for signature compatibility, documented) |
| **Discord UI** | Components V2 `LayoutView` player card + legacy embed fallback | 1 | `ui/player_card.py`, `ui/embeds.py`, `ui/assets.py` (Pillow-generated monochrome icons + progress segments) |
| **Commands** | 46 top-level / 91 subcommands / 1 context menu | 1 | Verified synchronized by `scripts/check_sync.py` |
| **Database** | Clean SQLite v1 WAL schema | 1 | `db/migrations.py`, `db/database.py`, `db/repositories.py`; added read-only `health_stats()` helper |
| **Security** | `UserCooldownLimiter` memory bound | 6 (DoS edge case) | `_prune_stale` freed 0 entries when all buckets were active (`security/ratelimit.py:41`) -> **Fixed with bounded LRU eviction** |
| **Security** | Web API `_client_ip` spoofing guard | 2 | Blindly trusted leftmost `X-Forwarded-For` (`web/routes.py:74`) -> **Fixed: trust proxy headers only from loopback/private peers** |
| **Security** | Cookie-auth mutation `Origin` verification | 2 | Only checked `X-CSRF-Token`; proxy did not forward `Origin` (`web/routes.py:385`, `app/api/bot/[...path]/route.ts:54`) -> **Fixed** |
| **Security** | Stream proxy per-user concurrency limit | 2 | `guild_stream` allowed unbounded simultaneous proxied streams per user (`web/routes.py:703`) -> **Fixed (cap: 4 per user)** |
| **Security** | `auth_logout` cookie clearing attributes | 2 | Cleared cookie without matching `secure` / `samesite` flags (`web/routes.py:509`) -> **Fixed** |
| **Frontend** | Companion Console visual hierarchy & Top Bar | 2 | Header mixed icon box, subtitle tagline, locale selector, and auth CTA; static pill badges in `CommandExplorer`; no `error.tsx` boundaries -> **Redesigned & polished** |
| **Frontend** | Discord Activity (`/activity`) | 1 (polish) | Full SDK bootstrap, Canvas FFT / RMS visualizer, queue, karaoke lyrics, trivia; added `app/activity/error.tsx` boundary |

---

## 2. Prioritized Remediation Plan Executed

1. **P0 — Security & DoS Hardening:** Bounded LRU cooldown limiter, trusted-proxy `X-Forwarded-For` validation, `Origin` check + Next.js proxy forwarding on cookie-authenticated mutations, `guild_stream` concurrency limit, `auth_logout` cookie flags, and DNS-rebinding peer verification in `smart_dj.py`.
2. **P1 — Reliability & Core Algorithms:** Worker auto-recovery backoff in `orchestra.py`, `guild_play` explicit worker-busy check, `Retry-After` + artist normalization in `lyrics.py`, max-frequency artist-spreading `smart_shuffle`, and `DatabaseManager.health_stats()`.
3. **P2 — Companion Console & Branding Redesign:** Original studio hero & vinyl emblem assets (`public/images/`), crisp 3-zone header contract, `app/globals.css` accessibility/motion rules, `CommandExplorer` zero-pill cleanup + `/` keyboard shortcut, `DeploymentGuide` copy buttons, `app/error.tsx` & `app/activity/error.tsx` boundaries, and Next.js `/api/status` security headers.
4. **P3 — Verification & Documentation:** Full TypeScript type-check, ESLint, `npm test`, `next build`, `python3 -m compileall`, `scripts/check_sync.py`, and truthful reporting of checks that cannot run without Python third-party packages (`pytest`/`ruff`/`mypy`) in this container.
