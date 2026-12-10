# AI providers — what is supported, what it costs, what was verified

Checked against the providers' official documentation on **2026-12-06**. Prices and free tiers change; the studio
re-checks nothing automatically, so treat the "cost" column as the state on that date.

**Zero-cost policy.** `FREE_ONLY=true` (default) lets through only models classed `free`: permanent free tiers that need
no card, no trial and no promotional credit. `free_trial` (trials / promotional credits), `paid` and `unknown` are refused
before any request. No provider below needs a credit card, a subscription or paid GPU rental, and none bills
automatically.

## Generative AI video (Text-to-Video, Image-to-Video)

| Provider (adapter) | Models | Cost class | Modes | Free allowance (tracked locally) | Needs | Status |
|---|---|---|---|---|---|---|
| Your ComfyUI server (`comfyui`) | **Wan 2.2 TI2V 5B** and **LTX-Video 2B 0.9.5** templates, or your own workflow | `COMFYUI_VIDEO_COST` (default **unknown** = blocked; `free` for your own hardware) | text, image | none (your GPU) | `COMFYUI_URL` (PC or LAN machine with a GPU) | Templates built from the official example workflows; tested against a mocked server only (no GPU here) |
| Hugging Face Spaces (`hfspace`) | `ltx-fast` (Space `Lightricks/ltx-video-distilled`, text+image), `wan22-fast` (Space `zerogpu-aoti/wan2-2-fp8da-aoti-faster`, image only) | free | text, image | ZeroGPU **2 min / 24 h** anonymous, **5 min** with a free account token | opt-in switch `HF_SPACES_ENABLED`; optional `HF_TOKEN` | **Live-tested 2026-12-06** (anonymous): text-to-video 480×832, 1.9 s clip in 16 s, 12 s of quota counted; with a free token: Wan 2.2 image-to-video 3 s clip in 45 s |
| Kaggle notebook (`kaggle`) | LTX-Video 2B via diffusers on a Kaggle GPU | free | text, image | weekly GPU hours **you enter** (`KAGGLE_WEEKLY_GPU_H`, 0 = off) | `KAGGLE_API_TOKEN`, `KAGGLE_USERNAME` | Experimental, tested with the CLI mocked (no Kaggle account here) |
| Google Colab (manual) | LTX-Video 2B notebook | free tier | text, image | Colab's own limits | a Google account | You run the downloaded notebook yourself; nothing is automated |

