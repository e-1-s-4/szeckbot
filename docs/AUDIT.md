# Szeckbot Codebase Audit (`https://github.com/e-1-s-4/szeckbot`)

**Audit Date:** 2026-12-18  
**Audited Baseline Files:**
- `vc.py` (590 lines, 22,545 bytes)
- `new_vc.py` (758 lines, 29,024 bytes)
- `2026_new.py` (1,019 lines, 40,035 bytes)
- `README.md` (67 lines, 1,901 bytes)
- `.gitignore` (194 lines, 4,698 bytes)
- `LICENSE` (MIT License, Copyright (c) 2026 qylen)

---

## 1. Existing Behaviors Inventory

Across the three monolithic root scripts (`vc.py`, `new_vc.py`, `2026_new.py`), the repository previously implemented a single-file Discord music bot ("ZapBot") using `discord.py`, `yt-dlp`, and `FFmpeg`:

1. **Slash commands implemented:**
   - `/play <query>`: Searches YouTube (`ytsearch5:`), displays up to 5 results (`vc.py`/`new_vc.py` auto-play result 1; `2026_new.py` renders `SearchView` buttons), connects to the user's voice channel, and queues/plays audio via `FFmpegPCMAudio` + `PCMVolumeTransformer(volume=0.5)`.
   - `/queue`: Displays current track, up to 10 queued tracks, loop status, and queue count.
   - `/loop`: Toggles single-track boolean loop state per guild.
   - `/pause`, `/resume`, `/skip`, `/stop`, `/disconnect`: Basic playback controls.
   - `/ping` (`new_vc.py`, `2026_new.py`): Reports WebSocket latency, `commands_synced` flag, and connected voice client count.
2. **Voice lifecycle & monitoring:**
   - `monitor_voice_channels` polls connected voice clients every 10s, sleeps 60s when zero non-bot members remain, and disconnects.
   - `safe_voice_connect` wraps connection retries and self-deafening.
   - `on_voice_state_update` clears guild state on disconnect (`vc.py`, `new_vc.py`) or attempts blind reconnection (`2026_new.py`).
3. **Configuration & deployment:**
   - Hardcoded `server_id`, `commands_channel_id`, and inline bot token placeholders in `__main__`.
   - No `pyproject.toml`, `requirements.txt`, `.env.example`, `Dockerfile`, test suite, CI workflow, or database persistence.

---

## 2. Concrete Bugs, Security Flaws & Architectural Defects Discovered

### A. Repository & Packaging Defects
1. **Duplicated, diverging monoliths:** Three near-identical copies (`vc.py`, `new_vc.py`, `2026_new.py`) exist in the repository root with inconsistent fixes and regressions between versions.
2. **Missing packaging & dependency pinning:** No `pyproject.toml`, no Python version pin (`README.md` loosely specifies Python 3.9+), no pinned versions for `discord.py` or `yt-dlp`, and no `Dockerfile` or `.env.example`.
3. **Residual ZapBot branding:** Presence strings (`"ZapBot"`, `"ZapBot | /play"`), `README.md` title/preview, and comments reflect legacy `ZapBot` naming instead of **Szeckbot**.

### B. Critical Security Flaws
4. **Global TLS/SSL verification bypass (`new_vc.py` lines 10–25; `2026_new.py` lines 31–46):**
   - Creates an unverified `ssl_context` with `check_hostname = False` and `verify_mode = ssl.CERT_NONE`.
   - Globally monkey-patches `aiohttp.connector.TCPConnector.__init__` to inject `kwargs['ssl'] = ssl_context` for **every** HTTP/HTTPS connection in the process, exposing Discord Gateway/REST requests and all outbound HTTP requests to MITM attacks.
5. **yt-dlp certificate check disabled (`vc.py` line 33, `new_vc.py` line 46, `2026_new.py` line 198):**
   - `'nocheckcertificate': True` disables TLS certificate verification for all media/metadata extraction.
