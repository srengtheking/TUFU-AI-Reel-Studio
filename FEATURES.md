# Features (v0.5.0) and their verification status

Legend: **live** = run for real in this project (native or Docker) · **mock** = automated tests with mocked
network/provider · **impl** = implemented, not tested · **blocked** = needs credentials / approval / hardware.

| Area | Feature | Status |
|---|---|---|
| Reels | One-click reel (topic → script → visuals → voice → captions → music → MP4), EN/KM | live (v0.4.7 regression) |
| Reels | Text/Image to Reel editor, storyboard, captions (Khmer-safe wrapping), transitions, effects, brand | live |
| Reels | Long video → shorts (scene/energy analysis, transcript, crop/face track) | live (face track: fixture only) |
| Reels | Long video → reels from a **link** (direct file, public Google Drive, YouTube/Facebook/TikTok/Vimeo via yt-dlp) or upload/library: auto import → transcript → highlights → 10 × 30–60 s 9:16 clips with face tracking, captions, titles, hashtags; batch links, pause/resume, ZIP, schedule with approval (URL_IMPORT.md) | **live** 2026-12-06: direct link (archive.org, 10 clips), Khmer auto-detect + captions, 30-min source with restart recovery, YouTube metadata probe; platform downloads and Drive: mock only |
| AI video | Text-to-Video via Hugging Face Spaces (LTX-Video distilled, free ZeroGPU) | **live** 2026-12-06 (anonymous, 480×832 1.9 s clip) + mock |
| AI video | Image-to-Video via Hugging Face Spaces (LTX, Wan 2.2 14B) | **live** 2026-12-06 (Wan 2.2, free token, 480×832 3 s clip in 45 s) + mock |
| AI video | Remote ComfyUI templates Wan 2.2 TI2V 5B / LTX-Video 2B (+ custom workflow), server node/model check | mock; live **blocked** (no GPU server) |
| AI video | Kaggle notebook provider (official CLI, private notebook, weekly GPU budget) | mock; live **blocked** (no Kaggle credentials) |
| AI video | Google Colab manual notebook (.ipynb download, import result to media library) | mock (notebook parsed); not run on Colab |
| AI video | FREE_ONLY (trials blocked), budget, approval, daily limits, cache, resume after restart | mock |
| AI video | Free quota tracking, automatic fallback between free providers, job pause until quota reset | mock (worker pause/resume tested) |
| Movie | AI movie: premise → characters + scenes → free AI clips / cinematic stills → narrated MP4, EN/KM, character sheet + fixed seed + reference start frame, pause or fallback on quota | mock AI script/provider, **real FFmpeg renders** (offline EN and KM) |
| Effects | Dolly, pseudo-parallax (2.5D from a still), film flicker; cinematic grade, letterbox, vignette, grain | live (FFmpeg, frames inspected) |
| Voice | Piper TTS (local CPU, offline), voice download with licence card; no Khmer voice exists | live native (en_US-lessac-medium) + mock |
| AI video | Explicit labelled fallbacks (animated still, stock) | mock (animated still rendered with real FFmpeg) |
| AI video | One-click "AI video: prefer / only", image-to-video scenes, per-scene labels | mock (real render) |
| AI video | AI Providers page: status, cost class, usage, last error, enable, test, encrypted key entry | live UI (browser), mock API |
| Images | AI image generator page (local LCM / ComfyUI) | live (v0.4.3 backend), UI browser-checked |
| Publishing | OAuth (state, PKCE for Google, paste-to-finish for HTTPS redirects), encrypted tokens, refresh | mock; live **blocked** (no developer apps) |
| Publishing | YouTube resumable upload, privacy, publishAt, AI disclosure, thumbnail, statistics | mock; live blocked |
| Publishing | Facebook Page Reels 3-step upload, draft/published/scheduled, spec validation | mock; live blocked |
| Publishing | TikTok creator info, Direct Post (UX rules), inbox draft, chunked upload, status | mock; live blocked |
| Publishing | Publish jobs: approval, idempotency, atomic claims, backoff, crash resume, per-platform isolation | mock |
| Scheduler | Asia/Phnom_Penh slots (07/12/19 ×3), weekly, catch-up window, no backlog, daily limit, pause/resume | mock |
| Scheduler | Topic suggestions with dedupe (Ollama or offline list), post metadata generation | mock (offline); Ollama path impl |
| UI | Sidebar with all sections, Generate Video button, EN/KM, Social Accounts, Auto Publisher, Content Calendar, History, Analytics, Settings | live (browser, native dev server) |
| Analytics | YouTube statistics; Facebook/TikTok reported as unavailable (permissions not requested) | mock |

Not implemented (honest list): voice cloning page beyond the existing Voices presets (VoxCPM2 cloning with consent
lives on the Voices page), a separate intro/outro editor and loudness normalisation step for publishing, platform
analytics for Facebook/TikTok, TikTok/Facebook cancel of an in-progress remote post.
