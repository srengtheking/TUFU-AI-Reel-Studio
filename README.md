# TUFU AI Reel Studio

Local-first studio for creating short vertical videos (Reels / Shorts / TikTok) in **English and Khmer (ភាសាខ្មែរ)**.
Runs on Windows 11 with Docker Desktop (Linux containers), CPU-only by default. No paid APIs, accounts or cloud hosting.

| Mode | What it does |
|---|---|
| **One-click reel** | Type a topic, pick English/Khmer and a duration, click **Generate reel**: script → storyboard → automatic visuals → voice → word-timed captions → music → MP4 in one job. Scenes are paced to the narration (no silent gaps; render setting **Pacing**, the editor keeps fixed scene lengths by default). Open the result in the editor to change anything. |
| **Text → Reel** | Write a script (or draft one with a local Ollama model / offline template), edit the storyboard, add voice, music, captions and branding. Visuals come from your own images/videos or local procedural templates. |
| **Image → Reel** | Animate your photos (pan / zoom), transitions between scenes, narration, captions, music. |
| **Long video → Reels** | Analyse a long video (scene changes, audio energy, optional transcript), pick highlight candidates, trim clips, reframe to 9:16 (center crop, blurred fit, or face-follow), add captions and music. Equal-length splitting is available when AI is not. |

Output: H.264 (yuv420p) MP4, AAC audio when audio exists, `+faststart`, 30 fps, 1080×1920 (final) or 720×1280 (preview); 1:1 and 16:9 presets. Every output is checked with ffprobe (size, codecs, duration) before the job is marked done. Sidecar files: `captions.srt/.vtt`, `script.txt`, `storyboard.json`, `metadata.json` (providers used, asset licenses, schedule).

## Honest capability notes

