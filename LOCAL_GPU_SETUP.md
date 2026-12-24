# Local GPU setup on Windows (no Docker needed)

Written 2026-12-11 on the new PC (Core i5-12450H, 16 GB RAM, **GeForce RTX 2050 4 GB**, driver 610.78). Every
step below was run on that PC; measured results are in [HARDWARE_BENCHMARK_REPORT.md](HARDWARE_BENCHMARK_REPORT.md)
and [VIDEO_GENERATION_BENCHMARK.md](VIDEO_GENERATION_BENCHMARK.md).

Why native: Docker Desktop needs WSL2, and WSL2 cannot start on this PC until **virtualization is switched on in
the BIOS/UEFI** (see "Docker" below). The GPU services do not need Docker: they run as normal Windows programs that
listen on `127.0.0.1` only.

| Service | What it does | Where | Port |
|---|---|---|---|
| ComfyUI (portable, NVIDIA build) | local AI video: Wan 2.1 T2V 1.3B template | `..\tufu-local-ai\ComfyUI_windows_portable` | 127.0.0.1:8188 |
| Image service (`services\imagegen`) | AI pictures: posters, character sheets, storyboard frames (LCM Dreamshaper v7) | `..\tufu-local-ai\imagegen-venv` | 127.0.0.1:8110 |
| Voice service (`services\voxcpm`) | VoxCPM2 speech and authorised cloning, int8 language model for 4 GB cards | `..\tufu-local-ai\voxcpm-venv` | 127.0.0.1:8100 |
| Sound separation (`services\separate`) | Demucs for film dialogue, 2.2 to 2.5 s per 30 s of film instead of about 25 s in the container. Optional | `..\tufu-local-ai\voxcpm-venv` + `..\tufu-local-ai\separate-lib` | 127.0.0.1:8130 |
| Ollama for Windows | story/screenplay writing (gemma3:4b, Khmer + English) | per-user install, tray app | 127.0.0.1:11434 |

## One-time setup (owner-approved downloads, 2026-12-11)

1. **FFmpeg** (per user, not system-wide): `winget install --id Gyan.FFmpeg --scope user`
2. **Python 3.12** for the studio (the copied `.venv` pointed at the old PC's Python; onnxruntime has no Python 3.15
   wheel): `uv python install 3.12`, `uv venv .venv312 --python 3.12 --seed`,
   `uv pip install --python .venv312\Scripts\python.exe -r requirements-dev.txt`.
   (The old `.venv` is kept as `.venv-oldpc`; once VS Code no longer locks it, `.venv312` can be renamed to `.venv`.)
3. **ComfyUI portable (NVIDIA)**: extract `ComfyUI_windows_portable_nvidia.7z` (already downloaded by the owner,
   ComfyUI 0.44.0, bundled Python 3.13 + PyTorch 2.14.1 CUDA 13.0) into `..\tufu-local-ai\`:
   `tar -xf ComfyUI_windows_portable_nvidia.7z -C D:\Sreng-personal\tools\tufu-local-ai` (Windows' own tar reads 7z).
4. **Wan 2.1 T2V 1.3B** (Apache-2.0, 9.8 GB) from `Comfy-Org/Wan_2.1_ComfyUI_repackaged` into ComfyUI's `models`:
   `diffusion_models\wan2.1_t2v_1.3B_fp16.safetensors` (2.84 GB), `text_encoders\umt5_xxl_fp8_e4m3fn_scaled.safetensors`
   (6.74 GB), `vae\wan_2.1_vae.safetensors` (0.25 GB). Sizes were checked against Hugging Face after download.
5. **Image service venv** (same pins as `services\imagegen\Dockerfile`, CUDA 12.8 wheels):
   `uv venv ..\tufu-local-ai\imagegen-venv --python 3.12`, then torch/torchaudio 2.9.1 from
   `https://download.pytorch.org/whl/cu128` and `diffusers==0.43.* transformers==5.26.* accelerate==1.16.* fastapi uvicorn psutil pillow`.
   The model itself was migrated with the data (`data\models\LCM_Dreamshaper_v7`).
