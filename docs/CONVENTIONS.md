# Szeckbot Architecture & Engineering Conventions

This document defines the enforced invariants across Szeckbot's Python bot/audio core and Next.js Companion Console / Discord Activity. Every rule maps directly to the code location or automated check that guards it.

## 1. Concurrency & Locking Order

- **Per-guild isolation:** All mutations to `GuildPlayer` playback state (`current`, `queue`, `state`, `_generation`, `_active_source`, `session_log`) happen strictly inside `async with self.lock:`.
- **Database serialization:** All SQLite WAL queries run inside `async with self._db.lock:` using parameterized SQL (`?` placeholders). Never concatenate untrusted strings into SQL.
- **Lock ordering:** Never hold `db.lock` while awaiting Discord gateway calls, HTTP requests, or `player.lock`. Always read/write DB rows before or after external I/O.
- **Stale callback protection:** Every playback start increments `self._generation`, and every voice reconnect increments `self._voice_generation`. Track-end callbacks and voice-disconnect handlers drop events whose generation does not match.

## 2. Audio Engine & Process Lifecycle

- **Subprocess cleanup:** Every `ManagedFFmpegAudio` created for playback or soundboard clips must be terminated in error paths as well as normal completion (`_cleanup_active_source()` and `try/except` in `GuildPlayer.play_soundboard_clip`).
- **Mid-stream recovery:** `GuildPlayer.handle_track_end` uses a progress-aware recovery budget: healthy playback lasting `>= 30s` resets the per-window `retry_count`, while `recovery_attempts` is hard-capped at `3` recoveries per track. Premature EOF (`< 3s` FFmpeg / `< 5s` Lavalink) fails fast without retrying infinitely.
- **Opus passthrough eligibility:** `can_passthrough_opus()` gates zero-transcode Opus passthrough strictly to `volume == 100`, inactive DSP filters, no fade-in, no active ducking, and `start_seconds <= 0.1`.
- **Voice encryption & Stage channels:** DAVE E2EE (`davey` + `PyNaCl`) is preserved across all voice connections. Stage channels automatically attempt `me.edit(suppress=False)` with graceful fallback to `request_to_speak()`.
- **Bounded FFmpeg behavior:** Verified by `python3 scripts/verify_audio_harness.py` (protocol whitelist blocks `file://`, `-rw_timeout` bounds stalled streams, rapid start/stop leaves zero orphan processes).

## 3. Source Policy, Compliance & Security

- **Uniform source policy:** `ProviderRegistry.is_source_allowed(...)` applies uniformly to **all** roles (including DJs and admins) across `/play`, search pickers (`SearchSelectView`), playlist playback, favorites playback, history replay, and deferred metadata resolution (`MediaResolver.ensure_stream_ready`).
- **Metadata-only services:** Spotify, Apple Music, Deezer, and Tidal stay strictly metadata-only and are matched to open playable sources. Never bypass DRM or paywalls.
- **Browser audio gate:** Discord Activity `<audio>` listen-along serves only `browserPlayable` open sources (`radio`, `direct`, `attachment`), returning `403 source_restricted` otherwise.
- **SSRF & input hygiene:** All user-supplied HTTP(S) URLs (including web favorites, playlists, radio, and direct streams) pass through `validate_http_url_async`. Numeric web API parameters use `_safe_int` / `_safe_float` (rejecting booleans, `NaN`, and `Inf`).
- **Moderation & quotas:** Secondary queuing paths (such as `/history` replay dropdowns and web queue routes) enforce the same text-channel, DJ-only, blocked-content, duration, and queue quota rules as `/play`.
- **Secret hygiene:** Never log bot tokens, cookies, OAuth secrets, voice tokens, session IDs, or encryption keys.

## 4. Discord UI & Localization

- **Shared player card privacy:** The guild-wide Now Playing card (`NowPlayingCardView` and `NowPlayingView`) never renders an individual user's personal favorite state. Personal favorite toggles return ephemeral confirmations.
- **Session recap accuracy:** `GuildPlayer.session_log` preserves chronological entries (`played` / `skipped`) with repeats kept separate and excludes failed/removed items. `stop(disconnect=True)` snapshots `last_session_recap` before clearing session state.
- **5-locale parity:** `src/szeckbot/i18n/__init__.py` and `lib/i18n.ts` maintain exact key and `{placeholder}` parity across `en`, `es`, `pt-BR`, `fr`, and `de`.
- **Enforced checks:** Run `python3 scripts/check_sync.py`, `python3 scripts/generate_command_registry.py --check`, `npx tsc --noEmit`, `npm test`, `npm run lint`, and `NODE_ENV=production npm run build`.

## 5. Voice-Ducking Feasibility Note

Real-time per-speaker voice ducking requires decrypting inbound Discord voice RTP packets under DAVE E2EE (`davey`). Because voice-receive support must preserve DAVE E2EE compatibility without downgrading encryption, inbound voice-receive ducking remains gated behind an explicit `davey`-compatible receive adapter rather than an unsafe legacy receiver.
