# Opt-in Weekly Server Recap

Server managers can opt a guild into an automatic weekly listening recap posted to a chosen
text channel. The feature is **off by default** and requires no bot-level API keys.

## Commands

- `/setup weeklyrecap channel:#recaps` — Enable weekly recaps in that channel. Szeckbot checks
  it has **Send Messages** and **Embed Links** permissions in the channel before saving.
- `/setup weeklyrecap` (omit `channel`) — Disable weekly recaps for the server.
- `/settings view` shows the current recap channel (or `Disabled`).
- Web dashboard settings include **Weekly Recap Channel ID** with the same validation and
  audit logging as other setting changes.

Requires **Manage Server** (or Administrator). Changes are written to the server audit log
when an audit channel is configured and only server managers can edit them via the dashboard.

## Schedule and Delivery

- Recaps cover the previous Monday 00:00 UTC through Sunday 23:59:59 UTC.
- They are scheduled for **Mondays 09:00 UTC** with a **48-hour catch-up window** so a restart
  or short outage on Monday still delivers that week's recap.
- Delivery is idempotent per guild/week (`weekly_recap_last_week` in `guild_settings`), so
  overlapping ticks or restarts never double-post.
- Quiet weeks with zero recorded plays are marked handled and skipped to avoid channel spam.
- If the channel is missing, permissions were revoked, or Discord rejects the post, the error
  is logged and the guild retries on the next 30-minute check within the grace window.
- Recaps respect the server locale and use existing play history, so users who opted out of
  analytics via `/privacy optout` do not record new plays and do not appear in future recaps.

## Content

The embed shows total plays, total listen time, top source, top tracks, and top artists for the
completed week. Track/artist names are Discord-Markdown sanitized before display.

## Privacy and Data

- No new personal data is stored for weekly recaps; they aggregate existing `play_history` rows.
- Disabling via `/setup weeklyrecap` or clearing the web settings field stops future posts.
