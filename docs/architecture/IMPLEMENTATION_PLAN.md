# Implementation plan (Movie Studio + new NVIDIA PC)

Source briefs: "MASTER PROMPT — Fully autonomous AI movie generator" (2026-12-07) and its continuation "Complete
previous implementation and optimize for new NVIDIA computer" (2026-12-07). Status per requirement:
FINAL_PRODUCTION_STATUS.md. Measured results: MOVIE_GENERATION_TEST_REPORT.md, HARDWARE_BENCHMARK_REPORT.md.
Exact next step: NEXT_TASK.md.

## Phase A — current PC (CPU only)

| # | Step | State |
|---|---|---|
| A1 | Audit both briefs | done (FINAL_PRODUCTION_STATUS.md) |
| A2 | Thai removal + language registry | done (commit 2bfd2f9) |
| A3 | Movie projects, screenplay, story memory (DB v19) | done; live Khmer 3-minute screenplay tested |
| A4 | Khmer generation fixes: topic planner (English → translate → script check), screenplay translation batching/cache | done |
| A5 | Hardware Manager, profiles, NVENC selection, Hardware page | done |
| A6 | GPU Compose override, low-VRAM image settings, Whisper CPU fallback | prepared (needs the new PC) |
| A7 | Storage budgets, free-space guard, safe cleanup | done |
| A8 | Windows start/stop/autostart scripts | done |
| A9 | Encrypted migration export/import | done (sample test); real-data dry run before the move |
| A10 | Character library + reference sheets + per-character voices (Edge TTS, VoxCPM optional) | done 2026-12-07 (VoxCPM voices, uploaded voice clips: not yet) |
| A11 | Storyboard versions; scene-level render jobs with cache, pause/resume, single-scene regeneration | done 2026-12-07 |
| A12 | Movie audio: dialogue + narration + music + SFX mix, ducking; Khmer subtitles; titles and credits | done 2026-12-07 (SFX = synthesised ambience beds; no per-event sound effects) |
| A13 | Movie assembly + movie QC + automatic scene repair | done 2026-12-08 (assembly in A12; QC + safe repairs in A13) |
| A14 | Poster, 30-second trailer, 3 promotional reels; Telegram approval per movie/trailer/reel | done 2026-12-08 (trailer, posters, reels; owner review per piece on Telegram/web) |
| A15 | Series / episodes (shared universe memory already in the DB) | |
| A16 | Production time estimator from measured scene benchmarks | |
| A17 | Acceptance: 3-minute Khmer movie on CPU; then 5–10 minutes | |
| A18 | Master Agent / Growth / Monetization integration of movies | |

## Phase B — new PC (after it arrives)

1. NVIDIA driver, WSL2, Docker GPU (`scripts\check-gpu.ps1`).
2. Migration import, `scripts\start-studio.ps1`, verify data.
3. NVIDIA_LOW_VRAM profile; benchmarks: Ollama, image model, Whisper, voices, NVENC (`scripts\benchmark-hardware.ps1`).
4. Evaluate lightweight animation / image-to-video models (owner approval before any large download).
5. Acceptance movies with measured time, RAM, VRAM, storage.

Rules carried over: no paid APIs, no cloud hosting, Telegram-only approval, nothing published without the owner, no
Thai, no invented results.
