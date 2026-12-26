# Privacy Policy Template (`docs/PRIVACY.md`)

**Project:** Szeckbot — https://github.com/e-1-s-4/szeckbot  
**Note:** Self-hosted operators must adapt contact details and retention windows to match their own deployment.

## Data Stored by Default (SQLite `v1` Clean Schema)
- **Server configuration (`guild_settings`):** Guild ID, DJ role ID, request/audit/allowed channel IDs, volume/queue/filter defaults, blocklist words, enabled/disabled source toggles, and locale.
- **Playlists & Favorites (`playlists`, `playlist_items`, `playlist_votes`, `favorites`):** User-created playlist titles, share codes, track metadata (title, artist, URL, duration, provider), and votes.
- **Playback History & Stats (`play_history`, `quiz_scores`, `skip_signals`):** Track plays, timestamps, guild/user IDs, trivia scores, and early-skip signals used to improve `/wrapped`, `/leaderboard`, and Autoplay.
- **User Preferences (`user_preferences`):** Lyrics sync offset, compact mode, locale, and `analytics_opt_out` flag.
- **Linked Accounts (`lastfm_accounts`, `spotify_accounts`):** Optional Last.fm username + encrypted session key and optional Spotify user ID/display name + encrypted OAuth tokens. Encryption uses PyNaCl SecretBox keyed from `SZECKBOT_SESSION_SECRET` (or the bot token fallback); raw tokens/keys are never returned by `/privacy export` and are deleted by `/privacy delete` or the unlink commands.
- **Queue Snapshots & Sessions (`queue_snapshots`, `guild_sessions`):** Saved queue state for restore/24-7 continuity.
- **Web/Activity Sessions:** Stored **in memory only** (`SZECKBOT_SESSION_SECRET` HMAC-signed cookie/Bearer tokens; expire after 3 days or on restart).

## What Szeckbot Does NOT Store
- Message contents (outside ephemeral request-channel queue parsing).
- Discord user passwords or raw OAuth access tokens in browser storage or database tables.
- Voice audio recordings.

## User Controls
Users can run `/privacy` to opt out of analytics (`analytics_opt_out`), and server administrators can remove guild data by clearing the database entry or contacting the host operator.
