# Free AI video: setup

The studio generates real AI video only through a provider you configure. Nothing is downloaded and nothing
paid runs by default (`FREE_ONLY=true`, `DAILY_AI_BUDGET_USD=0`).

The cloud providers CogVideoX-Flash (Zhipu BigModel) and Agnes AI Video were **removed on 2026-12-06** at the
user's request (BigModel sign-up does not offer Cambodia; Agnes answered "video queue is full" for every request).
No other free AI video API was found (see PROVIDERS.md). What is left:

## 1. Your own ComfyUI video workflow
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
| `COMFYUI_VIDEO_WORKFLOW`, `COMFYUI_VIDEO_COST` | empty, `unknown` | External ComfyUI video |
