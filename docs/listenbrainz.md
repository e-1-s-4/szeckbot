# ListenBrainz Scrobbling

Szeckbot can submit Now Playing updates and listens to [ListenBrainz](https://listenbrainz.org/)
for linked listeners, using the same "actively listening in voice" model as Last.fm.

## Setup

1. Find your personal user token at <https://listenbrainz.org/settings/>.
2. Run `/listenbrainz link`. Szeckbot opens a private modal so the token is never posted in a
   channel; paste the token there.
3. Szeckbot validates it against the ListenBrainz API, stores it encrypted at rest using
   `SZECKBOT_SESSION_SECRET`, and saves your ListenBrainz username.

If `SZECKBOT_SESSION_SECRET` is not configured, linking is refused with a clear message.
A changed secret marks the stored link as **needs relink** rather than silently discarding it.

## Commands

- `/listenbrainz link` — Open a private modal and link your ListenBrainz account.
- `/listenbrainz status` — Show linked username, relink state, and whether scrobbling is enabled.
- `/listenbrainz scrobbling enabled:<true|false>` — Pause or resume shows/listens without unlinking.
- `/listenbrainz unlink` — Delete the stored token and linked username.

## When Listens Send

- Now Playing is submitted when a music track starts.
- A listen is submitted when playback ends and the track meets ListenBrainz/Last.fm-style
  eligibility (tracks longer than 30 seconds must be played for at least half their duration or
  4 minutes; shorter tracks need the full duration).
- Only undeafened human members currently in the bot's voice channel receive updates; bots,
  deafened members and users outside the channel do not.
- Radio, TTS, soundboard, quiz audio, podcasts, live streams and explicitly non-scrobblable
  metadata are skipped.
- Respects per-user `/listenbrainz scrobbling` and `/privacy` export/delete (tokens are never
  included in exports; only username and relink state are listed).

## Security

- ListenBrainz requests are restricted to `api.listenbrainz.org` with peer-IP verification and
  no redirects on listen submission; tokens are sent only in the `Authorization` header and are
  never logged.
- ListenBrainz requires no bot-level API key: each Discord user brings their own token, and the
  feature is fully self-hosted with no third-party OAuth callback.
