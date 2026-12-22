# TUFU AI Reel Studio

Local-first studio for creating short vertical videos (Reels / Shorts / TikTok) in **English and Khmer (ភាសាខ្មែរ)**.
Runs on Windows 11 with Docker Desktop (Linux containers), CPU-only by default. Manual creation uses a local Studio account. Paid APIs and cloud hosting are optional.

| Mode | What it does |
|---|---|
| **One-click reel** | Type a topic, pick English/Khmer and a duration, click **Generate reel**: script → storyboard → automatic visuals → voice → word-timed captions → music → MP4 in one job. Scenes are paced to the narration (no silent gaps; render setting **Pacing**, the editor keeps fixed scene lengths by default). Open the result in the editor to change anything. |
| **Text → Reel** | Write a script (or draft one with a local Ollama model / offline template), edit the storyboard, add voice, music, captions and branding. Visuals come from your own images/videos or local procedural templates. |
| **Image → Reel** | Animate your photos (pan / zoom), transitions between scenes, narration, captions, music. |
| **Long video → Reels** | Analyse a long video (scene changes, audio energy, optional transcript), pick highlight candidates, trim clips, reframe to 9:16 (center crop, blurred fit, or face-follow), add captions and music. Equal-length splitting is available when AI is not. |

Output: H.264 (yuv420p) MP4, AAC audio when audio exists, `+faststart`, 30 fps, 1080×1920 (final) or 720×1280 (preview); 1:1 and 16:9 presets. Every output is checked with ffprobe (size, codecs, duration) before the job is marked done. Sidecar files: `captions.srt/.vtt`, `script.txt`, `storyboard.json`, `metadata.json` (providers used, asset licenses, schedule).

![Dashboard](docs/screenshots/dashboard.png)

User guides: [English](docs/USER_GUIDE_EN.md), [ខ្មែរ](docs/USER_GUIDE_KH.md). For developers: [frontend](docs/FRONTEND_ARCHITECTURE.md), [design system](docs/UI_UX_DESIGN_SYSTEM.md), [API map](docs/API_INTEGRATION_MAP.md), [hardware](docs/HARDWARE_OPTIMIZATION.md), [progress](docs/IMPLEMENTATION_PROGRESS.md), [test report](docs/TEST_REPORT.md).

## Honest capability notes

