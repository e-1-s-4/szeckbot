# Szeckbot Launch Overhaul Log (`docs/OVERHAUL.md`)

**Repository:** https://github.com/e-1-s-4/szeckbot  
**Updated:** 2026-12-23  
**Environment:** Linux Debian 12, Node.js `v22.24.0`, FFmpeg `4.4.2`, `libopus0`, Python `3.11.2` (no `pip`, `ruff`, `mypy`, `pytest`, or `deno`, no `.git`, no `DISCORD_TOKEN` / `SZECKBOT_DEV_GUILD_ID`).

> **Strict Honesty Policy:** Only checks that actually executed in this environment are marked `works` / `PASS`. Everything requiring Python `3.12+`, `discord.py`, `deno`, `yt-dlp`, or live Discord credentials is explicitly marked `untested` with the reason.

---

## 1. Baseline & Verification Status

| Check | Status | Result / Reason |
| --- | --- | --- |
| `npx tsc --noEmit` | **PASS** | 0 errors |
| `npm test` | **PASS** | 14/14 unit tests passing (`lib/*.test.ts`, including updated `alimiter` assertions) |
| `npm run lint` | **PASS** | ESLint clean |
| `NODE_ENV=production npm run build` | **PASS** | Next.js production build succeeded (default container `NODE_ENV` triggered non-standard env warning/404 prerender error without `NODE_ENV=production`) |
| Python AST parse across all `*.py` files | **PASS** | 0 syntax errors |
| `python3 scripts/verify_audio_harness.py` | **PASS** | All 27 `FILTER_PRESETS`, speed scaling, HTTP 403/429, truncated stream, `-rw_timeout` stall bound, `file://` redirect block via `-protocol_whitelist`, and 15 rapid start/stop cycles passed with 0 orphan FFmpeg processes |
| `ruff format --check src tests` | **untested** | `ruff` not installed in container (no `pip`/venv) |
| `ruff check src tests` | **untested** | `ruff` not installed in container |
| `mypy src/szeckbot` | **untested** | `mypy` not installed in container |
| `pytest` | **untested** | `pytest` and Python `3.12+` / `discord.py` not installed in container |
| `szeckbot --check` | **untested** | Python `3.12+` package and `DISCORD_TOKEN` unavailable |
| Live Discord voice / DAVE / Activity E2E | **untested** | No `DISCORD_TOKEN`, `SZECKBOT_DEV_GUILD_ID`, or `deno` |

---

## 2. Measured Audio Harness Results (Real FFmpeg 4.4.2)

Executed via `python3 scripts/verify_audio_harness.py` against a local `ThreadingHTTPServer` serving generated 48 kHz stereo 16-bit PCM WAV audio:

- **All 27 `FILTER_PRESETS`** decoded cleanly (`rc=0`, non-silent PCM frames, expected duration scaling):
  - `off`: 100 frames, `2.00s`, peak `12123`, RMS `0.196` (`235ms`)
  - `nightcore`: 80 frames, `1.60s` (`1.25×` faster)
  - `chipmunk`: 71 frames, `1.43s` (`1.40×` faster)
  - `vaporwave`: 125 frames, `2.50s` (`0.80×` slower)
  - `daycore`: 117 frames, `2.35s` (`0.85×` slower)
  - `party`: 100 frames, `2.00s`, peak `32767` (note: transient spike at wave onset before `alimiter` `attack=5ms` settles; consider adding a subtle micro-fade or lower `party` EQ gain if audible clipping occurs on hot masters)
- **Clean HTTP first-frame latency:** `122.9 ms`
- **Redirect to `file://`:** Blocked by `-protocol_whitelist http,https,tcp,tls,crypto` (`rc=1`, 0 bytes)
- **HTTP 403 / 429:** Rejected cleanly (`rc=1`, `126ms` / `137ms`)
- **Truncated stream:** Decoded 33 frames cleanly and exited (`134ms`, `rc=0`)
- **Stalled stream:** Bounded by `-rw_timeout 1000000` (`2364ms`, `rc=0`, `19200` bytes)
- **15 rapid start/stop cycles:** `2165ms` total (`144.3ms`/cycle), **0 orphan `ffmpeg` processes**

---

## 3. Bugs & Drift Fixed in This Session

