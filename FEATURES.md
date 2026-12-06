# Features (v0.5.0) and their verification status

Legend: **live** = run for real in this project (native or Docker) · **mock** = automated tests with mocked
network/provider · **impl** = implemented, not tested · **blocked** = needs credentials / approval / hardware.

| Area | Feature | Status |
|---|---|---|
| Reels | One-click reel (topic → script → visuals → voice → captions → music → MP4), EN/KM | live (v0.4.7 regression) |
| Reels | Text/Image to Reel editor, storyboard, captions (Khmer-safe wrapping), transitions, effects, brand | live |
| Reels | Long video → shorts (scene/energy analysis, transcript, crop/face track) | live (face track: fixture only) |
| AI video | Text-to-Video with provider/model/duration/aspect/resolution/style/camera/motion/seed/negative | mock (stand-in provider); only ComfyUI left (cloud adapters removed 2026-12-06), live **blocked** (no ComfyUI server/GPU) |
| AI video | Image-to-Video (ComfyUI workflow) | ComfyUI impl, not tested |
| AI video | FREE_ONLY, budget, approval, daily limits, cache, resume after restart, auto fallthrough | mock |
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
