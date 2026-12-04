# TUFU AI Reel Studio — Progress

Last updated: 2026-12-04 (session 2, v0.3.0). Resume from **Next action** at the bottom.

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
| 2 Text/Image → Reel | **Done (v0.3)** | + automatic visuals (keywords → Openverse/Pexels/Pixabay → library → template), stock search/import with licence + attribution, ComfyUI adapter (external server), cinematic motions/transitions/effects, word-timed captions + caption animations, one-click `/api/generate`. Not done: offline TTS, image-to-video |
| 3 Long → Reels | **Mostly done** | Scene + audio-energy analysis, heuristic highlight scoring, optional Ollama re-rank, optional faster-whisper transcript, clip editing, center/fit/face-track crop, captions from editable transcript, music. Transcription tested with Whisper `base`: EN exact; KM detected but romanized (note shown, edit transcript) |
| 4 React studio | **Done (browser-tested core flows)** | Dashboard, wizard for 3 modes, storyboard editor (reorder/drag, timeline, cue editor, SRT import), media library with license fields + upload progress, voice preview, music/caption/brand controls with live caption preview, projects/history with cancel/retry/delete/duplicate/batch ZIP, batch generation, calendar + CSV, system status, EN/KM UI toggle |
| 5 Release | **In progress** (v0.3 Docker-verified) | Compose (studio + worker + ollama, healthchecks, localhost binding, resource limits), GPU override file, `.env.example`, backup/restore/package/dev scripts, CI workflow (not run on GitHub) |

## Architecture (implemented)
`app/main.py` (app factory, SPA serving) → `app/api.py` (routes) → `app/schemas.py` (pydantic validation) → `app/repository.py` (SQLite jobs/assets, atomic `BEGIN IMMEDIATE` claims) → `app/worker.py` (embedded thread or `python -m app.worker`, heartbeats, stale-job recovery) → `app/context.py` (progress/cancel/timeout) → `app/media/{render,long,captions,ffmpeg}.py` → providers `app/providers/{ollama,script,tts,visual,transcribe}.py`. Migrations via `PRAGMA user_version` (`app/db.py`); original `data/jobs.db` rows are imported read-only as `legacy` jobs and their outputs remain downloadable.

API compatibility: original `POST /api/jobs` multipart, `GET /api/jobs/{id}` (`id,status,progress,message,outputs` keys kept) and `GET /api/health` still work (tested).

## Test evidence (actual runs)

### Automated — native Windows, Python 3.14.7, FFmpeg 9.1
Command: `.\.venv\Scripts\python.exe -m pytest -q` → **45 passed** (was 43; +Khmer-ratio and Whisper cache-layout tests) (≈28 s). `ruff check app tests scripts` → clean.
- Unit (19): Khmer grapheme clusters & wrapping never split COENG/vowel signs; SRT/VTT round-trip; ASS escaping; magic-byte sniffing; queue claim/cancel/retry/stale recovery; 5 threads × 15 jobs claim each job exactly once; storyboard from Khmer script; offline template; Ollama unreachable → clear error; Ollama malformed JSON → clear error; Ollama valid JSON (mocked HTTP); highlight scoring; crop expression.
- Integration (22, real FFmpeg): health/capabilities; rejects fake JPEG, text file, truncated MP4 (and temp files cleaned); size limit 413; kind mismatch; rotation metadata swaps display size; media path traversal blocked; request validation (422/400); text mode template/no voice 720p; Khmer text + mocked TTS + music ducking + watermark + boxed captions at 1080×1920 with AAC; image mode with transitions (slide/cut), logo overlay, uploaded voice, 1:1; video-as-scene 16:9; long manual split (5 s ×3, AAC); long clips + fit + captions + music; face-track fallback; analyze (scene cut detected at ~6 s, candidates, disclaimer); **cancel during FFmpeg render → cancelled**, retry, delete rules; **restart recovery** (stale heartbeat → re-queued → done, attempts=2, persists across app restart); failed TTS → actionable message; legacy multipart endpoint; ZIP + calendar CSV + metadata patch; per-job size limit (413) and rollback of assets from a failed legacy request; graceful worker shutdown re-queues the running job.

