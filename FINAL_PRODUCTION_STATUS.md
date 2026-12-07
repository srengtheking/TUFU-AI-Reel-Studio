# Production status and feature audit

Updated 2026-12-07. Status words: **Live** = tested with real services on this PC; **Implemented** = built, covered
by automated tests, not live-tested; **Partial** = some of the requested scope exists; **Missing** = not built;
**Blocked** = needs something only the owner can provide.

This is not a "ready" statement. The AI Movie Studio brief (2026-12-07) is mostly **Missing** and will be built in
phases (order below).

## Existing features

| Feature | Status | Notes |
|---|---|---|
| Text to Reel, Image to Reel, One-click reel | Live | many renders; 1080×1920 H.264/AAC |
| Long Video to Reels (uploads, direct links) | Live | Khmer + English, 30-min source tested |
| AI Video Translator (subtitles + dub) | Implemented | Thai removed; 8 targets via Edge TTS |
| AI Social Media Assistant (titles, hashtags, review, chat) | Implemented / partly Live | |
| AI Master Agent (daily research → plan → script → fact check → render → QC → metadata → approval) | Live (one agent video 2026-12-07) | topic planner produced garbled Khmer topics twice (open) |
| Telegram approval (pairing, cards, buttons, approve → publish) | Live | TELEGRAM_ONLY set on this install |
| Production autopilot: QC, auto repair, supervisor, 7-day trial | QC + loudness repair Live; supervisor Live checks; trial Implemented (not run) | |
| YouTube publishing + analytics | Live (private uploads) | public needs explicit approval per video |
| Facebook, TikTok publishing | Implemented, **Blocked** | developer apps + accounts not connected |
| Growth engine, content memory, planner | Partial | uses real analytics; no controlled experiments |
| Monetization center, payouts, revenue records | Implemented | revenue only from owner entries / imports; none recorded |
| Backups (SQLite + data) | Implemented | `scripts/backup.ps1` / `restore.ps1`; daily backup in agent; restore test not repeated |
| Windows startup | Partial | Docker `restart: unless-stopped`; autostart scripts from the brief not written yet |
| Language registry, Thai removed | Implemented | `app/languages.py`, 20 regression tests |

## AI Movie Studio brief (sections 7–66)

| Area | Status | What exists today |
|---|---|---|
| Short AI movie (premise → characters → scenes → MP4) | Implemented, Live once | `app/movie.py`, page *AI movie*: up to 180 s / 12 scenes, character sheet in every prompt, one seed, AI clips from free providers when available, otherwise labelled animated stills (Ken Burns, dolly, 2.5D parallax) |
| Movie projects DB, wizard, durations 1–90 min | Missing | single render job only |
| Screenplay (acts, chapters, dialogue), story memory | Missing | narration-only scene list |
| Character library, reference sheets, character voices | Missing | per-movie character sheet; no library, no per-character voice |
| Storyboard versions, scene-level render cache and regeneration | Missing | whole movie re-renders |
| CPU animation engine | Partial | camera moves, parallax, transitions, grade/grain/flicker; no character animation, no lip sync |
| Real AI video (Wan 2.2 / LTX) | Partial, **not on this hardware** | only via free remote Hugging Face Spaces / ComfyUI when reachable; no local GPU |
| Movie audio (dialogue, SFX, ducking) | Partial | narration, music, loudness normalisation; no dialogue mix / SFX library |
| Trailers, posters, movie-to-reels | Missing (movie-specific) | Long Video to Reels can cut any MP4 |
| Series / episodes | Missing | |
| Telegram movie approval (movie, trailer, each reel separate) | Partial | per-video approval exists; no movie-specific card / segmented review copies |
| Production time estimator | Missing | |
| Storage management dashboard | Missing | disk check in supervisor only |

## Next phases (dependency order)

1. Movie project database + screenplay generator + story memory (scene-by-scene, Ollama, offline template fallback).
2. Character library + per-character Edge TTS voices.
3. Storyboard with versions; scene-level rendering with cache and single-scene regeneration.
4. Movie assembly (titles, credits, dialogue + narration + music mix), QC per scene and per movie.
5. Trailer, poster and promotional reels from a finished movie; Telegram movie/trailer/reel approvals.
6. First acceptance movie: 3-minute Khmer short (two characters), measured production time and resources.
7. Windows autostart scripts, storage dashboard, production time estimator.