6. **Hardcoded secrets & guild IDs in source (`vc.py` lines 588–590; `new_vc.py` lines 751–755; `2026_new.py` lines 1005–1010):**
   - Inline token strings (`NEW_TOKEN = "your token goes here"`, `bot.run('Enter your bot token')`) and hardcoded `server_id` / `commands_channel_id` duplicated in both `MusicBot.__init__` and `__main__`.
7. **Unvalidated URL/input forwarding:**
   - User-supplied queries/URLs are passed straight into `ytsearch5:{query}` or `extract_info` without scheme validation, SSRF checks, or command-line option separator protections.

### C. Dead, Broken & Crash-Prone Code
8. **Dead `discord.Client` block overwritten (`2026_new.py` lines 12–28):**
   - Instantiates `bot = discord.Client(intents=intents)` with `intents.members = True` and registers `@bot.event async def on_member_join`, including a hardcoded `WELCOME_CHANNEL_ID = 1530404114402643999` and `await message.delete()` after 2s.
   - Immediately shadowed on line 513 by `bot = MusicBot()`, leaving `intents.members` unused and the welcome handler dead.
9. **Missing `import sys` before `os.execv` (`new_vc.py` lines 7, 766):**
   - `new_vc.py` never imports `sys` (`2026_new.py` fixed the import), causing `NameError: name 'sys' is not defined` inside the crash handler.
10. **Unbounded self-restart loop (`new_vc.py` lines 763–766; `2026_new.py` lines 1015–1019):**
    - Catches `Exception` on `bot.run()` (including invalid token `LoginFailure` or missing intents) and invokes `os.execv(sys.executable, ['python'] + sys.argv)` infinitely every 5 seconds.
11. **Missing `discord.py` DAVE voice dependency & opus loading checks:**
    - No `davey` dependency or check for Discord's mandatory **DAVE (Discord Audio & Video End-to-End Encryption)** protocol.
    - No startup check for `ffmpeg`, `libopus`, `deno` JS runtime, or writable persistence paths.

### D. `yt-dlp` & Media Extraction Bugs
12. **Typo in `player_client` (`new_vc.py` line 255):**
    - `'player_client': ['ios', 'android_embedo']` — `'android_embedo'` is an invalid client name.
13. **Broken search vs. direct URL handling (`vc.py` line 308; `new_vc.py` line 354; `2026_new.py` line 623):**
    - `play_slash` unconditionally prefixes every query with `f"ytsearch5:{query}"`—even when the user passes a direct YouTube/SoundCloud/HTTP URL!
    - In `vc.py` and `new_vc.py`, results 2–5 are displayed to the user only to immediately auto-play result 1 while ignoring results 2–5.
14. **Forced `noplaylist: True` and `skip: ['dash', 'hls']`:**
    - Prevents playlist/mix support and blocks valid DASH/HLS audio streams; also lacks `yt-dlp[default]` (`yt-dlp-ejs`) and Deno JS runtime support required for modern YouTube extraction.
15. **Non-thread-safe shared `YoutubeDL` instance:**
    - A single `self.ytdl = yt_dlp.YoutubeDL(...)` instance is shared concurrently across `loop.run_in_executor(None, ...)` calls without isolation.
16. **Stale stream URLs:**
    - Stream URLs are resolved right before playback (`get_audio_url(song_data['url'])`), which is good, *except* `SearchView` and queued items rely on `webpage_url` / `original_url` fallback chains where `original_url` can still be absent or unrefreshed on errors/retries.

### E. Concurrency, Voice & FFmpeg Bugs
17. **No per-guild `asyncio.Lock`:**
    - Concurrent `/play`, `/skip`, `/stop`, `/disconnect`, button clicks, and `after_playing` callbacks mutate `self.queues[guild_id]`, `self.loop_states[guild_id]`, and `self.now_playing[guild_id]` concurrently, causing race conditions, skipped tracks, or double playback.
18. **Double `play_next` / premature advancement (`vc.py`, `new_vc.py`, `2026_new.py`):**
    - When `voice_client.stop()` is called while playing to switch tracks (`play_song` calls `voice_client.stop()`), `after_playing` triggers `self.play_next()` asynchronously on the event loop *in addition* to the caller's `play_next` flow, causing skipped songs or overlapping starts.
