# NVIDIA GPU setup (new PC: RTX 2050, 4 GB VRAM)

**Status (2026-12-07): prepared, not tested on NVIDIA hardware.** The development PC has no NVIDIA GPU (Intel Iris
Xe). Nothing below is verified until it is run on the new PC; record the results in HARDWARE_BENCHMARK_REPORT.md.

The CPU setup keeps working unchanged: `compose.yaml` alone never needs CUDA.

## 1. Windows side (owner)

1. Install the current NVIDIA Game Ready or Studio driver for the RTX 2050 from nvidia.com (it includes the WSL2
   CUDA driver; do **not** install a Linux NVIDIA driver inside WSL).
2. Docker Desktop → Settings → General: "Use the WSL 2 based engine" on. GPU support in Docker Desktop needs no extra
   toolkit on Windows.
3. Check:

```powershell
nvidia-smi
```

```powershell
wsl --status
```

```powershell
wsl --list --verbose
```

## 2. Check from the project

```powershell
powershell -ExecutionPolicy Bypass -File scripts\check-gpu.ps1
```

Steps it runs (read-only; it uses the studio's own image, so nothing is downloaded):

| Step | Passes when |
|---|---|
| 1. NVIDIA Windows driver | `nvidia-smi` answers |
| 2. CUDA on Windows | a real calculation on the GPU succeeds (local AI Python) |
| 3. NVENC on Windows | a 1-second 1080×1920 `h264_nvenc` test encode succeeds |
| 4. Docker engine | Docker Desktop uses the WSL2 engine, and it is running |
| 5. GPU in Docker | `docker run --gpus all … nvidia-smi` sees the GPU |
| 6. NVENC in Docker | a 1-second 1080×1920 `h264_nvenc` test encode succeeds |

On success it writes `data\hardware\gpu-verified.json`; `scripts\start-studio.ps1` then adds `compose.gpu.yaml`.

## 3. Build and start with the GPU file (downloads several GB: owner approval)

```powershell
docker compose -f compose.yaml -f compose.gpu.yaml up -d --build
```

What `compose.gpu.yaml` changes:

| Service | GPU setting |
|---|---|
| ollama | GPU passed in; `OLLAMA_MAX_LOADED_MODELS=1`, `OLLAMA_NUM_PARALLEL=1`, flash attention, q8 KV cache (qwen2.5:3b ≈ 2 GB fits 4 GB VRAM) |
| worker | GPU + video capability (NVENC); CUDA 12 cuBLAS/cuDNN wheels for faster-whisper; `GPU_WHISPER_DEVICE=cuda`, `int8_float16` |
| imagegen (profile) | CUDA PyTorch (cu128 wheels); fp16, attention + VAE slicing + VAE tiling, `IMAGEGEN_OFFLOAD=model` (or `sequential` for lowest VRAM); an out-of-memory error reloads the model on the CPU |
| voxcpm (profile) | CUDA PyTorch available, but `GPU_VOXCPM_DEVICE=cpu` by default: a ~2B-parameter model is not expected to fit next to other work in 4 GB. Test before switching. |

## 4. Verify each provider separately (detection is not proof)

| Check | How | Pass |
|---|---|---|
| CUDA in PyTorch | Hardware page → **Run CUDA test** | "CUDA (real test): works" (a real fp16 matrix multiply ran) |
| NVENC | Hardware page → encoder line | "NVIDIA NVENC (test encode passed)" |
| Ollama on GPU | `docker compose exec ollama ollama ps` while a script is written | PROCESSOR column shows GPU |
| Image model on GPU | `/health` of imagegen (`device: cuda`, VRAM free) or Hardware benchmark | image in seconds, not minutes |
| Whisper on GPU | worker log has no "falling back to CPU" line | |

Then run `scripts\benchmark-hardware.ps1` and copy the numbers into HARDWARE_BENCHMARK_REPORT.md.

## 5. Low-VRAM rules used by the NVIDIA_LOW_VRAM profile

- One heavy model at a time (the shared heavy-AI lock in `app/heavy.py`); unload with **Unload AI models**.
- Native image sizes 512×512, 512×768, 512×896, 768×512, batch 1, fp16. The final movie is still exported at
  1080×1920 by FFmpeg scaling: native AI resolution ≠ export resolution.
- Larger sizes only after a measured benchmark shows they fit.
- Real AI video (image-to-video, text-to-video) stays off until a lightweight model is measured on this GPU. Wan 2.2,
  LTX-2 and similar large models are not installed automatically and are not expected to run well on 4 GB.

## 6. Going back to CPU

Hardware page → profile **CPU_ONLY**, or start with `scripts\start-studio.ps1 -Cpu`, or delete
`data\hardware\gpu-verified.json`.
