# TUFU AI Reel Studio — coding agent instructions

## Mission
Continue the existing repository into a reliable, local-first AI reel creation studio. Act as a senior Python, React and video-processing engineer. Implement and test actual code, not just plans. Preserve existing working features and user data. Target Windows 11 with Docker Desktop (Linux containers), CPU-first; optional GPU acceleration. No mandatory paid APIs, subscriptions or cloud hosting. Support English and Khmer (km-KH) in narration, captions and UI. Keep the product name TUFU AI Reel Studio.

## Existing baseline (inspect before changing)
- `app/main.py`: FastAPI, SQLite job state, single ThreadPoolExecutor, FFmpeg/ffprobe, Ollama script generation, Edge TTS, static media and frontend.
- `frontend/src.jsx`, `index.html`, `package.json`: basic React form, polling, video preview/download.
- `Dockerfile`, `compose.yaml`, `requirements.txt`, `README.md`: existing deployment.
- API: POST `/api/jobs` (multipart: mode=text/image/long, topic, lang=en/km, seconds, generate, narrate, images, video, music); GET `/api/jobs/{id}`; GET `/api/health`.
- Local URL http://localhost:8090; Ollama model qwen2.5:3b; persistent `data/`.
- Text mode currently uses a solid background if no images are supplied; image mode uses zoom; long mode splits consecutive clips and center-crops. Captions are approximate. No verified end-to-end Docker/online TTS/Ollama test yet. Do not claim these limitations are resolved until tested.

## Operating rules
1. Inspect repository, git status, dependencies, available RAM/GPU/disk, Docker and FFmpeg. Do not assume hardware or credentials. Establish baseline tests first.
2. Create `PROGRESS.md` with phases, tasks, actual test evidence, blockers and next action. Update it after each milestone; resume from it in later sessions. Keep this instruction file intact unless asked.
3. Work in small tested increments. Do not stop after planning. Continue through phases while feasible; if an external dependency blocks a task, implement a useful fallback and proceed with independent tasks.
4. Do not delete user data, overwrite original media, reset git, push remotely, install system-wide software, download large models, or expose services publicly without approval. Never invent test results, provider capabilities or credentials. Do not hardcode secrets. Use `.env.example` and gitignore local data and secrets.
5. Prefer maintainable modules, typed Python, clear API errors, migrations, reproducible pinned dependencies, and readable React components. Avoid unnecessary microservices. Keep existing API compatibility where practical and document changes.
6. All media must be user-owned or licensed for intended use. Track asset source/license; do not scrape restricted platforms, bypass access controls or automatically publish content without approval.

## Target architecture
FastAPI routes -> validation/project service -> persistent job queue -> rendering worker -> provider adapters (script, visual, TTS, transcription) -> FFmpeg -> local storage. Keep SQLite initially; use a separate worker and durable queue with atomic claims, cancellation and restart recovery. Add Redis/PostgreSQL only if justified. React UI communicates via API and polling or SSE. Bind host ports to localhost. Provide CPU default and optional GPU Compose profile.

## Phase 1 — Stabilize existing MVP
- Run baseline API, frontend build and FFmpeg smoke tests. Inspect Dockerfile and Compose; verify fonts, writable volume, health checks and model connectivity.
- Refactor monolithic backend into config, API, schemas, repositories, jobs, providers and media modules without breaking the three modes.
- Validate uploads using file signatures/ffprobe, limits on bytes, count, dimensions, duration and total job size; reject unsupported/corrupt files; clean partial uploads. Use generated paths and subprocess argument arrays; escape subtitle filter paths safely across OSes. Prevent path traversal and restrict media serving to intended outputs.
- Add job history, status, cancellation, retries, timeouts, cleanup, disk quota and meaningful progress. Avoid duplicate claims and preserve completed jobs across restart.
- Fix duration rounding, audio padding/trimming, silent clips, rotation metadata, aspect ratio and missing streams. Produce H.264 yuv420p MP4, AAC when audio exists, faststart, 1080x1920 at 30fps; offer 720x1280 preview. Verify with ffprobe.
- Add pytest unit/integration tests using small generated fixtures and mocked providers; real FFmpeg smoke tests for all modes, failure cases and restart behavior.

