# Accessibility Statement

Szeckbot aims to make music playback, queue management, and server administration usable for everyone across the **Companion Web Console (`/`)**, the **Discord Activity (`/activity`)**, and **Discord slash commands**.

Our target for web surfaces is **WCAG 2.1 Level AA**.

## Implemented Accessibility Features

### Keyboard Navigation & Focus Management
- **Skip link:** A keyboard-visible **Skip to main content** link jumps directly to `#main-content` on both the Web Console and Discord Activity.
- **Visible focus indicators:** Global `:focus-visible` outlines (`2px solid`, `2px` offset) ensure keyboard focus is clearly visible across dark surfaces.
- **Modal focus trapping:** Dialogs and modals (Shortcuts, Playlist Editor, Karaoke Stage, Dislikes Manager) use `hooks/use-modal-focus.ts` to trap focus, support `Escape` dismissal, and expose `aria-modal="true"`.
- **Protected shortcuts:** Global playback shortcuts (`Space`, `←`/`→`, `M`) automatically yield when typing in inputs/textareas/selects, activating interactive controls, or interacting with an open modal.

### Screen Readers & Semantic Landmarks
- Proper `<header>`, `<nav>`, and `<main id="main-content">` landmarks across the Web Console and Discord Activity.
- Live status and error announcements using `role="alert"`, `role="status"`, and `aria-live="polite"` / `"assertive"`.
- Screen-reader-only (`sr-only`) announcements for queue and reorder state updates.
- Decorative animated emoji bursts in the Activity are marked `aria-hidden="true"` to prevent unnecessary screen reader chatter.
- Accessible names (`aria-label`) on icon-only buttons, form selects, and dismiss controls.

### Visual Comfort & Reduced Motion
- Respects `@media (prefers-reduced-motion: reduce)` by disabling smooth scrolling and compressing animations/transitions across the app.
- High-contrast dark palette (`#F1F5F9` foreground on `#0B0E14` background), `tabular-nums` for timers/durations, and self-hosted fonts (`Plus Jakarta Sans` and `JetBrains Mono`) with `font-display: swap`.

### Discord Bot & Internationalization
- Every user-facing interactive embed and error includes readable text descriptions rather than relying on color or custom emojis alone.
- Interface text supports 5 locales (`en`, `es`, `pt-BR`, `fr`, `de`).

## Known Limitations

- The **Discord Activity** runs inside Discord's embedded iframe; some screen reader virtual cursor and zoom behaviors are controlled by the Discord desktop/mobile client.
- Canvas-based **Web Audio FFT visualization** is decorative; playback status, timestamps, and level indicators are also exposed as text.
- Manual screen-reader testing (NVDA, VoiceOver, TalkBack) on the latest release has **not** yet been completed in this environment.

## Reporting Accessibility Barriers

If you encounter a barrier, please open an [Accessibility Report](https://github.com/e-1-s-4/szeckbot/issues/new?template=accessibility.yml) with the affected surface, browser/OS, and assistive technology used. We prioritize keyboard traps, missing labels, and unreadable contrast issues.
