# Hardware optimization status

Updated 2026-12-07. Development PC: Intel i5-13500H, 16 GB RAM, Intel Iris Xe, **no NVIDIA GPU**. Target PC
(NEKO-FLY6, arriving next week): i5-12450H, 16 GB RAM, **RTX 2050 4 GB**, ~154 GB free disk.

Status words as in FINAL_PRODUCTION_STATUS.md. "Tested here" means on the CPU-only development PC.

| Requirement | Status | Evidence / notes |
|---|---|---|
| Hardware Manager (`app/hardware.py`): CPU, RAM, NVIDIA GPU, VRAM, driver, temperature, CUDA, Docker GPU, NVENC, disk | Implemented, tested here | `/api/hardware`; on this PC: CPU_ONLY, "nvidia-smi not found", libx264. GPU parsing tested with a recorded RTX 2050 `nvidia-smi` line (fake) |
| Profiles AUTO / CPU_ONLY / NVIDIA_LOW_VRAM / NVIDIA_STANDARD / NVIDIA_HIGH_VRAM | Implemented | AUTO: < 6 GB VRAM → LOW_VRAM; a GPU profile without a visible GPU falls back to CPU (CPU_FALLBACK_ENABLED). Choice saved from the Hardware page |
| "Detected" ≠ "works" | Implemented | CUDA counts only after a real fp16 matmul in a subprocess; NVENC only after a real test encode. Seen live here: Debian FFmpeg *lists* `h264_nvenc`, test encode fails (`Cannot load libcuda.so.1`) → libx264 kept |
| FFmpeg NVENC with software fallback | Implemented, not GPU-tested | `video_encode_args()` → `h264_nvenc -preset p5 -rc vbr -cq` when verified; still H.264 yuv420p + AAC + faststart |
| GPU Compose override | Prepared, not GPU-tested | `compose.gpu.yaml` (`docker compose … config` validated): Ollama, worker (Whisper CUDA, NVENC), imagegen (CUDA PyTorch), VoxCPM (CPU by default) |
| Low-VRAM image generation: fp16, attention slicing, VAE slicing + tiling, model/sequential CPU offload, batch 1, 512-px sizes, OOM → CPU | Implemented in `services/imagegen/server.py`, not GPU-tested | CPU path unchanged (default `IMAGEGEN_DEVICE=cpu`) |
| Whisper CUDA with CPU fallback | Implemented, not GPU-tested | CUDA load failure → CPU int8 with a log line |
| Shared heavy-AI lock (one model at a time) | Live (existing) | `app/heavy.py`; holder shown on the Hardware page |
| Model unloading | Implemented | Hardware page → Unload AI models (Ollama, image model, VoxCPM); idle unload already in the services |
| GPU memory monitoring / OOM recovery | Partial | VRAM via nvidia-smi on the dashboard; OOM fallback in the image service only |
| Resource usage history | Partial | benchmark history (`data/hardware/benchmarks.jsonl`), measured here: encode 3.3× real time, qwen2.5:3b 9.3 tok/s (HARDWARE_BENCHMARK_REPORT.md); no continuous sampling yet |
| Storage budgets, MIN_FREE_DISK_GB guard, safe cleanup | Implemented, tested here | heavy jobs **pause** (not fail) below 30 GB free and resume by themselves; cleanup only touches tmp (> 1 day) and caches (> 14 days). Here: 69.2 GB free; models 9.48 GB, projects 2.1 GB |
| Hardware dashboard | Implemented, browser-checked here | AI & system → Hardware |
| Windows scripts (start/stop/restart, autostart, check-hardware, check-gpu, benchmark) | Implemented; check-hardware, check-gpu, start refusal tested here | autostart not installed (owner decision) |
| Migration export/import (encrypted, checksums, duplicate-publishing guard) | Implemented, tested on a sample project | real-data run pending |
| Production time estimator from measured benchmarks | Partial | benchmark store + capacity from measured runs; per-scene estimates arrive with scene rendering |
| NVIDIA verification on the new PC | **Blocked (hardware not here yet)** | see NVIDIA_GPU_SETUP_GUIDE.md |

## Memory plan for 16 GB (to measure on the new PC)

Current Docker limits (compose.yaml): studio 2 GB, worker 6 GB, telegram 768 MB, ollama 6 GB, imagegen 6 GB, VoxCPM
5 GB. Only one heavy model runs at a time, so the realistic peak is worker + one model (≈ 8–10 GB in the WSL2 VM),
leaving Windows its share. Measured inside the WSL2 VM on this PC: 7.8 GB total (the `.wslconfig` limit), 3.6 GB
available while Ollama (2.0 GB model) was loaded.

## Not done / not claimed

- No NVIDIA test of any kind: driver, WSL2 GPU, Docker GPU, CUDA inference, NVENC speed, VRAM use.
- No real AI video model installed or evaluated (Wan 2.2 / LTX-2 not downloaded; lightweight alternatives to be
  measured on the RTX 2050 first, with owner approval for downloads).
- Ollama GPU offload percentage for qwen2.5:3b on 4 GB is unmeasured.
