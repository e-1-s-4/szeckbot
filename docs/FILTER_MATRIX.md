# Audio Filter & Feature Parity Matrix (`docs/FILTER_MATRIX.md`)

**Repository:** https://github.com/e-1-s-4/szeckbot  
**Enforced by:** `map_filter_to_lavalink()` and `select_backend_for_profile()` in `src/szeckbot/audio/backend.py`

Szeckbot **never silently drops** a filter or playback feature. When `SZECKBOT_AUDIO_BACKEND=lavalink` is opted in, any preset or capability marked **Route → FFmpeg** automatically routes to `FFmpegAudioBackend`.

| Filter / Feature | FFmpeg Backend | Lavalink v4.2+ Mapping | Routing Decision |
| --- | --- | --- | --- |
| `off` | Passthrough | `{}` (empty filters) | Lavalink OK |
| `bassboost` | `equalizer=f=60/120` + `alimiter (level=disabled)` | `equalizer` bands `0: 0.25, 1: 0.20` | Lavalink OK |
| `bassboost_high` | `equalizer=f=50/100/200` + `alimiter (level=disabled)` | `equalizer` bands `0: 0.45, 1: 0.35, 2: 0.20` | Lavalink OK |
| `treble` | `equalizer=f=8000/12000` + `alimiter (level=disabled)` | `equalizer` bands `8: 0.22, 9: 0.18` | Lavalink OK |
| `nightcore` | `asetrate=48000*1.25,aresample=48000` | `timescale: { speed: 1.25, pitch: 1.25, rate: 1.0 }` | Lavalink OK |
| `vaporwave` | `asetrate=48000*0.80,aresample=48000` | `timescale: { speed: 0.80, pitch: 0.80, rate: 1.0 }` | Lavalink OK |
| `daycore` | `asetrate=48000*0.85,aresample=48000` | `timescale: { speed: 0.85, pitch: 0.85, rate: 1.0 }` | Lavalink OK |
| `chipmunk` | `asetrate=48000*1.40,aresample=48000` | `timescale: { speed: 1.40, pitch: 1.40, rate: 1.0 }` | Lavalink OK |
| `8d` | `apulsator=hz=0.125` | `rotation: { rotationHz: 0.125 }` | Lavalink OK |
| `tremolo` | `tremolo=f=4.0:d=0.6` | `tremolo: { frequency: 4.0, depth: 0.6 }` | Lavalink OK |
| `vibrato` | `vibrato=f=6.0:d=0.5` | `vibrato: { frequency: 6.0, depth: 0.5 }` | Lavalink OK |
| `party` | `equalizer=f=60/120/8000` + `vibrato` + `alimiter (level=disabled)` | `equalizer` `0/1/8` + `vibrato` | Lavalink OK |
| `karaoke` | `stereotools=mlev=0.03` | `karaoke: { level: 1.0, monoLevel: 1.0, filterBand: 220.0, filterWidth: 100.0 }` | Lavalink OK |
| `soft` | `lowpass=f=4500,equalizer=f=300` | `lowPass: { smoothing: 16.0 }` | Lavalink OK |
| `pop` | 10-band Pop EQ curve | `equalizer` bands `0..9` | Lavalink OK (asymmetric negative clamp noted) |
| `rock` | 10-band Rock EQ curve | `equalizer` bands `0..9` | Lavalink OK (asymmetric negative clamp noted) |
| `jazz` | 10-band Jazz EQ curve | `equalizer` bands `0..9` | Lavalink OK (asymmetric negative clamp noted) |
| `classical` | 10-band Classical EQ curve | `equalizer` bands `0..9` | Lavalink OK (asymmetric negative clamp noted) |
| 10-band Graphic EQ | `equalizer` per band (`[-12, +12]` dB) | `equalizer` bands `0..9` (`gain / 12.0` clamped `[-0.25, 1.0]`) | Lavalink OK (asymmetric negative clamp noted) |
| Custom `speed` / `pitch` / `bass` / `treble` | `asetrate` + `_atempo_chain` + EQ | `timescale` + `equalizer` | Lavalink OK |
| `loudnorm` | `loudnorm=I=-16:TP=-1.5:LRA=11` | Not native in stock Lavalink | **Route → FFmpeg** |
| `lofi` | `asetrate=0.96,highpass,lowpass` | Approximate only without custom filter plugin | **Route → FFmpeg** |
| `compressor` | `acompressor=threshold=-18dB:...` | Not native in stock Lavalink | **Route → FFmpeg** |
| `slowed_reverb` | `asetrate=0.85,aecho=...` | No native reverb/echo | **Route → FFmpeg** |
| `echo` | `aecho=0.8:0.75:260:0.35` | No native echo/reverb | **Route → FFmpeg** |
| `wide` | `extrastereo=m=1.75` | Not equivalent to `channelMix` | **Route → FFmpeg** |
| Custom `reverb` / `stereo_width` | `aecho=...` / `extrastereo=m=...` | No native equivalent | **Route → FFmpeg** |
| `mono` | `pan=mono\|c0=0.5*c0+0.5*c1` | Not forced via `channelMix` yet | **Route → FFmpeg** |
| `vocal_boost` | Mid-range EQ curve | Marked FFmpeg-only to match exact curve | **Route → FFmpeg** |
| `electronic` | 10-band EQ + `compressor` | Triggers `compressor` flag | **Route → FFmpeg** |
| Crossfade fade-in | `afade=t=in:st=0:d=...` | Not native | **Route → FFmpeg** |
| `/quiz` clip-accurate seek | FFmpeg `-ss` + duration cap | Not verified | **Route → FFmpeg** |
| `/soundboard` interrupt | Pause + ephemeral clip + resume | Not verified | **Route → FFmpeg** |

> **Discord Select menu limit:** Discord allows at most 25 options per `Select` menu. The Now-Playing panel dropdown and `EffectsModal` expose 25 curated presets; `compressor` and `mono` remain available via `/filter preset <name>` and in the Web Console / Activity.

