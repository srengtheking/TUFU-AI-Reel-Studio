# AI providers — what is supported, what it costs, what was verified

Checked against the providers' official documentation on **2026-12-06**. Prices and free tiers change; the studio
re-checks nothing automatically, so treat the "cost" column as the state on that date. `FREE_ONLY=true` (default)
blocks every model that is not classed `free` or `free_trial`. Unknown pricing is treated as paid.

## Generative AI video (Text-to-Video, Image-to-Video)

| Provider (adapter) | Model | Cost class | Modes | Duration | Key | Status in this studio |
|---|---|---|---|---|---|---|
| Zhipu BigModel (`cogvideox`) | `cogvideox-flash` | **free** (BigModel model page: free model) | text, image (inline base64, PNG/JPEG ≤ 5 MB) | set by the provider (not selectable) | `BIGMODEL_API_KEY` | Implemented, mock-tested. **Not live-tested** (no key available in this session) |
| Agnes AI (`agnes`) | `agnes-video-2.5-flash` | **free_trial** ($0 limited-time price, list $0.025/s) | text only (image input needs a public URL) | 4–12 s | `AGNES_API_KEY` | Implemented, mock-tested. Not live-tested |
| Agnes AI (`agnes`) | `agnes-video-2.5` | **paid** ($0.025/s 720P, $0.040/s 1080P) | text | 4–12 s | `AGNES_API_KEY` | Blocked by FREE_ONLY; with FREE_ONLY=false needs explicit approval + budget |
| ComfyUI (`comfyui`) | your workflow | `COMFYUI_VIDEO_COST` (default **unknown** = blocked) | text, image | 2–8 s | `COMFYUI_URL` + `COMFYUI_VIDEO_WORKFLOW` | Implemented, not tested (no server). Set `COMFYUI_VIDEO_COST=free` only for your own hardware |

Endpoints used (official):
- BigModel: `POST https://open.bigmodel.cn/api/paas/v4/videos/generations` (Bearer key) → task id;
  `GET /api/paas/v4/async-result/{id}` → `PROCESSING | SUCCESS | FAIL`, `video_result[].url`.
  Undocumented: quota, rate limits, exact free duration. The studio counts its own requests (`VIDEO_DAILY_LIMIT`).
- Agnes: `POST https://apihub.agnes-ai.com/v1/videos`; `GET https://apihub.agnes-ai.com/agnesapi?video_id=&model_name=`.
- ComfyUI: `/upload/image`, `/prompt`, `/history/{id}`, `/view`, `/queue` (delete), `/interrupt`.

Not integrated (not free as of 2026-12-06): Hugging Face Inference Providers (no free credits since
7 Oct 2026; PRO $9/month includes $2 credit), Replicate, fal.ai, Runway, Luma, Kling, Pika. Adding one means
one adapter in `app/videogen/` with `cost_class="paid"`; FREE_ONLY will keep blocking it.

### Policy enforced on every request (`app/videogen/__init__.py`)
1. `VIDEO_GENERATION_ENABLED` → provider enabled on the AI Providers page → credentials present → mode supported.
2. `free` / `free_trial` models pass. Anything else: refused under `FREE_ONLY=true`; refused when the cost
   cannot be estimated; refused without `approve_cost=true`; refused when `DAILY_AI_BUDGET_USD` (default 0) would be exceeded.
3. `VIDEO_DAILY_LIMIT` requests per provider per day (Asia/Phnom_Penh day), reserved atomically before sending.
4. Identical requests (same provider, model, prompt, settings, source image hash) are served from the cache.
5. A job interrupted after submitting resumes polling the same remote task (no second request).
6. Auto mode tries providers free → free trial; a submit error moves to the next provider and is reported.
   It never silently switches to a non-AI visual: fallbacks (`animated_image`, `stock`) run only when chosen,
   and the result is labelled "NOT AI-generated video".

Each generation stores provider, model, prompt, settings, source asset, remote task id, status, estimated and
recorded cost, licence note and the resulting media-library asset (`video_generations` table,
`GET /api/video/generations`).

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
Script: Gemini (above) or Ollama (local). Voice: Edge TTS (online, unofficial), VoxCPM2 (local, optional), uploads. Images:
Openverse, Wikimedia Commons, Pexels, Pixabay, local LCM Dreamshaper (optional), ComfyUI. Transcription:
faster-whisper (optional). See README for details.
