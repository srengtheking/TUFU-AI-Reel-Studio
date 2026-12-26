# TUFU AI Reel Studio — Progress

Last updated: 2026-12-08 (AI Sound Director; Khmer video tutorials). Resume from **Next action** at the bottom.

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
- Khmer AI scripts: gemma3:4b with Khmer-only decoding is on-topic and pure Khmer but still contains odd/invented words — a draft to edit. Khmer ASR with the converted Khmer Whisper: ~18 % character errors on clean TTS speech; real recordings untested.
- Khmer caption line breaks: since 2026-12-06 lines break between ICU dictionary words (`app/media/khmer_words.py`,
  system ICU via ctypes: Docker `libicuuc.so.72`, Windows `icu.dll`). A single word longer than the line, or a system
  without ICU, still uses the old heuristic (joining words, otherwise mid-run).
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

## v0.3.1 — Khmer models (approved downloads, 2026-12-04)

Downloads (user approved "Yes, download both"):
- `gemma3:4b` pulled into the Ollama volume (~3.3 GB).
- `seanghay/whisper-small-khmer-v2` (Apache-2.0, 967 MB safetensors) downloaded and converted to CTranslate2 int8 in a throw-away container (torch/transformers only inside it): `data/models/whisper-small-khmer-v2-ct2` (248 MB, `PROVENANCE.txt` + source model card). Enabled locally via `.env` `WHISPER_MODEL_KM=whisper-small-khmer-v2-ct2`.

### Khmer ASR benchmark (`scripts/bench_khmer_asr.py`, `data/bench/asr`: 2 Edge-TTS Khmer clips, 23 s male / 14 s female, known text; CER ignores spaces/punctuation)
| Model / setting | km.wav CER | km2.wav CER | Notes |
|---|---|---|---|
| Whisper base | 1.000 | 1.000 | Latin romanization only |
| Khmer v2, 30 s windows (faster-whisper default) | 0.727 | 0.397 | Output **cut off** (~115 chars per window, ends in a split byte) |
| Khmer v2, 10 s / 8 s windows | 0.416 / 0.283 | 0.291 / 0.175 | |
| **Khmer v2, 6 s windows (new default)** | **0.177** | **0.180** | 53 s / 31 s on CPU |
| Khmer v2, 5 s windows | 0.335 | 0.222 | |
| no_repeat_ngram / repetition penalty | worse (0.85 / 0.60) | | produced garbage |

Root cause of the truncation: the fine-tune spends roughly one token per byte of Khmer, so a 30 s window exceeds Whisper's 448-token limit. App changes: `WHISPER_KM_CHUNK=6`; Khmer chosen → Khmer model directly (no general-model pass); auto-detected Khmer → routed; word spaces → zero-width spaces (Khmer has no inter-word spaces, captions still get break points); split-byte U+FFFD removed; a review note on every Khmer transcript. Live Docker analyze of `speech-km.mp4` with `lang=auto`: detected km, routed to the Khmer model, Khmer-script transcript, 57 s. Clean synthetic speech only — real recordings (noise, accents, music) untested.

### Khmer script benchmark (`scripts/bench_khmer_script.py`, 3 Khmer topics, 30 s)
- qwen2.5:3b: valid Khmer letters but incoherent; the water topic became "water pollution" with one line repeated (repetition 0.72).
- gemma3:4b, unconstrained: on topic, but 9 of 15 scenes mixed in Thai/Telugu/Latin/Korean letters, and one script came out entirely in English; one run hit an Ollama 500.
- **gemma3:4b + Khmer-only JSON pattern + repeat penalty (new default)**: 3/3 pure Khmer, on topic, 44–57 s each; still some odd or invented words (e.g. ពារ៉ាវិស័យ). Without the repeat penalty the constrained grammar failed 3/4 times ("token repeat limit reached").
- App changes: `OLLAMA_MODEL_KM=gemma3:4b` (used for Khmer only if installed; English stays on qwen2.5:3b); `OLLAMA_KM_CONSTRAINED=true` (narration and overlay must be Khmer script; falls back to unconstrained output with a note if decoding fails); one automatic retry on Ollama 5xx; a Khmer clean-up pass (LLM rewrite of lines with foreign letters, kept only if more Khmer); per-scene warnings for remaining foreign letters; a speaking-length budget in the prompt plus a warning when narration exceeds the target by 30 %.
- Live one-click KM (Docker, karaoke, Sreymom voice): water topic 30.03 s and Siem Reap topic 30.0 s, both 1080×1920 h264/aac. Frames checked: Khmer overlay and captions are shaped correctly; karaoke highlight works. Found and fixed: (1) an English overlay in a Khmer reel → overlay constrained too; (2) mid-word line breaks and a lone "ត!" orphan line → breaks before common joining words (និង, ដែល, ដើម្បី…) and balanced two-line splits. One stock image was off-topic (a Kraków church for a Siem Reap temple).

### Tests
- Native `pytest -q` → **72 passed**; Docker worker container → **72 passed** (after isolating `WHISPER_MODEL_KM` from the host `.env` in `tests/conftest.py`). `ruff check app tests scripts` → clean.

## Approvals needed (not done without permission)
- Done with approval (2026-12-04): `qwen2.5:3b` pulled; Whisper `base` downloaded.
- Done with approval: Whisper `small` (Khmer still unusable). Would need approval: Whisper `medium`/`large-v3` (1.5–3 GB) for Khmer; a larger Ollama model (e.g. `qwen2.5:7b` ≈ 4.7 GB, slow on CPU) for better Khmer scripts.

## 2026-12-06 (evening): zero-cost AI generation — free providers, quotas, movie mode, Piper
User spec: no trials, credits, subscriptions, cards, GPU rental or automatic billing; support Cambodia and this PC
(Iris Xe, i5-13500H, 16 GB); research official docs; invent no endpoints; install no large GPU models locally.
The local ComfyUI clone and CPU torch venv (data/comfyui, 769 MB, no weights) were removed at the user's direction.

### Research (official sources, 2026-12-06)
- **Hugging Face ZeroGPU** docs: per-day quota of 2 min (anonymous), 5 min (free account) or 40 min (PRO), reset 24 h
  after the first use.
- **Spaces**: API schemas were read live with `gradio_client.Client.view_api`:
  - `Lightricks/ltx-video-distilled`: `/text_to_video`, `/image_to_video`;
  - `zerogpu-aoti/wan2-2-fp8da-aoti-faster`: `/generate_video` (image only);
  - `Lightricks/ltx-2` is in RUNTIME_ERROR, so it is not used.
- **Kaggle CLI** docs: `kernels push/status/output`, `kernel-metadata.json` fields, and `KAGGLE_API_TOKEN` auth.
  kaggle 2.2.5 imports `six` without declaring it, so `six` is pinned.
- **Colab FAQ**: the free tier is interactive. Web UIs that bypass the notebook, remote desktops and automation are
  not allowed, so the studio offers a manual notebook only.
- **diffusers LTX-Video** docs: `LTXPipeline` / `LTXImageToVideoPipeline`, sizes divisible by 32, frame count 8k+1.
- **ComfyUI official example workflows**: downloaded the JSON for Wan 2.2 TI2V 5B and LTXV 0.9.5 (T2V and I2V) and
  transcribed the exact node classes, inputs and model file names.
- **Piper voices.json** (v1.0.0): 190 voices, **no Khmer**.

### Implemented
- **Zero-cost policy**:
  - `FREE_ONLY` now allows only `free`; trials and promotional credits (`free_trial`) are blocked.
  - Quota tracking (`app/videogen/quota.py`, migration v6: `quota_state` table, `jobs.not_before`). A rolling
    24 h / 7 day window is counted from each run's wall-clock time.
  - The provider's own "quota used up" replies are parsed ("Try again in H:MM:SS"; 0:00:00 means until the window
    resets).
  - Auto mode falls back between free providers.
  - `QuotaPaused`: the worker requeues the job with `not_before` and the message "Paused: …". The attempt is not
    counted.
  - Times are shown in Asia/Phnom_Penh.