Sources and details:
- **Hugging Face ZeroGPU** (https://huggingface.co/docs/hub/spaces-zerogpu): daily GPU quota per user. Unauthenticated
  2 min, free account 5 min, PRO 40 min; it resets 24 h after the first GPU use. Calls use the official `gradio_client`
  (`Client.submit` with the `api_name` the Space publishes; endpoint names are checked with `view_api` before every
  submit). The Hub API `GET /api/spaces/{id}` checks that the Space is running first. Quota errors ("Try again in
  H:MM:SS") mark the provider as used up until that time. Prompts and images go to Hugging Face and the Space owner's
  app, so the provider is **off until you enable it**. Licences: LTX-Video uses the Lightricks open-weights licence and
  Wan 2.2 uses Apache-2.0 (per the model cards). The Space terms are not verified, so check them before commercial use.
- **Kaggle** (https://github.com/Kaggle/kaggle-cli, `docs/kernels.md`, `kernels_metadata.md`): the studio writes a private
  script notebook (`enable_gpu`, `enable_internet`). It then runs `kaggle kernels push -p DIR -t 3600`,
  `kaggle kernels status`, and `kaggle kernels output --file-pattern video\.mp4$`. The token goes only into the CLI's
  environment, with an empty temporary `KAGGLE_CONFIG_DIR`. Kaggle publishes no quota API, so the studio counts each
  run's wall-clock time against the weekly hours you enter. Kaggle may require a phone-verified account for GPU or
  internet in notebooks; whether that works from Cambodia is **not verified**. The model (~10 GB) downloads inside
  Kaggle on every run, so this is slow.
- **Colab** (https://research.google.com/colaboratory/faq.html): the free tier is for interactive use. The studio
  creates an `.ipynb` (`POST /api/video/colab-notebook`); you open it, pick a T4 GPU, run it, and upload `video.mp4` to the
  media library with source and licence. There is no remote UI, tunnel or automation.
- **Notebook code** follows the diffusers LTX-Video docs (https://huggingface.co/docs/diffusers/main/en/api/pipelines/ltx_video):
  `LTXPipeline` / `LTXImageToVideoPipeline`, `Lightricks/LTX-Video`, sizes divisible by 32, frame count 8k+1,
  `export_to_video`. It has not yet been run on Kaggle or Colab.
- **ComfyUI templates**: transcribed from the official example workflows
  (https://comfyanonymous.github.io/ComfyUI_examples/wan22/ and `/ltxv/`, JSON files read 2026-12-06):
  - Wan 2.2: `UNETLoader` (wan2.2_ti2v_5B_fp16), `CLIPLoader` (umt5_xxl_fp8_e4m3fn_scaled, type wan), `VAELoader`
    (wan2.2_vae), `ModelSamplingSD3` shift 8, `Wan22ImageToVideoLatent`, `KSampler` uni_pc/simple 30 steps cfg 5.
  - LTX: `CheckpointLoaderSimple` (ltx-video-2b-v0.9.5), `CLIPLoader` (t5xxl_fp16, type ltxv), `LTXVConditioning`,
    `EmptyLTXVLatentVideo` / `LTXVImgToVideo` + `LTXVPreprocess`, `LTXVScheduler`, `SamplerCustom`.
  - Output: `SaveWEBM`.
  - Before sending, the studio reads `/object_info` and refuses when a node or model file is missing. Inputs that a
    newer ComfyUI requires get the server's own defaults.
- Nothing large is installed on this PC: no model weights, and no GPU stack.

Endpoints used:
- ComfyUI: `/object_info`, `/upload/image`, `/prompt`, `/history/{id}`, `/view`, `/queue` (delete), `/interrupt`.
- Hugging Face: Hub `GET /api/spaces/{id}`, and the Gradio API of each Space through `gradio_client`.
- Kaggle: official CLI only.

**Removed (2026-12-06, at the user's request):** Zhipu BigModel CogVideoX-Flash and Agnes AI Video.
- CogVideoX-Flash: sign-up needs a phone number from a supported country, and Cambodia is not offered.
- Agnes: every submit returned HTTP 503 `video_queue_full`.

Not integrated, because none of them are free as of 2026-12-06:
- Hugging Face Inference Providers: no free credits since 7 Oct 2026.
- Replicate, fal.ai, Runway, Luma, Kling and Pika.
- Gemini Veo.

### Policy enforced on every request (`app/videogen/__init__.py`)
1. Each request must pass, in order:
   - `VIDEO_GENERATION_ENABLED`;
   - the provider is enabled on the AI Providers page;
   - credentials or the opt-in are present;
   - the mode is supported.
2. Only `free` models pass under `FREE_ONLY=true`. With `FREE_ONLY=false`, a paid model is still refused unless all of these hold:
   - its cost can be estimated;
   - the request carries `approve_cost=true`;
   - it fits within `DAILY_AI_BUDGET_USD` (default 0).
3. **Free quota tracking** (`app/videogen/quota.py`, `quota_state` table):
   - Each provider declares its allowance: a rolling 24 h or 7 day window of GPU seconds.
   - The studio adds up the wall-clock time of every run, which is an upper bound of the GPU time used.
   - It also records "quota used up" replies from the provider.
   - A used-up provider is skipped **before** anything is sent.
4. **Automatic fallback**: auto mode tries the permitted free providers in order:
   - your ComfyUI;
   - Hugging Face Spaces;
   - Kaggle.

   A submit error or a quota reply moves on to the next provider.
5. **Pause when everything is used up**:
   - When no permitted free provider has quota left, the request raises `QuotaPaused` with the earliest reset time.
   - The worker puts the job back in the queue with `not_before` and the message "Paused: free AI quotas are used up;
     resumes automatically about …". The attempt is not counted.
   - The worker picks the job up again after that time.
   - Movie jobs can choose to pause or to finish with cinematic stills.
6. `VIDEO_DAILY_LIMIT` requests per provider per day (Asia/Phnom_Penh day), reserved atomically before sending.
7. Identical requests (same provider, model, prompt, settings, seed, source image hash) are served from the cache.
   Movies use one seed, so a resumed movie reuses the clips it already made.
8. A job interrupted after submitting resumes polling the same remote task (ComfyUI, Kaggle). A Gradio session job
   cannot survive a restart, so it is submitted again.
9. HTTP 429/503 or "queue full" at submit is retried with backoff for up to 15 min. It never silently switches to a
   non-AI visual: fallbacks run only when chosen, and they are labelled.

Each generation stores the provider, model, prompt, settings, source asset, remote task id, status, cost, licence note
and the resulting media-library asset (`video_generations` table, `GET /api/video/generations`).

## Movie mode and cinematic fallback
`POST /api/movies` (page **AI movie**) runs these steps:
1. The premise goes to the text AI (Gemini/Ollama) or to an offline story-arc template.
2. That produces 1–6 characters with a fixed look and 3–12 scenes.
3. Each scene gets AI video from the free providers above.
4. Every remaining scene gets a still image (stock, library or template) animated with **dolly**, **pseudo-parallax**
   (2.5D: a blurred background and a soft-masked foreground move apart) or Ken Burns, labelled as not AI video.
5. Finishing: cinematic grade, letterbox, vignette, grain, film flicker, narration (Edge TTS, Piper or VoxCPM2),
   captions and music.

Character consistency, best effort:
- the same character descriptions go word-for-word into every scene prompt;
- one seed is used for the whole film;
- a character reference image is the image-to-video start frame.

Separate generations can still differ; the result report (`movie-report.json`) lists each scene's real source.

## Text AI: scripts, topics, titles, hashtags
| Provider | Cost | Notes |
|---|---|---|
| **Google Gemini API** (`GEMINI_API_KEY`, default model `gemini-3.8-flash`) | Free tier with rate limits | Google AI Studio pricing page (read 2026-12-06) lists `gemini-3.8-flash`, `gemini-3.6-flash`, `gemini-3.5-flash-lite` and `gemini-4-hydrogen` as "Free of charge" on the free tier. On the free tier Google states content is **used to improve its products** — do not send private text. Rate limits are per Google Cloud project and not published per model on the docs page. Key: https://aistudio.google.com/apikey |
| **Ollama** (local) | Free, offline | Fallback; `qwen2.5:3b` / `gemma3:4b` for Khmer. |

`TEXT_PROVIDER` (`.env` or AI Providers page): `auto` (default: Gemini when a key is saved, Ollama if Gemini fails or
no key), `gemini` (Gemini only, errors shown), `ollama` (nothing sent to Google). Every script, topic list and post
text is labelled with the provider and model that actually wrote it; a Gemini → Ollama fallback adds a note.
Implementation: `generateContent` with the key in the `x-goog-api-key` header, `responseMimeType: application/json`
+ `responseJsonSchema`; if the schema is rejected (HTTP 400) the request is repeated once with the schema in the prompt.
Status: **live-tested 2026-12-06** (English and Khmer storyboards ≈ 9–10 s each, Khmer one-click reel). *Test connection* only lists models.
Veo (Gemini API video) is paid-only (no free tier) and is not integrated.

## Other providers (unchanged)
Script: Gemini (above) or Ollama (local). Voice: Edge TTS (online, unofficial), **Piper** (local CPU, offline; piper-tts 1.9.0 GPL-3.0, voices from `rhasspy/piper-voices` v1.0.0 downloaded on request, ~60–80 MB each, licence per voice MODEL_CARD; **no Khmer voice exists** — checked voices.json 2026-12-06), VoxCPM2 (local, optional), uploads. Images:
Openverse, Wikimedia Commons, Pexels, Pixabay, local LCM Dreamshaper (optional), ComfyUI. Transcription:
faster-whisper (optional). See README for details.
