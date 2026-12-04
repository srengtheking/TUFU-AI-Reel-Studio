# TUFU AI Reel Studio — Progress

Last updated: 2026-12-04 (session 1). Resume from **Next action** at the bottom.

## Environment (inspected 2026-12-04)
- Windows 11 Pro, 16 logical CPUs, 15.5 GB RAM, **no NVIDIA GPU** (`nvidia-smi` absent). Free disk: C 249 GB, D 89 GB.
- Docker Desktop server 29.7.2, Compose v5.4.0. Image `ollama/ollama:latest` already present locally.
- Native: Python 3.14.7 (no 3.12 on host; Docker uses 3.12), Node 24.19 / npm 11.17, FFmpeg 9.1 (gyan full build, libass/harfbuzz), git 2.55.
- Native Ollama 0.40.19 installed, **no models pulled**. Internet reachable.
- Khmer fonts on host: Khmer OS family, Khmer UI (no Noto Sans Khmer natively; Docker image uses `fonts-noto-core`).
- Repo was **not** a git repository: initialised locally (no remote) with a baseline commit `8abe406` of the original MVP.

## Baseline (original MVP, before changes)
- `npm run build` OK; `GET /api/health` OK.
- Text job natively on Windows **failed**: `subtitles` filter could not parse the Windows path (`Unable to parse "original_size"`), i.e. subtitle path escaping bug. No Docker test of the original was done.

## Phase status

| Phase | Status | Notes |
|---|---|---|
| 1 Stabilize MVP | **Done (native verified; Docker see below)** | Modular backend, validation, durable queue, cancellation, retries, recovery, output verification, tests |
| 2 Text/Image → Reel | **Mostly done** | Storyboard JSON + editor, Ollama/template/manual scripts, Edge TTS with sentence timing, transitions, overlays, ASS captions (Khmer-safe), music ducking, brand/watermark/logo. Not done: generative image/video providers (ComfyUI/SD), stock search, offline TTS |
| 3 Long → Reels | **Mostly done** | Scene + audio-energy analysis, heuristic highlight scoring, optional Ollama re-rank, optional faster-whisper transcript, clip editing, center/fit/face-track crop, captions from editable transcript, music. Transcription not tested with a real model (not installed/downloaded) |
| 4 React studio | **Done (browser-tested core flows)** | Dashboard, wizard for 3 modes, storyboard editor (reorder/drag, timeline, cue editor, SRT import), media library with license fields + upload progress, voice preview, music/caption/brand controls with live caption preview, projects/history with cancel/retry/delete/duplicate/batch ZIP, batch generation, calendar + CSV, system status, EN/KM UI toggle |
| 5 Release | **In progress** | Compose (studio + worker + ollama, healthchecks, localhost binding, resource limits), GPU override file, `.env.example`, backup/restore/package/dev scripts, CI workflow (not run on GitHub) |

## Architecture (implemented)
`app/main.py` (app factory, SPA serving) → `app/api.py` (routes) → `app/schemas.py` (pydantic validation) → `app/repository.py` (SQLite jobs/assets, atomic `BEGIN IMMEDIATE` claims) → `app/worker.py` (embedded thread or `python -m app.worker`, heartbeats, stale-job recovery) → `app/context.py` (progress/cancel/timeout) → `app/media/{render,long,captions,ffmpeg}.py` → providers `app/providers/{ollama,script,tts,visual,transcribe}.py`. Migrations via `PRAGMA user_version` (`app/db.py`); original `data/jobs.db` rows are imported read-only as `legacy` jobs and their outputs remain downloadable.

API compatibility: original `POST /api/jobs` multipart, `GET /api/jobs/{id}` (`id,status,progress,message,outputs` keys kept) and `GET /api/health` still work (tested).

## Test evidence (actual runs)

### Automated — native Windows, Python 3.14.7, FFmpeg 9.1
Command: `.\.venv\Scripts\python.exe -m pytest -q` → **43 passed** (≈28 s). `ruff check app tests scripts` → clean.
- Unit (19): Khmer grapheme clusters & wrapping never split COENG/vowel signs; SRT/VTT round-trip; ASS escaping; magic-byte sniffing; queue claim/cancel/retry/stale recovery; 5 threads × 15 jobs claim each job exactly once; storyboard from Khmer script; offline template; Ollama unreachable → clear error; Ollama malformed JSON → clear error; Ollama valid JSON (mocked HTTP); highlight scoring; crop expression.
- Integration (22, real FFmpeg): health/capabilities; rejects fake JPEG, text file, truncated MP4 (and temp files cleaned); size limit 413; kind mismatch; rotation metadata swaps display size; media path traversal blocked; request validation (422/400); text mode template/no voice 720p; Khmer text + mocked TTS + music ducking + watermark + boxed captions at 1080×1920 with AAC; image mode with transitions (slide/cut), logo overlay, uploaded voice, 1:1; video-as-scene 16:9; long manual split (5 s ×3, AAC); long clips + fit + captions + music; face-track fallback; analyze (scene cut detected at ~6 s, candidates, disclaimer); **cancel during FFmpeg render → cancelled**, retry, delete rules; **restart recovery** (stale heartbeat → re-queued → done, attempts=2, persists across app restart); failed TTS → actionable message; legacy multipart endpoint; ZIP + calendar CSV + metadata patch; per-job size limit (413) and rollback of assets from a failed legacy request; graceful worker shutdown re-queues the running job.