### Online/provider checks
- **Edge TTS (real, online)**: `scripts/sample_render.py <out> --tts edge` rendered EN and KM reels at 1080×1920, h264/aac, durations 12.0 s and 12.03 s (verified by ffprobe in-app). Voices `en-US-AriaNeural`, `km-KH-SreymomNeural`.
- **Ollama `qwen2.5:3b`** (pulled with user approval, Docker CPU):
  - EN storyboard: 200 in ~39 s, 6 coherent scenes (hook, 3 tips, CTA) with usable visual prompts.
  - KM storyboard: 200 in 80–96 s, valid Khmer script but semantically incoherent/repetitive (e.g. repeated phrases, off-topic sentences) and over-long titles. Mitigation added: titles capped at 80 chars; `Storyboard.warnings` returned for AI Khmer (plus a non-Khmer-script check), shown above the storyboard editor (browser-verified). No model quality claim beyond "rough draft".
- **faster-whisper 1.2.1 + Whisper `base`** (INSTALL_ML=true image, model 142 MB downloaded with approval into `data/models`):
  - First run failed: `TypeError: open() got an unexpected keyword argument 'metadata_errors'` (faster-whisper 1.2.1 vs PyAV 15+). Fix: FFmpeg extracts 16 kHz mono WAV, the app decodes it with `wave` and passes a numpy array. (Pinning `av==14.4.0` was tried and dropped — no wheel, needs a compiler.)
  - EN test video (32 s, known Edge-TTS script): language `en`, 10 segments, **text identical to the source script**, analysis 18 s; top candidate 6.16–21.68 s (score 81.8, hook words, clean boundaries).
  - KM test video (23 s): language detected `km`, but text returned as **Latin romanization** ("Somswa kum mokkan…"). A Khmer-script `initial_prompt` was tried and produced garbage, so it was removed. Mitigation: `khmer_ratio()` check adds an analysis note telling the user to edit the transcript or try a larger model. Whisper `small` (≈480 MB, downloaded with approval): KM auto → detected `km` but output was hallucinated English/Chinese ("KENN Y其实, it has been 7 years…", 180 s incl. download); KM forced `lang=km` → repeated English fillers ("Okay. Thank you…", 71 s); EN → accurate, longer segments (14 s). Conclusion: neither base nor small gives Khmer script; default stays `base`, the note tells the user to edit the transcript. `medium`/`large-v3` untested (1.5–3 GB, slow on CPU).
  - Bug found: System status reported `downloaded: false` for a cached model (looked only in `data/models/hub`), which would block use with `WHISPER_ALLOW_DOWNLOAD=false`. Fixed to check `data/models/models--Systran--…` too; live status now `downloaded: true`. Models on disk: base + small ≈ 600 MB in `data/models` (small can be deleted).
  - Long renders with transcript captions (Docker, `crop=fit`): EN 15.53 s (expected 15.533) and KM 15.0 s, 1080×1920 h264/aac. Frames inspected: EN cue matches speech timing; KM (user-edited Khmer transcript) shaped correctly with Noto Sans Khmer (ខ្ទឹម, ការ៉ុត), inside safe margins.
  - Test hermeticity fix: the container's `WHISPER_*` env leaked into pytest (one test downloaded a model into a temp dir); the fixture now disables Whisper. Docker suite 44 passed (23.6 s), native 44 passed.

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
- **Full pytest suite inside the container**: `docker compose run --rm --no-deps -v <repo>/tests:/studio/tests:ro ... worker python -m pytest -q` → **43 passed** (≈24 s); after ML rebuild **44 passed**.
- `scripts/sample_render.py --tts edge` inside the container: EN 12.73 s and KM 12.67 s, 1080×1920 h264/aac. **Visual check with Noto Sans Khmer**: ស្ត្រីខ្មែរ និងការអប់រំគឺជាគន្លឹះនៃអនាគត។ shaped correctly (stacked coeng), inside safe margins; English caption + overlay title + watermark OK.
- **Restart recovery**: long render (3 clips, fit) interrupted with `docker compose restart worker`:
  - first build (no graceful handling): job stayed `running` until heartbeat went stale (~45 s), then re-queued and finished on attempt 2;
  - after adding graceful shutdown: job immediately `queued` ("Re-queued (worker stopped)"), restart took 1 s, finished `done` on attempt 1.
- UI served by the container at http://localhost:8090 (System page shows FFmpeg 5.1, worker external OK, Ollama reachable but model not installed, Edge TTS OK, face tracking OK). Mobile width 375 px: no horizontal overflow (scrollWidth = 375).