| Severity | Issue | Fix Applied |
| --- | --- | --- |
| **High (Security)** | `build_ffmpeg_options()` in `src/szeckbot/audio/ffmpeg.py` omitted `-protocol_whitelist` on HTTP(S) inputs, allowing playlist/redirect protocol switching (e.g. `file://`, `concat:`). | Added `-protocol_whitelist http,https,tcp,tls,crypto` for `http://` and `https://` inputs; verified with real FFmpeg redirect test. |
| **Medium (Bug)** | `build_ffmpeg_options()` checked `start_seconds > 0.1` without `math.isfinite()`, so `float('inf')` would pass `-ss inf` to FFmpeg. | Guarded with `math.isfinite(start_seconds) and start_seconds > 0.1`. |
| **Medium (Bug)** | `src/szeckbot/utils/permissions.py` checked `isinstance(vc, discord.VoiceClient)` in `can_control_track()` and `ensure_same_voice()`, ignoring `LavalinkVoiceClient` (which subclasses `discord.VoiceProtocol`). | Added `_is_connected_voice_client()` helper supporting both `VoiceClient` and connected `VoiceProtocol` instances. |
| **Medium (Bug)** | `app/api/bot/[...path]/route.ts` dropped `range` request headers and `content-length`, `content-range`, `accept-ranges` response headers, breaking browser `<audio>` seeking for Activity listen-along. | Forwarded `range` and range-related response headers through the Next.js proxy. |
| **Medium (Drift)** | `lib/filter-engine.ts` omitted the `alimiter=limit=0.95:attack=5:release=50` safety limiter stage emitted by Python `src/szeckbot/audio/filters.py` on heavy boosts. | Added matching `alimiter` logic and updated `lib/filter-engine.test.ts` to assert exact parity and exclusion under `loudnorm`/`compressor`. |
| **Low (Drift)** | `components/dashboard/FilterStudio.tsx` `PRESET_DSP_NOTES` was missing 11 of 27 preset descriptions. | Added DSP notes for all 27 presets. |
| **Low (Drift)** | `components/activity/ActivityApp.tsx` pitch slider capped at `1.5×` while `FilterStudio` and Python allow `2.0×`. | Aligned pitch slider `max={2.0}`. |
| **Low (Drift)** | `HelpView` in `src/szeckbot/ui/views.py` listed `/settings request_channel` instead of `request-channel`, omitted `/autoplay`, `radio` in `/search`, `/lavalink drain|migrate|reconnect|clearcooldown`, and 8 filter presets. | Updated `HelpView.CATEGORIES` to match registered commands and all 27 presets (noting Discord's 25-option dropdown limit for `compressor` and `mono`). |
| **Low (Docs)** | `README.md` claimed "18 filter presets" and listed only 20 names; `docs/FILTER_MATRIX.md` omitted 10 presets. | Updated both to document all 27 presets and Discord's 25-option `Select` menu cap. |

---

## 4. Feature Matrix (Current Snapshot)

| Area | Status | Notes |
| --- | --- | --- |
| FFmpeg filtergraph builder (`filters.py` + `filter-engine.ts`) | **works** | Verified across all 27 presets via real FFmpeg 4.4.2 + 14/14 Node tests |
| FFmpeg HTTP protocol whitelist & fault bounds | **works** | Verified via `scripts/verify_audio_harness.py` |
| Next.js Companion Console (`/`) & Activity (`/activity`) build | **works** | Verified with `tsc --noEmit`, `eslint`, `NODE_ENV=production npm run build` |
| Next.js `/api/bot/[...path]` Range proxy | **works** | Updated; end-to-end stream seek untested without running Python API |
| Voice permission checks (`LavalinkVoiceClient` parity) | **partial** | Static fix + unit test added in `tests/test_overhaul_launch_fixes.py`; `pytest` not run (no Python 3.12+ / discord.py) |
| Slash commands & naming consistency | **partial** | `HelpView` synced; mixed `snake_case` / `kebab-case` command names remain (`dj_role` vs `request-channel`, `smartshuffle` vs `snapshot-save`) — deferred to avoid breaking existing tests without `pytest` |
| Discord Components V2 UI (`player_card.py`) & Application Emojis (`assets.py`) | **untested** | Present in repo; live rendering & Pillow preview script require Python `3.12+` + `discord.py>=2.7.1` + `Pillow` |
| Live YouTube / SoundCloud / Radio / Spotify metadata resolution | **untested** | Requires `yt-dlp[default]` + `deno` + outbound access |
| Multi-Bot Orchestra & Lavalink v4.2+ failover | **untested** | Requires `DISCORD_TOKEN` + `SZECKBOT_WORKER_TOKENS` + Lavalink node |
| Voice ducking | **untested** | Not implemented; discord.py receive/DAVE speaking detection remains unverified |
| 500-track soak & 50-guild event loop lag benchmark | **untested** | Requires Python `3.12+` environment with `discord.py` and `pytest` |

---

## 5. Gap Matrix vs Reference Bots

| Capability | Szeckbot | Jockie Music | FlaviBot | Rythm | Vocard | muse |
| --- | --- | --- | --- | --- | --- | --- |
| Free multi-instance / orchestra | Yes (`SZECKBOT_WORKER_TOKENS`) | Paid tiers for extra instances | Limited | No | No | No |
| Components V2 Now Playing panel | Yes (`player_card.py`) | Embed | Embed/Panel | Activity | Controller | Embed |
| Request channel auto-queue | Yes (`/settings request-channel`) | No | Yes | No | Yes | No |
| Web console + Discord Activity | Yes (Next.js `/` + `/activity`) | No | Yes | Yes (Activity) | Dashboard | No |
| 27 FFmpeg DSP presets + 10-band EQ | Yes | Basic (paid) | Paid filters | Limited | Yes | Limited |
| SponsorBlock skipping | Yes (`sponsorblock.py`) | No | No | No | No | Yes |
| Local persistent SQLite + privacy export/delete | Yes | No | No | No | MongoDB | SQLite |
| Lavalink v4.2+ DAVE + FFmpeg hybrid failover | Yes | N/A | N/A | N/A | Lavalink | No |
| Disk audio cache (size-capped) | Not yet | N/A | N/A | N/A | No | Yes |
| Voice ducking under DAVE | Not yet | N/A | N/A | N/A | No | Yes (pre-DAVE) |
| Last.fm scrobbling | Not yet | No | No | No | No | No |
| Single command-registry codegen (zero drift) | Not yet (`commands-catalog.ts`, `cogs/`, `HelpView`, `README.md`) | N/A | N/A | N/A | N/A | N/A |

---

## 6. Key Decisions

1. **No speculative renames of slash commands without `pytest`:** Renaming `dj_role` → `dj-role` or `smartshuffle` → `smart-shuffle` affects command registration, docs, web catalog, and tests simultaneously; deferred until Python 3.12+ test runner is available.
2. **Kept Discord `Select` menu at 25 presets:** Discord hard-caps `Select` options at 25 (enforced by `tests/test_ux_guards.py` and `tests/test_enhancements_v2.py`). Documented clearly in `/help`, `README.md`, and `docs/FILTER_MATRIX.md` that `compressor` and `mono` remain available via `/filter preset`.
3. **Zero-dependency audio harness (`scripts/verify_audio_harness.py`):** Allows real FFmpeg playback, fault-mode, protocol-whitelist, and leak verification in any container without Discord tokens or pip dependencies.

---

## 7. Next Steps (On a Python 3.12+ Host with Dev Tools)

1. Run `.venv/bin/ruff format --check src tests`, `.venv/bin/ruff check src tests`, `.venv/bin/mypy src/szeckbot`, and `.venv/bin/pytest` (including new `tests/test_overhaul_launch_fixes.py`).
2. Add a single Python command registry module to generate slash registration, `/help`, `lib/commands-catalog.ts`, and the `README.md` table, and normalize remaining snake_case subcommands to kebab-case.
3. Run 500-track change soak and 50-guild event-loop lag benchmark, plus live Discord verification with `DISCORD_TOKEN` and `SZECKBOT_DEV_GUILD_ID`.
4. Evaluate `party` preset onset peak (`32767` in synthetic sine harness) and consider subtle EQ headroom reduction before `alimiter`.
5. Investigate disk audio caching (size-capped) and Last.fm scrobbling as post-launch enhancements.
