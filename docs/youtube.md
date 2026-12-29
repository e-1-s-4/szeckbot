# YouTube Resilience Guide

YouTube aggressively rate-limits and challenges datacenter IPs (HTTP 403, `"Sign in to confirm you're not a bot"`, SABR-only responses, and PO-token requirements). Szeckbot v2.7.0 layers five opt-in resilience mechanisms on top of `yt-dlp` + **Deno >= 2.3.0** + `yt-dlp-ejs`.

> **Important Warnings (Ban Risk & ToS):**
> - Using cookies or automated extraction against YouTube may violate YouTube's Terms of Service and can result in temporary or permanent account/IP restrictions.
> - **Never use your primary Google/YouTube account.** If you choose to export cookies, use a dedicated throwaway account with minimal activity.
> - **Never commit cookies, PO tokens, or proxy credentials** to git or bake them into Docker images.

---

## VPS vs. Residential IP Reality

| Hosting Type | Typical YouTube Behavior | Recommended Setup |
| --- | --- | --- |
| Residential / Home Lab / Raspberry Pi | Often works without cookies or proxies | Keep `SZECKBOT_YTDLP_AUTOUPDATE=true` + Deno `>= 2.3.0` + `SZECKBOT_YT_FALLBACK=true` |
| Cloud VPS (Hetzner, AWS, GCP, DigitalOcean, etc.) | Frequently triggers bot checks & 403s | Combine `bgutil-ytdlp-pot-provider` sidecar, SoundCloud fallback, or dedicated cookies/proxies |

---

## 1. Cookies (`SZECKBOT_COOKIES_FILE`)

Export a Netscape-format `cookies.txt` file and mount it read-only:

```env
SZECKBOT_COOKIES_FILE=/run/secrets/cookies.txt
```

Legacy alias `SZECKBOT_YTDLP_COOKIES_FILE` remains supported (`SZECKBOT_COOKIES_FILE` takes precedence if both are set).

- **Hot reload:** Szeckbot checks file modification time and size before each extraction. Updating the file takes effect immediately without restarting the bot.
- **Permission check:** On POSIX systems, Szeckbot warns in logs and `szeckbot --check` if permissions are looser than `0600`. Run `chmod 600 cookies.txt`.
- **Safe handling:** Cookie contents are never logged. Each extraction copies the jar to a private `0600` temporary file deleted in `finally`.

Docker Compose example (read-only mount):

```yaml
volumes:
  - ./cookies.txt:/run/secrets/cookies.txt:ro
```

---

## 2. PO Tokens (`bgutil-ytdlp-pot-provider` or static token)

### Option A: Sidecar provider (recommended)

Uncomment the `bgutil-pot` service in `docker-compose.yml` and set:

```env
SZECKBOT_POT_PROVIDER_URL=http://bgutil-pot:4416
```

Szeckbot wires this into `yt-dlp` via `extractor_args["youtubepot-bgutilhttp"]["base_url"]`.

### Option B: Static token

```env
SZECKBOT_YOUTUBE_PO_TOKEN=<your_po_token>
```

Static tokens are redacted from logs and passed through `extractor_args["youtube"]["po_token"]`. If you persist tokens in storage, always encrypt them with `szeckbot.security.secretbox` (`SecretBox` / XSalsa20-Poly1305) keyed by `SZECKBOT_SESSION_SECRET`.

---

## 3. Proxy Rotation (`SZECKBOT_PROXY_URL`)

Provide one or more comma-separated HTTP/HTTPS proxy URLs:

```env
SZECKBOT_PROXY_URL=http://203.0.113.10:8080,http://203.0.113.11:8080
```

- Every URL is validated through `src/szeckbot/security/ssrf.py` (`validate_http_url`) before use. Private, loopback, link-local, metadata IPs, and URLs with embedded credentials (`user:pass@host`) are rejected — use IP-allowlisted proxy endpoints.
- Requests rotate round-robin across validated proxies and automatically retry the next proxy on extraction failure.

---

## 4. Fallback Chain (`SZECKBOT_YT_FALLBACK`)

Enabled by default (`SZECKBOT_YT_FALLBACK=true`). On YouTube bot-check, HTTP 403, or unavailable errors:

1. Szeckbot retries across alternate `yt-dlp` clients: default → `android_vr` → `web_safari` → `tv_embedded` → `ios` (and next proxy, if configured).
2. If all YouTube clients fail **and** server source policy allows `soundcloud`, Szeckbot falls back to a SoundCloud search matching `artist + title` and target duration.
3. The Now-Playing embed announces fallback playback: `Fallback active: playing from SoundCloud (Youtube unavailable)`.

Setting `SZECKBOT_YT_FALLBACK=false` disables alternate client and SoundCloud fallback escalation. Server source policy (`enabled_sources` / `disabled_sources`) is always enforced.

---

## 5. Managed `yt-dlp` Auto-Update

```env
SZECKBOT_YTDLP_AUTOUPDATE=true
SZECKBOT_YTDLP_UPDATE_INTERVAL_HOURS=24
```

- Stores a managed binary under `<data_dir>/bin/yt-dlp` (persisted across container upgrades in the `/data` volume).
- Downloads releases only from allowlisted GitHub hosts via `safe_fetch_bytes`.
- Verifies the binary against `SHA2-256SUMS` before touching disk.
- Keeps the previous binary as `yt-dlp.prev` for instant rollback and swaps atomically via `os.replace`.
- **Never swaps mid-track:** updates are deferred whenever any guild player is actively playing.
- Check version and last update timestamp anytime with `szeckbot --check`.

---

## Verification Status

- Unit-tested offline (mocked HTTP/yt-dlp responses, checksum verification, rollback, permission warnings, SSRF proxy rejection, fallback embed line).
- **Live YouTube bot-check / PO-token / proxy verification is pending human testing on a real deployment.**
