# Hardware benchmark report

Two machines. The **new PC** (2026-12-11, this section) is the one the studio runs on now; the previous PC's
numbers are kept below for comparison. Every value was measured; nothing is copied from a model card.

## New PC, hybrid mode (measured 2026-12-16)

The same work, twice each, before (image of 2026-12-15) and after the change: one 512x896 picture, then 64 tokens of text with gemma3:4b.

| | Before | After |
|---|---|---|
| Picture, calculation time | 2.7 to 16.5 s | 2.6 to 2.7 s |
| Picture, total including model load | 6.2 to 17.4 s (107 s for the very first load) | 11.5 to 13.9 s |
| Text speed | 8.4 to 20.1 tokens/s | 14.8 to 17.6 tokens/s |
| GPU memory still in use afterwards | 3.8 GB | 2.6 GB |

The change makes times steady and frees memory; it does not make this work faster overall, because the picture model loads again.

| Task | Result |
|---|---|
| AI video, Wan 2.1 1.3B, 2 s, 480x832, started from Docker | 518 s in total, peak 3842 MiB VRAM, lowest free Windows memory 1.2 GB, real motion in four inspected frames |
| Whisper base / small, CPU int8, 8.7 s of English | 1.2 s / 4.2 s, 0.6 / 1.6 GB RAM |
| Demucs, 8.7 s of speech, CPU | 8.5 s, 1.35 GB RAM |
| Emotion detection, CPU | 6.1 s including load, 1.4 GB RAM |
| Speaker similarity, CPU | 2.8 to 3.5 s including load |
| VoxCPM2, CPU int8 | load 59 s, 116 s for 2.1 s of speech, 4.8 GB RAM. Since then: about 19 s per second of speech on the CPU, 2.5 to 3.5 s on the GPU (docs/PRODUCTION_ACCEPTANCE.md) |
| Encoding 10 s of 1080x1920 on Windows, PC idle | libx264 3.6 s three times; NVENC 2.9, 3.1 and 4.1 s. No clear winner, so the automatic choice by measurement stays |

## New PC (measured 2026-12-11)

| Item | Value (measured) |
|---|---|
| Computer | MSI Thin 15 B12UCX, Windows 11 Pro 10.0.26200 |
| CPU | Intel Core i5-12450H, 8 cores / 12 threads |
| Memory | 15.7 GB (about 4–6 GB free with VS Code, Chrome and Defender running) |
| GPU | NVIDIA GeForce RTX 2050, 4 GB (4095 MiB), compute capability 8.6, driver 610.78 (CUDA 13.3); plus Intel UHD |
| Hardware profile | `NVIDIA_LOW_VRAM` (automatic, `app/hardware.py`) |
| Disk | D: 101.7 GB free of 220 GB, C: 186 GB free |
| Docker | Docker Desktop 29.10 installed, **cannot start**: virtualization is off in the firmware (`VirtualizationFirmwareEnabled = False`, WSL2 refuses to start). All tests below ran natively on Windows. |

| Task | How measured | Result |
|---|---|---|
| CUDA matrix multiply (4096², 20 runs) | PyTorch 2.14.1+cu130 (ComfyUI's bundled Python) | **fp16 9.88 TFLOPS**, bf16 13.74, fp32 3.66; 2.9 GB VRAM free with Windows' display reserve |
| H.264 encode, 10 s 1080x1920 test pattern | `hardware.benchmark_encode` (5 runs) | libx264 veryfast **7.4–8.0× real time**; h264_nvenc p5 4.1–5.5× |
| Full reel render (24 s, 6 scenes, transitions, captions, 1080x1920) | `scripts/bench_render.py --repeat 2` | **libx264 12.3 s** (clips 9.7 s, final 6.9 s); NVENC 21.1–21.3 s (final 12.0–14.5 s) |
| Text AI gemma3:4b (Ollama 0.40.21, Windows) | `hardware.benchmark_ollama` | **16.7 tokens/s**, model load 62.5 s; 14 of 35 layers on the GPU (54 % CPU / 46 % GPU). The first load crashed once in CUDA init ("shared object initialization failed"); Ollama's reload and the app's single retry recovered |
| Khmer story outline (3 scenes, JSON) | gemma3:4b through `ollama.chat_json` | 59.8 s. Rough draft quality: foreign words slipped in (Korean syllable, Indonesian and English words) and some invented Khmer words; the screenplay gate rejects such lines, and the Language check now flags them |
| AI image 512x896, 4 steps (LCM Dreamshaper v7) | native `services/imagegen` on CUDA fp16, offload none | **2.5–2.8 s per image** (model load 9.0 s); VRAM full (3946 MiB). Previous PC, CPU: ~72 s |
| AI video, Wan 2.1 T2V 1.3B | `scripts/bench_local_video.py` via ComfyUI 0.44.0 | see VIDEO_GENERATION_BENCHMARK.md |

Decision taken from these numbers: `NVENC_ENABLED=AUTO` now uses NVENC only when this machine's own encode
benchmark shows it faster; here it is slower, so renders use libx264.

## Previous PC (measured 2026-12-07)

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

## New NVIDIA PC (Phase B) — superseded

Measured on 2026-12-11 natively (Docker cannot start yet): see "New PC" at the top.

Not measured: Whisper transcription on the GPU.