## Known limitations / blockers
- AI images need an external ComfyUI server (adapter tested only against a fake ComfyUI HTTP server in tests; no real ComfyUI/SD model on this machine). No image-to-video. Templates and stock are labelled as such, never as AI.
- Pexels/Pixabay need free user API keys (not tested live: no keys). Openverse (keyless) tested live; some Flickr-hosted originals fail (HTTP 403/424) and are skipped with a note.
- Khmer AI scripts with `qwen2.5:3b` are poor (see v0.3 benchmark); Khmer ASR with Whisper base/small is unusable.
- No offline TTS; Khmer narration needs internet (Edge TTS, unofficial) or user audio.
- Caption timing: Edge TTS word boundaries (EN word-level, KM phrase-level). Uploaded narration timing is still approximate per scene.
- Face tracking uses OpenCV Haar cascades (frontal faces only); falls back to center crop.
- GPU compose override untested (no NVIDIA GPU on this machine); CUDA libs for faster-whisper are not in the image.
- CI workflow written but never executed on GitHub (no remote).
- Single user, no auth; bind to localhost only.

## v0.3.0 — automatic visuals, ComfyUI, one-click, studio UI (session 2, 2026-12-04)

### Implemented
- **P1 Automatic visuals** (`app/providers/keywords.py`, `app/providers/stock.py`, `app/visuals.py`): per-scene keywords (stop/style words removed; Khmer → English via Ollama, optional), Pexels / Pixabay (free user keys) and Openverse (keyless, commercial+modification CC filter); results cached 24 h; relevance ranking (title/tags overlap, unrelated results skipped with a note); downloads with SSRF guard (https only, public IPs, redirects re-checked), size cap, dedupe by origin; licence, author, attribution, tags stored on the asset (DB migration v3); `CREDITS.txt` in every render. Fallback order: AI (if ready) → stock → library match → template. Motion auto-assigned (zoom/pan/ken_burns). Users can replace any visual (Find visual dialog, drag-and-drop, media picker).
- **P2 ComfyUI** (`app/providers/comfyui.py`): external server via `COMFYUI_URL`; status/checkpoints, API-format workflow (default SD txt2img or custom file), progress from history polling, timeout, cancellation (queue delete / interrupt only our prompt), result cache by workflow hash. Images are labelled "AI-generated with ComfyUI (checkpoint, seed)". No GPU/ComfyUI required at startup. CPU generation not tested here (no model downloaded — needs approval).
- **P3 Khmer**: Edge TTS kept (retry ×3 with backoff for transient errors); word/phrase boundaries realigned to the original text so captions keep Khmer punctuation and shaping; `WHISPER_MODEL_KM` routes detected Khmer audio to a fine-tuned CTranslate2 model (none installed); `POST /api/transcript/realign` + "Paste the correct script" box in Long mode spreads corrected text over speech segments; `khmer_strategy=translate` option (EN script → KM translation) added but **not default** (benchmark below).
- **P4 One-click** (`app/autoreel.py`, `POST /api/generate`, page `#/create/auto`): topic + language + duration → script (Ollama / template / own script) → storyboard → visuals → template preset → voice → word-timed captions → built-in music → MP4, one job with staged progress; report of every visual choice; "Open in editor" turns the result into an editable storyboard.
- **P5 Studio UI**: one-click page and nav item; storyboard "Auto-select visuals" / "Replace all visuals" with report; per-scene Find visual (stock search + import, AI image tab when ComfyUI is ready); drag-and-drop file upload onto a scene; source badges (Stock / AI-generated / Your upload / Template (not AI)) and credit line; video templates (clean, cinematic, energetic, karaoke, news, vintage); caption animations (fade, pop, slide up, karaoke) with live preview; colour grade / vignette / grain / letterbox; export quality (high/standard/small CRF); built-in music library (4 locally synthesised CC0 loops); light/dark/auto theme toggle; media library shows origin/attribution and editable tags.