- **Providers**:
  - `hfspace`: opt-in switch, optional free `HF_TOKEN`, checks the Space stage via the Hub API and the endpoint via
    `view_api`.
  - `kaggle`: official CLI as a subprocess. The token is in the environment only, with an empty temporary config
    dir; the notebook is private; the weekly hours are the user's entry.
  - Colab: `.ipynb` generator (`POST /api/video/colab-notebook`).
  - ComfyUI: built-in templates `wan22-5b` / `ltxv-2b`, checked against `/object_info` (missing node or model file
    means refuse; new required inputs get the server's defaults). Remote or LAN `COMFYUI_URL`.
- **Movie mode** (`app/movie.py`, `POST /api/movies`, page *AI movie*):
  - script with a character sheet from Gemini/Ollama, or an offline EN/KM story arc;
  - the character look is injected verbatim into each scene prompt, with one seed per film and reference images as
    I2V start frames;
  - per-scene AI clips, with pause or fallback when quotas run out;
  - cinematic finish: grade, letterbox, vignette, grain, flicker.
- **Image-to-movie fallback**:
  - new motions `dolly` and `parallax` (2.5D pseudo-parallax: blurred background plus a soft-masked foreground);
  - `flicker` effect;
  - short AI clips under longer scenes play as a **boomerang** (forward then back, buffered at clip size) instead of
    a hard loop.
- **Piper TTS** (piper-tts 1.9.0):
  - voice download from the official repository, each with its licence card (Voices page);
  - voice option in all render settings, with preview;
  - Khmer refused with a clear message.
- **UI** (EN/KM):
  - AI movie page;
  - AI Providers: quota bar with local reset, Hugging Face switch, Kaggle username, notes, Colab card;
  - Piper card, Piper voice, flicker toggle, new motions in the editor.
- **Docs**: PROVIDERS, FREE_VIDEO_API_SETUP, FEATURES, USER_GUIDE and .env.example.
- **requirements.txt**: `gradio_client==2.7.2`, `piper-tts==1.9.0`, `kaggle==2.2.5`, `six==1.17.0`.

### Test evidence
- `.\.venv\Scripts\python.exe -m pytest -q`: **210 passed**, 2 failed. The failures are the known
  `test_visuals` stock-credit and keyword expectations from the uncommitted Codex/user stock work; they fail the same
  way without these changes.
- New test files: `test_hfspace` (8), `test_notebooks` (6), `test_comfy_templates` (4), `test_movie` (8),
  `test_piper` (3), plus 8 new tests in `test_videogen`. Covered: worker pause and resume, quota exhaustion,
  fallback, the 0:00:00 case, timezone and boomerang.
- `ruff check app tests` is clean. `npm.cmd run build` is OK.
- **Live Hugging Face (native, anonymous)**: LTX text-to-video, 480×832 H.264, 1.9 s clip in 16 s; 12.4 s of quota
  counted.
- **Live Docker, full movie workflow from the UI** (job `d22cf803`, 3 scenes, 30 s target):
  1. Gemini wrote the script ("The Lake's Ember") with character Sophea.
  2. Scenes 1–2 are **real AI video from the HF Space** (`ltx-fast`, 832×480, 5.1 s each, same character look
     visible: braid, white shirt, red scarf).
  3. Scene 3 hit the **real ZeroGPU quota error** ("120s requested vs. -60s left. Try again in 0:00:00"). It was
     caught, and the movie finished with a labelled Openverse still (Ken Burns).
  4. Narration by **Piper** (en_US-lessac-medium) and captions.
  5. Output: 1920×1080 H.264 + AAC, 25.7 s. Frames inspected.

  Fixes from this run: the boomerang loop, the 0:00:00 handling, Phnom Penh times, and the Kaggle "used up"
  display when off.
- Real FFmpeg: parallax 4 s 1080×1920 in 1.9 s, dolly in 0.8 s, boomerang 10.7 s 1080p in 1.9 s (frames inspected).
- Browser (Docker build): Movie, AI Providers and Voices pages work. The Khmer UI renders. No console errors.

- **Free HF token added by the user** (saved encrypted on the AI Providers page). The Hub `whoami` check passed: user
  account, role **read**. The quota is now 5 min per 24 h.
- **Live Wan 2.2 image-to-video** (Docker job `3d66de9d`, Space `zerogpu-aoti/wan2-2-fp8da-aoti-faster`):
  - input: the AI-generated river frame;
  - output: 480×832 H.264, 3.06 s at 16 fps, made in 44.8 s;
  - real motion (ripples, light on the water), frames inspected;
  - 41 s counted, 217.8 s of the 300 s quota left.

### Not verified / limits
- **ZeroGPU**: each call reserves about 120 s, so anonymous use gives only about 2 clips per day. A free HF token
  (5 min) is recommended. Our wall-clock count (41 s) was lower than Hugging Face's own accounting.
- **Kaggle** was not run live (no credentials). Phone verification for Cambodia is unknown.
- The **Colab / Kaggle notebook** code has not been executed on a GPU.
- **ComfyUI templates** are tested against a mock only (no GPU server).
- Khmer movie narration via Gemini or AI was not live-tested this round; the offline Khmer movie was rendered in
  tests.
- Character consistency is best effort.

## 2026-12-06 (afternoon): Long Video to Reels — import a link and generate reels automatically
Spec: paste a link / upload / library → Generate Reels → import, analysis, clips, captions, titles, hashtags, ZIP,
scheduling. Details and safety rules: `URL_IMPORT.md`.

### Implemented
- `app/importer.py`: link parsing and normalization (YouTube id forms → one key, tracking parameters removed, Drive
  file id), SSRF protection (http/https, ports 80/443, no credentials, private/loopback/link-local/reserved addresses
  and local names blocked, every redirect re-validated, the connected peer address re-checked against DNS rebinding),
  streamed direct downloads with size/time limits, the public Google Drive download form, and yt-dlp (pinned
  2026.12.6, Unlicense) restricted to the YouTube/Facebook/TikTok/Vimeo extractors with no cookies, netrc or login.
  Private, members-only, age-restricted, live, playlist and DRM videos are refused with actionable messages, and URLs
  are never put in messages. Migration v7 adds the `imports` table (download history and duplicate URLs) and an
  assets.sha256 index.
- `app/reels.py`: a new job kind, `reels`, runs these stages one at a time:
  1. Import or library video. Duplicate URLs and identical files are re-used.
  2. Analysis via the existing `media/long.analyze` (Whisper, Khmer Whisper, scenes, loudness, optional Ollama),
     cached in `data/cache/analysis/`.
  3. Selection of up to 10 best non-overlapping clips that are not near-duplicates, fitted to 30–60 s and ending on
     sentence boundaries. Clips scoring under 40 % of the best are skipped.
  4. Render via `render_long`: face tracking, 9:16 1080×1920, captions, normalized audio.
  5. A title, description and cleaned hashtags per clip, written to `reels.json`.
  Job kind `import` covers import only. `long.py` was not modified (it has uncommitted user/Codex changes).
- `app/api_reels.py`, with these endpoints:
  - `/api/import/status`, `/detect` (offline), `/probe` (metadata, no download);
  - `/api/import` and `/api/imports` (history, redacted);
  - `/api/reels`, plus `/api/reels/batch` (one job per link, duplicates skipped, 409 for a link already in progress);
  - `/api/jobs/{id}/pause` and `/resume` (queued jobs);
  - `/api/reels/{id}/schedule`: one post per clip × account on the 07:00/12:00/19:00 Asia/Phnom_Penh slots. These
    are *awaiting approval* unless the user presses "Approve & schedule"; TikTok uses inbox/draft.
- UI: Long Video to Shorts now has **Automatic reels** and **Manual clip editor** tabs (`ReelsAuto.jsx`).
  - Automatic reels has four source tabs: Paste video link (validate → title, thumbnail, duration, platform, licence;
    permission tick box; import progress; history), Upload video, Media library, and Batch links (queue with
    pause/resume/cancel/retry and download all as ZIP).
  - Settings: clip count, length, language, caption style, aspect ratio, resolution, face tracking, LLM, auto title
    and hashtags.
  - Results: previews, editable titles and hashtags, MP4/SRT/ZIP downloads, and the schedule panel.
  - JobPanel gained Pause/Resume. EN + KM strings.

### Test evidence
- `pytest -q` (2 known test_visuals failures deselected): **252 passed**. `tests/test_import_reels.py` has 42 tests:
  - URL forms and refusals: file/ftp, credentials, ports, localhost, 10/8, 169.254.169.254, ::1, .lan.
  - DNS to a private address, IPv4-mapped IPv6, redirects to private addresses, redirect loops, peer re-check.
  - HTML pages, 403, size limits (by header and while streaming), and partial-file cleanup.
  - Drive: public confirm form and private links.
  - Fake yt-dlp: safe options plus 9 refusal cases, none of which leak the URL.
  - Direct link → reels end to end, verified with ffprobe: 720×1280 h264 yuv420p + AAC. Signed query strings never
    show up in messages, assets or history.
  - Duplicate link re-use with no second download; batch duplicates; pause/resume.
  - Restart recovery re-uses the import.
  - Khmer transcript (mocked Whisper) → Khmer SRT, 1080×1920, and an analysis cache hit.
  - Clip selection; Phnom Penh slots; scheduling stays *awaiting_approval* and is idempotent.
  ruff clean; frontend built.
- **Live (Docker, http://localhost:8090)**:
  - **Direct link**, archive.org *Elephants Dream* `ed_1024_512kb.mp4` (CC-BY 3.0, 45 MB, 10.9 min), job 5f82a681.
    The probe followed archive.org's redirect. With the defaults it produced **10 clips of 43–47 s, each 1080×1920
    30 fps h264 yuv420p + AAC**, checked with ffprobe in the container. It took 941 s on CPU (download, scenes,
    Whisper base, Ollama ranking, face tracking, render, titles). English captions were checked visually (frame of
    reel-1). Two weak points were fixed afterwards (score threshold, `clean_hashtags`):
    - the LLM hashtags were partly malformed (merged words, CJK characters);
    - the 10th clip was the end credits (score 22 vs 79.5).
  - **Khmer** (job 2875496d, a 39 s Edge TTS Khmer narration, language "auto"):
    - Detected **km** and transcribed with whisper-small-khmer-v2-ct2. About 1 in 5 characters were wrong, as the
      app's own note already says.
    - Made 2 clips of 19–20 s at 1080×1920, with Khmer titles and hashtags.
    - Khmer captions were checked visually: shaped correctly (stacked consonants and vowels intact).
  - **30-minute video** (job 68b8036f, synthetic 640×360, tone only, uploaded): **10 clips × 45.0 s at 1080×1920**.
    The worker was **restarted mid-render** (Docker rebuild); the job was re-claimed, re-used the cached analysis
    ("Analysis re-used from cache.") and finished 248 s after the restart. It correctly reported "no transcript, no
    captions".
  - **YouTube**: `/api/import/probe` on Blender's *Big Buck Bunny* (CC-BY) returned the title, 635 s, thumbnail,
    uploader and "Creative Commons Attribution license", and the UI shows them after Validate link. **No YouTube
    download was made.**
  - Vimeo probe → "needs a login" (actionable).
  - Wikimedia Commons direct file → HTTP 403/429 for our client. Their robot policy asks for contact information, so
    the message now says so; the existing `WIKIMEDIA_CONTACT` is added to the User-Agent when set.
  - SSRF probe of `169.254.169.254` → blocked.

### Not tested / limits
- Platform downloads (YouTube/Facebook/TikTok) were not run. Only use them for your own or openly licensed videos;
  YouTube may ask for a sign-in ("not a bot"), and the studio then asks for a manual upload rather than using cookies.
- Google Drive was tested with mocks only (no public test file).
- The large-download test was the 45 MB / 10.9 min live file plus the mocked limit tests; no multi-GB download.
- Scheduling with real accounts was not done (no connected accounts); it was tested against the publisher with a
  stored test account.
- `useJob` stops polling a finished job, so a job resumed from a finished state needs a page refresh.

## v0.6.0 — AI Social Media Assistant, translator, previews, organic/paid modules (2026-12-06)
Implemented (`app/assistant/`, `app/api_assistant.py`, migration v8, `frontend/src/pages/Assistant.jsx`, `Growth.jsx`):
- **Review + score**: one FFmpeg pass (blackdetect, freezedetect, silencedetect, EBU R128) + ffprobe + subtitle
  checks (reading speed, sync vs silence, script language) + each platform's publisher `validate()`; optional text-AI
  opinion (transcript quoted as untrusted data) and optional Ollama vision (gemma3) on 3 frames. Score categories carry
  their basis (verified / ai / vision); missing AI = "unavailable", never invented. Cached by file fingerprint.
- **Metadata**: titles in 9 styles × 10 languages (clickbait/length/`<>` flagged), per-platform descriptions with
  code-added source attribution + AI/translation labels, grouped hashtags (spam and mixed-script glitches removed,
  language/location always kept, "trending" always empty with a note), saved edits (`video_meta`).
- **Hook**: measured opening + AI alternatives; job kind `revision` renders a NEW video (trim + libass overlay,
  shifted SRT) or a 6 s 720p preview. Original never modified.
- **Covers**: OpenCV-scored frames (sharpness/exposure/faces), Khmer/English text covers via libass, strict serving
  endpoint; publisher uses the cover as YouTube thumbnail or TikTok `video_cover_timestamp_ms`; FB documented as manual.
- **Translator**: job kind `translate` — cues → sentences → batch LLM translation → re-render the clip from the
  source asset with translated burned captions (reels/long jobs) → Edge TTS dub per sentence (≤1.5× atempo) mixed
  over ducked original audio → loudnorm. Voices added for th/vi/zh/ja/ko/fr/es/id; `fonts-noto-cjk` in the image.
- **Preview & queue**: simulated FB/TikTok/YT layouts (labelled), compatibility problems, rights checkbox, "Save for
  my approval" → existing `/api/publish/jobs` with `approve=false` (TikTok via inbox). Reschedule endpoint added.
- **Growth**: analytics from official metrics only (missing ≠ 0), group medians need ≥3 posts, posting times from
  data only with ≥10 posts (else labelled defaults), organic plan per video, content strategy skipping used topics.
- **Paid**: `PAID_BOOST_ENABLED=false` by default (403). When on: draft plans only; approval requires the exact
  budget and typed `APPROVE <x> USD`; budget change clears approval; no ads API is called (official tool links).
- **Chat**: rule-based EN/KM intent router over an allow-list; read-only intents run, translate/revision/schedule
  return proposals that need a click; publish/delete requests refused. Floating panel on every page.
- Nav reordered to the spec order (EN/KM strings in `i18n_assistant.js`).

Tests (exact):
- `.venv\Scripts\ruff.exe check app tests` → All checks passed.
- `.venv\Scripts\python.exe -m pytest -q --deselect tests/test_visuals.py::test_one_click_with_stock_writes_credits --deselect tests/test_visuals.py::test_selection_rules_coverage_title_crop_and_trim`
  → **299 passed, 2 deselected** (4 m 48 s), then `tests/test_assistant.py` alone → 48 passed after the hashtag fixes.
  `tests/test_assistant.py` builds a real 1080×1920 reel with the reels pipeline from a generated fixture (text AI
  and TTS mocked): prompt-injection quoting, clamped AI scores, vision-not-claimed, clickbait flags, spam/trending,
  revision (original hash unchanged, preview 720 px, duration −trim), covers + traversal, cover → YT thumbnail /
  TikTok timestamp, Khmer translation job with dub, analytics missing-vs-zero, posting times (12 posts), paid
  disabled/exact-approval/no network, chat intents and "never publishes/schedules directly".
- `npm.cmd run build` (frontend) → OK.
- **Live (Docker rebuilt, localhost:8090, real reels)**: Elephants Dream reel-1 review with Gemini + gemma3:4b vision
  on 3 frames → score 68, basis "technical checks + transcript (text AI) + 3 frames (gemma3:4b)" (≈5 min on CPU);
  translate EN→KM with live Edge TTS (km-KH-SreymomNeural) + Gemini → job a90a8940… 1080×1920 h264/aac 42.9 s, Khmer
  captions burned with no English underneath (frame checked visually), 1 note "sentence 12 overlaps"; revision job
  d314c38e… (trim 0.5 s + Khmer/English overlay); Khmer reel: covers, FB preview, Khmer titles/descriptions (Gemini),
  chat ready/translate-description/best-time/schedule-proposal/promote, injection "publish every video" refused,
  organic plan, paid → 403. UI Review tab checked in the browser pane (score 76, categories, checks table).
- Found live and fixed: hashtags returned as one string were glued together; mixed-script tags now dropped and
  language/location tags always kept.

Not verified / limitations:
- No real publishing, analytics fetch or paid activity (no accounts connected; not authorised in testing). Posting-time
  recommendations from real data are mock-tested only.
- gemma3:4b fallback still produces some odd Khmer hashtags; Gemini output was better. Gemini answers took ~90 s and
  fell back to Ollama later (likely free-tier limit). Facts in AI descriptions must be checked by the user.
- Vision review on CPU takes minutes. FB Reels cover is not set by API. TikTok cover only via direct post.
- Translation of non-reels videos keeps the original burned captions (sidecar SRT + dub instead), documented in the UI.

### Live YouTube test (2026-12-06, user-approved, private)
- User created their own Google OAuth client (Testing mode) and connected channel "Tufu" via Social Accounts → Connect.
  Setup errors hit and fixed by the user (now in SOCIAL_MEDIA_SETUP.md troubleshooting): access_denied (not a test
  user), channels 403 (API not enabled), "no YouTube channel" (wrong identity picked).
- Publish job 203b1387ee8b43c5a628675de06dce44: Khmer reel 508051a0…/reel.mp4, privacy private, AI label on, no
  thumbnail; queued with approve=false → approved at the user's request → queued → uploaded → processing → `published`
  ("YouTube: private"), https://www.youtube.com/watch?v=W6EoTnPd3tE. Metrics fetch returned real zeros from
  `videos.statistics` (viewCount 0, likeCount 0, commentCount 0).
- Still not live-tested: Facebook, TikTok, scheduled publishAt, custom thumbnails, Analytics with real traffic.

### Khmer word-aware captions (2026-12-06)
- `app/media/khmer_words.py`: ICU word break iterator through ctypes (no pip package, no download; ICU 72 with its
  Khmer dictionary is already in the image as an FFmpeg dependency, Windows ships `icu.dll`). Falls back cleanly.
- `captions.wrap` cuts unspaced Khmer runs only between words (balanced two lines, otherwise last boundary; never
  before punctuation). Karaoke/word-highlight units are now Khmer words instead of 3-cluster groups.
  Applies everywhere `wrap` is used (reel captions, translator, hook overlays, text covers).
- System page / `GET /api/capabilities` → `khmer_word_breaks` shows the engine.
- Evidence: `tests/test_khmer_words.py` 17 passed (Windows ICU); full suite 318 passed, 2 deselected; ruff clean.
  Docker: `ICU libicuuc.so.72 v72`, live render 096f722c70234da7a5c400dcc5a864a1 (1080×1920 h264, 14.97 s):
  SRT lines "ប្រាសាទអង្គរវត្តគឺជាប្រាសាទ / ដ៏ធំបំផុតនៅលើពិភពលោក។", "…ជួយឲ្យរាងកាយ / របស់យើងមានសុខភាពល្អ";
  frames checked visually. Found and fixed during testing: a run with no balanced 2-line split was cut mid-word
  ("រប|ស់") → now breaks at the last word boundary (3 lines). Edge TTS was temporarily failing (1006) so the
  live render had no voice; word-timed Khmer karaoke with real TTS timings not re-checked live.

### Automatic analytics + weekly report (2026-12-06)
- New `app/assistant/report.py`, migration v9 (`analytics_refresh`, `weekly_reports`), settings
  `ANALYTICS_REFRESH_HOURS=12` (0 = off), `WEEKLY_REPORT_ENABLED=true`, `WEEKLY_REPORT_HOUR=8` (APP_TIMEZONE).
- Worker background loop (every 10 min): re-fetches official metrics of posts published in the last 90 days whose
  newest snapshot is older than the interval (5 per tick, backoff ×2…×8 after failures, errors redacted); every
  Monday from 08:00 builds and stores last week's report once (catches up later in the week if the app was off).
- Weekly gain = snapshot at week end − snapshot at week start (0 for posts new that week; 12 h grace so the Monday
  refresh closes the week). Older posts without a pre-week snapshot are "not measurable", never counted as 0;
  metrics a platform does not return stay "missing". Week-over-week % change, top posts, by platform,
  bilingual (en/km) recommendations each labelled with its basis (analytics / default / rule / data note).
- API: `GET /api/analytics/status`, `POST /api/analytics/refresh`, `GET|POST /api/reports/weekly`,
  `GET /api/reports/weekly/{week}`, `GET /api/reports/weekly/{week}/markdown?lang=en|km` (download).
  `POST /api/publish/jobs/{id}/metrics` now shares the same fetch code.
- UI: Analytics page has a "Weekly report" card (week picker, Refresh metrics now, Build last week's report,
  auto status, KPI cards, top posts, recommendations, English/Khmer Markdown download).
- Evidence: `tests/test_weekly_report.py` 5 tests (gain/unmeasurable/missing, week-over-week, refresh interval +
  backoff, Monday tick once + throttle, API + markdown + validation). Full suite 323 passed, 2 deselected; ruff
  clean; frontend built. Docker rebuilt: worker log `weekly report 2026-11-23 generated` (automatic, empty week);
  report for 2026-11-30 refreshed the private test video live through YouTube Data API (1 view, 0 likes,
  0 comments, shares missing); Analytics page rendered with no console errors; Khmer Markdown download checked.
- Not verified: Facebook/TikTok metrics (permissions not requested); a real multi-week comparison (needs a week
  of history).

## Phase — Production autopilot, quality control, self-healing (2026-12-07)
- Added: `app/qc.py` (objective checks incl. EBU R128 LUFS/true peak, silent-on-purpose detection, Khmer font,
  licences, identical-video check; cached per content hash; repairs re-encode/loudnorm/fit_audio/re-render/title,
  max 3, originals archived, history kept), `app/supervisor.py` (5-min checks, bounded recovery, never retries uncertain
  uploads, Telegram alerts), `app/trial.py` (7-day trial counted from records), approval channels
  TELEGRAM_ONLY/WEB_ONLY/TELEGRAM_OR_WEB (env or Telegram page; worker re-checks the approver's channel; Telegram
  outage blocks uploads), QC on Telegram cards + Quality report button, failed QC never offered/approvable, `/health`,
  `/trial`, Khmer command menu, React System health + Trial panels, routes `/api/qc`, `/api/supervisor*`, `/api/trial*`.
- The 2 long-deselected stock tests were real failures (test data + weak keywords), now fixed; nothing deselected.
- Evidence: ruff clean; frontend build ok; full suite **431 passed, 0 deselected** (460 s). Docker rebuilt: studio,
  worker, telegram healthy; `/api/supervisor/check` all ok (Ollama models gemma3:4b, qwen2.5:3b); approval channel set to
  TELEGRAM_ONLY on the live install (bot connected); live QC: job 096f722c reported "silent on purpose" (info, not a
  failure); published job 9fede49b measured -21.2 LUFS (quieter than the -14 target, warning) and 40% silence.
  Browser: System health and Trial panels render on 8090.
- Not done / not verified: QC + auto-repair on a new live agent video; live Title edit, plain-language edit, Khmer on
  the phone, 22:00 report, /stop-/resume, restart with an open request; Facebook/TikTok (not connected); no real 7-day
  trial yet; Content Director and Growth gap work; originality only identical-hash (no similar-script check); fact
  corrections and scene replacement are held for the owner, not auto-repaired. The `/api/qc` endpoint requires a title
  in the job's metadata.json, so older jobs whose title lives only on the post show `no_title`.

- Live agent video (2026-12-07, job 250cac56, Khmer, Cambodian history): script (Ollama) -> fact check (1 partial,
  1 not found) -> render 4 min -> QC measured -20.3 LUFS -> automatic loudness repair -> -14.3 LUFS, true peak -2.2 dBTP
  (original kept as reel.qc1.mp4, history.json written) -> held for the owner (no fact evidence + Khmer text not yet
  checked by a person); "Video held" notification sent; no approval card. Found and fixed: QC/review looked only for
  reel.srt, story renders write captions.srt (now found: 5 cues, sync/readability/language pass); a QC refresh reused a
  stale review cache; the "Telegram bot offline" alert now says how long there was no contact.
- Seen live, not fixed: the Ollama qwen2.5:3b topic planner produced a garbled Khmer topic (twice today).

## Phase — AI Movie Studio brief, step 1-2: audit + Thai removed (2026-12-07)
- Audit: FINAL_PRODUCTION_STATUS.md (existing features classified; Movie Studio scope mostly missing; phase order).
- Added `app/languages.py` (central registry, DISABLED_LANGUAGES, Thai always disabled, aliases th/th-TH/tha/Thai/ภาษาไทย),
  `GET /api/languages`. Thai removed from translator targets, Edge dub voices, assistant API/chat, metadata tags,
  review/hook rules; Master Agent and planner reject Thai; Telegram refuses Thai (an AI reading of Thai no longer
  falls back to English); Whisper stops on detected Thai speech. Historical data untouched.
- Evidence: `tests/test_languages.py` 20 passed; full suite **453 passed** (518 s, nothing deselected); ruff clean;
  frontend build ok; Docker rebuilt; live `GET /api/languages` lists no Thai; live translate to `th-TH` -> 422
  "Thai (th-TH) is not supported by TUFU AI Studio".
- Docs: LANGUAGE_SUPPORT_GUIDE.md, LANGUAGE_REMOVAL_TEST_REPORT.md, README, .env.example.

## Phase — Movie Studio A10 + hardware/migration preparation (2026-12-07)
- Added: `app/hardware.py` (detection, real CUDA/NVENC tests, profiles AUTO/CPU_ONLY/NVIDIA_LOW_VRAM/STANDARD/HIGH,
  benchmarks), `app/storage.py` (budgets, MIN_FREE_DISK_GB guard pauses heavy jobs, safe cleanup), `app/api_hardware.py`,
  Hardware page; NVENC with libx264 fallback in `media/ffmpeg.py`; GPU-safe `compose.gpu.yaml` + image-service CUDA
  options with CPU fallback; Windows scripts (check-hardware/gpu, benchmark, start/stop/restart, autostart,
  encrypted export/import migration); `app/moviestudio/characters.py` + migration v20 (character library, voices with
  pitch/rate, reference sheets, voice preview); Cast UI; screenplay resume and re-translate; batched, cached,
  gated Khmer translation; Khmer topics written in English then translated and gated; Gemini 10-minute cooldown
  after a failure; vault bot-token regex fix (literal backspace bug).
- Fixes from live tests: mixed-script "Khmer" (Thai, Devanagari, Korean, Cyrillic, Arabic, CJK, Telugu signs) now
  rejected by a whitelist gate; child character drawn with an adult body/cleavage → explicit age + modest clothes in
  the prompt (LCM ignores negative prompts), humans "fully clothed", new-seed redo; `save_scenes` now keeps the
  hand-edited flag; cast of earlier versions marked.
- Evidence: ruff clean; frontend build ok; full suite 482 passed (765 s) before the last fixes, then
  final full suite 488 passed (475 s); Docker rebuilt
  (studio, worker, telegram) and `/api/health` ok; browser: Hardware page and Cast section with AI sheets.
- Live: v2 Khmer screenplay resumed (1054 s) → re-translated twice (390 s, 355 s): 18/37 lines clean Khmer, 19 kept
  in English; 4 voice previews 200 OK; 6 + 3 AI reference sheets (~56–76 s each); encode 3.3× real time; qwen2.5:3b
  9.3 tok/s; 24 s reel in 23.0 s. Reports: MOVIE_GENERATION_TEST_REPORT.md, HARDWARE_BENCHMARK_REPORT.md.
- Not verified: anything on NVIDIA (no GPU here), migration on real data, autostart at a real logon, voice pitch by ear.

## Khmer screenplay lines fixed (2026-12-07)
- Project cd31354d v2: all 37 narration/dialogue lines rewritten in Khmer by hand (Claude Code) through the scene
  editor API; English originals kept; quality gate passes on all; notes say so honestly. Backup of the previous
  version: `data/backups/movie-cd31354d-v2-before-khmer-rewrite.json`. Not reviewed by a native speaker yet.
- Fixes: editing a scene no longer drops the English originals (`narration_en`, `line_en` kept or accepted); the
  "N lines still in English" note is recounted after each edit.
- Evidence: test_moviestudio 20 passed; full suite 490 passed (421 s); ruff clean; Docker rebuilt; page shows the Khmer lines.

## Phase — Movie Studio A11: storyboard + scene render with cache (2026-12-07)
- Added: migration v21 `movie_storyboards` (versions per screenplay version), `app/moviestudio/storyboard.py` (one frame
  per scene: shot, camera move, transition, cast, short safe prompt with fixed seed, AI image or labelled fallback,
  edit/approve/redraw), `app/moviestudio/scenerender.py` (job `scene_render`: animated still + narration and each
  character's voice + Khmer/English captions + fades; cache key = hash of picture, move, text, voices, size; checkpoint
  after each scene; rough cut joined without re-encoding), worker kinds `storyboard` / `scene_render`, API under
  `/api/movie-projects/{pid}/storyboards…` and safe media routes, Storyboard panel in MovieStudio.jsx (en/km).
- Safety: storyboard v1 produced unsuitable (sexualised) pictures because CLIP cut off the long prompt; deleted. Now
  safety words first, 55-word cap, and an **owner approval gate**: no scene renders until its picture is approved.
  In v4 one more unsuitable frame (4) was caught by review, deleted and redrawn.
- Evidence: tests/test_storyboard.py 7 passed (fakes); live v4: 9 frames 523 s, preview render resumed twice after
  temporary Edge TTS failures (1 then 5 scenes kept), final run 53 s (5 from cache), rough cut 720x1280 H.264/AAC
  272.7 s; Khmer captions viewed; single-scene redo 22 s; UI checked in the in-app browser.
  Details: MOVIE_GENERATION_TEST_REPORT.md.
- Not verified: final 1080p render, voices by ear, owner review of the approved pictures, pause/resume via the
  agent pause button during a render (cancel + restart tested).

## Phase — Movie Studio A12: finished movie with titles, music, ambience and subtitles (2026-12-07)
- Added: `app/moviestudio/assembly.py` (job `movie_assemble`: title card + scenes + credits joined without re-encoding
  the picture; music = built-in CC0 / user's library audio / none, side-chain ducking under speech; per-scene ambience
  beds synthesised with FFmpeg; EBU R128 loudness normalisation to -16 LUFS / -1.5 dBTP, measured again; Khmer and
  English SRT/VTT + mov_text tracks), migration v22 (`movie_storyboards.movie`), `POST …/storyboards/{v}/assemble`
  (409 lists scenes not approved / not rendered / changed since render), `GET …/movie-files/{file}` (movie-* only),
  `scenerender.scene_cues`/`spans` shared by burned-in captions and subtitle files, "Finish the movie" panel (en/km).
- Evidence: tests/test_assembly.py 4 passed; live preview movie 288.9 s in ~60 s, -15.8 LUFS / -1.4 dBTP, 2 subtitle
  tracks; final 1080p: scene render 216.6 s + assembly 67.6 s; title/credits/captions viewed; panel checked in the
  in-app browser. Live fixes: ambience by location + whole words, 42-char English subtitle lines, short model name in
  the credits. Details: MOVIE_GENERATION_TEST_REPORT.md.
- Not verified: anything by ear (music level, ducking, ambience, voices); per-event SFX not built.

## Phase — Realistic AI Video Engine (2026-12-07/08)
- Added: `app/realvideo/` — `motionqc.py` (OpenCV feature tracking: generative / layered / camera-only / static /
  corrupt; only generative accepted), `catalog.py` (11 video / talking-head / lip-sync models with model-card facts
  and a verdict per hardware profile), `director.py` (shot plan per scene: type, camera, characters with action,
  expression, look, environment motion, speech timing → speaker, lip-sync flag, start frame, prompt),
  `production.py` (job `real_video`: per-shot generation via videogen, last-frame continuity, motion check, up to
  `VIDEO_REPAIR_ATTEMPTS` tries with new seed + stronger motion words, owner review accept/retry/skip, `NeedsOwner`
  hold when no provider, quota pause, cut with upscaling label; movie mode cuts scenes through the normal scene render
  with voices + captions). Migration v23 `real_productions`. `api_realvideo.py` (`/api/realvideo/status|models|plan|
  qc|productions…`). Config: DEFAULT_MOVIE_MODE=REALISTIC_VIDEO, REQUIRE_GENERATIVE_VIDEO, ALLOW_STATIC_IMAGE_FALLBACK,
  ALLOW_SLIDESHOW_FALLBACK, VIDEO_REPAIR_ATTEMPTS; hardware profile aliases GPU_LOW_VRAM/STANDARD/HIGH_VRAM + new
  GPU_ADVANCED (≥ 24 GB). Old AI movie job: `production_mode` (strict realistic forces AI video for every scene,
  motion-checked, holds instead of stills). Assembly: `source: real` (scene cuts under `real-<quality>`, credits
  "AI video …, motion-checked; no lip sync"). UI: Create → Realistic AI Video (en/km) + mode select on the AI movie page.
- Evidence: tests/test_realvideo.py 16 passed; full suite 511 passed + 6 expected failures (strict default and the
  new 24 GB profile) → test_movie/test_hardware updated, 16 passed. ruff clean, frontend build ok, Docker rebuilt,
  `/api/realvideo/status` live (CPU_ONLY, usable now: LTX-Video and Wan 2.2 via the free HF Space only).
- Live Test 1 (forest walk): 2 LTX shots via HF ZeroGPU, both `generative_motion` at the first try (0.174 / 0.212),
  shot 2 from shot 1's last frame, 720×1280 cut 10.2 s, labelled upscaled from 480×832, 71 s. Viewed: real walking,
  consistent outfit; stylised CG look, not photorealistic. REALISTIC_MOVIE_TEST_REPORT.md.
- Live Test 3 (running man, 2026-12-08): repair worked live (shot 2 try 1 `layered_motion` rejected → try 2
  accepted), but **failed on visual review**: no runner in the frames, only water/splashes/camera motion. The motion
  check cannot tell whether the subject is present; OpenCV HOG person detector separated the two cuts (8/21 vs 0/21
  frames) but is weak.
- Subject check added (`subjectqc.py`, `VIDEO_SUBJECT_CHECK`): full-body action shots of a person are rejected when
  no person is found in any sampled frame; repair prompt asks for the person in full body. Offline on the live clips:
  Test 1 passes, both accepted Test 3 clips rejected. tests/test_realvideo.py 20 passed; movie/assembly/hardware 20
  passed; ruff clean; frontend built; Docker rebuilt (setting active in the worker).
- Test 3 live re-run: try 1 `generative_motion` rejected by the subject check (0/22), try 2 `camera_only`; both viewed,
  no runner → rejections correct. Free quota used up → job paused, resumes ~2026-12-09 00:07 automatically.
- Not verified / blocked: lip sync (no model), two-character and Khmer realistic movies live (free quota),
  any local model (**no NVIDIA GPU, no ComfyUI**: the hardware blocker).

## Phase — Movie Studio A13: movie QC and automatic scene repair (2026-12-08)
- Added: `app/moviestudio/movieqc.py` (job `movie_qc`): ffprobe streams; title + scenes + credits add up; scenes vs
  the project's planned minutes (warn, longest scenes named, never trimmed); one FFmpeg pass (`review.measure`) for
  loudness/true peak, black and frozen picture, silences, each tied to its scene through the movie timeline (cards
  and scene edges excluded); every subtitle file (short/overlapping/late cues, speaking scene without a cue, English
  reading speed and line length); every spoken line through `khmer_translation_ok`; scenes changed or re-rendered
  after the movie. Safe repairs, max 2 rounds, logged, previous file kept as `*.before-repair.mp4`: re-render stale
  scenes + assemble again with the movie's own settings (assembly now stores `timeline` and `params`), loudness gain
  + limiter (audio only), subtitle timing fix + re-mux. Black/frozen pictures, Khmer lines and length are owner
  actions (pictures are never re-approved automatically). `POST …/storyboards/{v}/qc`; "Check quality" + results in
  the Finish-the-movie panel (en/km).
- Evidence: tests/test_movieqc.py 6 passed (clean movie; quiet movie → loudness repaired; late/short cue → fixed and
  re-muxed; 2.5 s black inside scene 1 → owner action, no silent fix; edited scene → re-rendered + re-assembled with
  the same music; bad Khmer lines → owner action). Live, Docker, project cd31354d storyboard v4: preview 13.5 s,
  final 1080p 20.0 s, both 11 pass / 1 warn / 0 fail — the warning is the length: scenes 273 s for 180 s planned
  (+51 %), longest scenes 3 (42 s), 7 (37 s), 9 (35 s). Nothing repaired, files untouched. Panel checked in the
  in-app browser (no console errors).
- Not verified: the frozen-picture check on a real-video movie; loudness repair on a real movie (tested on a test movie).

## Phase — Movie Studio A14: trailer, posters and reels (2026-12-08)
- Added: `app/moviestudio/promo.py` (job `movie_promo`), `POST …/storyboards/{v}/promo` (409 until the movie has a
  quality check that did not fail). Everything is cut from the finished movie file, so voices, burned-in captions and
  the mix are the movie's own. Trailer (15–60 s): scenes ranked by a deterministic score (conflict/action words,
  dialogue), the final scene left out, one whole spoken line per scene (dialogue first, timing from the renderer's
  cached voice lines), story order, title card with "coming soon", the movie's music ducked under the voices, −16 LUFS,
  English mov_text track + SRT/VTT. Posters 1080×1920 and 1080×1080: the key scene's approved picture (a movie frame
  for AI-video movies), smooth dark gradient, Khmer + English title (libass), sources line. Reels (0–3): one scene each
  from its start to the end of the last whole line within 30 s, plus a "watch the full movie" card, −16 LUFS.
  Results in `movie[rkey].promo`; re-assembling the movie deletes the old files and record. Panel under the QC results
  (en/km), with players, posters and downloads. Nothing is published.
- Evidence: full suite 530 passed (ruff clean, frontend build ok); tests/test_promo.py 3 passed (scoring/ending excluded; whole-line moments and reel spans; 409 before QC,
  422 for bad options, real FFmpeg trailer/posters/reels checked with ffprobe, files served, removed by a new cut).
  Live, Docker, project cd31354d storyboard v4: preview and final each made trailer 29.1 s (scenes 2, 3, 4, 6, 8;
  −16.0 LUFS, −3.5 dBTP; scene 3 had no line short enough and was cut by time — reported), reels from scenes 4, 6, 8
  (31.1 / 27.5 / 32.3 s incl. 3 s card, −15.7 to −16.5 LUFS), posters 9:16 and 1:1. Final job 50 s. Frames, title
  card, end card and both posters viewed: Khmer title shaped correctly. First poster had a hard band edge → replaced
  by a gradient and re-made. Panel checked in the in-app browser (no console errors).
- Not done / not verified: Telegram approval per trailer/reel (A14 part 2); the trailer has English subtitles as a
  track and the Khmer captions burned in (no separate Khmer track); not listened to; reels are cut directly from the
  movie, not through Long Video to Reels.

## Phase — Movie Studio A14 part 2: owner review per piece (2026-12-08)
- Added: `app/moviestudio/review.py` + table `movie_reviews` (migration v24). Pieces = movie, trailer, reel1–3,
  poster-9x16/1x1. A review stores the SHA-256 of the exact file sent; any change (new cut, QC repair, promo made
  again, or the file edited on disk) withdraws it (explicit hooks in assembly/movieqc/promo + a hash check on every
  read). Send / approve only while the movie's latest QC did not fail; approving follows `APPROVAL_CHANNEL` and the
  paired-user check (`approvals.channel_refusal`). Telegram: outbox kind `movie_review` sends the video (compressed
  copy over 50 MB, under `movies/<pid>/telegram/`, not served) or the poster as a photo, with one-shot Approve /
  Reject buttons (`movie_approve` / `movie_reject`); a withdrawn approval is announced. API: `GET/POST
  …/storyboards/{v}/reviews`, `POST /api/movie-reviews/{id}/decision`. Panel "Owner review" (en/km); under
  Telegram-only the web shows "approve on Telegram" instead of Approve. `review.is_approved()` is the gate for any
  later publishing of movie pieces (nothing publishes them yet).
- Evidence: full suite 532 passed (ruff clean, frontend build ok); tests/test_movie_review.py 2 passed (QC first; Telegram video + card, approve by button, replay stale;
  nothing left to send; a new cut withdraws + Telegram notice + decision refused; posters as photos; web reject; web
  approve refused under TELEGRAM_ONLY; edited poster → withdrawn; promo made again withdraws the trailer only).
  Live, Docker: bot connected, channel TELEGRAM_ONLY; trailer, reel 1 and 9:16 poster of storyboard v4 (preview)
  sent → 3 outbox items `sent` (Telegram message ids 67, 69, 70). Panel checked in the in-app browser.