## Phase 2 — AI text/image to reel
- Define validated storyboard JSON: scene id, narration, visual prompt, duration, asset, transition, caption cues. Generate via Ollama; handle malformed responses and unavailable model. Allow manual editing and offline manual scripts.
- Provide selectable visual providers: uploaded assets, local procedural templates, optional licensed stock search (user-supplied key if required), optional local ComfyUI/Stable Diffusion. No paid provider required. Do not silently label a static background as AI-generated imagery.
- Add image pan/zoom, transitions, overlays, scene timing and optional local image-to-video provider only if compatible hardware/model is available. Distinguish animated stills from genuine generative motion. Do not download large weights without approval; document license and requirements.
- TTS adapter: Edge TTS optional online unofficial service, user-uploaded audio, optional verified local English/Khmer voice model. Do not promise offline Khmer TTS without testing a suitable model. Support voice selection, speed and preview; actionable errors and manual fallback.
- Add synchronized captions using provider timing where available or local Whisper/faster-whisper transcription/alignment; allow editing SRT/VTT and ASS styles. Khmer Unicode shaping and line breaks must be visually checked with Noto Sans Khmer/libass. Avoid splitting grapheme clusters. Support safe caption margins, music volume, ducking and fades.

## Phase 3 — Long video to intelligent reels
- Transcribe local uploads with optional faster-whisper CPU int8/GPU; support Khmer and English, timestamps and editable transcript. Model downloads opt-in.
- Generate candidate highlights from transcript and scene boundaries; score relevance, coherence and hook strength with Ollama or deterministic fallback. No claims of guaranteed virality.
- Provide clip selection, start/end editing, 15/30/60/90-second presets, center/fit crop and optional local face/subject tracking with smooth reframing. Preserve original audio, optionally add captions and music. Retain manual duration splitting when AI unavailable.

## Phase 4 — Professional React studio
- Build responsive dashboard, project library, creation wizard for all three modes, storyboard editor, scene reorder, media library, preview player, simple timeline, trim controls, caption editor, voice/music controls, templates, brand colors and optional watermark.
- English/Khmer UI toggle, accessible labels, keyboard navigation, loading/error/empty states, upload progress, job history, cancel/retry, individual and batch downloads.
- Export presets: 9:16 default, optional 1:1 and 16:9. Keep previews lightweight and avoid unnecessary rerenders. Validate frontend builds and use browser tests if available.

## Phase 5 — Local release and optional automation
- Docker Compose startup, health checks, persistent data, backup/restore instructions, model setup, Windows PowerShell commands, native development steps, troubleshooting, `.env.example` and documented resource limits.
- Add batch generation and local content calendar/export metadata. Social publishing is optional and disabled by default; only official APIs with user credentials and explicit approval. Do not require it for local release.
- Add CI checks for lint, tests and frontend build; package release without secrets, generated videos, model weights, node_modules or virtual environments.

## Acceptance criteria
- Clean checkout builds using documented commands; `/api/health` works and UI loads at localhost:8090.
- Text, image and long-video modes each produce playable MP4 using free/manual paths without API keys. Ollama and online TTS tested separately when available; unavailable providers fail clearly or use explicitly selected fallback.
- Verify dimensions, duration tolerance, codecs, audio streams and subtitles; visually inspect English and Khmer captions and report any unverified cases.
- Job progress/history survive page reload; restart recovery, cancellation and invalid upload tests pass. No accidental exposure of raw uploads or secrets.
- All available tests run; record exact commands, results and skipped checks in `PROGRESS.md`. README matches actual functionality. Do not call the project complete while required acceptance tests fail.

## Starting commands (verify against repository)
```powershell
docker compose config
docker compose up -d --build
docker compose exec ollama ollama pull qwen2.5:3b
curl.exe http://localhost:8090/api/health
docker compose logs --tail=100 studio
```
The model pull requires approval if not already installed. If Docker is unavailable, run native Python/Node tests and clearly record the limitation. Native baseline: Python 3.12, Node 22, FFmpeg/ffprobe, Noto Sans Khmer; install dependencies in isolated environments.

## First task now
Read this file, README and actual source. Create PROGRESS.md, run feasible baseline checks, then implement Phase 1. Continue in order, prioritizing a working end-to-end local app over speculative AI integrations. At the end of each session report changed files, actual tests, blockers and the exact next task. Ask only when a consequential decision, permission, credential or hardware requirement cannot be resolved safely.