- **Visuals.** Automatic visuals search licensed stock media per scene: **Openverse** (Creative Commons, no key; tested), **Wikimedia Commons** video clips (no key; CC0 / public domain / CC BY / CC BY-SA only; Wikimedia asks for your email or website in `WIKIMEDIA_CONTACT`, without it requests may be refused), **Pexels** and **Pixabay** (free API keys you add to `.env`; not tested live here). Results must match at least half of the scene keywords (and the title, when there is one); searches broaden automatically, low-resolution clips are skipped, and long clips start a little way in. Safe search is on by default (`STOCK_SAFE_SEARCH`): provider safe-search where it exists (Pixabay, Openverse) plus a local word filter on titles, tags and Commons categories that drops sexual, slur and gore results before they reach the UI or job notes (a word list, so it can miss untagged content; review what you publish). Unrelated results are skipped; downloads store author, licence and attribution, and every render writes `CREDITS.txt`. Without any provider, your media library and designed templates are used. Stills are animated (zoom, pan, Ken Burns) — this is not generative motion. **AI images** (optional, explicit choice "AI images"): a bundled local service (compose profile `imagegen`, diffusers on CPU, default model `SimianLuo/LCM_Dreamshaper_v7`, MIT per its model card, ~4.3 GB opt-in download, 4 steps at 512x896; measured ~46–56 s per image and ~4.4 GB RAM on a 4-vCPU laptop; a 4-scene one-click reel took ~4 min; scenes, food and rooms look good, people's faces/hands and any text in the image are often distorted), or your own **ComfyUI** server (`COMFYUI_URL`, used first when ready; tested only against a simulated server). AI images are labelled AI-generated with model and seed, and stills are only animated with zoom/pan. Labels are honest: stock, uploads and templates are never called AI-generated. No image-to-video.
- **Voice:** Edge TTS is an *unofficial online* Microsoft service (internet required, may change or stop). English and Khmer voices were tested on 2026-12-04. Alternatives: upload your own narration audio, or no voice. **VoxCPM2** (OpenBMB, Apache-2.0) is integrated as an *optional local* engine with voice design, emotion and consented voice cloning; measured here on CPU: English is clear (Whisper transcribed it almost word for word), Khmer is understandable but some words are dropped or mispronounced (roughly Edge-level on 2 of 3 test sentences, worse on 1), and it is slow (~12× real time, ~4.7 GB RAM in low-memory mode). Edge TTS stays the default and the fallback. See "VoxCPM2 (optional local voice)" below.
- **Captions:** with Edge TTS, cues follow the voice's word boundaries (English word-level, Khmer phrase-level), with optional animations: fade, pop, slide up, karaoke, and word-level **highlight spoken word**, **typewriter** and **word pop** (one subtitle event per word; Khmer, which has no spaces, uses groups of 3 grapheme clusters, never splitting a cluster). Effects: colour grades, vignette, grain, cinema bars and a **progress bar** in the brand accent colour. With uploaded narration, timing is approximate per scene. You can type exact cues or import SRT/VTT per scene. Khmer is wrapped on grapheme-cluster boundaries (subscript consonants/vowels are never split) and rendered with libass + HarfBuzz using Noto Sans Khmer.
- **Script AI:** needs Ollama with the model pulled (≈2 GB, not downloaded automatically). For **Khmer**, the studio uses `gemma3:4b` when it is installed (`OLLAMA_MODEL_KM`, ≈3.3 GB, optional pull) with Khmer-only decoding: in our 3-topic test it stayed on topic and wrote only Khmer script, but still produced some odd or invented words, so treat it as a draft. qwen2.5:3b wrote incoherent Khmer. Writing your own Khmer script is still the most reliable option. Without Ollama, use your own script or the offline template draft (a generic outline you should edit). Tested live with `qwen2.5:3b` on CPU: English storyboards were coherent (~40 s); **Khmer output was valid Khmer script but repetitive and often off-topic** (~80–100 s), so the editor shows a warning on AI-written Khmer — treat it as a rough draft or write the Khmer script yourself.
- **Transcription** (long mode) needs the optional `faster-whisper` build and a model you choose to download. Without it, highlight scoring uses audio energy + scene changes only. For Khmer, set `WHISPER_MODEL_KM` to a Khmer fine-tuned model in CTranslate2 format (we converted [seanghay/whisper-small-khmer-v2](https://huggingface.co/seanghay/whisper-small-khmer-v2), Apache-2.0, to int8 ≈250 MB; `scripts/convert_khmer_whisper.sh`). On clean synthetic Khmer speech it wrote Khmer script with about 18 % character errors (Whisper base: 100 %, Latin romanization); real recordings are untested, so always review the transcript. Tested with Whisper `base` (CPU int8): English transcript matched the spoken text word for word; Khmer speech was correctly detected as Khmer but **transcribed as Latin romanization, not Khmer script** — the analysis shows a note, and you should edit the transcript (Whisper `small` was also tested and was worse: it invented English/Chinese text; `medium`/`large` are untested) before using it as captions.
- **Highlight scores** are heuristics, not predictions of views or virality.
- Single local user, no authentication. Ports are bound to `127.0.0.1`. Do not expose it to the internet.

## Quick start (Docker Desktop, PowerShell)

```powershell
copy .env.example .env          # optional: adjust limits/ports
docker compose up -d --build
curl.exe http://localhost:8090/api/health
```

Open <http://localhost:8090>. First build needs internet (base images, pip/npm packages).

Optional AI script generation (≈2 GB download, run once):

```powershell
docker compose exec ollama ollama pull qwen2.5:3b
```

Optional local transcription for long videos (build-time package + opt-in model download):

```powershell
$env:INSTALL_ML="true"; docker compose build
# then in .env: WHISPER_MODEL=base and WHISPER_ALLOW_DOWNLOAD=true (first use downloads ~150 MB into data\models)
docker compose up -d
```

Optional visuals providers (in `.env`, see `.env.example`):

```powershell
# PEXELS_API_KEY=...       free key from pexels.com/api
# PIXABAY_API_KEY=...      free key from pixabay.com/api/docs
# OPENVERSE_ENABLED=true   keyless Creative Commons search (default)
# STOCK_SAFE_SEARCH=true   filter explicit stock results (default)
# COMFYUI_URL=http://host.docker.internal:8188   your own ComfyUI server for AI images
# Local AI images (optional, ~4.3 GB model, download only when you choose):
#   docker compose --profile imagegen run --rm imagegen python server.py download
#   docker compose --profile imagegen up -d
# WHISPER_MODEL_KM=...     a Khmer fine-tuned Whisper in CTranslate2 format (optional)
```

Optional Khmer models (large downloads, opt-in):

```powershell
docker compose exec ollama ollama pull gemma3:4b      # Khmer scripts (OLLAMA_MODEL_KM)
# Khmer transcription (INSTALL_ML image): download + convert the Khmer Whisper fine-tune into data\models
docker compose run --rm --no-deps -v ./scripts:/job:ro -v ./data/models:/models --entrypoint sh worker /job/convert_khmer_whisper.sh
# then in .env: WHISPER_MODEL_KM=whisper-small-khmer-v2-ct2   and: docker compose up -d
```

Optional NVIDIA GPU (Ollama; untested on this machine — no NVIDIA GPU present):

```powershell
docker compose -f compose.yaml -f compose.gpu.yaml up -d --build
```

### Services

| Service | Purpose |
|---|---|
| `studio` | FastAPI API + React UI on `127.0.0.1:8090` |
| `worker` | Separate rendering worker (`python -m app.worker`) — durable SQLite queue, atomic claims, heartbeats, cancellation, restart recovery |
| `ollama` | Local LLM server (optional to use) |
| `voxcpm` | Optional VoxCPM2 TTS (profile `voxcpm`; internal port 8100 only) |

Data lives in `.\data` (database `studio.db`, `assets\`, `jobs\<id>\out\`). Media is served only through `/media/<job>/<file>` for files listed as job outputs, plus explicit asset endpoints for your own library previews.

### VoxCPM2 (optional local voice)

[VoxCPM2](https://github.com/OpenBMB/VoxCPM) runs in its own container (`services/voxcpm`, official `voxcpm` package, CPU PyTorch), only when you start the `voxcpm` profile. The studio talks to it over the internal network (`VOXCPM_URL`); it is never published on a host port.

```powershell
docker compose --profile voxcpm up -d --build voxcpm
# one-time model download (~5 GB, Apache-2.0) into data\models\VoxCPM2 (inside the running service):
docker compose exec voxcpm python server.py download
curl.exe http://localhost:8090/api/voices/status
```

- **Engines per render:** Voice → *VoxCPM2 local AI voice*, with a voice description (English works best, e.g. "deep calm male narrator") and an emotion. Saved voices live on the **Voices** page.
- **Cloning** needs a 5–30 s clean reference clip from your media library, a ticked consent box and a written consent statement (stored with the preset). Only clone your own voice or one whose owner agreed. Renders with VoxCPM2 record `voice.ai_generated_voice=true` (and the cloned asset + consent) in `metadata.json`. Label AI voices where you publish.
- **Memory:** the official loader needs more than 10 GB of RAM while loading, so the service uses an experimental **low-memory loader** by default (`VOXCPM_LOWMEM=int8-lm`: language models in int8, audio decoder in bf16, streaming audio decode): ~4.7 GB while loaded, ~51 s to load, ~12× slower than real time on 4 vCPUs. Quality was checked by transcribing the output, not against the official bf16 model (which cannot load on 16 GB with other apps). `VOXCPM_FP32_SCOPES=feat_decoder.` is ~20 % faster for +0.75 GB. A fully int8 decoder produced noise and is not offered as default. The model loads on first use and unloads after `VOXCPM_IDLE_UNLOAD` seconds (default 600) or with *Free memory* on the Voices page. Before synthesis, Ollama models are unloaded (`VOXCPM_UNLOAD_OLLAMA`). Whisper, Ollama, ComfyUI, the local image model and VoxCPM2 share one "heavy AI" lock (`data/locks/heavy-ai.lock`), so only one runs at a time across the API and the worker. With the default 8 GB Docker Desktop memory, avoid running other large containers during VoxCPM2 synthesis.
- **Fallback:** if VoxCPM2 is missing or fails, the whole video uses Edge TTS (never a mix of voices) and the job notes why. Untick *Use Edge TTS … if VoxCPM2 fails* to make the job fail instead.
- **Captions** follow per-sentence VoxCPM2 audio lengths (each sentence is synthesised and cached separately).
- **Benchmark** (speed, RAM, Whisper-based CER for EN/KM): `docker compose run --rm -v ${PWD}/scripts:/studio/scripts:ro worker python scripts/bench_voxcpm.py`
- **Intel GPU:** not used. Docker Desktop exposes no GPU device to Linux containers here (`/dev/dxg` and `/dev/dri` absent), `torch.xpu.is_available()` is false in the container, and VoxCPM documents CPU/CUDA/MPS only. Inference is CPU-only.

### Operations

```powershell
docker compose logs -f worker           # rendering logs
docker compose ps                       # health status
docker compose down                     # stop (data is kept)
powershell -ExecutionPolicy Bypass -File scripts\backup.ps1      # zip of data\ into backups\
powershell -ExecutionPolicy Bypass -File scripts\restore.ps1 -Archive backups\tufu-data-YYYYMMDD-HHMMSS.zip
```

Resource limits (compose): studio 2 GB, worker 6 GB / 4 CPUs, ollama 6 GB — override with `WORKER_MEM_LIMIT`, `WORKER_CPUS`, `OLLAMA_MEM_LIMIT`. See `.env.example` for upload limits, disk quota, job timeout and retention.

Render speed (measured in the Docker worker, 4 vCPUs, 24 s reel with 6 scenes, transitions, warm grade, word captions and progress bar): **~16 s at 1080x1920, ~7.5 s for the 720x1280 preview** (was ~28–33 s / ~14 s before v0.4.5). Scene clips render two at a time (`RENDER_PARALLEL`, default 2) and colour grades are applied once per still instead of on every frame. Each finished job lists its step timings (`result.timings`: script, visuals, narration, every clip, final encode), and one-click reports show seconds per scene for visual search. In a full one-click reel the slow parts are usually the local AI script (~30 s with qwen2.5:3b on CPU, ~13 tokens/s) and stock search/downloads (network-dependent). Benchmark: `docker compose run --rm -v ${PWD}/scripts:/studio/scripts:ro worker python scripts/bench_render.py /tmp/bench`.

## Native development (without Docker)

Requires Python 3.12+ (3.14 tested), Node 22+ (24 tested), FFmpeg/ffprobe on PATH. Noto Sans Khmer is recommended; on Windows `CAPTION_FONT="Khmer OS"` works with the system Khmer fonts.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
cd frontend; npm install; npm run build; cd ..
$env:DATA_DIR="data-dev"; $env:WORKER_MODE="embedded"
.\.venv\Scripts\python.exe -m uvicorn app.main:app --port 8090
```

Tests and lint:

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m ruff check app tests scripts
.\.venv\Scripts\python.exe scripts\sample_render.py out --tts edge   # renders EN+KM samples and extracts frames to inspect
```

Live regression against the running stack (all modes, providers, invalid uploads, cancel, worker restart and crash recovery; every MP4 checked with ffprobe, caption frames saved for inspection). It restarts and kills the `worker` container during the run. `--offline` skips Ollama, online voices, VoxCPM, AI images, Whisper and stock search:

```powershell
.\.venv\Scripts\python.exe scripts\regress_live.py data\regress
.\.venv\Scripts\python.exe scripts\regress_live.py data\regress --offline
```

## API (summary)

| Method & path | Purpose |
|---|---|
| `GET /api/health`, `GET /api/capabilities` | Status of FFmpeg, worker, disk; providers, voices, templates |
| `POST /api/assets` (multipart `file`, `license`, `source`, `kind`) · `GET/PATCH/DELETE /api/assets/{id}` · `/thumbnail` · `/content` | Media library (validated by signature + ffprobe/Pillow) |
| `POST /api/storyboard` | Storyboard from manual script, offline template or Ollama |
| `POST /api/tts/preview` | Voice preview (Edge TTS) |
| `POST /api/render/story` | Text/Image reel from a storyboard + options |
| `POST /api/analyze` · `POST /api/render/long` | Long-video analysis · clip rendering |
| `POST /api/batch` | Queue up to 20 story renders |
| `GET /api/jobs` · `GET/PATCH/DELETE /api/jobs/{id}` · `/cancel` · `/retry` · `/duplicate` · `/download.zip` | Job history and control |
| `GET /api/download.zip?ids=a,b` · `GET /api/calendar` · `GET /api/calendar.csv` | Batch download, content calendar |
| `POST /api/captions/parse` | Parse SRT/VTT into cues |
| `POST /api/generate` | One-click reel (topic, lang, seconds, template, visuals, music, options) |
| `POST /api/visuals/auto` · `POST /api/stock/search` · `POST /api/stock/import` · `POST /api/ai/image` | Automatic visuals job · stock search/import · AI image job (local model or ComfyUI) |
| `GET /api/presets` · `GET /api/music` · `POST /api/music/{id}` | Video templates · built-in music library (generated locally, CC0) |
| `POST /api/transcript/realign` | Replace transcript text with a corrected script, keeping speech timing |
| `POST /api/jobs` (multipart) | **Original MVP endpoint, still supported** (`mode`, `topic`, `lang`, `seconds`, `generate`, `narrate`, `images`, `video`, `music`) |

Publishing to social platforms is intentionally not included; the calendar is for local planning and CSV export.

## Media rights

Only use media you own or are licensed to use. Each library item stores its source, license and (for stock) author attribution; `metadata.json` and `CREDITS.txt` of every render list the assets and licenses used. Check each stock licence before publishing (CC BY requires credit; CC BY-SA requires share-alike).

See `PROGRESS.md` for test evidence, known limitations and next steps.