- Not verified: the owner pressing Approve/Reject on the phone (waiting for the owner); a web approval attempt was
  not made live (covered by the tests).

## Phase — AI Movie Director (2026-12-08)
- Added: `app/realvideo/moviedirector.py` on top of the realistic production engine (not a rebuild): modes auto /
  assisted / manual; 15 styles; story reading → vision (palette, lighting, lens, depth of field, moves, pacing,
  music), characters + relationships, emotional arc; per-shot direction (camera distance/angle/movement/lens/DOF/focus/
  composition — prompt only, no camera-control API exists; per-character positions, movement, expression, emotion,
  interactions; dialogue delivery → TTS rate/pitch/pauses; lighting key per location@time; sound plan; continuity
  notes; reference images); direction prompt + negative prompt (no slideshow). Revision history, edit / improve /
  regenerate one shot or scene, change style, objective review (motion/subject checks, continuity plan, colour jumps
  at cuts) kept apart from a "not assessed" list, ETA from measured shot times only, 20-step pipeline from stored
  evidence. `production.save` positional-only; negative prompt passed to providers; shot `took_s` recorded.
  API `app/api_director.py`; page AI Movie Director (en/km); Telegram /director, /directmovie, /scenes, /shots,
  /reviewscene, /regeneratescene, /movieprogress + plain-language requests, each confirmed by a button.
  Guide: AI_MOVIE_DIRECTOR_GUIDE.md.
- Evidence: full suite 537 passed in 893 s (ruff clean, frontend build ok); tests/test_moviedirector.py 5 passed. Live, Docker: storyboard v4 directed (production
  9c9de9f1…, 59 shots, 6 characters with references), style changed to fantasy with revision recorded; page checked
  in the in-app browser (no console errors).
- Not done: acceptance generation (Khmer short → 30–60 s → 3 min) — blocked: CPU_ONLY and the free video quota is
  used up until ~2026-12-09 00:07 (DIRECTOR_ACCEPTANCE_REPORT.md). No lip sync; per-event SFX planned only.

## Phase — Movie workflow chain: Master Agent → Director → crew → editor/QC → pieces → Telegram → platforms (2026-12-08)
- Owner asked for the full workflow diagram. Added `app/realvideo/chain.py` (worker background loop, every 30 s): for a
  directed production with the automatic workflow on (automatic mode by default; assisted/manual by the owner) it
  starts one existing job at a time — generate shots → finish the movie from the accepted AI video → movie QC with
  safe repairs → trailer/posters/reels → send every piece for the owner's Telegram review — from stored evidence only
  (restart-safe, no step twice; a movie older than the latest shot cut is finished again). A failed job, failed QC,
  held shot or missing input stops it with the reason (notification); switching on again continues. Each step is
  logged in the Master Agent's decisions (agent `movie_director`). `production.run` stamps `result.scenes_at`.
  Publishing: `app/moviestudio/publishing.py` + `POST /api/movie-reviews/{id}/publish` — only an approved movie/
  trailer/reel whose file is unchanged; a byte-identical copy becomes a finished `movie_export` job so the normal
  publisher runs unchanged and every post waits for the separate publishing approval (YouTube private, Facebook draft
  by default; duplicates refused). Pipeline steps "master_agent" and "publish" now show the real state. Page: the
  workflow diagram with live state per box, the on/off switch, quality, next step/reason, and "Publish approved pieces".
- Evidence: full suite 540 passed in 895 s (ruff clean, frontend build ok); tests/test_movie_chain.py 2 passed (whole chain with real FFmpeg/QC/promo jobs and the fake
  video provider to the Telegram review; decisions logged; approval on the web; poster refused for publishing; trailer
  post created waiting for approval, copy hash = approved hash, second request a duplicate; a failing assembly
  stops the chain, switching on again clears the stop).
- Not verified live: a real chain run (needs generated shots: no GPU, free quota used up); no live publish was made.
- Then (owner: "for other no storyboard" / "Realistic AI Video"): projects without a storyboard can be directed.
  `production.create_pending` / `plan_from_storyboard` (status `preparing`), `moviedirector.start(version=0)` and
  `direct()`, chain prepare steps screenplay → character sheets → storyboard (drawn) → plan + direction; assisted/manual
  stop when the plan is ready (notification). Director form accepts a project with no storyboard; Realistic AI Video
  shows "no storyboard yet" with *Prepare and make it automatically* / *Prepare the plan only* (en/km) instead of a
  broken version picker. Test: `test_a_project_without_storyboard_is_prepared_then_directed` (fake writer/images).

## Phase — AI Voice Cleaner for VoxCPM2 cloning (2026-12-08)
- Added: optional service `services/voiceclean` (Demucs 4.1.0 htdemucs, Silero VAD 6.3, DeepFilterNet3 0.5.6 binary,
  FastAPI, one request at a time, idle unload + malloc_trim, path-restricted to `data/voiceclean`), compose profile
  `voiceclean` + GPU override, `app/voiceclean/` (measure, client, pipeline), jobs `voice_clean` and
  `voice_clone_compare` (heavy kinds), `app/api_voiceclean.py`, migration v25 (`voice_cleanings`), VOICE_* settings,
  clean-reference default for new cloned presets (`use_original_reference` to opt out), VoxCPM2 unloads the cleaner
  first, React `components/VoiceCleaner.jsx` on the Voices page (en/km strings in `i18n_voiceclean.js`).
- Dependency checks before installing: demucs 4.1.0 and silero-vad 6.3 have Python 3.12 wheels; deepfilterlib has none
  for 3.12 → standalone release binary. Downloads approved by the owner on 2026-12-08 (image ≈2.9 GB, htdemucs 81 MB).
- Evidence: `tests/test_voiceclean.py` 8 passed; 8 live cleaning cases in Docker (VOXCPM_VOICE_CLONE_TEST_REPORT.md):
  SI-SDR vs clean speech 2.9→17.5, 4.2→11.7, 4.8→19.7, 18.4→24.1, 18.4→24.0 dB; clean recordings skipped in ≈4 s;
  peak RAM ≈1.9 GB; live unload before VoxCPM2 checked; UI checked in the in-app browser (results, speaker choice, Khmer labels).
- Fixed during live tests: MFCC speaker grouping (split one voice into up to 10) → pitch grouping on cleaned audio;
  Demucs weights now persist in data/models/hf-cache; robust pause level; memory returned after unload.
- Speaker model (owner-approved later 2026-12-08): SpeechBrain 1.1.2 ECAPA-TDNN (Apache-2.0, 85 MB), compatibility
  checked with a dry-run first; threshold 0.45 calibrated on the 8 cases; live re-run: all 8 grouped correctly, incl.
  two similar male voices (pitch grouping had missed them); pitch stays as fallback.
- Open: owner's own recording for the live clone comparison; no dereverberation model; GPU path untested; server
  step texts English only; speaker margins modest (≤0.40 one voice vs 0.53 two voices).

## Phase — VoxCPM2 auto voice cloning, emotion and style detection (2026-12-08)
- Owner approved SpeechBrain IEMOCAP for emotion (2026-12-08); live acceptance uses the owner's own recordings and is
  **pending** (owner: continue without waiting). IEMOCAP training data is research-only: noted for commercial use.
- Service (`services/voiceclean`): modular `EMOTION_REGISTRY` (speechbrain-iemocap, rebuilt with transformers 5.27.0
  without the repo's remote code), `POST /emotion` (per segment, 8 s windows), `POST /analyze` (librosa F0, pitch range/
  variation, onset rate, pauses, loudness, effort, harmonicity, phrase endings), `POST /similarity` (ECAPA cosine).
- Studio: `app/voiceclean/expressive.py` (Unknown below 0.60 score / 0.15 margin, acoustic style rules, delivery text,
  Director delivery per emotion + genre), `app/voiceclean/autoclone.py` (job `voice_auto_clone`: clean → speaker check
  (needs_speaker under 70 %) → Whisper language/transcript → emotion → acoustics → preset with profile → VoxCPM2 preview
  → validation incl. ECAPA similarity), migration v26 (`voice_presets.profile`, `.delivery`, `voice_cleanings.preset_id`),
  VOICE_* settings, `POST /api/voice-cleaner/auto-clone`, `GET …/auto-clone/settings`, preview/patch `delivery`.
