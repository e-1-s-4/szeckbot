# Podcast RSS/Atom Playback

Szeckbot can play audio episodes from public Podcast RSS 2.0, RSS 1.0/RDF, and Atom feeds.

## Commands

- `/podcast episodes feed_url:<url> [limit]` — list recent episodes (newest first as ordered by the feed).
- `/podcast play feed_url:<url> [episode]` — queue episode by 1-based number or title substring (default newest, `1`).
- `/podcast latest feed_url:<url>` — queue the newest episode.
- `/podcast progress [feed_url]` — show your saved resume positions.
- `/podcast reset [feed_url]` — clear one feed's or all of your podcast resume positions.

## Resume Behavior

- Positions are stored per user and episode in SQLite (`podcast_progress`) whenever an episode ends,
  is skipped, is stopped, or during periodic session snapshots (about every 30 seconds).
- When you queue the same episode again, playback automatically starts from the saved position.
- Finishing within 10 seconds of the end clears the saved position; `/privacy export` includes it and
  `/privacy delete` removes it.

## Limits and Security

- Feed and audio URLs are validated with the SSRF guard (public HTTP/HTTPS only; redirects revalidated).
- Feed XML is capped at 3 MiB/100 episodes, rejects DOCTYPE/entity declarations, and external
  entity expansion is never performed.
- Server settings apply as on `/play`: source policy (`podcast` key), channel whitelist, DJ-only mode,
  queue lockdown, blocklist, max track duration, queue size, per-user limits, and the play cooldown.
- Podcast episodes are not sent to Last.fm (music scrobbling); they are eligible for browser
  listen-along in the Activity when open audio URLs are used.

## Graceful Failures

Invalid XML, non-podcast XML, empty feeds, HTTP errors, blocked private/local audio URLs, and timeouts
return clear embed errors without leaving the interaction pending.
