# Hardware benchmark report

All numbers were measured on 2026-12-07 on the **current PC**. Nothing here was measured on NVIDIA hardware: the
new PC is not available yet, so every NVIDIA row is "not tested".

## Current PC

| Item | Value (measured) |
|---|---|
| CPU | Intel Core i5-13500H; Docker sees 4 threads |
| Memory | Docker Desktop WSL2 VM: 7.8 GB total, 4.2 GB available at benchmark time |
| GPU | none visible (`nvidia-smi` not found) → profile **CPU_ONLY** (automatic) |
| NVENC | `h264_nvenc` is *listed* by FFmpeg but the real test encode fails (`Cannot load libcuda.so.1`) → libx264 used |
| Disk | 69.2 GB free of 301 GB (studio data: models 9.48 GB, projects 2.1 GB, assets 0.64 GB) |

Memory while idle with all services up (`docker stats`): Ollama 2.44 GB (gemma3:4b loaded), image service 2.17 GB,
studio 204 MB, VoxCPM 121 MB (model not loaded), worker 38 MB, Telegram 34 MB.

## Results

| Task | How measured | Result |
|---|---|---|
| H.264 encode (libx264) | `POST /api/hardware/benchmark` — 5 s test clip, 1080x1920 | 1.51 s → **3.3× real time** |
| Text AI (qwen2.5:3b, CPU) | same call with `?ollama=true` | **9.3 tokens/s**, model load 10.7 s |
| Full reel render | `scripts/bench_render.py` in the worker: 24 s reel, 6 scenes, transitions, captions, 1080x1920 | **23.0 s** wall (clips 18.1 s, final encode 12.8 s) |
| AI image, 512x896, 4 steps (LCM Dreamshaper v7, CPU) | character reference sheets job | 6 images in 433 s (**~72 s each**); single images 56–76 s |
| Khmer screenplay translation (gemma3:4b, CPU) | movie project v2, 37 lines | first pass 1054 s; re-checks 390 s and 355 s |
| Edge TTS voice preview (online) | 4 Khmer character previews | 5–30 s each (includes retries); `km-KH-SreymomNeural` was refused for a few minutes, then worked |

Notes:
- The reel render (23.0 s) is slower than the 16 s recorded in v0.4.5 because the Ollama and image services were
  loaded at the same time this time (less free memory). Not re-measured with them stopped.
- Benchmarks are stored in `data/hardware/benchmarks.jsonl` and shown on the Hardware page.

## What this means for movies on this PC

- Screenplays work but are slow (15–20 minutes for 3 minutes of Khmer story, mostly translation).
- One AI still image takes about a minute; a 3-minute movie at ~20 s per scene (9 scenes) with one image per scene
  would need ~11 minutes of image generation alone, plus character sheets.
- No AI video model (Wan 2.2, LTX-Video, etc.) runs on this PC; none was tried, and none is claimed.

## New NVIDIA PC (Phase B) — not tested

Run on the new PC after the migration: `scripts\check-gpu.ps1` (real CUDA + NVENC tests inside Docker), then
`scripts\benchmark-hardware.ps1` and fill in this table with measured values only.

| Task | RTX result |
|---|---|
| NVENC encode | not tested |
| CUDA fp16 matmul | not tested |
| AI image 512x896 | not tested |
| Ollama tokens/s (GPU) | not tested |
| Whisper (GPU) | not tested |
