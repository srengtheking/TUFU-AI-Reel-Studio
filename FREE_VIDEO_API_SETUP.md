# Free AI video: setup

The studio generates real AI video only through free providers you switch on. Nothing paid runs: `FREE_ONLY=true`
allows only permanent free tiers (no trials, no promotional credits, no card), and `DAILY_AI_BUDGET_USD=0`. No video
model is installed on this PC. Details, sources and test status: PROVIDERS.md.

## 1. Hugging Face Spaces (easiest; works from Cambodia without an account)
1. **AI Providers** page → *Hugging Face Spaces* → switch on **Allow Hugging Face Spaces**. This sends your prompts and
   images to huggingface.co.
2. Optional: create a free account and a **read** token at https://huggingface.co/settings/tokens and save it as
   `HF_TOKEN`. That raises the ZeroGPU quota from 2 to 5 GPU minutes per day. No card is needed; never buy PRO for this.
3. Models:
   - `ltx-fast` (LTX-Video distilled): text- and image-to-video, about 15–30 s per 2 s clip.
   - `wan22-fast` (Wan 2.2 14B): image-to-video only.
4. The page shows the free quota used, what is left, and when it resets. When it is used up the studio skips the
   provider and pauses jobs that need it. Use *Reset local counter* only if the real quota has reset.

## 2. Your own ComfyUI server (a PC or LAN machine with an NVIDIA GPU)
1. Install ComfyUI there. Put the model files in its `models/` folders:
   - **Wan 2.2 TI2V 5B**: `diffusion_models/wan2.2_ti2v_5B_fp16.safetensors`,
     `text_encoders/umt5_xxl_fp8_e4m3fn_scaled.safetensors`, `vae/wan2.2_vae.safetensors`;
   - **LTX-Video 2B**: `checkpoints/ltx-video-2b-v0.9.5.safetensors`, `text_encoders/t5xxl_fp16.safetensors`.

   Download links are on https://comfyanonymous.github.io/ComfyUI_examples/wan22/ and `/ltxv/`.
2. Start ComfyUI listening on your LAN, for example `--listen 0.0.0.0`. Expose it only inside your own network.
3. `.env` (then restart):
   - `COMFYUI_URL=http://<that-machine>:8188`
   - `COMFYUI_VIDEO_COST=free` (your own hardware)
4. **Test connection** reports for each template either "ready" or the node or model file that is missing.

   A custom API-format workflow still works through `COMFYUI_VIDEO_WORKFLOW`. Placeholders:
   `{{prompt}} {{negative}} {{seed}} {{width}} {{height}} {{seconds}} {{frames}} {{image}}`.

## 3. Kaggle notebooks (experimental)
1. On kaggle.com: create an account. GPU notebooks may require phone verification; whether Cambodian numbers are
   accepted is **not verified**. Then go to *Settings → API → Create New Token*.
2. Save `KAGGLE_API_TOKEN` and `KAGGLE_USERNAME` on the AI Providers page.
3. In `.env`, set `KAGGLE_WEEKLY_GPU_H` to the weekly GPU hours your Kaggle account shows (0 keeps it off). Restart.
4. Each clip pushes a **private** notebook that installs diffusers and downloads LTX-Video inside Kaggle. That is slow
   (several minutes) and counts against your weekly hours.

## 4. Google Colab (manual)
1. AI Providers page → *Google Colab* → enter a prompt → **Download notebook (.ipynb)**.
2. In https://colab.research.google.com: *File → Upload notebook*, then *Runtime → Change runtime type → T4 GPU*
   (if the free tier offers one), then *Run all*.
3. Download `video.mp4` and upload it in the **Media library**. Set the source "Google Colab (LTX-Video)" and the
   licence from the model card.

   Colab's free tier is for interactive use. The studio does not automate it.

## When no free provider is available
Text/Image to Video show why (missing key, FREE_ONLY, limit reached, provider disabled). You can choose an explicit
fallback per request: *Animated still image* (pan/zoom) or *Licensed stock footage*. Both are labelled
"NOT AI-generated video" in the result and in the reel metadata.

## Settings
| Variable | Default | Meaning |
|---|---|---|
| `FREE_ONLY` | `true` | Only permanent free tiers (trials and promotional credits blocked) |
| `VIDEO_GENERATION_ENABLED` | `true` | Master switch |
| `VIDEO_PROVIDER` | `auto` | Preferred provider in auto mode |
| `DAILY_AI_BUDGET_USD` | `0` | Paid spend cap per day (FREE_ONLY=false only) |
| `VIDEO_DAILY_LIMIT` | `20` | Requests per provider per day |
| `COMFYUI_VIDEO_WORKFLOW`, `COMFYUI_VIDEO_COST` | empty, `unknown` | External ComfyUI video (templates need only `COMFYUI_URL`) |
| `HF_SPACES_ENABLED`, `HF_TOKEN`, `HF_DAILY_GPU_S` | off, empty, 0 | Hugging Face Spaces opt-in, free token, quota override |
| `KAGGLE_WEEKLY_GPU_H`, `KAGGLE_API_TOKEN`, `KAGGLE_USERNAME` | 0, empty, empty | Kaggle notebooks (0 h = off) |