- VoxCPM2 provider: a control text is never sent together with prompt continuation (VoxCPM2 2.0.3's CLI refuses it).
- Movie Director: character `voice.preset_id` (validated, kept across language changes); `spoken_parts(…, genre)` adds
  per-line delivery; delivery in the scene cache key only for saved-voice lines (existing scene keys unchanged).
- UI: `components/AutoClone.jsx` in the AI Voice Cleaner (all toggles, delivery modes, speaker choice, detected values,
  notes, preview, save delivery), Movie Studio → Cast "Saved voice (VoxCPM2)"; en/km strings. Browser-checked: panel,
  custom fields, consent gating, Khmer labels, no console errors.
- Measured (8 TTS test cases, CPU): emotion 2.2–4.4 s per recording (first call 127.8 s incl. download), analysis
  3.1–7.3 s, service RSS ≈1.5 GB. Model overconfident on TTS audio (calm English → angry up to 1.00; Khmer → happy 1.00)
  → Preserve is the default delivery. VOICE_EMOTION_STYLE_TEST_REPORT.md, VOXCPM2_AUTO_CLONE_GUIDE.md.
- Evidence: `tests/test_voice_autoclone.py` 10 passed; full suite 558 passed (895 s); ruff clean; frontend build ok; studio/worker/telegram/voiceclean rebuilt and live (`/api/voice-cleaner/auto-clone/settings`, migration v26 on the real DB: existing preset unchanged, consent refusal 422).
- Open: live tests 1–10 in VOICE_EMOTION_STYLE_TEST_REPORT.md (owner's recordings), control-text effect on cloned
  voices, style thresholds on real fast/slow/whispered speech, GPU.

## Phase — AI Sound Director: voice acting, effects, ambience, score, mixer, QC (2026-12-08)
- Owner choices (2026-12-08): original local synthesis for music/SFX/ambience; Stable Audio Open + ACE-Step and lip
  sync prepared only (no downloads, GPU tests deferred to the new PC); acceptance with Vannda + one designed voice;
  do not rebuild the VoxCPM2 service.
- `app/sound/`:
  - `synth.py`: numpy only, 48 kHz; 21 effects, 13 stereo ambience beds, 11 music moods; seeded.
  - `plan.py`: screenplay → dialogue/emotion/delivery/pan, ambience, music mood and timed events (English + Khmer
    keywords); reactions only in pauses.
  - `mixer.py`: 8 tracks, per-line levelling to −20 dB, sidechain ducking (music −10, ambience −6, effect tails −10,
    foley −4), equal-power pan, look-ahead limiter −1.5 dBFS, EBU R128 measure.
  - `qc.py`: 10 checks; ≤3 repairs, with the bed reduction sized from the measured shortfall.
  - `director.py`: job `sound_design`; time-fitted new takes; ECAPA identity check.
  - `models.py`: registry and refusing adapters for Stable Audio Open, ACE-Step, MuseTalk, LatentSync and Wav2Lip,
    with licence notes.
- Wiring and UI:
  - Migration v27 `movie_sound`; `app/api_sound.py` (run, read, edit, regenerate, files, `/api/sound/models`).
  - Assembly `sound=director` (scene mixes plus opening/ending themes).
  - Movie Director status "sound" now real.
  - Movie Studio audio timeline editor `components/SoundDirector.jsx` (en/km).
  - Voice acting: per-line emotion from the line first (`line_emotion`), so pauses and delivery follow each line.
- Live (CINEMATIC_AUDIO_TEST_REPORT.md), Khmer storm scene, Vannda clone + designed voice, real VoxCPM2:
  - **QC ok** after 1 repair; emotions fear, fear, sadness, calm.
  - Voices matched within 0.3 dB; voice over background +15…+18 dB.
  - Master −16.4 LUFS / −1.5 dBTP.
  - 378 s on CPU; worker 205 MB, VoxCPM2 3.6–3.8 GB.
  - Run 1 exposed 4 defects (all fear, 10 dB voice mismatch, a gasp over a line, a wrong measurement), all fixed.
- Whole storyboard ("Guardian", 9 scenes): job done in 93 s, all scenes ok.
- Evidence:
  - `tests/test_sound_director.py` 16 passed.
  - Full suite 572 passed before the live fixes; re-run after them (TEST_REPORT.md).
  - ruff clean; frontend build ok; studio/worker/telegram rebuilt (VoxCPM2 untouched).
  - Commit fce9526 pushed to `feature/ai-movie-director-workflow`.
- Open:
  - Owner listening check of `data/sound-acceptance/20261208-083006/master-16lufs.wav`.
  - Full-movie assembly with `sound=director` live.
  - Lip sync and neural music on the GPU PC.

## Next action
S. Owner: listen to the Sound Director acceptance master and stems; then Finish the movie with Sound → AI Sound
   Director scene mixes and judge the result.
V. Owner: record your own voice (Khmer + English, plus music/two-speaker/acted-emotion clips) and run the live auto
   clone tests 1–10 in VOICE_EMOTION_STYLE_TEST_REPORT.md (see NEXT_TASK.md).
T. Owner: approve or reject the 3 pieces on Telegram, then check the panel shows the decision. Next build: A15 per
   IMPLEMENTATION_PLAN.md (publishing approved movie pieces would use `review.is_approved`).
R. Realistic video: run Tests 2–4 when the free quota allows (one production per day); on the NVIDIA PC benchmark
   CogVideoX-2B / Wan 2.1 1.3B / MuseTalk via ComfyUI (owner approves each download). See NEXT_TASK.md.
M. Movie Studio A13: movie QC + automatic scene repair (see NEXT_TASK.md). Before moving PCs: run
   `scripts\export-migration.ps1` on the real data with the owner present.
H. Let the agent make one video: confirm QC/auto-repair live and the Quality report button on the phone; check that
   loudness normalisation brings narration near -14 LUFS (published reel measured -21.2).
- AI Assistant (v0.6.0): YouTube live-tested (private). Next: Facebook/TikTok draft posts when the user has developer
  apps; re-fetch YouTube metrics after a few days to exercise Organic Boost with real data.
0. Done 2026-12-05: stock safe search (v0.4.6) and full regression (v0.4.7, below). Open from the regression: stock relevance for loosely described scenes (Khmer one-click picked weakly related images); one-click visuals time depends on Commons download speed.
1. (User) Optional free Pexels key for more vertical footage. Listen to `data/bench/voxcpm/service/*.wav` (EN + KM) and judge Khmer pronunciation. Then continue with stock video clips, one-click pacing, AI images, effects, performance and full regression.
1. (User) Optional free Pexels/Pixabay keys in `.env` → live-test those providers.
2. Khmer: test the Khmer Whisper on real recordings (user-supplied clip); consider a Khmer word segmenter (e.g. a small dictionary/CRF model, licence check + approval) for caption line breaks; Openverse relevance for Khmer place names.
3. (Approval/optional) ComfyUI + a small CPU model (e.g. SD-Turbo) to test AI images end to end.
4. ~~One-click pacing~~ done in v0.4.2 (see below). Still open: footage cut per sentence inside a long scene.
5. Test face tracking with a real talking-head clip; run the CI workflow once a remote exists (never pushed from here).

## v0.4.0 — VoxCPM2 local voice (2026-12-04)

### Implemented
- `services/voxcpm/` (Dockerfile + `server.py`): official `voxcpm` **2.0.3** on CPU torch **2.9.1**; lazy load, idle unload (600 s), one inference at a time, `/health`, `/load`, `/synthesize` (WAV + `X-Gen-Seconds`/`X-RTF`/`X-RSS-MB` headers), `/unload`; download only with `VOXCPM_ALLOW_DOWNLOAD=true` or `python server.py download`. Checked against the installed source: no `seed` kwarg (torch global seed used), `optimize` (torch.compile) is CUDA-only so off on CPU, CPU keeps the checkpoint's bf16.
- Compose `voxcpm` service behind profile `voxcpm` (no host port, 7 GB limit, healthcheck); `VOXCPM_URL` default for studio/worker; `.env.example` entries.
- `app/heavy.py`: cross-process heavy-AI lock (file lock + holder name), used by Ollama, Whisper, ComfyUI and VoxCPM2; cancellable waits; clear "X is still running" error.
- `app/providers/voxcpm.py`: per-sentence synthesis with disk cache, emotion/design control prefix, sentence-timed captions, Ollama unload before synthesis.
- Voice presets (DB migration v4): Edge or VoxCPM2, design/emotion/CFG/steps/seed, cloning with required consent statement (≥20 chars) + timestamp; reference audio protected from deletion (409); 16 kHz reference conversion.
- Render: `voice.provider="voxcpm"`, `preset_id`, `design`, `emotion`, `fallback` (whole-video Edge fallback with a note); metadata labels AI voice, preset, cloned asset and consent.
- UI: VoxCPM2 option with saved voice / description / emotion / fallback / preview; new **Voices** page (status, RAM, free memory, presets, cloning with consent); EN + KM strings.
- `scripts/bench_voxcpm.py`: load time, RTF, RSS, Whisper CER for 2 EN + 3 KM sentences.

### Test evidence
- `.\.venv\Scripts\python.exe -m pytest -q` → **80 passed** (82 s); `ruff check app tests scripts services` → clean. New `tests/test_voice.py` (8): heavy lock serialise/timeout/re-entrancy/cancel, control text, sentence timing + cache against a fake VoxCPM2 HTTP service, not-configured and HTTP 500 errors, preset consent validation + asset guard + cloned preview payload, render with VoxCPM2 (AI-voice metadata), Edge fallback and no-fallback failure.
- Docker: `tufu-voxcpm:local` built (4.1 GB image); service healthy, reports `model_present=false`; `/synthesize` → HTTP 503 "model not found … needs approval". Studio `/api/voices/status` reaches it.
- Browser (in-app, Docker app on :8090): Voices page shows the status, saved a design preset through the form, Create → Voice step lists VoxCPM2 with the saved voice, emotions and fallback toggle. Test preset deleted afterwards.
- Intel acceleration: no `/dev/dxg` or `/dev/dri` in containers, `torch.xpu.is_available()` false → CPU only. Not pursued further (would need a native Windows runtime outside Docker; VoxCPM documents CPU/CUDA/MPS).

### Not yet verified (blocked on approval)
- Real VoxCPM2 inference: weights (≈4.96 GB: model.safetensors 4.58 GB + audiovae.pth 377 MB) **not downloaded**. Speed, RAM, Khmer pronunciation and cloning quality are unmeasured. Expect bf16 on a 4-vCPU VM without AVX-512/AMX to be slow; the Docker VM is capped at 8 GB (`.wslconfig`), so other large containers should be stopped during synthesis.

### VoxCPM2 download + first load attempt (2026-12-04, approved)
- Weights downloaded into `data/models/VoxCPM2` (model.safetensors 4,580,080,592 B; audiovae.pth 376,951,122 B; matches HF). Stale partial files removed.
- First load (bf16, CPU) **stalled**: Windows had ~2.2 GB free of 16 GB (SQL Developer, Java, Chrome, Telegram, VS Code open); the Docker VM (8 GB cap) was swapped to disk; Docker and WSL stopped responding. User restarts Docker manually. Not a code bug: VoxCPM2 bf16 needs ~5-6 GB of real RAM.
- Root cause found in the official loader (`VoxCPM2Model.from_local`, voxcpm 2.0.3): it builds the model in float32 (~9 GB), converts to bf16, then loads the whole 4.6 GB checkpoint — >10 GB peak.

### Low-memory mode (`services/voxcpm/lowmem.py`, experimental, default `VOXCPM_LOWMEM=int8-lm`)
- Builds the official classes with Linear/Embedding weights on the `meta` device, fills them one tensor at a time from the memory-mapped safetensors, quantizes the two language models' linear layers to dynamic int8 (per-channel), keeps the local encoder + diffusion decoder in bf16 and small layers in float32, AudioVAE float32; audio decoded with the official `generate_streaming` (avoids a large float32 decode); `malloc_trim` after load/unload.
- Variants measured in a 4-5 GB capped container (4 vCPU, i5-13500H, torch 2.9.1 CPU), sentence "Hello, this is a low memory test." + a Khmer sentence, transcribed back with Whisper:
  | variant | RSS | RTF | result |
  |---|---|---|---|
  | `int8` (decoder also int8) | 4.0 GB | 3.6 | **noise** — Whisper heard nothing in EN, gibberish in KM. Not usable. |
  | `int8-lm`, decoder bf16 (default) | 4.3 GB | ~10 | EN exact; KM close |
  | `int8-lm`, decoder float32 (`VOXCPM_FP32_SCOPES=feat_decoder.`) | 5.05 GB | 7-9.5 | EN exact; KM close |
- Microbenchmark (4 threads): float32 matmul 2-4x faster than bf16 for decoder shapes (no AMX/AVX-512 on this CPU); int8 dynamic ~4x faster than float32.
- Official bf16 mode could **not** be compared (needs >10 GB RAM), so the effect of int8 on quality is not measured against the reference.

### Service benchmark (`scripts/bench_voxcpm.py`, default int8-lm, 10 steps, CFG 2.0, seed 1234; `data/bench/voxcpm/service`)
| sample | audio | gen | RTF | CER (Whisper) | Edge TTS CER, same text |
|---|---|---|---|---|---|
| EN "Welcome to TUFU AI Reel Studio…" | 7.36 s | 87 s | 11.9 | 0.077 ("Teofu", "Real") | – |
| EN cheerful "Drink a glass of water…" | 2.56 s | 29 s | 11.4 | 0.000 | – |
| KM "សួស្តី! សូមស្វាគមន៍…" | 3.36 s | 44 s | 13.2 | 0.444 | 0.422 |
| KM warm "ថ្ងៃនេះ យើងនឹងចែករំលែក…" | 2.88 s | 39 s | 13.4 | 0.340 | 0.320 |
| KM "ផឹកទឹកមួយកែវ…" | 2.08 s | 28 s | 13.4 | 0.553 | 0.289 |
- Load 51 s (first request), RSS 4.7 GB while loaded; idle unload after 600 s. CER uses the Khmer Whisper fine-tune, which itself errs on these sentences (see the Edge column); VoxCPM2 Khmer is comparable to Edge on 2/3 sentences and worse on 1, and speaks faster than Edge. **Listening check by a Khmer speaker still needed.**
- Streaming decode disables VoxCPM's "bad case" retry (official limitation).

### End-to-end render
- Khmer text reel, voice=voxcpm (design "young Cambodian woman, clear and friendly", emotion warm, fallback off) → job `b5d63ff1…` done in 62 s: 720x1280 h264/aac, 8.0 s, captions at sentence timing (0-2.24 s, 4.0-5.6 s), metadata `ai_generated_voice: true`, Khmer caption frame checked visually.

### Practical guidance (this PC: 16 GB RAM, ~2 GB free with the user's apps)
- VoxCPM2 runs in ~4.7 GB; it worked with the user's apps open in these tests, but leave headroom. Expect ~12x real time: a 30 s narration ≈ 6 min. Edge TTS remains the default.

## v0.4.1 — automatic stock footage selection (2026-12-04)

### Implemented
- **Wikimedia Commons video provider** (`wikimedia`, keyless, `WIKIMEDIA_ENABLED=true`): `filetype:video` search, licence filter (CC0 / public domain / CC BY / CC BY-SA only; GFDL-only and unknown skipped), clips < 2 s skipped, WebM transcode chosen (smallest with short side >= 1080, else largest), author/licence/page/description/categories recorded; ≥1 s between API calls; actionable 403 (robot policy) / 429 messages. Optional `WIKIMEDIA_CONTACT` (your email/website) is added to the User-Agent as Wikimedia's robot policy asks.
- **Selection rules** (`app/visuals.py`, `stock.py`): a result must match ≥ 50 % of the query words and, if it has a descriptive title, share a word with the title; ranking uses the resolution left after the 9:16 crop (`crop_quality`); clips that would be upscaled > ~3x are skipped; queries broaden step by step (drop trailing keywords, down to 2 words) with a note; long clips start 30 % into the spare time (max 8 s) instead of at 0 s.
- UI: "Wikimedia Commons videos" source in One-click; EN/KM labels; `.env.example`.

### Test evidence
- `pytest -q` → **83 passed** before the User-Agent change, then `tests/test_visuals.py` **23 passed** (new: Commons parsing/licence filter/derivative choice/cache, selection rules, query broadening + unrelated-clip skip + trim start, User-Agent contact + 403/429 messages). `ruff check` clean.
- Live from Windows (native): Commons searches returned HD clips with licences, e.g. "rice field" → "Rice field Japan autumn" 1920x1080 31 s CC BY 4.0; "city traffic night" → "Traffic situation in Mango Avenue Cebu City" CC BY-SA 4.0; "drinking water glass" broadened to "drinking water" (old rules picked "Glass blowing…" and an alcohol video).
- Live in Docker, before `WIKIMEDIA_CONTACT`: Commons answered **403 "Please respect our robot policy"** (and 429 after my burst of test queries); the test reel fell back to Openverse images. After the user set `WIKIMEDIA_CONTACT`: searches worked, but **file downloads still got 403** (download step used the plain User-Agent) → fixed: downloads from Wikimedia use the same contact User-Agent (other providers never receive the contact; tested).
- Live one-click after the fix (job `647f567d…`, own 4-sentence script, media=video, Edge voice): 20.0 s 720x1280 h264/aac in 47 s; **all 4 scenes real Commons footage**: "Rice field Japan autumn" (CC BY 4.0), "Watering plants" (farmer working a field, CC BY-SA 4.0), NOAA/CIRA satellite storm loop for "monsoon rain" (public domain; on-topic but satellite view, carries a NOAA logo), "Traffic situation in Mango Avenue Cebu City" (CC BY-SA 4.0). Two queries broadened, one unrelated clip skipped; clip starts 0.9-8 s. CREDITS.txt lists all four. Found + fixed: metadata labelled these "uploaded video clip" (label now derives from the stock provider list; test covers every provider).
- Final: `pytest -q` → **86 passed**; ruff clean.

## v0.4.2 — one-click pacing (2026-12-04)

### Problem (measured)
Live one-click reel (job `647f567d…`): each 5 s scene had only 2.2–2.6 s of speech (captions at 0.1–2.5, 5.1–7.75, 10.1–12.55, 15.1–17.34 s) — about half of every scene was silence covered by music.

### Implemented
- `RenderOptions.pacing`: `auto` (default) | `fixed` | `fit_voice`. `auto` = `fit_voice` for one-click (`app/autoreel.py`) and `fixed` in the editor, so existing projects render exactly as before.
- `fit_voice` (`app/media/render.py`): each narrated scene = end of speech + 0.45 s (`FIT_PAUSE`), last scene + 0.6 s more (`FIT_END_HOLD`), minimum 1.8 s (`FIT_MIN_SCENE`). Unnarrated scenes and voice "none"/upload are unchanged.
- End of speech = `speech_end()` (`app/media/ffmpeg.py`, silencedetect −40 dB, trailing silence only; ffmpeg's EOF `silence_end` handled) but never earlier than the provider's last word/sentence timing, capped at the file length. Edge MP3s carry ~0.5 s trailing silence, which otherwise doubled the pause.
- One-click writes the rendered scene lengths back into the returned storyboard ("open in editor" keeps the pacing) and adds a note when the reel ends < 75 % of the requested length.
- UI: "Pacing" select in render settings (EN/KM).

### Test evidence
- New tests: `test_fit_voice_pacing_sizes_scenes_to_the_narration`, `test_fixed_pacing_is_the_editor_default`, `test_speech_end_ignores_trailing_silence`, one-click asserts `fit_voice` + storyboard lengths. `pytest -q` → **89 passed**; ruff clean; frontend build OK.
- Live Docker one-click ("Three tips for better sleep", 20 s, Ollama script, Edge EN voice, auto visuals):
  - before the trailing-silence fix: 27.4 s, ~1.1 s gap at every scene boundary;
  - after (job `d5ced82f…`): 18.3 s 720x1280 h264/aac, 6 scenes 2.0–4.6 s, **largest gap between captions 0.21 s**, end hold 0.71 s.
- Not verified: listening check of the cut points by ear; Khmer + VoxCPM2 under fit_voice (same code path, VoxCPM sentence timings).

## v0.4.3 — optional local AI images (2026-12-04)

### Implemented
- `services/imagegen/` (Dockerfile + `server.py`): diffusers 0.43 on CPU torch 2.9.1 (first layers shared with the VoxCPM image); `/health`, `/load`, `/generate` (JSON -> PNG, `X-Gen-Seconds`/`X-Steps`/`X-RSS-MB`), `/unload`; lazy load, idle unload (300 s), one generation at a time; safety checker not loaded (-1.2 GB); LCM models get `LCMScheduler` (4 steps, guidance 8), other SD1.x folders 25 steps. Download opt-in: `python server.py download` fetches only the diffusers files (~4.3 GB; skips ONNX copies, the single-file checkpoint and the safety checker).
- Compose service `imagegen` (profile `imagegen`, no host port, 6 GB limit, healthcheck); `IMAGEGEN_URL` default for studio/worker; `.env.example`.
- `app/providers/imagegen.py` (status with actionable reasons, cache by model+parameters, heavy-AI lock, unloads Ollama/VoxCPM2 first) and `app/providers/aiimage.py` (ComfyUI when ready, else local). Used by auto visuals (`source="ai"`), the `/api/ai/image` job and `/api/capabilities` (`ai_image`). `AIImageRequest.steps/cfg` now default to the engine's own (None).
- Labels: asset source "AI-generated locally (<model>, seed N)", licence note with the model licence; `visual_label` "AI-generated image via local model (…; motion is not generative)"; library marks `imagegen:` assets as AI.
- UI: AI availability from `caps.ai_image` (local or ComfyUI); EN/KM strings.

### Test evidence
- New tests (simulated service): generate + cache + other models unloaded first, missing-model message, API 503 + capabilities, AI image job + labels. `pytest -q` → **92 passed**; ruff clean; frontend build OK.
- Real service in Docker with the 8.8 MB test pipeline `hf-internal-testing/tiny-stable-diffusion-torch` (deleted afterwards): SD path (25 steps) and LCM path (4 steps) both returned valid PNGs; studio `/api/capabilities` → `ai_image.ready=true, backend=local`; `/api/ai/image` job → 512x896 asset labelled "AI-generated locally (…, seed 3)". Found + fixed: attention slicing made generation **3x slower** on this CPU (20.4 s vs 6.5 s) → now opt-in (`IMAGEGEN_ATTENTION_SLICING`).
- Speed of the real model, measured with its exact UNet/VAE configs and random weights (same compute, no download), 4 threads: UNet **3.1 s/step** at 512x512, **6.2 s/step** at 512x896; VAE decode 512x896 **18.3 s** → ~45 s per 9:16 image with 4 LCM steps, plus model load.
- **Real model (user approved the download, 2026-12-04):** `python server.py download` fetched 13 files in 10 min 53 s, 4.0 GB on disk (unet 3,438,495,328 B, text encoder 492,265,168 B, VAE 334,643,268 B, matching the Hub sizes).
- Benchmark (`data/bench/imagegen/`, 512x896, 4 LCM steps, seed 42, 4 threads): 56.5 / 46.3 / 51.9 / 46.4 s per image (the first includes the ~1 s memory-mapped load); RSS 3.6 → 4.4 GB; container 3.5 GiB afterwards (idle unload after 300 s).
- Visual check (contact sheet): soup and dark bedroom look clean and photographic; rice-field farmer has a duplicated hat and a smeared face; the neon street is painterly with gibberish signs. People, hands and text are the weak spots (typical for SD1.5-class models; LCM ignores negative prompts).
- Live one-click reel with `visuals.source="ai"` (job `847f42a4…`, "Easy vegetable soup for a rainy day", Edge EN, fit_voice): **230 s** total, 4/4 scenes `ai:local`, 16.4 s 720x1280 h264/aac; frames on-topic (kitchen, chef chopping carrots, soup pots, bowl with bread); the chef's face and hands are distorted. Metadata: "AI-generated locally (SimianLuo/LCM_Dreamshaper_v7, seed 1000…)", licence "MIT (per model card)", visual labels "animated still … motion is not generative".
- Not verified: ComfyUI against a real server; Khmer visual prompts (keywords are translated to English first, as for stock search).

## v0.4.4 — animated word captions + progress bar (2026-12-05)

### Implemented
- Caption animations `word_highlight` (spoken unit in the highlight colour, 110 %), `typewriter` (later words laid out but invisible via alpha, so lines never reflow) and `word_pop` (typewriter + scale bounce). One ASS event per unit; timing from provider word boundaries when there is one per unit, else spread by displayed length (`captions.unit_times`). Units come from `karaoke_tokens`: words for spaced text, groups of 3 grapheme clusters for unspaced Khmer. `word_pop` with the boxed style falls back to typewriter (popping words inside per-piece boxes looked jumpy).
- Effect `progress_bar` (`EffectOptions`): accent-coloured strip along the bottom, full at the end. `drawbox` cannot animate size over time (FFmpeg rejects `t` in its width), so a colour source is overlaid with a time-based x (`render.progress_bar_graph`).
- UI: new animation options + progress-bar toggle, live preview (EN/KM labels). Fixed a pre-existing preview bug: the karaoke preview used a transparent text fill, so only the black outline was visible; previews now animate the text colour.

### Test evidence
- `tests/test_effects.py` (5): word timings + one highlighted word per event + line breaks kept; typewriter/pop hide later words without reflow; Khmer units never start with a COENG or dependent vowel for all three animations; `to_ass` event count; real render with progress bar measured by pixels (bar 15–35 % wide at 25 % of the video, 65–85 % at 75 %). `pytest -q` → **97 passed** (wall clock 8 h 33 min because the PC slept during the run; normally ~100 s); ruff clean; frontend build OK.
- Docker renders checked by eye (`data/bench/effects/`): EN `word_highlight` follows Edge word timing ("a" → "water" → "up."); KM `word_highlight` highlights cluster groups with correct shaping (e.g. ភ្លាម subscripts intact); KM `word_pop` + boxed reveals progressively (this is what led to the boxed fallback). Progress bar visible in all.
- Browser (localhost:8090, One-click → Voice, captions, look and export): the three new animations are listed, the progress-bar toggle shows a bar in the preview, and the caption preview is readable.
- Not verified: Khmer highlight at real word boundaries (needs a Khmer word segmenter); VoxCPM2 sentence-level timing with word animations (falls back to proportional timing).

## v0.4.5 — render performance (2026-12-05)

### Measured first (`scripts/bench_render.py`, Docker worker, 4 vCPUs, 24 s 1080x1920 reel: 6 scenes = stills, video clip, templates; transitions; warm grade; word-highlight captions; progress bar)
- Baseline 46.5 / 31–33 s (noisy: the PC runs other apps). Scene clips ~6–8 s, final pass ~25–37 s.
- Final pass ablation (best of 2): transitions only 3.1 s; **+ warm grade 13.7 s** (colorbalance: ~0.4 s per second of 1080x1920 video); + captions 14.3 s; + progress bar 16.1 s; + x264 encode 20.6 s. `FFMPEG_THREADS` changes were within noise.
- Rejected: Hald CLUT / lut3d (1.7–3.7 s per 8 s: no better); per-channel YUV curves (only half of the look reproduced); per-channel RGB curves alone (shadow tint missed in cinematic/cool, visible side by side).

### Implemented
- Grades `cinematic`/`warm`/`cool`: per-channel cubic RGB curves (`lutrgb`) + 3x3 matrix (`colorchannelmixer`) fitted to colorbalance output on real frames + the full colour cube (`scripts/fit_grades.py`; held-out error 0.9–1.2/255 in the fit, ~2/255 through the full YUV pipeline, grades themselves change pixels by 3.8–7.8). 3.0–3.7 s → 1.25–1.3 s per 8 s of 1080x1920. Originals kept as `LEGACY_GRADES` for tests.
- Grade applied per scene clip: before zoompan on stills/templates (once per image, not per frame), after downscaling on video clips; the final pass keeps vignette/grain/letterbox/captions/progress bar.
- Scene clips rendered in parallel (`RENDER_PARALLEL`, default 2; 1–4 measured 16.6/15.1/14.6/14.6 s, so 2 keeps memory low). Cancellation/errors propagate from the threads.
- Progress-bar strip generated in YUV (no RGB conversion).
- Timings: every job result has `timings` (each ffmpeg step; one-click adds script / visuals / narration / render stages); visual reports have seconds per scene.
- Stock downloads: 10 s connect / 30 s read timeout (was 60 s each) so a stalled host can't hold a scene for minutes.

### Test evidence
- Same container, old (HEAD) vs new code alternating: final **27.9–33.5 s → 15.6–17.6 s**, preview **13.6–13.9 s → 7.3–7.8 s** (~1.8x). Frames old vs new side by side identical by eye (`data/bench/perf/old-vs-new.jpg`), also mid-transition; real-photo grade comparison in `data/bench/grades/`.
- One-click 20 s reel, final 1080x1920, Edge voice, warm grade (live): 109 s total = script 31.9 s (Ollama, 12.9 tok/s measured), visuals 51.6 s (Openverse/Wikimedia searches incl. failed downloads HTTP 403/424 and broadened queries), narration 6.3 s, clips 1.3–3.1 s each, final encode 6.9 s. A cold re-run of the same visual search took 11.4 s and downloads 3.4 s, so the 51.6 s was network-dependent (not reproduced).
- New `tests/test_performance.py` (5): fast grades within 3.5/255 of colorbalance on a deterministic colourful frame; grade in clip commands (before zoompan for stills) and not in the final graph; timings present; parallel runner overlaps 2 tasks, raises the first error, runs serially with 1. `pytest -q` → **102 passed** (1 min 56 s); ruff clean.
- Not done: Ollama script speed (bound by the 3B model on CPU); GPU encoding (no NVIDIA; Intel Quick Sync inside Docker/WSL not tried).

## Frontend styling — 2026-12-04

- Refreshed the studio sidebar, dashboard, creation cards, and upload controls. Shared creation cards across Dashboard and Create, and replaced navigation and editor glyphs with React Icons 5.5.0. Added English and Khmer labels for the updated shell controls.
- `cd frontend; npm.cmd run build` passed. `git diff --check` passed.
- Local headless Edge and Chrome both exited before rendering because their GPU process could not start in this environment. Next frontend check is to verify desktop, 375 px mobile, and Khmer navigation in an interactive browser.

### Flat styling pass

- Applied a zinc palette with one indigo accent, 1 px borders, system typography with Khmer fallbacks, and Feather SVG icons. Removed frontend gradients and shadows. Brand colors appear as solid samples in the brand and caption previews.
- `cd frontend; npm.cmd run build` and `git diff --check` passed. A source scan of `frontend/src` and `frontend/public` found no gradient functions, shadow declarations, or emoji glyphs.
- Next check is a visual review of light and dark mode on desktop and at 375 px, including Khmer labels and the updated previews.

## v0.4.6 Stock safe search — 2026-12-05

- Why: one-click job notes quoted explicit Openverse/Wikimedia titles (a slur; porn videos found by "smiling man" through Commons search), even though they were skipped as unrelated.
- `STOCK_SAFE_SEARCH` (default true): Pixabay `safesearch=true`, Openverse `mature=false` plus results flagged `mature` dropped, and a local whole-word filter (`stock.EXPLICIT`: sexual terms, slurs, graphic violence) on title + tags/alt text + Commons categories/description. Applied in `stock.search()` to fresh and cached results, so blocked items never reach the UI, rankings or notes; explicit search queries are refused with a clear error. `false` restores provider defaults.
- Tests: `test_stock_safe_search_filters_explicit_results` (`pytest -q` → **103 passed**, ruff clean; explicit title/tag/mature items dropped, cache still filtered, whole words only e.g. "Analysis"/"Essex" kept, query blocked, params sent, opt-out). Live in the Docker worker: Wikimedia "smiling man" 12 raw → 4 kept (all 8 dropped were porn-category clips), Openverse "smiling stretching" 12 → 4 (fetish/lingerie tags), "man putting away" 12 → 11 (the slur title), "drinking water" 12 → 12. No false positives seen in these samples.
- Limit: a word list, not image classification; untagged explicit media can still appear. No NSFW image model is used (none bundled; would be a download).

## v0.4.7 Full regression — 2026-12-05

New `scripts/regress_live.py OUT_DIR [--offline] [--only a,b]`: drives the running stack over HTTP like the UI, downloads every output and checks it with ffprobe (size, 30 fps, H.264 yuv420p, AAC when there is audio, no stray audio on silent reels, duration, audio/video length, faststart), extracts caption frames, writes `report.json`. Generated fixtures only.

### Run (Docker image rebuilt from the working tree, reporting `0.4.6`; bumped to `0.4.7` after the fixes; host port bound to 127.0.0.1)
`docker compose config` OK; `docker compose up -d --build studio worker` OK; `/api/health` ok; UI 200.
`python scripts/regress_live.py data/regress` → **21/21 cases pass** (after the fixes below; first pass found the bugs):

| Case | Result |
|---|---|
| legacy `/api/jobs` text / image+music / long split (45 s by 20 s → 3 parts summing to 45 s) | pass, 1080x1920 |
| story final: still + video (trimmed) + silent video + template, cinematic grade, vignette, grain, progress bar, boxed word-highlight captions, music, watermark | pass, 16.0 s (scenes are extended by the transition, so total = sum of scenes) |
| Khmer captions karaoke / word_pop / typewriter | pass; frames checked: coeng subscripts and vowels shaped, units never split clusters |
| aspects 1:1 (720x720) and 16:9 (1280x720) preview | pass |
| `/api/render/long` 2 explicit clips, fit crop, transcript captions | pass, 15.0 / 15.5 s |
| one-click offline (template script + template visuals, built-in music) | pass |
| batch (2) + history + ZIP | pass |
| invalid uploads (text as .jpg, truncated MP4, SVG, video as image, legacy job with one bad image, 0.2 s scene) | 4xx/422, no assets left behind |
| path traversal / exposure (`/media/../studio.db`, encoded variants, `/data/...`, `/.env`, assets via `/media`) | all 404/SPA page, nothing leaked |
| cancel a running render, then retry + cancel | pass (cancelled in ~2 s, no MP4) |
| restart: graceful `docker compose restart worker` mid-render | re-queued without spending an attempt, finished (attempts 1) |
| restart: hard crash `docker compose kill -s SIGKILL worker` + start | recovered after the 45 s heartbeat window, finished as attempt 2 (73 s) |
| studio API restart | job history kept (75 → 75) |
| Ollama storyboard EN (qwen2.5:3b) / KM (gemma3:4b) | pass, 66 s / 81 s; KM text is Khmer |
| TTS preview Edge EN / Edge KM / VoxCPM2 EN | pass, 2.2 s / 2.6 s / 90 s (VoxCPM on CPU) |
| Khmer story with Edge voice, fit_voice pacing, word highlight | pass; frames show word-level highlight in sync |
| stock search Openverse / Wikimedia; explicit query | 18 / 18 results; explicit query 400 |
| one-click EN auto (Ollama + stock + Edge, final) | pass; 385 s → 370 s → **296 s** over the fixes (script 37 s, visuals 224 s, render 31 s). Visuals time is Wikimedia Commons bandwidth (0.09–0.2 MB/s during the runs): five Commons clips were abandoned early as too slow |
| one-click KM auto (preview) | pass, 139 s, 13 s reel (paced to narration) |
| AI image (local imagegen, LCM Dreamshaper) | pass, 84 s incl. model load |
| analyze long video (Edge speech → Whisper base) | pass, transcript contains the spoken words |

Browser (in-app pane, live Docker): dashboard, projects history, one-click form, EN↔KM UI switch, no console errors, 375 px mobile without horizontal overflow.
Final confirmation: image rebuilt with all fixes, full suite again → **21/21 pass** (`data/regress/report.json`; first pass in `report-pass1.json`).
Host: `pytest -q` → **108 passed**; `ruff check .` clean; `npm run build` OK; `git diff --check` clean.

### Bugs found and fixed
1. One-click EN took 385 s: one Commons clip trickled for 3+ min before failing. Downloads now have an overall deadline (60 s images, 120 s videos) on top of the 30 s read timeout, give up after 8 s when the measured rate cannot finish before the deadline (e.g. "0.09 MB/s, 174 MB would take 1960 s"), and refuse files over `STOCK_MAX_DOWNLOAD_MB` from `Content-Length` before reading; partial files are removed.
2. Query broadening dropped the key word ("doing quick stretch" → "doing quick") and used a Russian Wikipedia screencast. Broadening now tries the query without generic words (`keywords.WEAK`) first, then shorter ones and the last two words, and never searches a query made only of generic words.
3. Openverse images hosted on upload.wikimedia.org got HTTP 403: the Wikimedia contact User-Agent is now used for any `*.wikimedia.org` URL, not only Wikimedia-provider items.
4. Boxed captions + word highlight drew a separate, taller box for the highlighted word (libass draws one box per styled run). Now one box per line from a background event; the animated text hides its own boxes and is not scaled. Checked by rendering both styles with libass.
5. Explicit stock search returned 503; now 400 with a clear message.
6. `/api/capabilities.visual_providers` was hard-coded (`stock: false` while Openverse/Wikimedia work); now computed, plus `ai`.
7. Version strings were stale (`0.3.0` API, `0.2.0` UI) → `0.4.7`.

### Not covered / unverified
- Pexels/Pixabay (no keys), ComfyUI (no server), face tracking on a real talking head, GPU paths (no NVIDIA), Khmer TTS quality by ear, upload of a real phone video with rotation metadata (covered only by the unit fixture).
- Stock relevance is keyword-based: the Khmer one-click picked loosely related images.
- Possible follow-up: remember a slow host for the rest of a job (scene 5 still tried four slow Commons clips, ~8 s each).


## v0.5.0 — free AI video generation + social auto publisher (2026-12-06)

### Research (official docs, 2026-12-06) — details in PROVIDERS.md / SOCIAL_MEDIA_SETUP.md
- Only officially free video API found: **Zhipu CogVideoX-Flash** (BigModel). **Agnes Video 2.5 Flash** is $0 as a
  limited-time trial (classed `free_trial`). Hugging Face (no free credits since 7 Oct 2026), Replicate, fal: paid → documented, not integrated.
- Publishing: YouTube Data API v3 (localhost redirect allowed, unverified projects upload private), Facebook Graph
  v27.0 Reels (HTTPS redirect, Standard vs Advanced Access, 30 Reels/24 h), TikTok Content Posting API (HTTPS
  redirect, unaudited apps SELF_ONLY / 5 users per day). TikTok token endpoint page returned 403 → not verified.

### Implemented
- `app/videogen/` adapters (CogVideoX, Agnes, ComfyUI video) with capabilities + cost classes; policy (FREE_ONLY,
  unknown = paid, approval, `DAILY_AI_BUDGET_USD`, `VIDEO_DAILY_LIMIT` reserved atomically), cache, resume after
  restart, auto fallthrough, explicit labelled fallbacks; `video_generations` history; worker kind `aivideo`;
  `/api/video/*`. One-click `ai_video: off|prefer|only`, image-to-video scenes, per-scene labels.
- `app/vault.py` (Fernet-encrypted UI-saved keys/tokens, env precedence, redaction), `app/net.py` (SSRF-safe downloads).
- `app/publish/` YouTube / Facebook / TikTok adapters, OAuth (single-use state, PKCE for Google, paste-to-finish),
  token refresh/rotation, publish jobs (approval gate, idempotency, atomic claims with lock expiry, resumable state,
  backoff, per-platform isolation), publisher loop in the worker (10 s). `/api/publish/*`, `/api/analytics`.
- `app/scheduler.py` (Asia/Phnom_Penh, 07/12/19 ×3 defaults, weekly, catch-up window, no backlog, daily limit,
  pause/resume), `app/topics.py` (dedupe, Ollama or offline list, post metadata). `/api/schedules`, `/api/content-calendar`.
- DB migration v5. UI: new sidebar (all requested sections), Generate Video button, Text/Image to Video, AI Image
  Generator, AI Providers, Social Accounts, publish form (TikTok UX rules), Auto Publisher, Content Calendar,
  Publishing History, Analytics, Settings; EN/KM strings.
- Docs: PROVIDERS.md, FREE_VIDEO_API_SETUP.md, SOCIAL_MEDIA_SETUP.md, AUTO_PUBLISHER_GUIDE.md, FEATURES.md,
  USER_GUIDE.md, `.env.example`.

### Test evidence
- `pytest -q tests/test_videogen.py tests/test_publish.py` → **38 passed** (all provider/platform HTTP mocked; real
  FFmpeg renders for the worker, fallback and one-click cases).
- Full suite `pytest -q --ignore=tests/test_ai_collaborate.py` → **153 passed, 2 failed**. Both failures are in
  `tests/test_visuals.py` (`test_one_click_with_stock_writes_credits`, `test_selection_rules_coverage_title_crop_and_trim`)
  and come from the uncommitted Codex stock-relevance work in `app/providers/stock.py` / `app/visuals.py`
  (files not touched in this session). Proof: on a clean `git worktree` of commit 4c7ceff (all v0.5 changes, without
  the uncommitted Codex diff) both tests pass (`2 passed`).
- `ruff check app tests` clean; `npm run build` OK.
- Browser (native dev server :8091): Text to Video (estimate explains missing keys, Generate disabled), AI Providers,
  publish form (video preview + generated thumbnail), Social Accounts, Auto Publisher, Content Calendar (schedule
  created via the modal, offline Khmer topic preview, then deleted), History, Analytics, Settings, AI Image, Image to
  Video; Khmer UI checked visually; no console errors.

### Classification
| Check | Result |
|---|---|
| Real AI video generation (5 s clip) | **blocked by credentials** (no BIGMODEL/AGNES key) |
| AI video policy, cache, resume, fallthrough, fallbacks, one-click modes | mock-tested |
| OAuth + upload + status for YouTube / Facebook / TikTok | mock-tested; live **blocked by credentials/app review** |
| Scheduler, topics, calendar | mock-tested (offline topics); Ollama topic path implemented-not-tested |
| 30-second Khmer reel (existing pipeline) | live in v0.4.7 regression; not repeated with AI video (no key) |
| ComfyUI video | implemented-not-tested (no server/GPU) |

### Live (Docker, image rebuilt from the working tree, `/api/health` → version 0.5.0, studio + worker healthy)
- `GET /api/video/providers`: FREE_ONLY on, all three providers "not ready" with actionable reasons; `/api/publish/platforms`: none configured.
- `POST /api/video/generate` (text, no fallback) → **409** with the reason list (nothing queued, nothing sent).
- Image-to-Video with `fallback=animated_image` → done in Docker: 1080×1920 h264, 5.0 s, result label
  "Animated still image (pan/zoom), NOT generative AI video".
- One-click Khmer, 30 s target, `ai_video=prefer`, Ollama script, Edge TTS → done: 1080×1920 h264/aac, **15.8 s**
  (existing fit-to-voice pacing: the Ollama script was short; the note says so), per-scene note "AI video
  unavailable … used other visuals instead", AI video stopped after the first policy refusal. Frame at 6 s checked:
  Khmer captions shaped correctly.
- Docker UI (`/#/providers`) loads, no console errors; served bundle contains the new pages.

## 2026-12-06 (later): first live AI video attempts, busy-retry, Gemini text AI
### First live AI video attempts (Agnes, user's key)
- BigModel sign-up is not possible from Cambodia (no Cambodian phone option) → user created an **Agnes** API key
  (personal "API Keys", not Enterprise) and saved it on the AI Providers page.
- `POST /api/video/providers/agnes/test` → ok ("API key accepted, model list HTTP 200"); estimate → `free_trial`, $0.00.
- `POST /api/video/generate` (agnes, 5 s, 9:16): **Agnes answered HTTP 503 `video_queue_full`** on every submit.
  First job failed immediately (bug: busy treated as fatal). Fixed (commit d6926e3): HTTP 429/503 at submit →
  `ProviderBusy`, resubmit with backoff 20/40/60/120 s for up to 15 min, progress shows the reason, cancellable, one
  daily-limit reservation. Second job (Docker, fixed image) retried ~10× over 15 min, still queue full → failed with
  "Agnes AI Video stayed busy for 15 min". A background loop retries every 30 min (max 4). **No real AI clip yet.**
- VoxCPM2 "not reachable" report: the optional `voxcpm` container had shut down cleanly (not OOM) and is not started
  by `docker compose up -d` without `--profile voxcpm`; restarted, `/health` 200 from the studio container.

### Gemini text AI (user choice: Gemini first for scripts and text)
- New `app/providers/gemini.py` (generateContent, key in header, JSON schema + prompt-schema retry, clear 400/403/404/
  429 errors, blocked/empty answers) and `app/providers/llm.py` router (`TEXT_PROVIDER` auto|gemini|ollama).
  `ollama.generate_json` now routes through the router, so every existing caller (scripts, Khmer cleanup/translation,
  topics, post metadata, keyword/highlight helpers) uses Gemini first when a key is saved; pure Ollama is `chat_json`.
- Scripts are labelled `source=gemini|ollama`, topics/metadata `source="Gemini (model)"`; a fallback adds a note.
  Khmer constrained decoding (an Ollama grammar trick) is skipped when Gemini answers.
- Keys: `GEMINI_API_KEY` (encrypted, write-only), `GEMINI_MODEL`, `TEXT_PROVIDER` (validated) on the AI Providers
  page; `GET /api/text-ai`, `POST /api/text-ai/test` (model list only); capabilities include `text_ai`.
- UI: "Text AI" card on AI Providers (mode, key, model, test, privacy note, link to AI Studio), Manage status row,
  script-source labels, EN/KM strings.
- Tests: `tests/test_llm.py` 9 passed (mock); `pytest -q` excluding test_visuals: 135 passed; test_visuals: 2 failed
  (the known Codex stock-matching expectations; unchanged), `ruff check app tests` clean, `npm.cmd run build` ok.
- Live (Docker rebuilt): `/api/text-ai` → mode auto, chain `ollama:qwen2.5:3b` (no Gemini key yet); AI Providers
  page shows the Text AI card, no console errors.
- **Live Gemini (user's key, Docker):** `POST /api/text-ai/test` → ok, `gemini-3.8-flash` available (key also lists
  gemini-3.5-flash, -3.5-flash-lite, -flash-latest …). `POST /api/storyboard` English 30 s → 9.2 s, `source=gemini`,
  5 on-topic scenes, no warnings. Khmer 30 s (ប្រវត្តិប្រាសាទអង្គរវត្ត) → 9.9 s, `source=gemini`, fluent Khmer, facts
  checked (Suryavarman II, early 12th c., Vishnu, ~30 years), only the standard "read and edit" warning.
- **Live one-click Khmer reel** (job 508051a0…, Gemini script, auto visuals, Edge TTS): done, 1080×1920 h264 yuv420p
  30 fps + AAC, **30.77 s for a 30 s target** (the Ollama reel earlier: 15.8 s), CREDITS.txt written; frames at 3/14/25 s
  checked: Khmer captions shaped correctly. Weak point (stock matching, not Gemini): scene 3 ("millions of sandstone
  blocks") got a space-nebula image.

### Removed CogVideoX-Flash and Agnes (user request)
- Deleted `app/videogen/cogvideox.py`, `app/videogen/agnes.py`, their config/vault keys (`BIGMODEL_API_KEY`,
  `AGNES_API_KEY`), the Settings-page group and .env.example entries; docs updated (PROVIDERS, FREE_VIDEO_API_SETUP,
  FEATURES). Registry now `{"comfyui"}`; the schemas accept any registered provider name and `choose()` refuses an
  unknown/removed name with a clear 409 instead of a 500. The busy-retry, policy, cache, resume and cancel logic is kept.
- The background Agnes retry loop was stopped and its running job cancelled; the Agnes key saved in the UI was deleted
  from `app_settings` (1 row). Old `video_generations` history rows are kept.
- `tests/test_videogen.py` rewritten around stand-in providers (22 tests incl. "only comfyui remains").
  Full suite: 174 passed, 2 failed (the known test_visuals stock-matching expectations). ruff clean, frontend built.
- Docker rebuilt: `/api/video/providers` → `["comfyui"]`; Text to Video shows the new "only your own ComfyUI server …
  or a labelled fallback" notice; Settings page has no BigModel/Agnes entry; no console errors.

### YouTube Trend Finder (2026-12-06)
- New `app/assistant/trends.py`, page `frontend/src/pages/Trends.jsx` (nav: Grow → YouTube Trend Finder), migration
  v10 (`api_quota` ledger). Official YouTube Data API v3 only; auth = connected YouTube account (`youtube.readonly`,
  already granted) or optional `YOUTUBE_API_KEY` (env or encrypted from the UI, write-only, redacted from errors).
- Trending now (`videos.list chart=mostPopular`, 1 unit, 15 regions, optional category) and keyword search
  (`search.list` order=viewCount + `videos.list`, 101 units; days, language, short videos ≤ 4 min then ≤ 180 s).
  Per-Pacific-day budget `TRENDS_DAILY_UNITS=1000` (checked before any call), cache `TRENDS_CACHE_HOURS=6`.
- Per video: real views/likes/comments (hidden counts stay "hidden", not 0), views per hour, length, ≤3 min flag,
  Khmer title detection. Insights: keywords (Latin + ICU Khmer words, en/km stop words), hashtags, short share,
  Khmer share, median length and views/hour, common upload hours.
- Reel ideas: AI (titles quoted as untrusted data; ideas equal to a trending title are dropped) or labelled
  templates; "Make this reel" opens One-click reel with the topic filled in.
- Evidence: `tests/test_trends.py` 9 tests (no-auth error, parsing, cache = no call/no quota, search cost 101 +
  shorts filter, budget blocks before calling, error hint + key redaction, categories, ideas rule/AI/copy filter,
  stop words). Full suite 331 passed, 2 deselected; ruff clean; frontend built.
- Live (Docker, user's connected account "Tufu"): KH trending → 49 real videos; keyword search "angkor" (7 days,
  short) → 24 videos; ledger 104/1000 units after all checks. AI ideas came from local Ollama after ~3.5 min
  (Gemini is first in the chain and did not answer in time; not investigated); "Make this reel" prefilled the topic.
- Not verified: API-key auth path live (no key saved); other regions/categories beyond KH "All".

### Comment reply assistant (2026-12-06)
- New `app/assistant/comments.py`, page `frontend/src/pages/Comments.jsx` (nav: Assistant & publishing → Comment
  replies), migration v11 (`comments`, `comment_fetch`), settings `COMMENTS_REFRESH_HOURS=6`,
  `COMMENTS_DAILY_UNITS=500`, `COMMENT_REPLIES_PER_HOUR=20`. Quota ledger shared with the Trend Finder
  (`trends.spend`, separate budget per feature).
- Reads top-level comments of your published YouTube videos (last 60 days) with `commentThreads.list`
  (1 unit/video), skips your own comments, marks threads you already answered, never overwrites drafts.
  Rule-based type (question / complaint / praise / possible spam / other, English + Khmer words) and language.
- Drafts: text AI with the comment quoted as untrusted data (≤ 2 sentences, no links/hashtags/promises; links
  stripped) or labelled en/km templates; spam cannot be drafted or answered.
- Posting: only from the per-comment Post button with a confirm dialog (`confirm=true`), needs `youtube.force-ssl`,
  50 units, no links, hourly cap, never automatic or bulk. The worker only reads.
- **Live finding:** Google returns 403 "insufficient authentication scopes" for `commentThreads.list` with
  `youtube.readonly`; reading comments via the account also needs `youtube.force-ssl`. So "Allow comment access"
  (`POST /api/publish/oauth/youtube/start?comments=true`, adds force-ssl; URL checked) is needed to read and
  reply; an API key can read public videos only. Without either, no request is sent and no quota is used.
- Evidence: `tests/test_comments.py` 8 tests (classification, fetch/skip own/answered/no overwrite, AI + template
  drafts with link stripping and spam block, reply confirm/permission/links/spam/already/cap/quota, ignore/restore,
  comments disabled, budget + read-only tick, read needs scope or key, OAuth scope). Full suite 339 passed,
  2 deselected (before the scope change; comments tests re-run after: 8 passed); ruff clean; frontend built.
  Docker: 2 live 403s (2 units) found the scope rule; after the fix the page shows "Comment access is off" with
  no API call; no console errors.
- Not verified live: reading real comments and posting a reply (needs the user to grant comment access, and the
  only published video is a private test video, probably without comments).

### Next phase — AI Creator Business Platform (spec received 2026-12-06)
Phase 1 audit: README line "Publishing to social platforms is intentionally not included" is outdated (the
official-API publisher exists: YouTube live-tested; Facebook/TikTok implemented, not live-tested). README is a
user-edited file, so it is not changed without approval. Licence/provenance metadata, import permission
confirmation, scheduler and Organic Boost already exist and are reused, not rebuilt.

### Phase 2 — Content research + content planner (2026-12-07)
- `app/assistant/research.py` (free, no key): Wikimedia top articles (yesterday, km + en), per-article daily
  pageviews (last 7 vs previous 7 days), Wikipedia search / `morelike:` related topics, page summaries; optional
  YouTube trending/search (quota ledger); public channel analysis via the official API (3 units); content gaps
  vs your topic history; duplicate check; audience from your own official metrics + comments (says "unknown"
  with no data); fact check of script sentences against Wikipedia summaries. Every result is stored in
  `research_items` with sources (name, URL, retrieval time, evidence). Nothing is invented: unavailable page
  views are `null` with the error, not 0.
- Fact check is rule-based evidence, not proof: `supported` needs ≥60 % word overlap, all numbers present and
  no capitalised name missing from the source; else `partial` / `check_numbers` / `not_found`.
- `app/assistant/planner.py`: daily/weekly plans (categories, km/en, platforms, audience, 07:00/12:00/19:00 or
  your best times), each item with topic, hook, audience, language, duration, platforms, date/time, Wikipedia
  source, duplicate warning; Write script (text AI, or offline: sentences from the item's own source + credit,
  generic template only as a last resort with a warning); edit; Make reel → `auto` job with the script and
  schedule (render only — publishing still needs approval). DB v12: `research_items`, `content_plans`, `plan_items`.
- UI: Content research and Content planner pages (Grow group), en + km strings.
- Live (native, real Wikimedia, 2026-12-07): km top list (ប្រាសាទ អង្គរវត្ត 159 views), en top list, "Angkor Wat"
  interest 14,997 views/7 days (−2.8 %) with related topics, Khmer keyword អង្គរវត្ត (ប្រាសាទ អង្គរវត្ត 744/7 days).
  Live findings fixed: (1) Wikimedia HTTP 429 → retry with backoff, then a clear error, per-article interest
  marked unavailable; (2) "Angkor Wat is located in Battambang province" was `supported` → now `partial` with
  "Names not found: Battambang"; (3) "162.6" was split into two claims → decimal-safe sentence split;
  (4) offline script was generic filler → built from source sentences ("Jayavarman VII … built the Bayon …
  Source: Wikipedia."); (5) awkward hooks for question topics fixed. Browser (native dev server :8091): fact
  check, plan creation (3 items with sources), script writing checked; no console errors.
- Evidence: `tests/test_research_planner.py` 14 passed; full suite 351 passed, 2 deselected (before the last
  fixes; re-run below); ruff clean; frontend built. Docker was not running, so no Docker check this phase.
- Not verified live: competitor analysis and YouTube options (need the API key/quota; mock-tested), AI-written
  plan scripts (Ollama/Gemini not started for this test), rendering a plan item to MP4 (uses the existing,
  previously live-tested `auto` pipeline).

### Phase 3 — Copyright and monetization readiness (2026-12-07)
- `app/assistant/rights.py`, Assistant → **Rights & monetization** tab, `POST /api/assistant/rights`,
  `POST|DELETE /api/assistant/rights/confirm`. DB v13: `rights_confirmations`, `video_fingerprints`.
- Licences: every asset in the render's metadata.json (visuals, music, logo, uploaded voice) plus the source video
  is classified: commercial use yes/no/unknown, credit required (credit text missing → warning), non-commercial
  (fails the monetization checklists), no-derivatives (blocks publishing), unknown/unrecognised (check manually).
- Imported footage (`reels`/`translate`/`long`/`import` outputs built from a source video): publishing is blocked
  until you confirm your rights (own / licensed / public domain, optional proof note). The gate sits in the
  publisher: `approve` raises, and `create(approve=True)` or auto-publish keeps the post waiting with the reason.
- Originality / reused-content risk (low/medium/high with reasons): someone else's footage stays high even with a
  licence (YouTube applies reused-content rules regardless of permission); translation/crop/subtitles are named
  as not enough; fully automatic AI script + stock/template videos are medium (mass-produced risk).
- Near-duplicates: 16-frame perceptual dHash per finished video (one FFmpeg pass, cached by file size/mtime),
  compared with your other recent videos; flat frames ignored; ≥90 % = duplicate, ≥50 % = near-duplicate.
- AI disclosure items (generative-motion video, AI stills, synthetic voice, AI script) and per-platform
  checklists citing the official pages, checked 2026-12-07: YouTube monetization policies (reused/inauthentic)
  and altered/synthetic disclosure, Facebook Content Monetization Policies and original-content guidelines,
  TikTok Creator Rewards (original, ≥ 1 minute) and AI-generated content label. Shown as a checklist, never as a
  guarantee.
- Evidence: `tests/test_rights.py` 7 passed (licence table, attribution/NC/ND, imported-footage gate incl. publish
  approve/auto-approve hold, confirm/revoke, duplicate vs different real FFmpeg clips, hash cache, disclosure);
  rights + publish + assistant tests 72 passed; ruff clean; frontend built. Live (native dev server, dev data):
  long-video reel → "blocked" with the source named, confirm "own" → all checklists ok, withdraw restores the
  block; story reel → "review", medium risk, 16 frames hashed, no duplicates; no console errors.
- Not verified: music licence of real uploaded songs (none in dev data), Facebook/TikTok labels in their apps.

### Phase 5 — Monetization Center and revenue ledger (2026-12-07)
- `app/assistant/money.py`, page **Monetization & revenue** (Grow group), routes `/api/money/*`. DB v14:
  `monetization_metrics`, `revenue_entries`.
- Programs and requirements from the official pages, each with URL and "checked 2026-12-07": YouTube Partner
  Program (1,000 subscribers + 4,000 long-form watch hours/12 months or 10M Shorts views/90 days; plus policies,
  2-Step Verification, country; note on the announced higher thresholds for new applicants from 1 Feb 2027),
  YPP lower tier (500 subs, 3 uploads/90 days, 3,000 h or 3M Shorts views), TikTok Creator Rewards (10,000
  followers, 100,000 views/30 days, 18+, personal account, country; videos ≥ 1 minute), Facebook in-stream ads
  (5,000 followers, 60,000 minutes/60 days, 30-day presence), Facebook Subscriptions, Facebook Content
  Monetization (Meta decides eligibility in the Professional Dashboard; no number threshold tracked).
- Your numbers are entered by you (or cleared); unknown is shown as unknown, never zero; "one of" rules stay
  unknown while an alternative is unknown. "Numbers met" says the platform still reviews — no eligibility is
  claimed or fabricated.
- Revenue ledger: platform payouts, ads, affiliate, sponsorship, other income and costs; each entry is actual
  (paid), reported (platform figure that may change) or estimate. Totals/net per kind kept apart, grouped by
  month/platform/account/video/language/category/type, per currency (no conversion), date and platform filters,
  CSV export (formula-safe), CSV report import with dry-run preview (date + revenue columns, totals rows skipped).
- Evidence: `tests/test_money.py` 5 passed; full suite after Phases 2, 3 and 5: 366 passed, 2 deselected (the two
  Codex-owned `test_visuals.py` expectations); ruff clean; frontend built. Live (native dev server): entered Shorts views in the UI → lower tier
  "one of" met, others unknown; added a revenue entry in the UI → Actual 12.50 USD card; test data removed
  afterwards; no console errors.
- Not verified: importing a real YouTube Studio revenue export (no monetized account; format matched by header
  names only), automatic pull of program metrics (YouTube watch hours/Shorts views need YouTube Analytics API
  scopes not requested; manual entry used instead).

### Phase 4 — Manual posting kit and language-specific accounts (2026-12-07)
- `app/assistant/export.py`, `GET /api/assistant/export.zip?job_id&file&platforms`, button **Download posting kit**
  (Assistant → Preview & schedule). ZIP: `video.mp4`, `captions.srt/.vtt`, saved cover, `CREDITS.txt`,
  `<platform>/post.txt` (title, platform description, hashtags, labels to switch on with the policy URL, AI-use
  notes, credits, items to check, upload steps), `rights.json`, `README.txt`. Uploads nothing. Refused (400 with
  the reason, shown in the page) while rights blockers exist, e.g. imported footage not yet confirmed.
- Accounts: DB v15 `social_accounts.langs`; Social accounts page sets "Posts in: ខ្មែរ / English" per account
  (`PATCH /api/publish/accounts/{id}`); the Assistant preview lists accounts for the video's language first, then
  any-language accounts, and marks accounts set to another language. Reconnecting an account keeps the setting.
- Evidence: full suite 369 passed, 2 deselected; ruff clean; frontend built. `tests/test_export_kit.py` 3 passed (kit contents and per-platform text, blocked export then allowed
  after confirmation, path validation, language ranking, setting kept after reconnect). Live (native dev server):
  story reel kit 1.3 MB with video, SRT/VTT, three post.txt files; long-video reel refused with the reason shown
  in the page. Wording fixed after reading the real kit (neutral AI-label note, hint when no hashtags saved).
- Not verified: language toggles on a real connected account (dev data has none; covered by tests).

### Phase 6 — Content agent controls and quality gate (2026-12-07)
- `app/agent.py`: one global mode stored in `app_settings` (`agent_state`). **Running**: schedules work as before.
  **Paused**: no new scheduled videos start; renders already running finish and are still gated; approved posts
  keep uploading. **Emergency stop**: scheduler does nothing, scheduled renders that have not finished are
  cancelled (runs marked `cancelled`, "Emergency stop"), the publisher starts and retries nothing, and uploads in
  progress are asked to cancel. Nothing is deleted; Resume is a deliberate click.
- Quality + rights gate on every finished scheduled video before posts are created: offline generic template
  script, no narration, too little narration for the length (EN words / KM characters), text-AI failure notes,
  and `rights.blockers` (e.g. imported footage not confirmed). A failing video is **held** ("Held for your
  review: ...") instead of queued; **Release** creates its posts, which still wait for approval (never auto-approved).
- API: `GET /api/agent`, `POST /api/agent/mode` {mode, reason}, `POST /api/agent/runs/{id}/release`.
  UI: Content agent card at the top of Content Calendar (mode, Resume/Pause/Emergency stop with confirm and
  reason, videos today / daily limit, schedules, approval and upload queues, time zone, held list). EN + KM strings.
- Already in place from earlier phases: default plan 3/day at 07:00/12:00/19:00 Asia/Phnom_Penh, persistent
  schedule runs with `UNIQUE(schedule_id, slot_key)` duplicate prevention, daily video limit.
- Evidence: `tests/test_agent.py` 3 passed (filler held then released into awaiting-approval posts, good video
  passes, pause stops new generation, emergency stop cancels the scheduled render and run and blocks the
  publisher); scheduler test updated to use a realistic script. Full suite 372 passed, 2 deselected (336 s);
  ruff clean; frontend built. Live (native dev server, #/calendar): Pause → "paused" with reason shown, Emergency
  stop → "emergency stop" (no runs or uploads existed in dev data), Resume → running; no new console errors.
- Not verified live: a real scheduled render being held/cancelled (dev data has no schedules; covered by tests).

### Khmer quality tools — spec section 12 (2026-12-07)
- New page **Language check** (Publish group, `#/language`), EN + KM UI, three tabs:
  - **Review & captions**: Khmer videos with their check status; caption editor for any finished video (text and
    start/end per cue, click a time to play the video there, proofreading issues per cue with one-click fixes,
    **Fix timing**, save). Translated videos show the original-language cue above each line (translation editing).
    Saving rewrites the SRT/VTT sidecars used for uploads and posting kits; the first edit keeps `<name>.orig.srt`.
    Burned-in captions and dubbed audio need a re-render (stated in the UI).
  - **Proofread & listen**: rule checks (Khmer: sign typed before vowel, COENG without consonant, vowel sign without a
    base, doubled vowel/sign, U+FFFD, `.` → `។`, repeated word via ICU words; English: repeated word, space before
    punctuation, lower-case sentence start; both: double spaces, control characters, dictionary wrong forms), the
    text with certain fixes applied, optional AI suggestions (configured text AI, labelled, only kept when the quoted
    fragment exists, never auto-applied), voice preview, and "the voice will say ..." from the dictionary.
  - **Dictionary**: term, optional spoken form, wrong forms, type (word/person/place/brand/term), note; edit, delete,
    search, CSV export (formula-safe) and import with a dry-run check first.
- Dictionary use (`app/lexicon.py`, DB v16 `lexicon`): TTS narration and previews read the spoken form and the timed
  words are mapped back, so captions keep the written term (all engines, via `voices.narrate`; dubbing too);
  transcription corrects wrong forms and adds a note; the general Whisper model gets the terms as `initial_prompt`.
  The Khmer fine-tuned model gets no prompt: it spends ~1 token per byte and the prompt would shrink its 448-token
  window (the cause of the earlier cut-off output). Khmer wrong forms are not matched inside a longer correct word.
- Human review before publishing (`app/assistant/langreview.py`, DB v16 `language_reviews`, `REQUIRE_KHMER_REVIEW=true`
  default): a Khmer video is a rights-check blocker (publish approval, posting kit) until a person marks its text as
  checked; the check is tied to the caption file, so editing captions afterwards needs a new check. The content
  agent does not hold scheduled videos for it (the posts wait for approval anyway).
- Subtitle timing (`app/textcheck.py`, `POST /api/captions/fix-timing`): sort, offset, clamp to the video, remove real
  overlaps (touching cues are fine), lengthen cues too short to read (Khmer 14 / English 20 characters per second),
  borrowing spare time from the next cue, warnings when still too fast or longer than 7 s. Text is never changed.
- API: `/api/lexicon` (GET/POST/PUT/DELETE, `export.csv`, `import?dry_run`, `spoken`), `/api/proofread`,
  `/api/captions/fix-timing`, `/api/language/captions` (GET/PUT), `/api/language/reviews`, `/api/language/review`.
- Evidence: `tests/test_language.py` 6 passed (dictionary CRUD/CSV/correction incl. the prefix case, pronunciation
  applied to TTS and mapped back, Khmer + English proofreading, timing fixes incl. back-to-back cues, review gate on
  publish/export with caption edit invalidation and the setting off, transcription corrections and prompt only for the
  general model). Full suite 378 passed, 2 deselected (338 s); ruff clean; frontend built.
- Live (native dev server): real Edge TTS was given `សូមស្វាគមន៍មកកាន់ ទូហ្វូ។` for the script `... TUFU។` and the
  timed words came back as `TUFU។`; a Khmer preview reel (11.2 s, Edge TTS) rendered with captions showing `TUFU`;
  Review list showed it "not checked", publish blocker present; marked checked → no blocker; caption edit + save →
  "changed since check", kit export 400 again. Proofread tab: 4 issues found and fixed in a Khmer sample; Khmer
  voice preview 13.8 KB MP3. Fixed after live checks: the dictionary flagged the correct អង្គរវត្ត (wrong form is a
  prefix), Fix timing changed back-to-back cues, Khmer in `<code>` was not shaped (monospace font) → page font.
- **Not verified**: real (human) Khmer recordings: none are available on this machine and the two benchmark clips in
  `data/bench/asr` are Edge TTS speech. faster-whisper is only in the Docker image and Docker Desktop was not running,
  so dictionary corrections on Whisper output are tested with a fake model only. AI proofreading not run live.

### Real Khmer speech test — Google FLEURS (2026-12-07)
- Data (user-approved download): first 6 clips of FLEURS `km_kh/audio/dev.tar.gz` (streamed, 6.3 MB kept, not the
  233 MB archive) + `dev.tsv` transcripts, CC BY 4.0, in `data/bench/asr-real/` (original float WAV) and
  `data/bench/asr-real16/` (16 kHz mono), with `SOURCE.txt`. Real read speech, 6 male speakers' clips, 9.5–25.7 s,
  several with English names. `data/` is gitignored.
- Run: Docker Desktop started; `tufu-reel-studio:local` (faster-whisper 1.2.1, ctranslate2 4.9.2), current `app/`
  mounted read-only, `--network none`, scratch `DATA_DIR` (models mounted read-only, real DB untouched), model
  `whisper-small-khmer-v2-ct2`, the app's own `transcribe.transcribe(..., "km")` (6 s windows). Script:
  `scripts/bench_khmer_app_asr.py`.
- Results (CER, spaces/punctuation ignored):
  | Clip | 10054233 | 10109620 | 10179577 | 10285284 | 10290323 | 10304855 | mean |
  |---|---|---|---|---|---|---|---|
  | Khmer model (app path) | 0.420 | 0.460 | 0.662 | 0.405 | 0.440 | 0.512 | **0.483** |
  | + dictionary (same output) | 0.203 | 0.460 | 0.590 | 0.364 | 0.440 | 0.502 | **0.426** |
  Real speech is far harder than the synthetic clips (0.18): about half the characters are wrong. The dictionary
  rows were added after seeing these errors (Byzantine, Sentinel Range, Mount Vinson, NSA, Rockhampton,
  Antarctic): this shows the "fix a recurring name once" workflow, not an unbiased accuracy gain. A second full run
  differed only by a random hallucinated tail on 10304855 (temperature fallback), so the dictionary effect was
  measured on the same baseline output.
- Vocabulary prompt on the Khmer model (temperature 0, 4 clips, mean CER): none 0.459, Latin-name prompt 0.546,
  Khmer-name prompt 0.609 (one clip 1.37). Confirms: no prompt for the Khmer model.
- Fixed from the real output: dictionary did not match across the zero-width spaces Whisper puts between Khmer words
  (`រក​ខែម​ថន`) or Latin names touching Khmer letters (`mount vinsonស្វី`); recognition loops
  (`ស្លីស្លីស្លីស្លី…`) are now flagged in proofreading (one issue per loop, no false hits in the 6 references or on
  ៗ/repetition) and in transcript notes with their time; the Khmer transcript note now states the real-speech error
  rate; the caption editor shows how many timing problems Fix timing can repair (real Whisper segments overlap,
  e.g. 0.56–6.70 / 6.56–12.56).
- Live (native dev server): test video from clip 10304855 with its real Whisper segments as captions → Review list
  "not checked"; editor showed the repeated word (`លុះលុះ`, reference `លុកលុយ`), both loops, "Fix timing (2)" and
  one too-fast warning on the hallucinated last line; Fix timing + save → overlaps gone, `.orig.srt` kept. Khmer
  captions shaped correctly in the editor (screenshot checked).
- Evidence: `tests/test_language.py` 7 passed (adds strings from the real output); full suite 379 passed,
  2 deselected (342 s); ruff clean; frontend built.
- Not verified: female speakers and noisy/music recordings (the first 6 dev clips are all male read speech);
  Khmer captions burned into a rendered video from real ASR output.

## Phase — AI Master Agent (2026-12-07)
- Added: `app/master.py` (stored daily workflow: analyze → research → plan → script → fact check → render → review →
  metadata → queue → report; atomic claims, retries with backoff, restart recovery, Manual/Assisted/Autonomous,
  no filler videos, emergency stop integration), `app/assistant/payouts.py` (Payout Center, last-4 masking only),
  `app/api_master.py` (master, notifications, daily reports, payouts, backups), migration v17, `AGENT_ENABLED`,
  `DAILY_VIDEO_TARGET`, `TIMEZONE` alias; publisher `require_approval`; React page `pages/Master.jsx` (control
  center, 8-step wizard, decisions, notifications), Business reports, Payout Center, Backup; nav groups
  Workspace/Content/Social/Business/System. Docs: AI_AGENT_GUIDE.md, MONETIZATION_GUIDE.md, SOCIAL_ACCOUNT_SETUP.md,
  README, USER_GUIDE (section 11 + menu), TEST_REPORT, .env.example.
- Evidence: ruff clean; frontend build ok; full suite 393 passed, 2 deselected (417 s); Docker rebuilt, health ok;
  live Docker scratch run with Ollama produced a 31.4 s 1080x1920 reel through every agent step (details in
  TEST_REPORT.md). Real instance: agent left off.
- Videos whose fact check finds no evidence for any statement are now held (user decision, 2026-12-07).
- Open:  USER_GUIDE_KM.md not yet updated for the agent; payout platform text is English-only in the Khmer UI;
  Image to Reel not in the new nav; Facebook/TikTok still not live-tested.

## Phase — Telegram bot and publishing approval (2026-12-07)
- Added: `app/approvals.py` (video revisions with content hash, approval requests/targets/decisions, 15 states,
  fingerprint over file+text+account+settings+schedule, atomic approve, expiry without auto-approval, reject reasons,
  regenerate = new revision, publish-time re-verification in `publish/service.process`), `app/telegram/` (httpx Bot API
  client with token redaction, cards en/km, outbox with dedup/retry/retry_after, handlers with server-side one-shot
  callback tokens, pairing codes, fixed-intent conversation edits, commands, daily/weekly report, single-poller lease),
  `app/api_telegram.py` (`/api/telegram*`, `/api/approvals*`), migration v18, `TELEGRAM_*` settings, Compose service
  `telegram` (no ports, health check), React page System -> Telegram Bot + Publishing approvals list.
- Behaviour change: `TELEGRAM_REQUIRE_APPROVAL=true` (default) blocks policy approvals (AUTO_PUBLISH rules, agent
  autonomous mode); agent Facebook posts default to DRAFT. Posts approved before v18 are grandfathered.
- Evidence: ruff clean; frontend build ok; `tests/test_telegram.py` 18 passed (simulated Telegram); full suite
  413 passed, 2 deselected (452 s); browser check of the page on the dev server; Docker rebuilt, studio/worker/telegram
  healthy, telegram state `disabled` (no token), `/api/approvals` ok, 112 existing jobs kept, DB user_version 18.
- Live (real Telegram, 2026-12-07): connection, refusal of a stranger/group, pairing, test notification, Khmer video +
  approval card (no accounts attached), /help /dashboard /agent. Fixed: bare code / deep link pairing + hint
  (19 Telegram tests pass, image rebuilt, bot connected). After the button fixes: full suite 415 passed, 2 deselected.
- Live card buttons (Details, Improve, Accounts, Reject + note, Regenerate) passed after 2 fixes: posts for accounts
  added later now get the video's title/text, untitled YouTube posts cannot be approved; a replaced request is closed
  as REJECTED. Original Angkor reel confirmed to have no audio stream (user's "no sound" rejection); regenerated
  version has audio and waits as request aa1eadb9 (YouTube private, not approved).
- Live approve: owner approved aa1eadb9 in Telegram -> private YouTube upload (tVQuAKIutpU), request PUBLISHED, notice sent.
- Not verified: Title edit live, 22:00 report, live restart with an open request.
  Docs: TELEGRAM_BOT_SETUP.md, TELEGRAM_BOT_TEST_REPORT.md, README, USER_GUIDE section 12, .env.example.

## Page renamed, Watch Anime removed (2026-12-25)
- "AI Anime Khmer Dubbing" is now "AI Movie Khmer Dubbing" in English and Khmer. The address `#/anime`, API paths and saved projects are unchanged.
- At the owner's request the page Watch Anime is gone, with its two API routes, channel search, texts and styles. A watchlist saved in the browser is not touched.

## Caption cover, Khmer captions and logo for episodes (2026-12-25)
- Movie to Episodes has a card that makes an extra copy of a finished episode (`episode_look`, `app/assistant/episode_look.py`): box or blur over
  the original caption, Khmer captions from `khmer.srt`, transparent logo. All off by default. The episode file and the film are only read.
  Stops after episode 3 in Development Mode, blocked from publishing, needs the permission tick.
- Tests: whole pytest suite 1018 passed, 2 skipped (torch missing, Windows file lock), plus 3 new in `tests/test_episode_look.py`; unit 47 passed;
  browser: episode-look, episodes, production, script, subtitles and pages (57 pages, 6 sizes) passed. flows, lipsync, memory, open, regressions,
  review and voicecast specs were not run.
- Khmer shaping seen on five test pictures (1920x1080 and 1080x1920). Drama episode 1: only a 20 s test. The film shows two captions, about 69 to
  73 % and 80 to 90 % of the height; a box from 68 to 90.5 % covers both (brightest covered pixel 2 of 255), Episode 1 file unchanged (same hash).
- Open: the owner has to look at the test. No full copy was made. In normal reels a transparent logo still loses its transparency.

## Khmer video lessons for the new interface (2026-12-25)
- Seven new step-by-step lessons and one full video with chapters (5:29) in `data/tutorials/`; script `scripts/tutorials/tutorials.json`,
  guide KHMER_VIDEO_TUTORIALS.md. They replace the eight lessons of 2026-12-08. Recorded in a separate empty container with the open film
  Sintel (`seed.py`), never in the real studio.
- Fixed in the recorder: request origin, cursor after scrolling, a failed recording leaves no timeline, changed text is spoken again.
  Fixed in the renderer: quick pictures were each given a full frame, so the picture ran seconds behind the voice (lessons 3 and 6).
- Checked: 45 of 45 steps show the recorded picture at the end of the step (SSIM 0.988 to 0.998), all files decode without errors, -16.2 LUFS.
- Not checked: the Khmer wording by Gemini (the studio is set to the local text AI) or by a Khmer speaker.

## Phase — Khmer video tutorials: real screen recordings (2026-12-08)
- `scripts/tutorials/recorder.mjs` (headless Chrome over CDP, no npm packages), `tutorials.json` (8 lessons, Khmer
  narration + English subtitle text), and `render.py` (runs in the studio container: burned Khmer ASS subtitles,
  km/en SRT, H.264/AAC 1080p). Guide and results: KHMER_VIDEO_TUTORIALS.md.
- Recorded and rendered all 8 lessons from the live Khmer UI (`data/tutorials/*.mp4`, 32–83 s each). Lesson 2 ran a
  real one-click job (2f9b010a); Lesson 4 a real long-video reels job (9d833986) on Lesson 1's own MP4.
- Recorder fixes along the way: full page load for the language, monotonic clock, re-measure after smooth scroll,
  option-based select targeting, 15 s element waits, waiting for the uploaded video before continuing.
- Limits: the Edge TTS narration is online and unofficial (it hit transient SSL errors; retries fixed them), the
  wording still needs a native review, and GPU-only features are not demonstrated.

## Next action
K. Owner: watch the 8 Khmer tutorials in `data/tutorials/` (KHMER_VIDEO_TUTORIALS.md) and correct the narration
   wording in `scripts/tutorials/tutorials.json`; re-record with `node scripts/tutorials/recorder.mjs <ids>`.
F. Telegram: live-test Title edit on a new card (old button refused), the 22:00 report and a restart with an open
   request.
G. Approval card: warn when a video has no audio stream (job 096f722c was made with voice "none" and no music, so
   it was silent by its settings, not a render bug).
E. AI Master Agent: Khmer guide section; translate payout texts; Image to Reel in the nav.
Creator Business Platform spec — remaining, in order:
A. Done 2026-12-07 (posting kit, language accounts). Still open: live-test Facebook/TikTok once their apps exist.
B. Done 2026-12-07 (content agent pause/resume/emergency stop, quality + rights gate, held/release).
C. Done 2026-12-07 (Language check page: dictionary, proofreading, caption/translation editor, timing fix,
   Khmer review gate); real-speech test with 6 FLEURS clips done (CER 0.48, dictionary 0.43). Optional: female/noisy
   recordings; temperature-0 decoding was mixed (lower CER on 2 of 4 clips, higher on 2): more clips before changing the default.
D. Docs: USER_GUIDE.md / USER_GUIDE_KM.md for the new pages (README and TEST_REPORT updated 2026-12-07).
0. Long Video to Reels from links: done and live-verified (direct link, Khmer, 30 min, restart). Optional next:
   test a Drive public file and your own YouTube upload when available, and check clip choice on a real talk video.
1. Gemini text AI: done and live-verified. Improve visual matching for abstract scene prompts (scene 3 nebula) —
   overlaps the open Codex stock-relevance work in stock.py/visuals.py.
2. AI video: free Hugging Face Spaces work (live). Recommend a free HF read token for 5 GPU min/day; live-test
   Wan 2.2 image-to-video and a Khmer movie when quota allows; Kaggle once the user has a token.
2. Create a Google OAuth client and do the first real YouTube upload as **private**; then Facebook (draft) and
   TikTok (SELF_ONLY / inbox) once their apps are set up with HTTPS redirect URIs.
3. Let the Codex stock-relevance task finish and fix/accept the two `tests/test_visuals.py` expectations.
4. Optional: loudness normalisation / intro-outro step before publishing; Facebook/TikTok analytics need extra
   permissions (not requested).


## 2026-12-10 migration candidate

Prepared an isolated merge of the movie-director workflow branch onto main. Main already has the newer fit-voice implementation, so the older Claude pacing commit was preserved on its branch. Added Windows setup and migration entry points, serialized SQLite schema upgrades, fixed a Thai-language test fixture, isolated backup writers and excluded additional private artifacts from Git and the Docker context.

Passed candidate frontend build, Ruff, CPU and GPU Compose validation, native API health/UI, clean CPU Docker build and isolated service health. Scratch backup, encrypted migration and concurrent v24 to v27 SQLite upgrade passed. See TEST_REPORT.md for final suite evidence and scope.

## 2026-12-12 worker shown as "Unavailable" while rendering (fixed)

Cause: `data/worker.alive` was written only by the worker's main loop, which is blocked while a job renders, so `/api/health`
(30 s), the Compose health check (60 s) and the supervisor/Telegram alerts reported the worker down during any long job.
Fix: the per-job 5 s heartbeat thread now also refreshes `worker.alive` (`Worker.touch_alive`, app/worker.py).
Evidence: new `tests/test_worker_alive.py` (6.5 s job; file refreshed mid-job) passed; `ruff check app tests` clean; full
`pytest -q` (.venv312) → **580 passed** in 18 min. Live: rebuilt and recreated only the worker; 8 health readings over 2 min
during a running auto job all showed `alive: True` with `last_seen_s` ≤ 4.9; Docker status `healthy`.

## 2026-12-12 Hardware page: 1.9 GB RAM and a scary NVENC error (fixed)
- Cause 1: Docker Desktop uses the Docker VMM engine, so `.wslconfig` (memory=10GB) never applied and the VM ran on the 2 GB default.
  Set `MemoryMiB=10240, Cpus=8, SwapMiB=4096` in Docker Desktop settings and restarted it. Evidence: `docker info` → `10489880576 8`;
  `/api/hardware` memory `total_gb 9.8, available_gb 8.6`; all 6 containers healthy after restart.
- Cause 2: the NVENC probe's raw, truncated FFmpeg error ("…0x5588…] Cannot load libcuda.so.1") was shown next to "libx264 (CPU)".
  `app/hardware.py` now reports "NVENC unavailable: no NVIDIA GPU/driver reachable here, so the CPU encoder libx264 is used" (commit e324195).
  Evidence: `pytest -q tests/test_hardware.py` 10 passed; live `/api/hardware` shows the new text after `docker compose up -d --build studio worker`.
- `.venv` was a broken stub (no pyvenv.cfg); moved to `.venv-broken-20261212` and recreated with `uv venv --python 3.12` + requirements-dev.txt.
  `ruff check app tests scripts`: all checks passed.
- The RTX 2050 is not visible in containers (Docker VMM has no GPU passthrough); expected, see LOCAL_GPU_SETUP.md.

## 2026-12-12 Adaptive hardware and storage (branch feat/adaptive-hardware-storage-optimization)
- Docker memory: root cause = Docker VMM engine ignores .wslconfig; set Docker Desktop resources to 10 GB / 8 CPU / 4 GB swap
  (owner-approved restart). `docker info` 10.5 GB / 8 CPU; app sees 9.8 GB.
- GPU in containers: `docker run --gpus all` fails (`libnvidia-ml.so.1` missing): Docker VMM has no NVIDIA bridge; only the WSL2
  engine has. Engine switch NOT done (global change, ≈25 GB rebuild/re-pull, hides the other app's oracle12c container): owner decision.
- Real GPU evidence (native Windows): PyTorch 2.9.1+cu128 in imagegen-venv allocates/computes/frees on the RTX 2050 (cc 8.6,
  3.23 GiB free); native Ollama puts 1.49 GB of gemma3:4b in VRAM (11 tok/s vs 8.5 tok/s CPU-only); native FFmpeg NVENC
  encodes valid H.264/HEVC 1080x1920 (ffprobe) but is not faster than libx264 here, so libx264 stays.
- New: `OLLAMA_GPU_URL=auto` (providers/ollama.py `gpu_url`, `gpu_status`, `km_settings`; per-URL tag cache). Khmer writing uses
  OLLAMA_MODEL_KM on the GPU Ollama when the Docker Ollama lacks it. Live: worker container → host.docker.internal:11434
  gemma3:4b, Khmer JSON in 40 s (cold), unload freed it. Before this, Docker Khmer writing silently used qwen2.5:3b.
- New: `scripts\check-hardware.ps1 -Snapshot` → data/hardware/host.json (Windows CPU/RAM/page file/GPUs/VRAM/driver/CUDA 13.3,
  drives, disks, Docker engine + resources + disk use, native GPU services); start-studio.ps1 refreshes it on every start.
- New in app/hardware.py: `host_snapshot`, `container_limits` (cgroup), `memory_headroom_gb`, `fingerprint` +
  `hardware_changes` (hardware ID; a change drops cached CUDA/NVENC results; benchmarks carry the ID so old-PC rows are ignored).
- Hardware page: Windows host / Docker and containers / Drives sections, GPU Ollama + Khmer route, hardware ID, container cards
  labelled "inside Docker". English + Khmer strings. Visual check: English screenshot OK; Khmer panel not visually checked.
- Waiting jobs: 2 owner-paused real_video jobs (77af32be6b45, df50c8f077d8, 2026-12-08), need ComfyUI; left untouched.
- Evidence: `.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider` → 585 passed (1225 s); `ruff check app tests scripts` clean;
  `npm.cmd run build` OK; `setup.ps1 -ValidateOnly` rc 0; `scripts\start-studio.ps1` rc 0 (snapshot refreshed, studio healthy);
  live `/api/hardware` shows host snapshot, container limit 2 GB, GPU Ollama reachable, km_route gemma3:4b.
- Not done / not measured: GPU inside Docker; image/voice/Whisper/ComfyUI re-benchmarks (services not started); RAM admission check
  before heavy jobs (heavy lock + disk guard unchanged); IMAGEGEN_URL/COMFYUI_URL via host.docker.internal untested.
- Reports: docs/testing/NEW_COMPUTER_HARDWARE_REPORT.md, docs/testing/AI_PERFORMANCE_BENCHMARK.md,
  docs/guides/HARDWARE_OPTIMIZATION_GUIDE.md, docs/guides/STORAGE_MANAGEMENT_GUIDE.md, docs/features/AI_MODEL_COMPATIBILITY.md.

## 2026-12-12 Agent does the work, the owner only approves (branch feat/khmer-review-in-approval)
- Problem 1: tonight's Khmer plan video was held: quality control failed "Khmer text not yet checked by a person". The agent gate
  already deferred the language check "to approval", but QC and the approval step still required the separate Language-check page,
  so a Khmer video could never be approved in Telegram alone.
- Fix: `KHMER_REVIEW_IN_APPROVAL=true` (default). QC shows an info check instead of failing; the Telegram/web approval card shows the
  whole Khmer narration/caption text (≤ 1800 chars, placed before the description so Telegram's 4096 cut never hits it) with
  "Approving confirms you checked this Khmer text"; `approvals.approve` records the language review as approved by that person
  (only if no other rights blocker exists). Longer texts, "changes needed" reviews and policy approvals keep the separate check.
- Problem 2: the posting step said "no allowed connected account for km" although YouTube was connected and allowed: each day's run
  uses the settings snapshot from when it started (account_ids [] this morning). `_queue` now reads account permissions and mode
  live, so an account allowed later is used and one removed stops getting posts at once.
- Live: re-ran today's review + posting steps (run reopened); YouTube post 59b4e9d8 awaiting approval for 19:00 (private), approval
  card 8dffb0 sent to Telegram with the full Khmer text; QC passed (20 ok).
- Tests: new `test_khmer_check_is_done_by_the_person_approving`, `test_khmer_check_stays_separate_when_it_cannot_be_shown_or_is_switched_off`,
  `test_queue_uses_current_account_permissions`, `test_queue_stops_posting_to_an_account_removed_during_the_day` (both fail on the old code).

## 2026-12-12 Local AI video from Docker through Windows ComfyUI (branch feat/local-video-via-comfyui)
- Realistic AI Video page said "No NVIDIA GPU visible: no video model can run locally" and listed remote-only models as
  "Usable now". Causes: COMFYUI_URL empty in Docker; local verdict used the container's GPU (none, Docker VMM); benchmarks
  matched only the container host name, so the 2026-12-11 Wan 2.1 run on this PC was ignored.
- Fix: compose `COMFYUI_URL=${COMFYUI_URL:-auto}`; config `_auto_url` (host.docker.internal in Docker, 127.0.0.1 natively;
  auto implies COMFYUI_VIDEO_COST=free unless set); catalog `gpu_info` uses ComfyUI's /system_stats CUDA device, or names
  the Windows GPU from the host snapshot when ComfyUI is off; `measured_runs` accepts the Windows computer name; page splits
  "On this PC (local GPU)" from "Online (free Hugging Face GPU)" with a data note; production hardware line updated.
- Live: ComfyUI started (`start-local-ai.ps1 -Services comfyui`); page: GPU RTX 2050 4 GB (ComfyUI on Windows), local
  wan21-t2v-1.3b, online ltx-video-2b + wan22-i2v-a14b. End-to-end from the worker: videogen.generate(provider comfyui,
  wan21-1.3b, 2 s 9:16) succeeded in 477 s; vp9 480x832 16 fps 33 frames; motionqc verdict generative_motion (21 % of points
  move independently); frames inspected: bird flying, palms moving. Images unaffected (ComfyUI has no SD checkpoint).
- Tests: `test_local_video_uses_comfyuis_gpu_when_the_container_has_none`, `test_comfyui_url_auto`.


## 2026-12-02 UI style polish (branch feat/ui-style-polish, based on feat/local-video-via-comfyui)
- Root cause of the "everything is purple" look: 53 buttons/links use `className="btn"` (Realistic Video, Movie Studio,
  Director, Hardware, Sound Director) but no `.btn` rule existed, so they fell back to the primary accent; `a.button.ghost`
  links ("Prepare for publishing") also stayed purple because ghost/danger rules matched only `<button>`. Now `.btn` is
  neutral, `.btn.primary` is the accent, and ghost/danger apply to link-buttons too: one primary action per group.
- Realistic Video: engine card is a key/value list (`.facts`) with model chips; productions are compact rows with status and
  count chips instead of full-width buttons. Fixed i18n key collision (`rv_none` used for both "No productions yet." and
  "none right now"; the latter is now `rv_none_now`).
- Dashboard: quick-start tiles auto-fit (4 in a row, no orphan); project rows give the title full width with smaller actions
  underneath; on phones tiles become compact rows and stats are 2 columns (page ~30 % shorter).
- Phones: card action rows wrap, wide tables scroll inside their card, long chips wrap.
- Evidence: DevTools device emulation (scratchpad `mshot.mjs`) at 390 px over all 36 routes in light and dark:
  `scrollWidth == 390`, no overflowing element (before: realvideo 446, telegram 518, voices 473). Screenshots checked at
  1400 px light/dark and 390 px, English and Khmer (Khmer shaping and wrapping OK). Note: headless `--window-size=390`
  renders ~500 px wide; it is not a valid phone check.
- Tests: `npm.cmd run build` OK; `pytest tests/test_languages.py tests/test_realvideo.py` 43 passed; ruff clean.
  Running container received the new assets via `docker cp`; a rebuild (`start-studio.ps1`) makes it permanent.


## 2026-12-15 Complete interface redesign (branch feature/complete-ui-ux-redesign)
- New flat design system, five-group navigation, 52 pages, English/Khmer locale files, light and dark themes. Details and open
  points: `docs/IMPLEMENTATION_PROGRESS.md`; evidence: `docs/TEST_REPORT.md`; screenshots: `docs/screenshots/`.
- Backend additions: studio metrics, overview, search, waveforms, posters, model manager, editable translations, 4:5, clip speed,
  rotation, framing, volume and sound effects. Existing addresses unchanged. Translations are checked for a third alphabet
  (gemma3:4b wrote Telugu words into Khmer); one retry, then the line is marked. Local model addresses use 127.0.0.1 on Windows.
- Evidence: pytest 608 passed, then 511 passed again for the files affected by the last edits; ruff clean; interface unit tests 23
  passed; browser tests 15 passed natively and 15 passed against a separate Docker container (healthy, empty storage, publishing off,
  removed afterwards).
- Not done: no real upload, no Telegram approval, no model download, Compose stack with the real data not started.
- Next action: owner starts the studio with the new image (`scripts\start-studio.ps1 -Build`), checks the pages with real data, then
  merges the branch. After that: Khmer texts for messages that come from the server.


## 2026-12-15 Review of the redesign
- Report: `docs/CODEX_REVIEW_REPORT.md` (own review plus a separate read-only Codex review). 16 confirmed bugs fixed; the important ones:
  drafts shown as published, changes accepted from other websites, remaining platforms not approvable after the first one was posted.
- Evidence: pytest 626 passed; ruff clean; 23 interface unit tests; 15 browser workflows on Windows; 22 browser tests against a separate
  Docker container (removed afterwards); 52 pages read-only on the running studio.
- Not done: real publishing and real Telegram decisions.
- Next action: restart the studio with the rebuilt image, then add the missing dashboard shortcuts and Khmer server messages.


## 2026-12-15 Live local AI video test; daily limit counted requests that were never sent
- Found: `VIDEO_DAILY_LIMIT` showed 20/20 for ComfyUI, but all 20 were ConnectErrors (two real-video jobs ran while ComfyUI was off).
  `_reserve` counted before sending and never gave the request back. Today's counter was reset 20 -> 0 with the owner's approval.
- Fix: `NotSent` (server unreachable, model files missing) gives the reservation back; an unreachable provider is tried once instead of
  once per model; with no model chosen, a template without files falls through to the installed one. Hand-picked models are never swapped.
- Live (image before the fix): job 6c34d92f, ComfyUI wan21-1.3b, 2 s 9:16, RTX 2050: succeeded in 940 s (477 s on 2026-12-12); 480x832,
  16 fps, 33 frames, no audio; five frames inspected: boat drifts, ripples move, no visible distortion.
- Evidence: pytest 628 passed (2 new tests); ruff clean.
- Also found and fixed (branch fix/ai-video-mp4-and-daily-limit):
  - ComfyUI's WebM/VP9 clip was delivered under the name `video.mp4`. New clips are stored as H.264 yuv420p MP4 at their own frame rate
    (repeated frames would upset the motion check); older WebM clips are converted when reused by a single-clip job. The real boat clip
    converts in 0.9 s, 33 frames kept, motion verdict unchanged (generative_motion).
  - Real-video jobs repeated every shot after the daily limit (about 1,900 refused rows on this day). When no provider took the request,
    `generate` now raises `PolicyError`, so the production is held after one refusal and keeps its shots; a refused image-to-video shot
    is tried from text first.
- Evidence: 3 new tests; full-suite result in the commit message. Not run live: a held production, and a new GPU clip on the fixed code.
- Next action: rebuild and restart the studio (`scripts\start-studio.ps1 -Build`), then make one new clip.

### ComfyUI clip limit 50 minutes
- A 5 s clip (wan21-1.3b, 9:16, RTX 2050) took 26 min 42 s of the fixed 30 min wait. ComfyUI clips may now take 50 min
  (`COMFYUI_VIDEO_TIMEOUT`, seconds); online providers keep 30 min.
- Evidence: pytest 632 passed (1 new), ruff clean; limit read back inside the restarted worker.
- `JOB_TIMEOUT_S` covers a whole job, so a production with many local shots stopped after 60 min. Raised to 14400 (4 h) in this PC's
  `.env` at the owner's request; the default stays 3600. Not tested live with a long production.

### Prompt productions repeated one clip for several shots
- First live 8 s production (4 x 2 s, ComfyUI wan21-1.3b): shots 2-4 had the same words, so the same seed; without a start picture the
  requests were identical and shots 3 and 4 reused shot 2's clip.
- Fix: the shot id is part of the seed; prompts of multi-shot productions name the shot type and camera move, unless the owner's prompt
  already describes the camera.
- Evidence: pytest 633 passed (1 new), ruff clean. Live rerun b9d9d356: 4 different clips, all accepted on the first try, 32.5 min,
  8.27 s 720x1280 H.264/AAC (upscaled from 480x832); two frames per shot inspected, no visible distortion.
- Limits seen: boat, shore and sky differ between shots (no local image-to-video model); the shot types had little visible effect.
  The 4 h job limit is still untested (no job ran longer than 60 min).
- Next action: let the owner give each shot of a prompt production its own subject.

## 2026-12-15 Shot subjects, Start/Stop for local AI, live GPU
- Prompt productions: an optional subject per shot (max 300 characters). The main prompt then gives the setting; the shot starts fresh instead
  of from the previous frame. "Your own camera words" are now looked for only in the owner's text (the planner's "previous shot" matched).
- GPU card showed "-": Docker VMM gives containers no GPU, so only the name from the last startup check was known. New Windows helper
  `scripts\host-helper.ps1` writes live readings to `data\host\status.json`; readings older than 20 s are not shown as live.
- Start/Stop buttons (System monitor, Realistic AI Video) through the same helper: `GET/POST /api/local-ai`, fixed actions and names only.
- `start-local-ai.ps1 -Stop` ended only the image service's launcher and left the server running; it now ends the whole process tree and
  checks that the process belongs to the local AI folder.
- Evidence: live on this PC: imagegen stopped (6 s, no process left) and started (24 s) through the API; GPU live in the metrics; browser check of
  both pages in English, and the monitor in Khmer at 390 px; 23 interface unit tests; full pytest result in the commit message.
- Not run: a production with shot subjects on the GPU; ComfyUI stop/start through the button (same code path); the helper after a Windows restart.
- Note: `IMAGEGEN_URL` points to the Docker image service, so the studio does not use the Windows one; the card says so.


## 2026-12-16 Adaptive hardware, hybrid mode (branch fix/complete-adaptive-hardware-optimization)
- `setup.ps1` forced CPU mode and a rebuild on every run; it now detects the mode and builds only after source changes.
- Containers use the Windows card for the profile (`hybrid`, NVIDIA_LOW_VRAM) and find the Windows image service (`IMAGEGEN_GPU_URL=auto`).
- Local ComfyUI clips take the heavy-AI lock; a change of engine unloads the previous model; the Master Agent has its own thread, so a waiting text
  request cannot delay publishing.
- Model space follows Docker's real disk location; storage shows Docker, Ollama and ComfyUI folders; hard links count once.
- Whisper base/small, Demucs, emotion and speaker models had lost their links in the migration; repaired with `scripts/repair_model_links.py`, nothing downloaded.
- Speaker similarity failed on Docker VMM (no symlinks in Windows folders): files are copied now (`services/voiceclean`).
- Evidence: baseline pytest 640 passed; afterwards 648 passed and 1 failed: the test expected exactly one unload request before VoxCPM2, now there are two (harmless);
  test corrected and the voice and hardware tests run again, 47 passed; full suite repeated on the committed code (23a4289): 649 passed in 19:04; ruff clean; 23 interface unit tests; 22 browser tests against an isolated Docker
  container; measurements in HARDWARE_BENCHMARK_REPORT.md.
- Not done: start of the real studio (its data, Telegram and Master Agent), Docker GPU (not possible with this engine).
- Next action: NEXT_TASK.md, first entry.

## 2026-12-16 AI production: speed, Khmer quality, acceptance (branch feat/ai-production-final-optimization)
- Fair AI queue with heartbeat, waiting apart from working time, recovery of dead holders; video quality profiles; VoxCPM2 on the Windows GPU.
- Khmer recognition cuts speech in pauses; AI services use as many threads as their container has cores; containers recover after sleep.
- Film planning and length fixes, resume after pause, Khmer checks in the Master Agent.
- Evidence: every measured number is in docs/PRODUCTION_ACCEPTANCE.md (real inference in an isolated studio). Test results: backend 665 passed, 1 skipped (Linux only; checked with real containers); ruff clean; 23 interface and 22 browser tests passed. Linux container: 653 passed, 2 failed (waveform, poster text); main fails the same two there (older FFmpeg and fonts).
- Not verified: naturalness and wording of Khmer speech (needs a listener). Not started: the real studio, its agent, publishing.
- Next action: NEXT_TASK.md, first entry.

## 2026-12-17 Khmer quality, facts, pictures, film (branch feat/ai-intelligence-production-quality)
- Khmer comes from Gemini only, is checked by rules, word list and a second model, and corrected once; films get natural lines and a Khmer title.
- Facts count only with a quoted source sentence. Pictures and AI shots are looked at by a vision model; other places, weapons, portraits and impossible things are refused.
- Master Agent: last video of the day, Retry, no repeated subjects, holds for empty or AI-made pictures. Production modes, channel profiles, text library, measured capacity.
- Film: checked reference sheets, cast per scene editable, poster without subtitle, short cards for short films, outdoor sound.
- Evidence: docs/PRODUCTION_ACCEPTANCE.md (second round), docs/KHMER_QUALITY.md, docs/VIDEO_MODEL_COMPATIBILITY.md. Real inference: one film, three agent days, 43 benchmark texts.
- Tests: backend 704 passed, 1 skipped (Linux only) in 16:48; ruff clean; 23 interface and 22 browser tests passed; frontend build OK. Docker image not rebuilt or tested.
- Not verified: Khmer by a native reader or listener, the same face over several shots, lip sync (no model for it), Wikipedia access from Docker, an agent day with the last
  picture change, Docker (Docker Desktop could not start). The real studio was not started and nothing was published.
- Next action: NEXT_TASK.md, first entry.

## Movie Dubbing V2 | 2026-12-21
Baseline 07743bb matches GitHub HEAD. Plan in order
1. Remove voice inference from numeric labels, add explicit character casting and bounded scene mixing.
2. Share casting with Translator, persist scene state and context, validate recovery and provider limits.
3. Exercise real long media, review Khmer performance with a native listener and verify exports.
Baseline Windows sandbox denied pytest temporary directories. Outside sandbox, .\.venv\Scripts\python.exe -m pytest -q tests/test_anime.py tests/test_anime_auto.py tests/test_dub_translation.py tests/test_dub_fit.py --basetemp=".pytest_cache/test-$([guid]::NewGuid())" --tb=line passed 41 tests. .\.venv\Scripts\ruff.exe check app tests passed.

### Movie dubbing V2 first implementation
Translator now accepts per-line speaker and cast overrides, reuses matching voice engines, validates presets and blocks unresolved overruns. Anime leaves detected voices unset, accepts 5,000 lines and three-hour timestamps, bounds scene mixes and streams overlapping float audio. Speaker sampling writes PCM in increments. Same-job generated-take reuse is tested with simulated restart state. The API, both React editors, locales, tests and docs/ANIME_KHMER_DUBBING.md changed.

Windows native verification on 2026-12-21
- .\.venv\Scripts\python.exe -m pytest -q tests/test_episode_voices.py tests/test_anime.py tests/test_anime_auto.py tests/test_dub_translation.py tests/test_dub_fit.py --basetemp=".pytest_cache/test-$([guid]::NewGuid())" --tb=line passed 50 in 119.96 s, one FastAPI telemetry deprecation warning.
- .\.venv\Scripts\ruff.exe check app tests passed. git diff --check passed with Windows line-ending warnings.
- From frontend, npm.cmd test passed 24 and npm.cmd run build passed. Node required outside-sandbox execution after spawn EPERM.
- npm.cmd run test:e2e passed 30 of 31. The clone test assumed only one selector. Updated to check both selectors and the discard dialog. First focused rerun passed 10/11 before the dialog was handled. Final npm.cmd run test:e2e -- --grep "movie casting|translator:|anime:" passed 11/11 in 19.3 s, including 1,001 lines and reload. Full browser suite not repeated after the fix.
- Generated 30 s and 300 s MP4s with three tones verified frame equality, track durations and original/dubbed frequencies. Emotion strings are metadata only. Simulated 2,160-cue three-hour schedule with 20 labels, no long video render. No full repository test run.
- Hardware under tests had about 1.5 GiB RAM free, RTX 2050 4 GiB, 12 logical CPUs and 98.5 GB disk free. No Docker, model starts, API charges or external publishing. Docker restart and live provider tests remain Claude-only. No authorized film, performance references or native review supplied for acceptance.
- Next implement user-owned shared cast and story records across both editors. Remaining work in TASKS.md. Do not infer movie-length quality from these tests.

## Movie Dubbing V2 phase 2
Continue existing edits. Sequence owner-scoped storage and revision conflicts, shared casting and memory, recovery, local speaker analysis, editor integration and isolated tests. Keep live provider assessment separate.

### Movie dubbing V2 phase 2 result, 2026-12-22 (uncommitted, on top of 07743bb and the earlier uncommitted work)
Implemented
- Migration 33: translation memory and one record per spoken line. The owner's database was at version 31 when read; 32 and 33 run at the next start of the studio.
- Movie director (`app/assistant/movie_director.py`): story notes and missing Khmer from Gemini, scene by scene, with bounded context, saved after every batch, as proposals. Scene voices with retry for failed lines, one line or one character.
- Delivery (`voice_director.py`): emotion, intensity, manner and pace. Edge only follows pace, recordings follow nothing; the editor names what is ignored.
- A known character keeps ID, name and voice in a new analysis, also after a merge. Short interjections are bridged with low confidence and stay in review.
- Translation batches get nearby lines instead of the whole transcript. The overrun stop applies to edited exports; one-click translation warns and marks for review as before.
- Workspace in Translator and Anime: scene list, auditions, delivery editor, saved quality reports, English and Khmer.

Software tests (all voices, Gemini answers and voice prints are simulated)
- Full backend suite in three parallel parts: 820 passed, 1 skipped, 1 failed (`test_translate_reel_to_khmer_with_dub`). It started before the last edits. After the fix, 8 affected files (assistant, movie_director, movie_dubbing, dub_translation, anime_auto, episode_voices, anime, dub_fit) passed 125 of 125 on the final code. The other files were not repeated.
- `npm.cmd test` 31 passed, `npm.cmd run build` passed, `npm.cmd run test:e2e` 34 of 34 passed in 8.0 min on the final code.
- `ruff check app tests services scripts/dubbing_restart_check.py` and `git diff --check` clean.
- `scripts\dubbing_restart_check.ps1` (isolated container, no network, no ports, no access to `data/`, tone voice, 24 lines, 6 scenes): killed while speaking, restarted while mixing. Both jobs ended `done`, 24 takes for 24 lines shared by both jobs, 6 mixes for 6 scenes, 56 s. The first run stopped at its report step (PowerShell treated log lines as errors); fixed and repeated.

Dubbing quality: nothing measured. Not verified: live Gemini, VoxCPM2 and ECAPA with this code, voice likeness, whether emotion descriptions are followed in Khmer, a real film, a native Khmer listener, the real studio stack with this code.
- Next action: with the owner's approval, one short licensed scene end to end (rebuild `tufu-voiceclean`, live Gemini, consented voice), judged by a native listener. Then the 30-minute and two-hour benchmarks in TASKS.md.

### Movie dubbing phase 3, 2026-12-22 (uncommitted, on top of 2208073)
All measurements and limits: docs/DUBBING_ACCEPTANCE.md. Real media: *Elephants Dream* (10:54, two actors). Everything ran in a separate Compose project (`tufu-phase3`, port 8098, copy of the database, publishing off).

Preparation
- Backup `backups/phase3-20261222/`: 6,085 files, 7.34 GB, hashes equal. It contains `secret.key`: keep it private. Models and caches are not in it.
- Migration 31 to 33 rehearsed on a copy: 0.09 s, integrity ok, no counts changed. The owner's database is still at 31 and upgrades at the next start of the studio.
- Earlier images kept as `tufu-reel-studio:rollback-phase3` and `tufu-voiceclean:rollback-phase3`.

Changed after real defects
- Speakers: whole-film grouping on separated dialogue (126 voices for two actors became 7).
- Khmer: film names no longer refuse a line (72 of 86 lines became 86), one refused line is corrected alone, notes on pronouns, new film review with single corrections, shorter proposals for long lines.
- Voices: designed voices stay one person, silence cut, one speech level, babbling takes repeated at most twice, likeness measured against the character's own reference, GPU cache freed after each line.
- Sound: separation is exact to the sample (was 21 ms late).
- Report: speech without a Khmer line, Gemini requests and tokens per job.

Tests on the final code
- Backend in three parallel parts: 837 passed, 1 skipped, 0 failed. ruff and `git diff --check` clean.
- Frontend: 33 unit tests passed, build passed, Browser suite: 33 of 34 passed; the failing one expected a line to be too long that the new timing rule lets fit. Its film was changed (assertions kept) and that test passed alone; the whole browser suite was not repeated. Studio and voice cleaner images rebuilt with the final code; the real studio was not started.
- Real run: review film of the whole 10:54 with 75 of 86 lines. Worker killed during real speech and continued.

Not verified: Khmer by a native listener, three or more characters, overlapping speech, crying, laughing and fighting, 30 minutes, two hours, a reference in another language, a restart of Docker Desktop, the real studio stack with this code.
- Next action: the owner supplies the inputs listed in TASKS.md, phase 3.

### Login removed, 2026-12-22 (uncommitted, on top of 84475a8)
The owner asked for it and confirmed the consequences: everyone who uses this computer has all rights, including publishing.
- Removed: login, sign-up, password, Google login, accounts, trial and licence key code, pages, texts (163 per language), tests and docs/AUTH.md. `app/owner.py` gives each request the owner's identity. Database tables and migrations stay.
- The studio answers only on this computer (address and port binding are checked) and refuses requests of other websites. `scripts/start-studio.ps1` used to open HTTPS to the whole network when `tls/lan` exists; it now binds to 127.0.0.1. Phones and other PCs can no longer open the studio.
- Tests: backend 854 passed, 1 skipped, 1 failed (`test_other_websites_cannot_change_anything` expected network addresses to work). It now expects a refusal and passed with its whole file (30 passed). Browser 35 of 35, frontend unit 33, ruff clean.
- New image on a copy of the owner's database, no network: schema 31 to 33, integrity ok, 324 jobs listed. The owner's own studio was not started.
- `dubbing_restart_check.ps1`: both jobs done after a kill and a restart, 24 takes for 24 lines (one spoken twice because of the kill), 6 mixes for 6 scenes.

### Drama test, 5 and 30 minutes, 2026-12-22/23 (uncommitted)
Numbers and limits: docs/DUBBING_ACCEPTANCE.md, "Second film". Review film: `data-scratch/phase3/review-30min/`.
- Fixed after real defects: crash in the analysis, two women merged into one, two voices in one line, invented text of Whisper, Latin names, amounts ten times too high, hanging Edge requests, one-at-a-time voices, quiet Khmer track, songs and laughter removed with the speech.
- Tests on the final code, film sound fix included: backend 856 passed, 1 skipped, 0 failed (three parts, 9 min). The image was rebuilt with the same code.
- Not verified: the Khmer by a native listener, the full film.
- Next action: a Khmer speaker listens to the review film.

### Dubbing and episodes V3, night of 2026-12-23 (uncommitted, on top of d32f25d)
Measurements: docs/MORNING_DUBBING_REPORT.md. How it works: docs/ANIME_KHMER_DUBBING.md.
- `timing.py`: the whole film is placed at once; 40 of the 47 missing lines fit with their old takes, 6 through the new `fit` task, 1 by hand. 30-minute film rendered with 457 of 457 lines.
- `episode_split.py`, `episodes.py`, page `#/episodes`, migration 34. `dub_review.py`, review center, film status, migration 35.
- All backend tests in three parts (01:42 to 02:01): 332 + 259 + 289 passed, 1 skipped. Later changes were tested on their own; a last full run follows.
- `speakers` task measured on 379 hand-labelled lines: 84.7 % to 90.5 %. Lines the voice and both models agree on: 142 of 144.
- Second worker lane for texts (`WORKER_TEXT_LANE`), Telegram questions for episodes (words only), episode texts checked against the dialogue by a second model.
- Sound separation on the graphics card (scratch script): 3 to 4 s per 30 s instead of 25 s; difference to the processor result -33 to -40 dB.
- Bug found with the full film: sound parts written by another FFmpeg version (larger FLAC blocks) were dropped without an error when joined, 20 s of 30 in the counter-check. The join now checks its length and repairs itself (`anime._join`, test). The reason of a failed speaker analysis is kept (`speaker_error`) and shown.
- Subtitles from a file or read from the picture as input of the analysis (`picture_text.py`, `scripts/read-picture-text.ps1`, helper action `read-text`). Real check: 130 s of the drama in 9 s through a scratch copy of the helper.
- Whole browser suite (02:07 to 02:14): 37 of 38 passed. The one failure expected a line to be too long that now fits; test changed to a longer take, passes. Pages: 6 combinations of size, language and theme.
- Migration 33 to 35 on a copy of the real database: 0.05 s, integrity ok, 87,503 rows unchanged, second run changes nothing.
- Lesson: never open the SQLite file of a running container from Windows ("disk I/O error"). Run the query inside the container.
- Last full runs on the final code: backend 299 + 347 + 243 = 889 passed, 1 skipped (04:29 to 04:43); browser suite 38 of 38; frontend unit 36. Image rebuilt with `INSTALL_ML=true` (without it speech recognition is missing) and checked without network; the image before is `tufu-reel-studio:before-v3`.
- Story of a long film now comes from all parts. Very short pieces of one subtitle sentence are joined (`anime_auto.join_short`).
- Full film: 17 episodes, texts of EP01 to EP09 complete, EP10 to EP17 wait for the Gemini quota. EP01 to EP09 rendered and compared with the film (EP09 was held three times: the listening check chose a longer take than the check before the render had measured). 67 lines were written or shortened by Claude, without a second model, and are marked for a person (`data-scratch/phase3/drama/byhand.txt`).
- Next action: after the quota reset run `film17.sh` in `data-scratch/phase3` again (finished work is kept), then a Khmer speaker listens.

### Dubbing V3, continued on 2026-12-23 by day (uncommitted)
Report: docs/FULL_MOVIE_REVIEW_REPORT.md. Speaker numbers: docs/DUBBING_ACCEPTANCE.md.
- `dub_quality._settle`: a take is chosen only when it fits together with its neighbours (cause of the three failed EP09 renders).
- `Cue.unchecked`: text no second model has judged. 67 lines marked; review center 243 pending, 67 unchecked, 853 speakers not certain.
- `movie_speakers.line_voices` and `sure`: 129 of 131 right on labelled lines, 103 lines of the film settled, no speaker changed. 95 % not reached (90.8 %).
- `services/separate` (port 8130) and `voiceclean.client`: sound separation on the graphics card, fallback to the container. 2.2 to 2.5 s per 30 s, 967 MB.
- `gemini`: a used-up daily limit is named with its end and not asked again.
- Fixed before release: the label `aq_unchecked` existed twice, so "No transcript" was overwritten; a unit test now finds double names.
- Real database backed up (`backups/v3-20261223/real-data/`); upgrade 33 to 35 on a copy without loss.
- Docker: Desktop was started from inside the Claude app, whose private AppData view breaks its socket files (error 10022). Lesson: start Docker Desktop from the Start menu, never from here.
- Next action: Docker back, then at 15:00 `recheck.py start`, `fullrun.py texts 10 17`, `film17.sh` in `data-scratch/phase3`; image test on a copy of the data.
- After the restart (09:18): Docker healthy. Backend 898 passed, 1 skipped; browser 38 of 38; frontend unit 39; ruff clean. New image tested without network on a copy of the real data. GPU separation called from the container: 3.3 s instead of 24.9 s.

### Movie Dubbing V4, 2026-12-23 afternoon (uncommitted)
How it works: docs/ANIME_KHMER_DUBBING.md ("Who is who", "Exact speech times"). Numbers: docs/DUBBING_ACCEPTANCE.md.
- New: `faces.py` (YuNet, SFace, mouth movement), `who_speaks.py` (decision and confidence), `recognition.py` (job `dub_people`, names and confirmed lines kept, Gemini gets names and numbers only), `speech_times.py` (job `dub_times`), page "Who is who", review center with evidence, change of speaker, both sounds, one line again.
- The two face models were downloaded with the owner's approval (`data/models/faces`, 39 MB, hashes checked).
- Speakers: EP04 76.4 % before; the method reaches 95.1 % there (tuned on it) and 85.7 % on 91 unseen lines (48.4 % before). 95 % is not reached on unseen film.
- EP04 against the original export: starts more than 0.5 s off 13 to 4 lines; ends more than 0.5 s off 34 to 39 (not better); speech without Khmer 6.2 to 3.6 s; about 3.5 s of loud original speech remain. Picture identical (MD5 of the video stream). Files: `data-scratch/phase3/review-ep04/`.
- `timing.arrange` slows a short sentence by up to 8 %; a second plan of the same film does not read the pictures again.
- Fixed: "ends too late" ignored the playback speed; face numbers could not be saved as JSON; two dubbing tests failed because the sound check calls their test tone flat (check left out there).
- Tests on this code: backend 931 passed, 1 skipped (six parts, 48 min); browser 38 of 40 in the full run, the other two passed when run again (one expectation changed, one memory check failed only under full load); frontend unit 41; ruff clean.
- The voice program stopped once at 13:37 without an error text, probably from lack of memory, and was started again.

### Owner's report on EP04: "older man has a female voice, keep the background" (2026-12-23)
- **Father**: true. The voice from the first tests was described as "man of fifty-five, deep" and came out at 225 Hz (actor 159 Hz); his lines were spoken at about 245 Hz. Only the leads had been cast by measurement. Jiang Hao (98 Hz) had 190 Hz.
- **The first repair (version 5) failed**: his takes still had a median of 213 Hz. The pitch used for choosing came from the voice service, which counts frames without a voice; it said 135 Hz for a voice of about 200 to 220 Hz. Two other methods agree with each other (`take_check.pitch_track`, YIN), so voices are now measured with the first of them. Earlier voice pitches in these notes that came from the service (leads, V3 pilot) may be too low.
- Now: a voice in the register of the other sex is never chosen and is reported in the voice manager; a line that leaves its voice by more than 6 semitones towards the other sex is spoken again (up to 3 takes) and marked; shouting no longer makes an older man "light, higher".
- **Background**: true. Music dropped 4 to 5 dB under every Khmer line (a compressor in the mix), and laughs and gasps in pauses under 3 s were lost. Now no lowering, and the film's own sound from pauses of about 1 s (99 instead of 68 of 103 such sounds in EP04, 0.4 s more of the original dialogue).
- **Version 6** (`review-ep04/EP04-6-father-fixed.mp4`): Father's 43 lines have a median of 140 Hz in the finished sound (222 in version 5), one line above 175 Hz. Background -0.9 dB under Khmer and between lines (version 4: -3.3 and +1.0). Starts more than 0.5 s off 3, ends 41. Original voices audible: 22.8 s between the subtitled dialogue (laughs, sighs, gasps; version 4: 13.2 s) and 0.2 s during it (at 398 s). 34 lines to listen to. Picture MD5 unchanged.
- His slower voice needed shorter text in two lines (Gemini). "He plays chess with me every day after work" lost "every day"; "Okay. Then you hold onto it" lost "then". For the owner to accept or change.
- New voices for Jiang Hao (106 Hz, was 190), Aunt, Zhou Cheng, Radio voice, S12, S23, S31, S49: all within 2.3 semitones of the actor. Their lines are not spoken again yet.
- Still to do: Qin Xu has 5 lines above 175 Hz; the other episodes keep the old voices and background until they are rendered again.
- The owner approved the Father's voice of version 6 ("Yes, use this voice"); it is locked. EP05 to EP09: speakers of 220 of 809 lines changed by the recognition, 243 left for review.
- **Paused at the owner's request, 2026-12-23 evening.** The schedule (test studio, `auto_next` off) redoes EP01 to EP03; EP01 voices were at 82 %. To go on: start the voice program (port 8100, see LOCAL_GPU_SETUP.md), then Resume on "Daily production". After that `revoice` for EP05 to EP09.
- Dubbing tests on this code: 94 passed.

### Movie Dubbing V6, night of 2026-12-23/24 (uncommitted, Development Mode, Episodes 1 to 3 only)
The owner stopped production ("don't start next ep"): the schedule is paused and stays paused. Database backup before the work: `data-scratch/phase3/data/backup-before-v6.db`.
- New: Development Mode (`devmode.py`, on by default, stops behind episode 3 in the jobs themselves), acting director (`acting.py`), room and loudness of the scene, breath and pauses kept, check of the finished track (`scene_sound.py`), clean original speech per character for listening (`references.py`), portrait and permission in the voice manager.
- **A fault of my own, found by measuring twice**: in a job from the middle of the film the separated voice track was not cut to the episode, so the wrong moments counted as pauses and words of the actors came back at nearly full level in five places of the test minute. The check in the program did not see it, because it left those moments out on purpose. Fixed; the check now searches the pauses too (`leaks`). The older copies of Episodes 1 to 3 do not have this fault.
- **Correction**: "the high lines of Qin Xu are mostly a fault of the meter" was wrong. The old meter was faulty in short lines, but two independent methods agree that seven of his 47 measured lines in Episode 1 are 6 to 8 semitones above his voice. No limit caught them because they stay under 190 Hz. New flag `unsteady` (5.5 semitones, 8 with a strong feeling); such a line is spoken again, up to 3 takes.
- Timing: no line of Episode 1 is missing. Speech without Khmer is the end of longer original sentences. A Khmer sentence now waits in its own pause when the actor waits (`scene_sound.rest`), and a full line is never directed to be slow (`acting.tight`).
- Speakers: a lonely line in a conversation of others is asked about (`movie_director.lonely`), and a clearly wrong pitch refuses a proposal.
- Restart check (`scripts/dubbing_restart_check.ps1`): killed once, restarted once, 24 takes for 24 lines, 6 mixes for 6 scenes.
- Tests before the last changes: backend 954 passed, 1 skipped; browser 40 of 40; frontend unit 42.
- **Result (03:30)**: Episodes 1 to 3 rendered with V6: 502 of 502 lines, 0 failed, 73 for a person, picture identical. Numbers, clips and open points: [MORNING_REPORT.md](MORNING_REPORT.md).
- Later fixes: a shorter line that loses a fact is never applied by itself (second model and a syllable limit), a long line gets a third take and then one without acting, model loading keeps memory free (73 MB before, 2.5 GB after), one clean start after a lack of graphics memory.
- Final tests: `pytest` in two groups 472 + 494 = 966 passed, 1 skipped; Playwright 40 passed; frontend unit 42 passed; `ruff` clean; restart check six runs.
- Stopped at the end: voice program, test containers `tufu-phase3`, logger. The owner's studio (8090) and `oracle12c` were not touched. Nothing committed.
- Next action: the owner listens (clips, then Episode 1) and decides the open speakers. Then repair the named scenes only.

### Movie Dubbing V7, 2026-12-24 (uncommitted, Development Mode, Episodes 1 to 3 only)
Report with all figures, lists and open points: [V7_REPORT.md](V7_REPORT.md). Database backup before the work: `data-scratch/phase3/data/backup-before-v7.db`.
- **Main cause of bad timing**: line times came from the English subtitle (0.4 s grid). Exact times from the burned-in subtitle and the voice moved most lines and added 14 missing ones (now 519). The V6 timing figures were measured against the inexact times and looked too good.
- New: `take_score.py` (doubtful lines get new takes, kept only when better and worse on no side), approved takes kept and reused, own pronunciation per character, lead-in for short lines of deep voices, longer texts and neighbours that give way (`movie_director.py`), scene tone, distance, left/right, music gives way, repair of holes and leaks (`scene_sound.py`).
- Result V6 to V7: starts over 0.5 s off 103 to 1, ends 136 to 30, jumping voices 47 to 31, missing background 4.0 to 2.0 s. Worse: faster lines 69 to 90 (limit 1.15). Speakers 94.5 % on Episodes 2 and 3 (goal 95 % not reached). One faint rest of the original in EP03 at 8:05.3.
- **Fault found by the episode**: the echo behind the last word made the sound 0.15 s longer than the picture, and EP03 failed at the very end after 56 minutes. The voice track is now cut at the end of the picture (`anime.py`, test `test_the_room_behind_the_last_word_does_not_make_the_film_longer`).
- **Memory**: the Windows voice program ended once when Windows ran short of virtual memory (event 26). Restart the worker between episodes; it keeps Whisper in memory.
- Tests: backend, all 79 files in two groups, 480 + 501 = 981 passed, 1 skipped. Frontend unit 43 passed, build ok, `ruff` clean on app, tests, services, scripts; Playwright 41 passed on the final code. The test for "Match the length to the lips" was claimed but missing in `0d2eee8`; it was added afterwards.
- Stopped at the end: voice program, test containers `tufu-phase3`. The owner's studio (8090) and `oracle12c` were not touched. Nothing committed, pushed or published.
- Next action: the owner listens (eight clips, then Episode 1) and decides the marked speakers. Then repair only the named lines.

### Movie Dubbing V7.1, 2026-12-24 (uncommitted, Development Mode, Episodes 1 to 3 only)
Report with all figures and timestamps: [V7_1_REPORT.md](V7_1_REPORT.md). Database backup before the work: `data-scratch/phase3/data/backup-before-v71.db`.
- V7 (`0d2eee8`) and its correction (`231d78f`) are on GitHub. V7.1 is not committed.
- Result V7 to V7.1: jumping voices 31 to 20, unclear lines 55 to 42, ends over 0.5 s off 31 to 22, faster lines 90 to 81, starts unchanged. Slightly worse: loudness following in Episode 1 (0.74 to 0.70). Speakers 83.0 % on 47 new lines (goal 95 % not reached). Trace at EP3 8:05.3 quieter, not gone.
- **Memory**: the safetensors library reserved the whole 4.6 GB file; the loader now reads tensor by tensor. A first limit of 9 GB for loading again made one scene stand still for 36 minutes; it is 4.5 GB now, and a job without room stops after 10 minutes.
- Seven review points had real faults: single candidate, unknown voice, missing sample, overlap across lines, old figures after a new voice, partly missing dialogue, Production Mode through saving. Each has a test.
- Tests on the final code: backend, all 79 files in two groups, 489 + 512 = 1001 passed, 2 skipped; frontend unit 44 passed; Playwright 41 passed; build and `ruff` clean.
- Stopped at the end: voice program, test containers `tufu-phase3`. The owner's studio (8090) and `oracle12c` were not touched. Nothing published.
- **Owner's verdict: not accepted.** Voices not good in 7 of 7 judged clips (clip 05 has no answer), timing in 6, words in 4, background in 2; background better than V7 in 5. The voice and timing figures did not predict this.
- Next action: learn what exactly sounds wrong and get one short clip accepted. No more episodes before that.

### Voice engine test, 2026-12-24 (uncommitted, clip 01 only)
- Findings, limits and figures: [docs/KHMER_VOICE_ENGINES.md](docs/KHMER_VOICE_ENGINES.md). Scripts in `data-scratch/phase3/v8/`. App code unchanged, so no tests were run again.
- Gemini speech answered nine requests on the free tier key (Khmer text of the clip only); Microsoft voices are the benchmark. No download, no episode render.
- The owner chose version A (VoxCPM2, new voices). It was carried into new lines (likeness 0.83 to 0.89, angry 0.76 to 0.83), and six voices were made for her. She has voice 4. Whole-turn speech is in the studio behind DUB_WHOLE_TURNS (off); one scene was made with it. Three phrases had the wrong speaker, about five more lines are doubtful (docs/KHMER_VOICE_ENGINES.md). The owner accepted the studio version. Tests: 1008 passed, 2 skipped. The voices are chosen and the eight clips are made. The owner found all eight better than V7.1.

### Episode 1 with the chosen voices, 2026-12-25 (uncommitted)
- 188 of 188 lines, none blocked, picture unchanged. Figures against V7.1, better and worse: [docs/KHMER_VOICE_ENGINES.md](docs/KHMER_VOICE_ENGINES.md). Worse: words understood 0.90 to 0.86, ends over 0.5 s off 8 to 21, loudness following 0.70 to 0.62.
- Fixed: a line of a turn in the height of the other sex is spoken again (`dub_quality.keeps_turn`, test in `tests/test_turns.py`). The mother's three lines at 31:10 to 31:26 are hers again (judged from the words).
- Next action: the owner listens to `data-scratch/phase3/review-episode-1/index.html`. No Episode 2 before that.
- Tests on this code: backend, all 80 files in two groups, 498 + 512 = 1010 passed, 2 skipped, 0 failed; `ruff` clean. Frontend not changed, not run again. The voice program and the test containers are stopped.

### Episode 2 with the chosen voices, 2026-12-25 (uncommitted)
- 116 of 116 lines, none blocked, picture unchanged. Figures: [docs/KHMER_VOICE_ENGINES.md](docs/KHMER_VOICE_ENGINES.md). Fixed: a whole scene in a voice six semitones too high (`take_check.away`, `anime._spoken_in_turn`, tests in `tests/test_turns.py`). Worse than V7.1: words understood 0.88 to 0.84, ends over 0.5 s off 6 to 19.
- Next action: the owner listens to `data-scratch/phase3/review-episode-1/` and `review-episode-2/index.html`. No Episode 3 before the owner says so.
- Tests on this code: 498 + 512 = 1010 passed, 2 skipped, 0 failed; `ruff` clean.

### Early endings, paused by the owner on 2026-12-25
- Cause: 34 lines of Episodes 1 and 2 stop more than 0.5 s early; their Khmer lasts about half as long as the actor (median 0.56). The leads speak fast (7.0 and 8.4 syllables a second, the friend 6.2) and the actors pause inside the lines.
- The owner prefers B but finds it too slow; the slower sample does less than thought, see [docs/KHMER_VOICE_ENGINES.md](docs/KHMER_VOICE_ENGINES.md). Speed C is built in (`timing._liven`). A drunk voice was tried in two rounds; the owner keeps her normal voice.

### Episodes 1 and 2 with speed C, 2026-12-25
- Episode 1: 188 of 188 lines, Episode 2: 116 of 116, none blocked, picture unchanged (15466 and 16031 pictures), both files decode without an error.
- Three faults found by the checks and fixed: a line without a place, a whole turn beside its voice, and lines spoken twice ([docs/KHMER_VOICE_ENGINES.md](docs/KHMER_VOICE_ENGINES.md)).
- Against V7.1, Episode 1: likeness 0.62 to 0.69, lines off their pitch 9 to 6. Worse: words understood 0.90 to 0.88, lines understood below 0.7 10 to 26, starts more than 0.3 s off 10 to 17, ends more than 0.5 s off 8 to 11, loudness following the actor 0.70 to 0.59, a trace of the original voice at 8:04.
- Against V7.1, Episode 2: starts 10 to 7, likeness 0.60 to 0.64. Worse: words understood 0.88 to 0.87, below 0.7 13 to 21, ends 6 to 17, lines off their pitch 7 to 9, a trace of the original voice at 9:43.
- Script editor beside the episodes: `frontend/src/components/ScriptEditor.jsx`.
- Next action: the owner listens to `data-scratch/phase3/review-episode-1/index.html` and `review-episode-2/index.html`. No Episode 3 before the owner says so. Production Mode stays off.
- Tests on this code: backend in three groups 506 + 307 + 205 = 1018 passed, 2 skipped (Windows file lock, no torch), 0 failed; `ruff` clean; frontend 47 unit tests and build. Browser: 41 of 42, then the failed one (a supplied recording was played faster, fixed in `timing.paced`) and `script.spec` passed; the other 40 were not run again after that fix.

### One scene of a new drama, 2026-12-25
- Asked by the owner: does a new movie come out as well as the accepted drama? One scene (86 s, two people, 21 lines), project `ed42ed3e404d489a9bfab61843a69427`, render `ddc2d4a4e4ef4e46a64497435aa41060`. Owner confirmed permission for the film; only this scene's text went to Gemini.
- Analysis before the project was saved: 14 speakers for two people. With a saved project (voice separated first): 11 of her lines in one group; his lines and short ones were set by hand.
- Voices chosen by the owner blind from four each: her B (design version 4), him D (version 3), VoxCPM2 for all 21 lines, no stock voice, no clone.
- Khmer: the saved key was refused (401) until the owner replaced it. `TEXT_PROVIDER` is `ollama` in the owner's settings, so the project's own translation answers 503; this scene was translated with a one-time override. Four lines were asked again (two wrong or literal, one too long, one 0.14 s long); the taxi line uses only the first sentence of the answer.
- Checks: decoded picture and video stream identical to the source; original sound kept as second track; report 15 passed, 2 repaired, 4 to review, 0 failed. The reported leak at 61.5 s was not confirmed by a separate comparison with the original. Open: a short original sound at 82.2 s has no Khmer, and it is not certain who says the last "Okay".
- Not judged yet: the owner has not listened to the scene.

### The voice changed between lines, 2026-12-25
- Owner on the first version of the new scene: "sometime voice change". Measured: his chosen voice 136 Hz, lines 5 to 7 at 102 Hz, line 14 at 134 Hz; hers 250 Hz, short lines up to 308 Hz.
- Causes: (1) lines are spoken together only when their mood is equal, and the guessed moods split 15 of her lines into 10 recordings; (2) `take_check.turn_away` never counted a man who gets deeper.
- Fix: a whole turn of a man more than 3 semitones too deep is now recorded again (a drop of 9 or more counts as a wrong measurement). The scene got one mood, so her lines come from 4 recordings. Recordings of accepted episodes are not measured again.
- Second render: his lines 5 to 7 at 140 to 147 Hz, hers 246 to 296 Hz, 0 failed, no trace of the original voice reported, picture identical. Still too deep: his last "Okay" (68 Hz, really that deep; six repeats with the same seed gave the same take).
- Not solved in general by this step; see the next section.
- Tests: `test_turns`, `test_anime`, `test_scene_sound`, `test_voice_cast`, `ruff`; the whole suite was not run.
- **Owner's verdict on version 2 of the scene (2026-12-25): "All good now".** This covers this one scene (render of plan `7900d251a31a44089f753a1b8bfcd59f`), not a whole episode of the new drama.
- Next action, on the owner's yes: stop guessed moods from splitting the recordings of a new film. No full episode and no Production Mode without a clear yes.

### Guessed moods no longer split a person's turn, 2026-12-25
- Owner's yes. `anime_auto.steady`: a film detected inside a saved project gets the mood `neutral` on every line; the guesses stay in `turns` and only hint at the words (`movie_director.tone`). A mood chosen by a person still counts. Projects detected earlier are unchanged.
- Live check on the accepted scene, nothing saved: 9 recordings instead of 14 for 21 lines. No new listening test yet.
- Tests: whole suite in two halves 499 + 521 passed, 2 skipped, 0 failed; `test_turns`, `test_anime`, `test_anime_auto`, `test_movie_director`, `test_picture_text` and `ruff` passed.
- Friend's guide: `data-scratch/friend-guide/Khmer-Movie-Guide.pdf` (13 pages, not in git). Its settings were checked with `docker compose config` on a fresh clone and the Whisper command in the worker; the whole install was not tried on a second PC.
- Pushed with the owner's yes. Next action: the owner listens to a new film made with this fix.

### Project permissions, 2026-12-26
- Asked by the owner: confirm once per movie project instead of a box at every step. New table `dub_permissions` (database version 37), `app/assistant/permissions.py`, page **Settings → Project permissions**, panel on the four movie pages, English and Khmer. See [docs/PROJECT_PERMISSIONS.md](docs/PROJECT_PERMISSIONS.md).
- Three separate answers: movie, Gemini, online voices. Voice copying, publishing rights and Telegram approval are unchanged. The four existing projects have no permission until the owner gives it.
- The owner called this "the existing V8 implementation"; nothing in the repository is named V8 and no test or job was running.
- Tests: whole backend suite in four parts, 1028 passed, 2 skipped, 1 failed. The failure was `test_consent_and_settings_are_checked`, which tested the old boxes; its replacement `test_permission_and_settings_are_checked` passes. New `tests/test_permissions.py`: 9 passed. `ruff` clean. Frontend: 47 unit tests, build, all browser tests (57 pages in 6 sizes) passed; `review.spec.mjs` was corrected because it rendered without a permission.
- Installed: backup `data/backups/before-permissions-1798253035.sqlite`, upgrade tried on a copy first. Afterwards the counts of projects, takes, translations, assets, jobs, voices and plans are equal and the project documents identical. A voice request without permission answers 403 in the live studio.
- Not tested: a real dubbing job after a permission in the live studio, because only the owner may give it.
- Next action: the owner confirms the permissions of the movie in use.

### Easier movie page and new friend's guide, 2026-12-26
- Owner: "a feature on my tool is difficult to use" (which one was not said). Started with AI Movie Khmer Dubbing: a card at the top names the next of nine steps from the saved project and goes there (`lib/movieSteps.js`, `components/MovieSteps.jsx`). Rarely used buttons are under **More options** and **More tools**; the two repair buttons show only when a line failed. Nothing was removed.
- A tick means the film is past that step, not that a person checked it.
- Permission box: stays open after the first answer. Bug fixed: a second tick while the first was being saved was lost.
- Tests: 49 unit tests, build, all browser tests passed (57 pages in 6 sizes; new `steps.spec.mjs`). Four older specs were adapted to the moved buttons. No backend change, so the backend suite was not run again.
- Installed in the local studio. Guide `data-scratch/friend-guide/Khmer-Movie-Guide.pdf` (not in git) has the one-time permission and new pictures; pictures come from `pictures.spec.mjs` in the same folder. Not pushed.
- Next action: the owner tries the page and names the next difficult one.
