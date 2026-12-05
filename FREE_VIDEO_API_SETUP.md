# Free AI video: setup

The studio generates real AI video only through a provider you configure. Nothing is downloaded and nothing
paid runs by default (`FREE_ONLY=true`, `DAILY_AI_BUDGET_USD=0`).

## 1. CogVideoX-Flash (Zhipu BigModel) — free model
1. Create an account at https://open.bigmodel.cn/ (phone verification may be required) and create an API key
   in the console ("API keys").
2. In the studio open **AI Providers** → *CogVideoX-Flash* → paste the key → **Save**. (Or set
   `BIGMODEL_API_KEY=` in `.env` and restart; `.env` wins over the UI.) The key is encrypted at rest
   (`data/secret.key` or `TOKEN_ENCRYPTION_KEY`) and never shown again.
3. **Test connection** checks the key without generating anything.
4. **Text to Video** → write a prompt → **Generate video**. Typical wait: a few minutes (provider queue).

Notes: output carries the provider's watermark (`watermark_enabled=true` is sent). Image-to-video sends the
image inline (base64, recompressed to ≤ 5 MB), so no public URL is needed. Quotas and rate limits are not
published; the studio caps its own requests with `VIDEO_DAILY_LIMIT` (default 20/day/provider) and backs off on HTTP 429.

## 2. Agnes Video 2.5 Flash — $0 limited-time trial
1. Create an API key at https://agnes-ai.com/ (developer docs: wiki.agnes-ai.com).
2. AI Providers → *Agnes AI Video* → paste the key. Only the Flash model is allowed under FREE_ONLY.
3. Text-to-video only (Agnes needs a public image URL for image input). 4–12 s, 720p.
The trial price can end at any time; when Agnes starts billing, change nothing and requests may cost money —
check the price page and disable the provider if needed.

## 3. Your own ComfyUI video workflow
1. Run ComfyUI yourself with a video model (needs a suitable GPU; this PC has none).
2. Export the workflow in API format with placeholders `{{prompt}} {{negative}} {{seed}} {{width}} {{height}}
   {{seconds}} {{frames}} {{image}}`; the output node must save a video file.
3. `.env`: `COMFYUI_URL=http://host.docker.internal:8188`, `COMFYUI_VIDEO_WORKFLOW=/data/workflows/video.json`,
   `COMFYUI_VIDEO_COST=free` (only if it runs on hardware you do not pay for per use).

## When no free provider is available
Text/Image to Video show why (missing key, FREE_ONLY, limit reached, provider disabled). You can choose an explicit
fallback per request: *Animated still image* (pan/zoom) or *Licensed stock footage*. Both are labelled
"NOT AI-generated video" in the result and in the reel metadata.

## Settings
| Variable | Default | Meaning |
|---|---|---|
| `FREE_ONLY` | `true` | Only free / free-trial models |
| `VIDEO_GENERATION_ENABLED` | `true` | Master switch |
| `VIDEO_PROVIDER` | `auto` | Preferred provider in auto mode |
| `DAILY_AI_BUDGET_USD` | `0` | Paid spend cap per day (FREE_ONLY=false only) |
| `VIDEO_DAILY_LIMIT` | `20` | Requests per provider per day |
| `BIGMODEL_API_KEY`, `AGNES_API_KEY` | empty | Or save them on the AI Providers page |
| `COMFYUI_VIDEO_WORKFLOW`, `COMFYUI_VIDEO_COST` | empty, `unknown` | External ComfyUI video |