### Online/provider checks
- **Edge TTS (real, online)**: `scripts/sample_render.py <out> --tts edge` rendered EN and KM reels at 1080×1920, h264/aac, durations 12.0 s and 12.03 s (verified by ffprobe in-app). Voices `en-US-AriaNeural`, `km-KH-SreymomNeural`.
- **Ollama**: NOT tested live — no model installed (pull needs approval, ≈2 GB). Code path tested with mocked HTTP only.
- **faster-whisper**: NOT tested — package not installed natively (Python 3.14) and no model downloaded.

### Visual inspection
- Frames extracted from the EN/KM sample renders (native, Khmer OS fallback font): Khmer shaping correct (subscripts in បង្កើត, ផ្ទាល់ render properly), captions inside safe margins, watermark top-right, overlay title. Found and fixed: a cue spanning a Khmer sentence end (`Studio។បង្កើត…`) → cues now never cross sentence boundaries.
- Docker/Noto Sans Khmer visual check: see Docker section.

### Browser (in-app browser against native server, port 8091)
- Text → Reel: script → storyboard (bug found & fixed: empty scene absorbing spare time) → settings → **Render preview with Edge voice → done, 720×1280 30 s h264/aac**, downloads listed.
- Long → Reels: pick library video → Find highlights → add candidate → render preview → done (`reel-1.mp4`, 0–30 s, center).
- Projects list, Khmer UI toggle, layout fix for project rows; cache-busting asset URLs added.
- Not browser-tested: file-chooser uploads (browser tool cannot attach files; upload endpoint covered by API tests), media library detail page, batch page, calendar editing, mobile width.

### Docker (Docker Desktop 29.7.2, image python:3.12-slim-bookworm, FFmpeg 5.1.9)
- `docker compose config` and `docker compose -f compose.yaml -f compose.gpu.yaml config`: valid.
- `docker compose up -d --build`: build OK; `studio` and `worker` report **healthy**; `curl.exe http://localhost:8090/api/health` → `status: ok`, worker `external` alive (separate container sharing `./data` SQLite — worked).
- `fc-list` in image: Noto Sans Khmer Regular/Bold present.
- **Full pytest suite inside the container**: `docker compose run --rm --no-deps -v <repo>/tests:/studio/tests:ro ... worker python -m pytest -q` → **42 passed** (before the graceful-shutdown test was added; native run is 43).
- `scripts/sample_render.py --tts edge` inside the container: EN 12.73 s and KM 12.67 s, 1080×1920 h264/aac. **Visual check with Noto Sans Khmer**: ស្ត្រីខ្មែរ និងការអប់រំគឺជាគន្លឹះនៃអនាគត។ shaped correctly (stacked coeng), inside safe margins; English caption + overlay title + watermark OK.
- **Restart recovery**: long render (3 clips, fit) interrupted with `docker compose restart worker`:
  - first build (no graceful handling): job stayed `running` until heartbeat went stale (~45 s), then re-queued and finished on attempt 2;
  - after adding graceful shutdown: job immediately `queued` ("Re-queued (worker stopped)"), restart took 1 s, finished `done` on attempt 1.
- UI served by the container at http://localhost:8090 (System page shows FFmpeg 5.1, worker external OK, Ollama reachable but model not installed, Edge TTS OK, face tracking OK). Mobile width 375 px: no horizontal overflow (scrollWidth = 375).

## Known limitations / blockers
- No generative visuals (ComfyUI/SD/image-to-video) or stock search implemented — templates are labelled "not AI-generated".
- No offline TTS; Khmer narration needs internet (Edge TTS, unofficial) or user audio.
- Caption timing within a sentence is proportional (no word-level alignment); uploaded narration timing is approximate.
- Face tracking uses OpenCV Haar cascades (frontal faces only); falls back to center crop.
- GPU compose override untested (no NVIDIA GPU on this machine); CUDA libs for faster-whisper are not in the image.
- CI workflow written but never executed on GitHub (no remote).
- Single user, no auth; bind to localhost only.

## Approvals needed (not done without permission)
1. `docker compose exec ollama ollama pull qwen2.5:3b` (~2 GB) to test AI script generation live.
2. Build with `INSTALL_ML=true` and download a Whisper model (`base` ≈150 MB) to test transcription for long videos.

## Next action
1. With approval: pull `qwen2.5:3b` and test Ollama storyboard generation live in EN and KM (check Khmer script quality, malformed-output handling).
2. With approval: build `INSTALL_ML=true`, download Whisper `base`/`small`, test long-video transcription in EN and KM and transcript-driven highlights + captions.
3. Test face tracking with a real talking-head clip (user-supplied; no face fixture exists).
4. Optional providers not yet implemented: ComfyUI/Stable Diffusion image generation, licensed stock search (user API key), offline English TTS (e.g. Piper — needs model download approval).
