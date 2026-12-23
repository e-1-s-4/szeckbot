# Szeckbot Custom Application Emoji System

Szeckbot ships a cohesive, original **83-emoji** custom Discord Application Emoji system (**81 static PNGs + 2 animated GIFs**) designed specifically for Discord Dark and Light themes.

## Assets & Layout

| Path | Contents |
| --- | --- |
| `scripts/build_emojis.py` | Deterministic SVG + Pillow generator producing all icons, progress-bar pills, animated GIFs, manifest, and preview sheet |
| `scripts/sync_emojis.py` | Idempotent CLI uploader with SHA-256 diffing (`--dry-run`, `--prune`, `--force`) |
| `assets/emojis/svg/` | 83 editable source vector SVGs |
| `assets/emojis/png/` | 81 crisp 128×128 anti-aliased PNGs + 2 animated GIFs (`sz_eq_live.gif`, `sz_loading.gif`) |
| `assets/emojis/manifest.json` | Machine-readable manifest (`count`, `animatedCount`, category, file path, byte size, SHA-256 hash) |
| `assets/emojis/preview.png` | Dark/Light split contact sheet for quick visual QA |

## Categories

- **Transport (8):** `sz_play`, `sz_pause`, `sz_stop`, `sz_next`, `sz_prev`, `sz_rewind_10`, `sz_forward_10`, `sz_restart`
- **Modes & Flags (9):** `sz_loop_off`, `sz_loop_track`, `sz_loop_queue`, `sz_shuffle`, `sz_smart_shuffle`, `sz_autoplay`, `sz_mode_247`, `sz_dj`, `sz_lock`
- **Volume (6):** `sz_vol_mute`, `sz_vol_low`, `sz_vol_mid`, `sz_vol_high`, `sz_vol_down`, `sz_vol_up`
- **Features (19):** `sz_queue`, `sz_lyrics`, `sz_heart_empty`, `sz_heart_filled`, `sz_filter`, `sz_eq`, `sz_radio`, `sz_playlist`, `sz_history`, `sz_search`, `sz_sparkle_dj`, `sz_sleep_timer`, `sz_soundboard`, `sz_quiz`, `sz_wrapped`, `sz_settings`, `sz_activity`, `sz_web`, `sz_bot_orchestra`
- **Navigation (9):** `sz_first_page`, `sz_prev_page`, `sz_next_page`, `sz_last_page`, `sz_jump`, `sz_close`, `sz_trash`, `sz_edit`, `sz_more`
- **Sources (13):** `sz_src_youtube`, `sz_src_soundcloud`, `sz_src_spotify`, `sz_src_apple`, `sz_src_deezer`, `sz_src_tidal`, `sz_src_bandcamp`, `sz_src_vimeo`, `sz_src_mixcloud`, `sz_src_twitch`, `sz_src_radio`, `sz_src_direct`, `sz_src_file`
- **Status (8, incl. 2 animated):** `sz_live_dot`, `sz_ok`, `sz_warn`, `sz_error`, `sz_info`, `sz_dot_sep`, `sz_eq_live` (animated GIF), `sz_loading` (animated GIF)
- **Progress Bar (11):** `sz_pb_lf`, `sz_pb_cf`, `sz_pb_rf`, `sz_pb_hf`, `sz_pb_le`, `sz_pb_ce`, `sz_pb_re`, `sz_pb_head`, `sz_pb_live_lf`, `sz_pb_live_cf`, `sz_pb_live_rf`

## Commands

### Rebuild Assets & Preview Sheet
```bash
python scripts/build_emojis.py
```

### Preview What Would Upload (No Token Required)
```bash
python scripts/sync_emojis.py --dry-run
```

### Upload / Sync to Discord Developer Portal Application Emojis
```bash
DISCORD_TOKEN=your_bot_token python scripts/sync_emojis.py
# Flags:
#   --dry-run   Show planned creates/updates/deletes without calling Discord
#   --force     Re-upload even when SHA-256 hash matches .synced_hashes.json
#   --prune     Delete remote sz_* emojis no longer present in manifest.json
```

### Runtime Auto-Sync
By default, `SZECKBOT_AUTO_SYNC_EMOJIS=true` uploads any missing emojis on bot startup via `ensure_ui_application_emojis(bot)`. Set `SZECKBOT_AUTO_SYNC_EMOJIS=false` to manage syncing strictly via `scripts/sync_emojis.py`.

## Multi-Bot Orchestra Isolation & Graceful Fallback

- `src/szeckbot/ui/assets.py` stores resolved emoji registries per Discord `application_id` (`_REGISTRIES_BY_APP_ID`), so Primary and Worker Orchestra bots never leak custom emoji IDs across different Discord Applications.
- If Application Emojis have not been uploaded yet (or Discord is unreachable), every field in `UiEmojiRegistry` transparently falls back to crisp Unicode equivalents.