6. **Ollama**: `winget install --id Ollama.Ollama --scope user`, then `ollama pull gemma3:4b` (3.3 GB, Gemma terms).
7. **Voice service venv** (2026-12-16). It shares PyTorch (2.9.1, CUDA 12.8) with the image service, so nothing large is installed twice:
   `uv venv ..\tufu-local-ai\voxcpm-venv --python 3.12`, then a file `Lib\site-packages\tufu-shared.pth` in it with one line, the full path of
   `imagegen-venv\Lib\site-packages`. Install `voxcpm==2.0.3` without its dependencies (`uv pip install --no-deps`) and then the packages it
   reports as missing, among them `librosa==1.0.1`, `soundfile==0.14.0` and `cloudpickle==3.1.3`. Without `cloudpickle` normal speech works but cloning fails.
   The model is the one the container uses (`data\models\VoxCPM2`).

## Daily use

```powershell
powershell -ExecutionPolicy Bypass -File scripts\start-local-ai.ps1          # ComfyUI, image service and voice service
powershell -ExecutionPolicy Bypass -File scripts\start-local-ai.ps1 -Stop
```

Or use **System monitor → Local AI on this PC** in the studio (also on the Realistic AI Video page): Start and Stop buttons. They need
the Windows helper `scripts\host-helper.ps1`, which `start-studio.ps1` starts hidden. It also gives the studio the live GPU load, because
Docker VMM cannot see the card. It opens no port: both sides use files in `data\host`, and only start/stop of these two services is
accepted. By hand: `powershell -ExecutionPolicy Bypass -File scripts\host-helper.ps1` (`-Stop` ends it). Log: `data\logs\host-helper.log`.

Point the studio at them (environment or `.env`):

```
COMFYUI_URL=http://127.0.0.1:8188
COMFYUI_VIDEO_COST=free
IMAGEGEN_URL=http://127.0.0.1:8110
OLLAMA_URL=http://127.0.0.1:11434
OLLAMA_MODEL=gemma3:4b
```

These are for running the studio directly on Windows. In Docker nothing has to be set: ComfyUI (`COMFYUI_URL=auto`), Ollama for Windows (`OLLAMA_GPU_URL=auto`) and
the image service (`IMAGEGEN_GPU_URL=auto`, since 2026-12-16) are found through `host.docker.internal` while they run.

Only one large model fits in 4 GB of VRAM. All heavy AI tasks take turns, and each one unloads the previous engine's model (docs/HARDWARE_OPTIMIZATION.md). The studio's ComfyUI provider unloads the image service before a clip
and asks ComfyUI to free its models after each clip (`COMFYUI_VIDEO_FREE_AFTER=true`).

## Docker (Docker VMM engine, updated 2026-12-12)

Docker Desktop on this PC runs with the **Docker VMM** engine (`"EngineTypeWindows": "docker-vmm"` in
`%APPDATA%\Docker\settings-store.json`); no WSL distro is installed. Consequences, checked 2026-12-12:

- `C:\Users\SRENG\.wslconfig` is **ignored**. The VM size comes from Docker Desktop → Settings → Resources (stored as
  `MemoryMiB` / `Cpus` / `SwapMiB`). The default was 2 GB, which left Ollama/VoxCPM/worker starved; it is now set to
  10240 MiB, 8 CPUs, 4096 MiB swap (`docker info` reports 10.5 GB / 8 CPUs; the Hardware page shows 9.8 GB).
  Backup of the old file: `settings-store.json.bak-20261212`. Restart with `docker desktop stop` / `docker desktop start`.
- The RTX 2050 is **not passed into containers** (no `nvidia-smi` inside; GPU passthrough needs the WSL2 engine).
  The Docker app therefore encodes with libx264, which is expected: NVENC measured slower than libx264 on this GPU
  anyway (HARDWARE_BENCHMARK_REPORT.md). GPU AI work runs natively on Windows as described above.

## Sound separation on the graphics card (optional, prepared 2026-12-23)

The studio uses `services\separate` while it runs (`SEPARATE_GPU_URL=auto`) and the container otherwise, also after an error.
It needs four plain Python packages that are **not installed** by the studio: `demucs`, `einops`, `julius`, `tqdm` (about 2 MB) in the folder
`..\tufu-local-ai\separate-lib`. The model (161 MB) is already in `data\models\hf-cache`. The test copied the packages out of the voice cleaner container.

```powershell
.\scripts\start-local-ai.ps1 -Services separate
```

- Measured on the RTX 2050: 967 MB graphics memory at most, -35 to -68 dB difference to the parts the container made.
- It shares the card: before another engine starts, `heavy.py` asks it to free its memory. It frees itself after 120 idle seconds.
- It works only inside `data\voiceclean`, listens on this computer only and downloads nothing.
- From the studio container (`host.docker.internal`): 3.3 s per 30 s of film (12 s the first time), 24.9 s without the Windows program. The switch back to the container was tested with the program off.