19. **Blocking sleep inside `monitor_voice_channels` loop:**
    - `for voice_client in self.voice_clients: ... await asyncio.sleep(60)` blocks monitoring for all other guilds for 60 full seconds whenever a single guild's VC is empty.
20. **FFmpeg pipeline inefficiencies & missing cleanup:**
    - `new_vc.py` and `vc.py` pass `-probesize 25M -analyzeduration 25M` (causing huge startup latency) and `-b:a 128k` on raw PCM output (`s16le`), where bitrate flags are meaningless.
    - `2026_new.py` drops `-ac 2` and `stderr=DEVNULL` while still passing `-reconnect 1` unconditionally even for non-HTTP sources; process cleanup on rapid skips/stops relies solely on `discord.py` GC rather than explicit lifecycle cleanup.
21. **Blind auto-rejoin into arbitrary VCs (`2026_new.py` lines 254–285, 594–601):**
    - When the bot is kicked or disconnected by a moderator, `on_voice_state_update` triggers `attempt_reconnect`, which iterates `guild.voice_channels` and joins the *first* VC with any human member—hijacking unrelated channels even after an intentional kick.
22. **Unbounded recursive `sync_commands()` (`new_vc.py` line 127; `2026_new.py` line 183):**
    - `except Exception:` sleeps 60s and calls `await self.sync_commands()` recursively without a retry limit or cancellation handling, risking infinite recursion and stack/task growth.
23. **`SearchView` persistence & interaction bugs (`2026_new.py` lines 50–175):**
    - `SearchView(timeout=None)` is never registered via `bot.add_view()` on startup and uses per-user `custom_id=f"search_{i}_{user_id}"` that collides across multiple searches by the same user and holds stale in-memory `self.results` that vanish on restart.
    - `bot.get_channel(self.channel_id)` can return `None` (uncached thread/DM/deleted channel) and raises `AttributeError: 'NoneType' object has no attribute 'send'`.
    - `SearchView` is not actually persisted across restarts, so `timeout=None` buttons silently fail with "This interaction failed" after reboot.
24. **Missing handler guards:**
    - `/pause`, `/resume`, `/skip`, `/stop`, `/loop`, `/disconnect` do not verify that the invoking user is in the *same* voice channel as the bot (any user anywhere in the guild can interrupt playback).
    - Single-guild `self.server_id` and `self.commands_channel_id` break multi-server deployments completely.

---

## 3. Clean-Slate Architecture Plan

1. **Packaging & Runtime (`pyproject.toml`, `Dockerfile`):**
   - Pin Python `>=3.12,<3.14` (`3.12` default) with `discord.py[voice]>=2.7.1` (providing `davey` DAVE E2EE + `PyNaCl`), `yt-dlp[default]` + Deno `>=2.3.0`, `FFmpeg` + `libopus`, `aiosqlite`, and `aiohttp`.