- **Visuals.** Automatic visuals search licensed stock media per scene: **Openverse** (Creative Commons, no key; tested), **Wikimedia Commons** video clips (no key; CC0 / public domain / CC BY / CC BY-SA only; Wikimedia asks for your email or website in `WIKIMEDIA_CONTACT`; it answers without it, but limits anonymous requests), **Pexels** and **Pixabay** (free API keys you add to `.env`; not tested live here). Results must match at least half of the scene keywords (and the title, when there is one); searches broaden automatically, low-resolution clips are skipped, and long clips start a little way in. Safe search is on by default (`STOCK_SAFE_SEARCH`): provider safe-search where it exists (Pixabay, Openverse) plus a local word filter on titles, tags and Commons categories that drops sexual, slur and gore results before they reach the UI or job notes (a word list, so it can miss untagged content; review what you publish). With a free Gemini key the searches are planned for the whole script ("Angkor Wat carvings" instead of "famous architectural unity") and a vision model looks at each found picture: another real place, a screenshot or a chart is refused (`VISUAL_REVIEW=off` stops this; your own uploads are never sent). A scene without a fitting picture keeps a coloured background, and the Master Agent holds such a video for you. Unrelated results are skipped; downloads store author, licence and attribution, and every render writes `CREDITS.txt`. Without any provider, your media library and designed templates are used. Stills are animated (zoom, pan, Ken Burns) — this is not generative motion. **AI images** (optional, explicit choice "AI images"): a bundled local service (compose profile `imagegen`, diffusers on CPU, default model `SimianLuo/LCM_Dreamshaper_v7`, MIT per its model card, ~4.3 GB opt-in download, 4 steps at 512x896; measured ~46–56 s per image and ~4.4 GB RAM on a 4-vCPU laptop; a 4-scene one-click reel took ~4 min; scenes, food and rooms look good, people's faces/hands and any text in the image are often distorted), or your own **ComfyUI** server (`COMFYUI_URL`, used first when ready; tested only against a simulated server). AI images are labelled AI-generated with model and seed, and stills are only animated with zoom/pan. Labels are honest: stock, uploads and templates are never called AI-generated. Optional image-to-video generation runs through the [Realistic AI Video Engine](REALISTIC_VIDEO_ENGINE_GUIDE.md) when a compatible provider is available.
- **Voice:** Edge TTS is an *unofficial online* Microsoft service (internet required, may change or stop). English and Khmer voices were tested on 2026-12-04. Alternatives: upload your own narration audio, or no voice. **VoxCPM2** (OpenBMB, Apache-2.0) is integrated as an *optional local* engine with voice design, emotion and consented voice cloning; measured here on CPU: English is clear (Whisper transcribed it almost word for word), Khmer is understandable but some words are dropped or mispronounced (roughly Edge-level on 2 of 3 test sentences, worse on 1), and it is slow (~12× real time, ~4.7 GB RAM in low-memory mode). Edge TTS stays the default and the fallback. See "VoxCPM2 (optional local voice)" below.
- **Captions:** with Edge TTS, cues follow the voice's word boundaries (English word-level, Khmer phrase-level), with optional animations: fade, pop, slide up, karaoke, and word-level **highlight spoken word**, **typewriter** and **word pop** (one subtitle event per word; Khmer, which has no spaces, uses groups of 3 grapheme clusters, never splitting a cluster). Effects: colour grades, vignette, grain, cinema bars and a **progress bar** in the brand accent colour. With uploaded narration, timing is approximate per scene. You can type exact cues or import SRT/VTT per scene. Khmer is wrapped on grapheme-cluster boundaries (subscript consonants/vowels are never split) and rendered with libass + HarfBuzz using Noto Sans Khmer.
- **Script AI:** a free Gemini key (recommended, needed for good Khmer) or a local Ollama model (English is fine, Khmer is not). Khmer scripts come from Gemini only: they are checked by rules, a Khmer word list and a second AI model, corrected once, and held for you when faults remain. There is no silent change to the local model (`KHMER_LOCAL_FALLBACK=true` allows it). Measured: faults in 1 of 33 texts with Gemini 3.1 flash-lite, in 25 of 33 with the local `gemma3:4b`. No native reader has judged them yet, so read every Khmer script. The free key may use what you send to improve Google's products. Details: [docs/KHMER_QUALITY.md](docs/KHMER_QUALITY.md).
- **Transcription** (long mode) needs the optional `faster-whisper` build and a model you choose to download. Without it, highlight scoring uses audio energy + scene changes only. For Khmer, set `WHISPER_MODEL_KM` to a Khmer fine-tuned model in CTranslate2 format (we converted [seanghay/whisper-small-khmer-v2](https://huggingface.co/seanghay/whisper-small-khmer-v2), Apache-2.0, to int8 ≈250 MB; `scripts/convert_khmer_whisper.sh`). On clean synthetic Khmer speech it wrote Khmer script with about 18 % character errors (Whisper base: 100 %, Latin romanization); on 10 real recordings about one character in three was wrong (docs/PRODUCTION_ACCEPTANCE.md), so always review the transcript. Tested with Whisper `base` (CPU int8): English transcript matched the spoken text word for word; Khmer speech was correctly detected as Khmer but **transcribed as Latin romanization, not Khmer script** — the analysis shows a note, and you should edit the transcript (Whisper `small` was also tested and was worse: it invented English/Chinese text; `medium`/`large` are untested) before using it as captions.
- **Highlight scores** are heuristics, not predictions of views or virality.
- Single local user, no authentication. HTTP binds to `127.0.0.1` by default. For private LAN access over HTTPS, follow the [Windows setup guide](SETUP_GUIDE.md#https-on-your-local-network). Keep the studio off the public internet.

## Quick start (Docker Desktop, PowerShell)

See [Windows setup](SETUP_GUIDE.md) and [migration](MIGRATION_GUIDE.md) for prerequisites and data transfer.

```powershell
.\setup.ps1
curl.exe http://localhost:8090/api/health
```

Open <http://localhost:8090>. First build needs internet (base images, pip/npm packages).

On first use, run `docker compose exec studio python -m app.auth` on the host and enter the one-time code in Studio. Existing HTTPS installations can use their previous Studio password to verify ownership. Complete the administrator form once. See [Authentication and recovery](docs/AUTH.md) for LAN HTTPS, permissions, optional Google login and SQLite migration.

Creators can register without a key for a seven-day trial. Registration exposes the shared project library to new members. Keep Studio on a trusted network. The Super Admin issues renewable Viewer and Creator keys under **Account and security ? License keys**. See [trials, configuration and rollback](docs/AUTH.md#trials-and-licenses).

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
| `voiceclean` | Optional AI Voice Cleaner: Demucs, Silero VAD, DeepFilterNet3 (profile `voiceclean`; internal port 8120 only) |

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
- **NVIDIA GPU (Windows):** `scripts\start-local-ai.ps1 -Services voxcpm` runs the same service as a Windows program on 127.0.0.1:8100; the studio uses it by itself and falls back to the container. Measured on an RTX 2050 (4 GB): 2.5 to 3.5 s of work per second of speech, against about 19 s in the container. Setup: LOCAL_GPU_SETUP.md.
- **Intel GPU:** not used. Docker Desktop exposes no GPU device to Linux containers here (`/dev/dxg` and `/dev/dri` absent), `torch.xpu.is_available()` is false in the container, and VoxCPM documents CPU/CUDA/MPS only. Inference is CPU-only.

### AI Voice Cleaner (optional, before voice cloning)

Voices → **AI Voice Cleaner** removes background music (Demucs htdemucs) and noise (DeepFilterNet3), finds speech
(Silero VAD), trims silence, normalises loudness and builds a 16 kHz VoxCPM2 reference (rate read from the installed
model). Free local models only; the upload is never changed; clean recordings are left alone.

```powershell
docker compose --profile voiceclean up -d --build voiceclean
```

Measured on CPU (synthetic speech + CC0 music/noise): 37–77 s per 23–32 s recording, peak ≈1.9 GB RAM; background
in pauses fell from about -28 dB to -67…-120 dB. Voices are grouped with SpeechBrain ECAPA embeddings (approximate;
overlapping speech is not detected).
Without the service: FFmpeg-only cleaning, no music removal. Details: AI_VOICE_CLEANER_GUIDE.md,
VOXCPM_VOICE_CLONE_TEST_REPORT.md.

**Auto Clone (VoxCPM2)** in the same panel goes from a recording to a saved voice in one click. It cleans the recording,
picks one speaker (and asks you when several are present), detects the language and transcript (Whisper), the emotion
(SpeechBrain IEMOCAP, 4 labels, *Unknown* when uncertain) and the speaking style (rules on measured pitch, speed, pauses
and loudness). It then builds the reference, clones with VoxCPM2, checks a preview (speech, clipping, ECAPA similarity)
and saves the voice profile. Consent is always required. By default a voice keeps the emotion and style of the recording
(*Preserve*); *Detected* and *Custom* deliveries add a VoxCPM2 control text. In Movie Studio → Cast, a character can use
a saved VoxCPM2 voice; the AI Movie Director then sets each line's delivery from the scene emotion and the genre.
Emotion results on Khmer are untested, and live tests with your own recordings are pending. Details:
VOXCPM2_AUTO_CLONE_GUIDE.md, VOICE_EMOTION_STYLE_TEST_REPORT.md.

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

## Claude Code and Codex collaboration on Windows

From the repository root, launch the Claude lead and a separate Codex activity monitor.

```powershell
./.venv/Scripts/python.exe scripts/ai_collaborate.py lead --monitor
```

Enter the requirement in the Claude session. For VS Code split terminals, use `lead` in the left PowerShell pane and `watch` in the right pane, using the same command prefix. Existing interactive agent sessions can be exited normally before starting these commands. The right pane follows the bridge's task state and final reports. Codex runs as a child process when Claude delegates work.

Claude writes a short task Markdown file under `.ai-bridge/` and uses the following commands. A Codex response can include a question for the lead. Claude answers it in the follow-up task file.

```powershell
./.venv/Scripts/python.exe scripts/ai_collaborate.py run codex --task-file .ai-bridge/task.md
./.venv/Scripts/python.exe scripts/ai_collaborate.py run codex --task-file .ai-bridge/task.md --files app/example.py
./.venv/Scripts/python.exe scripts/ai_collaborate.py run claude --task-file .ai-bridge/review.md
./.venv/Scripts/python.exe scripts/ai_collaborate.py status
```

Analysis defaults to read-only. Implementation requires exact relative paths and clean target files. Claude must leave delegated files alone until the run returns, inspect the diff, and run its own checks. The existing wrapper audits changes after execution. Its allow-list is a task instruction and an audit check within Codex's workspace sandbox. It cannot prevent an editor or another interactive agent from writing to a delegated file.

Use `--correct ID` with the same file list for up to two corrections. A content hash check rejects the correction if a delegated file has changed since Codex finished. Use `cancel ID` to request cancellation and `recover` to reconcile interrupted work after its process exits. After checking the recorded error or account usage limit, use `run codex --retry ID` to retry a read-only run. Inspect any partial implementation diff before resuming a write task.

Task history and reports live in the Git-ignored `.ai-bridge/` and `.codex-runs/` folders. Each CLI uses its existing sign-in and approval settings. Keep credentials and private media out of task prompts and review diffs. A CLI can claim it ran tests even in a text-only review, so treat the independently executed commands as the test evidence.

## API (summary)

Studio protects project, media and settings endpoints with session cookies. See [authentication](docs/AUTH.md) for login and origin requirements. Anonymous health probes only report readiness.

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

Social publishing is optional and goes through the platforms' official APIs only (**Auto Publisher**: YouTube, Facebook Pages, TikTok). Accounts are connected with OAuth from the app; nothing is posted until you approve each post (`REQUIRE_PUBLISH_APPROVAL=true`, `AUTO_PUBLISH_ENABLED=false` by default). YouTube uploads were live-tested (private); Facebook and TikTok are implemented but not live-tested. Setup: [SOCIAL_MEDIA_SETUP.md](SOCIAL_MEDIA_SETUP.md). The content calendar also works without any account, for local planning and CSV export. Routes: `/api/publish/*`.

## Media rights

Only use media you own or are licensed to use. Each library item stores its source, license and (for stock) author attribution; `metadata.json` and `CREDITS.txt` of every render list the assets and licenses used. Check each stock licence before publishing (CC BY requires credit; CC BY-SA requires share-alike). **Assistant → Rights & monetization** checks this for you per video: commercial use and credit for every asset, music licence, a required rights confirmation for reels cut from imported footage (publishing is blocked until you confirm), reused-content risk, near-duplicates of your other videos and AI-disclosure items. It is a checklist, not legal advice or a monetization guarantee; translating, cropping or subtitling someone else's video does not make it original.

See `PROGRESS.md` for test evidence, known limitations and next steps.

## Long Video to Reels from a link

**Long Video to Shorts → Automatic reels**: paste a link (direct MP4/MOV/WEBM, a Google Drive file shared as "Anyone with the link", or a single YouTube/Facebook/TikTok/Vimeo video), upload a file, pick one from the media library, or paste a batch of links. **Validate link** shows the title, thumbnail, duration and platform without downloading. You must confirm you own the video or have permission. **Generate reels** then runs these steps:

1. Import the video.
2. Transcribe it (Whisper / Khmer Whisper).
3. Find highlights.
4. Render up to 10 clips of 30–60 s (9:16, 1080×1920, face tracking, captions).
5. Write titles and hashtags.

Clips can be previewed and downloaded (MP4/SRT/ZIP), or scheduled to the 07:00/12:00/19:00 Asia/Phnom_Penh slots. Scheduled posts wait for your approval.

Private, login-only, paid, live and DRM-protected videos are refused; upload your authorized copy instead. Links to local or private networks are blocked. Platform downloads (yt-dlp) are not live-tested; direct links, Khmer audio and 30-minute sources are. Details, limits and the API: [URL_IMPORT.md](URL_IMPORT.md).

## AI Social Media Assistant

### Saved movie dubbing projects

Video Translator and Anime share a [movie project manager](docs/ANIME_KHMER_DUBBING.md#saved-projects). Choose a library video, name the project and save it. Save again after changing the story, character registry, voice assignment or timeline. Reopen the saved revision from either editor for Khmer projects. **Scenes, dialogue and voices** shows the state of every scene, drafts story notes and missing Khmer lines, and prepares voice takes. A failed line does not stop the film. Changes in a browser draft are local until saved. Review the detected voices and word boundaries yourself before exporting.

### English to Khmer in Video Translator

Choose an installed Whisper model (default `small`) or import subtitles. The Translator requests word timings for uploads and splits at punctuation, approximately six seconds or 80 characters. Set `TRANSLATION_MODEL` in the worker and API environment or select a model in the editor. The default is `gemini-3.8-flash`. Select `gemini-3.1-flash-lite` if needed. Check model access and quota before use. Each request covers up to 20 rows and includes only nearby lines (12 before, 6 after) and the last four Khmer lines. Allow for additional Khmer quality checks. Review the lines before rendering.

Enable **Remove original on-screen text** and drag over the text. The same rectangle applies throughout the video. Use a solid box to fully cover text inside it. Blur can leave some letters readable. Check moving text across the clip. Burned subtitles are drawn last. For native Windows, point `FONTS_DIR` to a directory containing Noto Sans Khmer font files if libass substitutes another font. SRT and VTT remain separate downloads.

With dubbing enabled, select a consented voice preset and optionally separate the background and adjust its level. Short lines keep their natural speed and receive silence. Longer lines can use up to 1.25× speed and the gap before the next line. If this is insufficient, Gemini can receive the Khmer line and its source for up to two shortening attempts. Check automated edits before publishing. A line still marked **Too long** blocks export. Edit the line or its timing and run the timing check again. With burned subtitles, optional slowdown can extend the final segment by up to 10% when that resolves the overrun. Earlier starts and SRT/VTT times stay fixed.

Editing a line and leaving the text box starts a fit job when a video and voice are available. **Re-fit** runs it again. The editor shows measured speech duration before tempo adjustment. Render again to update the exported video. The local `data/cache/translator` directory stores speech and rate estimates per account and voice. Later drafts use the selected voice’s measured characters per second as a length guide.

**AI Assistant** (page + a chat button on every page) works on finished reels: verified technical review and an estimated 0–100 quality score (not a view prediction), titles/descriptions/hashtags per platform in 10 languages, hook analysis with a new trimmed/overlaid revision, cover frames with Khmer/English text, simulated Facebook/TikTok/YouTube previews, and "Save for my approval" into Auto Publisher. **AI Video Translator** makes a new version with translated subtitles and an Edge TTS dub. **Organic Boost** uses official analytics only (missing metrics stay missing) and plans content; **Paid Promotion** is off by default (`PAID_BOOST_ENABLED=false`) and only prepares plans you approve and create yourself in the official ads tools — the app never spends money. Text AI: local Ollama (or your Gemini key if saved); transcripts are passed as quoted data, never as instructions. Routes: `/api/assistant/*` (see `app/api_assistant.py`). Guide: USER_GUIDE.md → *AI Assistant*.

## Creator business tools

All free, local-first and approval-based; nothing here guarantees views, followers or income.

- **Weekly report** (Analytics): official metrics are refreshed automatically (every 12 h) and a Monday report compares the week with the previous one, with bilingual recommendations and Markdown export. Missing metrics stay missing.
- **Trend Finder** (Grow): YouTube trending by region and keyword search through the official YouTube Data API (your free API key or the connected account), with a daily quota budget (`TRENDS_DAILY_UNITS`) and cache; Khmer-aware keywords and original reel ideas. It never copies trending titles.
- **Content research** (Grow): free Wikipedia/Wikimedia data (no key; set `WIKIMEDIA_CONTACT`): what people read yesterday in Khmer and English, keyword interest over the last 7 vs previous 7 days, related topics, public-channel analysis (official API, 3 quota units), content gaps, your audience from your own metrics, and a fact check that quotes the Wikipedia sentence for every statement (word matching without a Gemini key). Every result keeps its sources, URLs, retrieval time and evidence; a figure that could not be fetched is shown as unavailable, not zero. The fact check means "found in the source", not "proven".
- **Content planner** (Grow): daily/weekly plans (default 3 a day at 07:00, 12:00, 19:00) with topic, audience, language, hook, script, storyboard, duration, visuals, platforms, date and a Wikipedia source; duplicate warnings; one click turns an item into a reel (rendering only; publishing still needs approval). Without text AI, the script is built from the item's own source text, which you should rewrite in your own words.
- **Comment replies** (Assistant & publishing): reads YouTube comments (official API; needs "Allow comment access"), sorts questions/complaints/praise/spam, drafts replies; a reply is posted only when you click Post on that comment.
- **Rights & monetization** (Assistant tab): see *Media rights* above.
- **Posting kit** (Assistant → Preview & schedule): a ZIP for posting by hand — video, SRT/VTT, cover, `CREDITS.txt`, and a `post.txt` per platform with text, labels to switch on and upload steps. Refused while rights blockers exist; nothing is uploaded. Social accounts can be set to post in Khmer and/or English, and the matching accounts are suggested first.
- **Content agent** (top of Content Calendar): **Pause** (no new scheduled videos), **Emergency stop** (cancels scheduled renders, no upload starts or retries, uploads in progress asked to stop; nothing deleted) and **Resume**. Finished scheduled videos with a generic offline template script, too little narration or a rights blocker are held for your review instead of creating posts.
- **Language check** (Assistant & publishing): caption editor for finished videos (text, timing, **Fix timing**, original-language lines for translations; the first save keeps `<name>.orig.srt`), offline Khmer/English proofreading with optional labelled AI suggestions, and a dictionary of names/words with pronunciation for the voice and wrong forms corrected in transcripts. Khmer videos need a person's check before publishing or a posting kit (`REQUIRE_KHMER_REVIEW=true`); by default the Telegram/web approval message shows the whole Khmer narration and captions and approving counts as that check (`KHMER_REVIEW_IN_APPROVAL=true`; longer texts, or a video you marked as needing changes, still need the separate check). Measured on 6 real Khmer recordings (Google FLEURS): the Khmer Whisper model got about half of the characters wrong, so check Khmer transcripts.
- **Monetization & revenue** (Grow): each program's official requirements (YouTube Partner Program and its lower tier, TikTok Creator Rewards, Facebook in-stream ads, Subscriptions, Content Monetization), each with its source link and the date it was checked, compared with numbers you copy from the platforms. Unknown numbers stay unknown, and "numbers met" still means the platform reviews you. The revenue ledger records payouts, ads, affiliate, sponsorship income and costs as **actual**, **platform-reported** or **estimate** (never added together), per currency, with filters, grouping, CSV export and CSV report import with preview.

Routes: `/api/trends/*`, `/api/research/*`, `/api/plans`, `/api/plan-items/*`, `/api/comments/*`, `/api/assistant/rights*`, `/api/money/*`, `/api/reports/weekly*`. Test evidence and what is not yet live-tested: [TEST_REPORT.md](TEST_REPORT.md) and `PROGRESS.md`.

## AI Master Agent, Payout Center, reports and backups

**Workspace → AI Master Agent** (off by default, `AGENT_ENABLED=false`) runs one stored daily workflow: analyze your
own published results → Wikipedia/Wikimedia research → plan → script → fact check → render → quality + rights check
→ titles/hashtags → posts → daily report. Tasks live in SQLite (`agent_runs`, `agent_tasks`) with atomic claims,
retries with backoff, restart recovery and one task at a time. Modes: Manual, Assisted (default; every post waits
for approval) and Autonomous (auto-approval only for accounts you tick and only if `AUTO_PUBLISH_ENABLED=true` and
`REQUIRE_PUBLISH_APPROVAL=false`; TikTok always waits). Pause, Resume and Emergency stop are shared with the content
agent. Without a text AI the agent makes no filler videos and asks for your script. Every decision is logged; in-app
notifications only. **Payout Center** links each platform's official payout settings and thresholds and records
payouts you enter (last 4 characters only; no withdrawals, no bank credentials). **Business reports** keeps the
daily reports; **Backup** makes SQLite backups in `data/backups` (newest 20 kept). Guides:
[AI_AGENT_GUIDE.md](AI_AGENT_GUIDE.md), [MONETIZATION_GUIDE.md](MONETIZATION_GUIDE.md),
[SOCIAL_ACCOUNT_SETUP.md](SOCIAL_ACCOUNT_SETUP.md). Routes: `/api/master/*`, `/api/notifications*`,
`/api/reports/daily`, `/api/payouts*`, `/api/backups`.

## Telegram bot and mandatory publishing approval

**System → Telegram Bot** connects your own bot (from @BotFather; free Bot API, long polling, no public URL or open
port) running in the `telegram` Compose service. Finished videos arrive with a preview (compressed copy only when
above Telegram's 50 MB limit), metadata, quality and copyright status and buttons to approve (all or per platform),
reject with a reason, regenerate (same, stronger hook, female/male voice, new topic), improve the text with the local
AI, edit title/description/hashtags, change cover, language, schedule or accounts, view details or cancel. Replies in
plain words map to a fixed list of actions and are confirmed before anything changes. Commands: `/dashboard`,
`/pending`, `/generate`, `/approveall`, `/schedule`, `/published`, `/analytics`, `/revenue`, `/payout` (read-only),
`/report`, `/agent`, `/pause`, `/resume`, `/stop`, `/settings`, `/help`. Daily report at 22:00 (Asia/Phnom_Penh) and
deduplicated notifications from real events.

Every post is now bound to an approval record (`app/approvals.py`): video revision + content hash + metadata revision +
account + settings + who approved. The publishing worker re-checks it right before each upload; any change, expiry,
rejection or regeneration blocks the upload and asks again. `TELEGRAM_REQUIRE_APPROVAL=true` (default) means a person
approves every post (web or Telegram); automatic approval is blocked. Pairing uses a one-time code; the token is
encrypted, masked and redacted from logs. Live-tested with the real Telegram (pairing, notification, video card,
commands); card buttons so far by automated tests only: see
[TELEGRAM_BOT_SETUP.md](TELEGRAM_BOT_SETUP.md) and [TELEGRAM_BOT_TEST_REPORT.md](TELEGRAM_BOT_TEST_REPORT.md).
Routes: `/api/telegram*`, `/api/approvals*`.

## Production autopilot: quality control, automatic repair, supervisor, trial

- **Approval channel** (`APPROVAL_CHANNEL` or System → Telegram Bot): `TELEGRAM_ONLY` (recommended), `WEB_ONLY`,
  `TELEGRAM_OR_WEB` (default when unset). With Telegram only, the web cannot approve, the publishing worker rejects any
  non-Telegram approval and no upload starts while the bot cannot reach Telegram.
- **Quality control** (`app/qc.py`): container, codecs, duration, resolution, aspect, frame rate, audio presence,
  silence, EBU R128 loudness (LUFS) and true peak, audio/video length, black/frozen frames, subtitles, Khmer font,
  title, licences, identical videos. Only passing videos get a Telegram approval card; failed ones cannot be approved.
  Details: [QUALITY_CONTROL_GUIDE.md](QUALITY_CONTROL_GUIDE.md).
- **Automatic repair** (Master Agent, max 3 per video, originals kept): re-render, loudness normalisation, audio
  fitting, re-encode, title.
- **Supervisor** (`app/supervisor.py`, every 5 min): database, worker, Telegram, Ollama, disk, memory, CPU, failed
  jobs, accounts, stuck work; bounded safe recovery; Telegram alerts. `/health` in Telegram.
- **Seven-day production trial**: counted daily scoreboard ([SEVEN_DAY_PRODUCTION_GUIDE.md](SEVEN_DAY_PRODUCTION_GUIDE.md)).
- Guides: [PRODUCTION_AUTOPILOT_GUIDE.md](PRODUCTION_AUTOPILOT_GUIDE.md), [LIVE_INTEGRATION_STATUS.md](LIVE_INTEGRATION_STATUS.md).
  Routes: `/api/qc/{job_id}`, `/api/supervisor`, `/api/supervisor/check`, `/api/trial`, `/api/trial/start|stop`.

## AI Movie Studio (in progress)

Movie projects (`#/movies`): an idea becomes a versioned screenplay (outline → chapters → scenes with narration and
dialogue) with story memory and a continuity check. Khmer screenplays are written in English first, then translated
line by line; each line is then rewritten as a Cambodian would say it and judged by a second AI model. Every line passes a quality gate (Khmer script, no loops or stray Latin words,
sane length) and failing lines stay in English with a note. A failed version can be continued from its saved chapters.
**Cast and voices**: a character library per story universe (look, fixed seed, reference sheet, Edge TTS voice with
its own pitch/speed). Reference sheets use the local AI image service when it runs; otherwise they are labelled
placeholder cards, never called AI images. A vision model compares each sheet with the description and shows what is wrong. The same description does not guarantee the same face in every shot. "Keep the character's look" in the AI Movie Director gives the local model the reference picture: clothes, hair and age stay closer, the face can still differ. Lip sync and image-to-video need models that are not installed ([what would fit this computer](docs/VIDEO_MODEL_COMPATIBILITY.md)). **Storyboard and scenes**: one frame per scene (AI image when the local
service runs), scenes rendered as animated stills with each character's voice and Khmer/English captions, cached per
scene, joined into a rough cut — not AI video. **Finish the movie** adds a title card, credits, music (built-in CC0
or your own licensed track, ducked under the voices), locally synthesised ambience, loudness normalisation and Khmer +
English subtitle files. **Check quality** measures the finished movie (streams, length, loudness, black/frozen
picture, silences, subtitles, Khmer lines, stale scenes) and makes only safe repairs. After a check that did not
fail, **Trailer, posters and reels** cuts a 15–60 s trailer (ending kept out), 9:16 and 1:1 posters and up to 3
short reels from the movie — nothing is published. Each piece can be sent for the owner's review (Telegram or web); series are not built yet —
see [AI_MOVIE_STUDIO_GUIDE.md](AI_MOVIE_STUDIO_GUIDE.md) and [NEXT_TASK.md](NEXT_TASK.md).

## Realistic AI Video Engine

Create → **Realistic AI Video**: real generated motion shot by shot (prompt or movie storyboard). Every clip passes an
objective motion check (zoom/pan over a still is rejected), up to 3 automatic repairs, then owner review. With the
default `DEFAULT_MOVIE_MODE=REALISTIC_VIDEO` nothing is silently replaced by stills or a slideshow: without a usable
provider the job is held with the reason. On this PC (no NVIDIA GPU) real video comes only from the free Hugging Face
ZeroGPU Spaces (a few 5-second clips per day); no lip sync. Guide: REALISTIC_VIDEO_ENGINE_GUIDE.md; models:
VIDEO_MODEL_COMPATIBILITY.md; results: REALISTIC_MOVIE_TEST_REPORT.md.

## AI Movie Director

AI Movie Studio → **AI Movie Director** (អ្នកដឹកនាំរឿង AI): directs a movie storyboard shot by shot — style (15),
camera, acting, dialogue delivery, lighting, sound and continuity — then generates it with the Realistic AI Video
engine (same checks, up to 3 repairs, held without a provider, never a slideshow). Edit, improve or regenerate one shot
or scene; also from Telegram (/director, /directmovie, …) with a confirmation button. The **automatic workflow**
chains generate → finished movie → QC → trailer, posters, reels → your Telegram review, stopping on any failure;
approved pieces can then be requested for publishing, and each post waits for its own publishing approval. Direction reaches the video model
as prompt text only; no lip sync. Guide: AI_MOVIE_DIRECTOR_GUIDE.md; status: DIRECTOR_ACCEPTANCE_REPORT.md.

## AI Sound Director

Movie Studio → a project → **AI Sound Director** (អ្នកដឹកនាំសំឡេង AI):
- It gives every rendered scene voice acting (VoxCPM2 saved voices get a per-line emotion, style and pause),
  synthesised sound effects, ambience and an original score.
- It mixes them on separate tracks with dialogue levelling and ducking, then checks and repairs the mix up to 3 times.
- You can edit each scene's timeline: volumes, mute/solo, move/replace/trim effects, and ask for a new take, a new
  music variation or a new effect variation.
- **Finish the movie → Sound → AI Sound Director scene mixes** uses these mixes.

Every sound is made on this PC, with no downloads. Effects are timed from the screenplay, not from the picture, and
there is no lip sync without an NVIDIA GPU. Guide: AI_SOUND_DIRECTOR_GUIDE.md; tests: CINEMATIC_AUDIO_TEST_REPORT.md.

## Khmer video tutorials

Eight screen-recorded lessons of the real studio, with Khmer narration and subtitles (soft English subtitles too).
They are made by `scripts/tutorials/` and written to `data/tutorials/`. See KHMER_VIDEO_TUTORIALS.md for the lesson
list, how to re-record, and the limitations.

## Hardware Manager, storage and moving to a new PC

- **Hardware page** (`#/hardware`, `GET /api/hardware?deep=1`): CPU, RAM, disk, NVIDIA GPU (via `nvidia-smi`), a
  real CUDA test and a real NVENC test encode, the active profile (AUTO / CPU_ONLY / NVIDIA_LOW_VRAM /
  NVIDIA_STANDARD / NVIDIA_HIGH_VRAM), loaded Ollama models, benchmarks and storage use. A GPU being listed is not
  treated as working until the tests pass; video falls back to libx264.
- **Windows host vs Docker**: `start-studio.ps1` (and `setup.ps1`) writes a read-only host snapshot
  (`scripts\check-hardware.ps1 -Snapshot` → `data\hardware\host.json`), so the page shows Windows RAM, GPUs/VRAM,
  driver/CUDA, drives and the Docker engine/VM size separately from the container's own cgroup limit. A hardware ID
  detects a new PC, RAM/GPU/driver or Docker change and discards old CUDA/NVENC results and benchmarks.
- **GPU Ollama**: `OLLAMA_GPU_URL=auto` lets the Docker app use native Ollama for Windows (GPU) for the Khmer model when
  the Docker Ollama does not have it (Docker VMM cannot pass the GPU into containers). See
  [docs/guides/HARDWARE_OPTIMIZATION_GUIDE.md](docs/guides/HARDWARE_OPTIMIZATION_GUIDE.md),
  [docs/guides/STORAGE_MANAGEMENT_GUIDE.md](docs/guides/STORAGE_MANAGEMENT_GUIDE.md),
  [docs/features/AI_MODEL_COMPATIBILITY.md](docs/features/AI_MODEL_COMPATIBILITY.md) and the measured
  [hardware report](docs/testing/NEW_COMPUTER_HARDWARE_REPORT.md) / [benchmarks](docs/testing/AI_PERFORMANCE_BENCHMARK.md).
- **Storage guard**: heavy jobs pause (not fail) when free disk is below `MIN_FREE_DISK_GB` (30 by default);
  cleanup removes only old temp/cache files, never approved movies, published content, originals or character
  references.
- **Hybrid mode**: when Docker cannot use the GPU, `setup.ps1` keeps the containers on the CPU and the studio uses the GPU services on Windows
  (Ollama, pictures, ComfyUI) while they run. Details: [docs/HARDWARE_OPTIMIZATION.md](docs/HARDWARE_OPTIMIZATION.md).
- **NVIDIA**: `compose.gpu.yaml` (opt-in, needs Docker Desktop's WSL2 engine) — see
  [NVIDIA_GPU_SETUP_GUIDE.md](NVIDIA_GPU_SETUP_GUIDE.md). GPU passthrough into containers is not tested yet (this PC
  runs the Docker VMM engine; native GPU use is verified, see LOCAL_GPU_SETUP.md); [HARDWARE_OPTIMIZATION_STATUS.md](HARDWARE_OPTIMIZATION_STATUS.md) lists what is verified.
- **Scripts** (PowerShell): `scripts\check-hardware.ps1`, `check-gpu.ps1`, `benchmark-hardware.ps1`,
  `start-studio.ps1`, `stop-studio.ps1`, `restart-studio.ps1`, `install-autostart.ps1` / `remove-autostart.ps1`
  (Task Scheduler at logon, no stored password), `export-migration.ps1` / `import-migration.ps1` (encrypted archive
  with SHA-256 checksums; the old PC is marked migrated so both machines never publish) — see
  [NEW_COMPUTER_MIGRATION_GUIDE.md](NEW_COMPUTER_MIGRATION_GUIDE.md).

## Languages

Content: Khmer (default) and English. AI Video Translator: also Vietnamese, Chinese, Japanese, Korean, French,
Spanish, Indonesian. **Thai is not supported** (refused by the API, assistant, Master Agent, planner, Telegram and
Whisper). Rules: `app/languages.py`, `GET /api/languages`, [LANGUAGE_SUPPORT_GUIDE.md](LANGUAGE_SUPPORT_GUIDE.md).