### Test evidence (v0.3)
- Native: `.\.venv\Scripts\python.exe -m pytest -q` → **69 passed** (64 s); `ruff check app tests` → clean. New tests: `tests/test_visuals.py` (19: keywords, stock parsing/cache/ranking, SSRF/errors, download + dedupe, tamper-proof import, auto visuals, fake ComfyUI server status/generate/cache/cancel/unavailable/job, Khmer karaoke ASS, presets, music, effects render, one-click offline and with stock credits, Openverse proxy fallback) plus TTS retry, word-timed cues, Khmer Whisper routing, realign.
- Docker (rebuilt image): same suite in the worker container → **69 passed** (50 s). `/api/health` ok, version 0.3.0.
- Live one-click EN (API, Ollama + Openverse + Edge + cinematic): 1080×1920, 27.57 s, h264/aac, 96 s wall time; frames checked (grade, letterbox, vignette visible; all 5 visuals on-topic).
- Live one-click KM karaoke (API): 1080×1920, 24.0 s, 182 s; karaoke highlight checked at 20/50/81 % of a cue, Khmer subscripts intact across highlight boundaries. Script content poor (qwen misread the topic).
- **Live one-click from the browser UI** (Docker, "3 quick tips for drinking more water", 15 s target, cinematic, auto visuals): done in 120 s, 1080×1920, **20.7 s** (narration from Ollama ran longer than the target), h264/aac; 3 Openverse images + 2 templates (unrelated results skipped; two downloads failed 403/424 and were skipped). Result panel, visual report, "Open in editor", Find visual (search + import with Stock badge and credit), Auto-select visuals (manual choice kept), light theme and Khmer UI checked in the in-app browser.
- Khmer script benchmark (qwen2.5:3b, 3 topics): `direct` = valid Khmer script but incoherent (repetition 0.18–0.34, off-topic visual prompts); `translate` = failed every time (EN topic mistranslated, EN→KM gibberish). Default stays `direct` + warning; recommendation: own script for Khmer.
- Realign on the real 23 s Khmer clip split text exactly at Whisper segment boundaries.
- Not tested: Pexels/Pixabay live (no keys), real ComfyUI, drag-and-drop from the OS (browser tool cannot drop files; upload path covered by API tests), batch page with one-click jobs.

### Research: Khmer models (not downloaded; need approval)
- ASR: `seanghay/whisper-small-khmer-v2` (Apache-2.0), `Thareah/Tha-ASR` (MIT) — need CTranslate2 conversion for faster-whisper; then set `WHISPER_MODEL_KM`.
- LLM: `gemma3:4b` (~3.3 GB) or a Khmer fine-tune such as `VANNVISAL/gemma-3-4b-khmer` — untested; benchmark before changing the default.

## Approvals needed (not done without permission)
- Done with approval (2026-12-04): `qwen2.5:3b` pulled; Whisper `base` downloaded.
- Done with approval: Whisper `small` (Khmer still unusable). Would need approval: Whisper `medium`/`large-v3` (1.5–3 GB) for Khmer; a larger Ollama model (e.g. `qwen2.5:7b` ≈ 4.7 GB, slow on CPU) for better Khmer scripts.

## Next action
1. (User) Optional free Pexels/Pixabay keys in `.env` → live-test those providers.
2. (Approval) Khmer: download + convert `seanghay/whisper-small-khmer-v2` and benchmark against base; try `gemma3:4b` for Khmer scripts with the 3-topic benchmark.
3. (Approval/optional) ComfyUI + a small CPU model (e.g. SD-Turbo) to test AI images end to end.
4. Make one-click respect the target duration more tightly (trim AI narration to the requested seconds).
5. Test face tracking with a real talking-head clip; run the CI workflow once a remote exists (never pushed from here).

## Frontend styling — 2026-12-04

- Refreshed the studio sidebar, dashboard, creation cards, and upload controls. Shared creation cards across Dashboard and Create, and replaced navigation and editor glyphs with React Icons 5.5.0. Added English and Khmer labels for the updated shell controls.
- `cd frontend; npm.cmd run build` passed. `git diff --check` passed.
- Local headless Edge and Chrome both exited before rendering because their GPU process could not start in this environment. Next frontend check is to verify desktop, 375 px mobile, and Khmer navigation in an interactive browser.

### Flat styling pass

- Applied a zinc palette with one indigo accent, 1 px borders, system typography with Khmer fallbacks, and Feather SVG icons. Removed frontend gradients and shadows. Brand colors appear as solid samples in the brand and caption previews.
- `cd frontend; npm.cmd run build` and `git diff --check` passed. A source scan of `frontend/src` and `frontend/public` found no gradient functions, shadow declarations, or emoji glyphs.
- Next check is a visual review of light and dark mode on desktop and at 375 px, including Khmer labels and the updated previews.