2. **Modular Package (`src/szeckbot/`):**
   - `config.py`: Environment-driven configuration (`DISCORD_TOKEN`, `SZECKBOT_DEV_GUILD_ID`, `SZECKBOT_DB_PATH`, `SZECKBOT_LOG_LEVEL`, etc.) with zero hardcoded IDs or tokens.
   - `diagnostics.py`: Startup preflight checks (`DISCORD_TOKEN`, `ffmpeg`, `libopus`, `davey`, `deno`, SQLite directory writability) and `/diagnostics` reporting.
   - `security/`: SSRF validator (DNS resolution IP filtering + scheme allowlist + redirect validation), input sanitizer, token redacting log filter, per-user cooldown rate limiter.
   - `db/`: `aiosqlite` connection manager (`WAL`, `foreign_keys=ON`), versioned forward migration runner, and repositories for guild settings, playlists, favorites, listening history/stats, and filter presets.
   - `providers/`: `AudioProvider` interface, typed exceptions, isolated per-call `yt-dlp` extraction (`YouTube`, `SoundCloud`, `Bandcamp`), SSRF-safe direct HTTP/HTTPS audio streams, Discord audio attachments, and metadata-only Spotify/Apple Music resolver matched to playable sources, plus LRCLIB lyrics client and SponsorBlock client.
   - `audio/`: `PlayerManager`, `GuildPlayer` state machine (`IDLE -> LOADING -> PLAYING <-> PAUSED -> STOPPING -> IDLE`) guarded by per-guild `asyncio.Lock`, `GuildQueue` (with fair-play interleaving, loop modes `off`/`track`/`queue`, history stack), pre-resolution, stream refresh, FFmpeg filtergraph & timestamp-accurate seeking/pausing, and non-blocking per-guild inactivity/sleep timers.
   - `ui/`: Persistent `NowPlayingView` (`custom_id` prefixed with `szeckbot:`), paginated `QueueView`, interactive `SearchSelectView`, `HelpView`, and `LyricsView` (plain & live-synced).
   - `cogs/`: Clean `app_commands` groups (`playback`, `queue`, `playlists`, `discovery`, `settings`, `utility`) with smart autocomplete, strict same-VC/DJ/requester guards, and request-channel message listener.
   - `bot.py` & `__main__.py`: Graceful `SIGINT`/`SIGTERM` lifecycle, tracked background tasks, Docker heartbeat health probe, centralized error handling, and structured logging.
3. **Verification & CI:**
   - Offline `pytest` + `pytest-asyncio` suite, `ruff check .`, `ruff format --check .`, `mypy`, `pip-audit`, `.github/workflows/ci.yml`, and `docs/SMOKE_TEST.md`.

---

## 4. Phase 1–8 Hardening & Expansion Audit (2026-12-19)

| Severity | Finding | Resolution |
| --- | --- | --- |
| **High** | Missing `await interaction.response.defer()` in `/search` (`cogs/discovery.py`) caused Discord 3s timeout / interaction errors on search. | Added explicit ephemeral pre-defer guards for channel & blocklist checks followed by `await interaction.response.defer()` before `search_tracks`. |
| **High** | Multi-Bot Orchestra voice disconnect/session routing gaps when multiple workers operate concurrently in one guild. | Scoped `GuildPlayer.get_voice_client()` and `VoiceStateUpdate` cleanup strictly by `bot_index` via `OrchestraCoordinator`. |
| **High** | Discord Activity browser listen-along could risk re-streaming DRM/third-party sources if unguarded. | Enforced `browserPlayable` strict gating (`radio`, `direct`, `attachment` only) on `/api/bot/guilds/{id}/stream`, returning HTTP `403 source_restricted` otherwise. |
| **High** | Smart DJ optional LLM endpoint could introduce SSRF if configured with internal/private URLs. | Validated `SZECKBOT_DJ_LLM_ENDPOINT` via `validate_http_url_async` before outbound POST, gracefully falling back to deterministic planning on SSRF blocks or network failures. |
| **Medium** | `/play` autocomplete fired repeated live searches per keystroke; `/queue import` lacked payload size/SSRF/moderation checks. | Added a 20-second per-(guild, user) TTL cache for autocomplete queries and enforced 512 KiB / 100-track limits, SSRF checks, blocklist checks, and provider policy inside `/queue import`. |
| **Medium** | Moderation (`allowed_text_channel_ids`, `blocked_words`) and `audit_channel_id` missing on discovery, radio, Web API play/search, and destructive actions. | Enforced `is_text_channel_allowed` + `check_blocked_content` across `playback`, `queue`, `discovery`, and `web/routes.py`, plus audit log emissions on stops, skips, clears, and settings updates. |
| **Low** | Sync test gap between `HelpView`, Next.js `COMMAND_CATALOG`, and implemented commands (`Add to Queue`, `/dj`, `/radio`, `/wrapped`, `/leaderboard`, `/quiz`, `/soundboard`, `/privacy`, `/instances`, `/activity`, `/queue import`). | Updated `HelpView.CATEGORIES`, `lib/commands-catalog.ts`, and `README.md`, and verified registration in `tests/test_smart_dj_moderation_i18n.py`. |

