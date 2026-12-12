# New computer hardware report (measured 2026-12-12)

Every value below was measured on this PC on 2026-12-12 by `scripts\check-hardware.ps1 -Snapshot`, `nvidia-smi`,
`docker info` and the studio's `/api/hardware`. Nothing is hardcoded in the app: the snapshot is re-taken on every
`start-studio.ps1` / `setup.ps1` run, and the app re-detects its own container view each time.

## Windows host
| Item | Measured |
|---|---|
| CPU | 12th Gen Intel Core i5-12450H, 8 cores / 12 threads |
| RAM | 15.7 GB physical; 2.1–6.5 GB free during the session (VS Code, Chrome, Docker VM running) |
| Page file | C:\pagefile.sys, 3783 MB allocated (system managed) |
| GPUs | Intel UHD Graphics (integrated) + NVIDIA GeForce RTX 2050 |
| RTX 2050 | 4096 MiB VRAM (3962 MiB free idle), driver 610.78, WDDM, compute capability 8.6, CUDA driver (UMD) 13.3, 42–45 °C idle |
| Disk | 1 × NVMe SSD Micron 2400 512 GB, split into C: (256 GB, ~112 GB free) and D: (220 GB, 81 GB free) |
| Project | D:\Sreng-personal\tools\tufu-ai-reel-studio (data in `data\`, bind-mounted into the containers) |
| OS / power | Windows 11 Pro 10.0.26200, power plan Balanced; hypervisor present (virtualization works) |
| Docker | Docker Desktop 29.10.1, Compose 5.8.1, engine **docker-vmm** (not WSL2); no WSL distro installed |

## Docker VM and containers
| Item | Before | After |
|---|---|---|
| Docker VM memory | 1.9 GB (2 009 152 kB) | 9.8 GB (`docker info`: 10 489 880 576 B) |
| Docker VM CPUs | 12 (default) | 8 |
| Swap | default | 4096 MiB |

Container limits (Compose `mem_limit`, unchanged): studio 2 GB, worker 6 GB, ollama 6 GB, voxcpm 5 GB, voiceclean 4 GB,
telegram 768 MB. The Hardware page now shows this container's own cgroup limit next to the VM total.

### Root cause of the 1.9 GB
Docker Desktop runs the **Docker VMM** engine (`"EngineTypeWindows": "docker-vmm"`). That engine ignores
`%USERPROFILE%\.wslconfig` (which already said `memory=10GB`) and uses Docker Desktop's own `MemoryMiB`/`Cpus`
resource settings, which were unset, so the VM ran at its 2 GB default. Fixed (with the owner's approval) by setting
`MemoryMiB=10240, Cpus=8, SwapMiB=4096` in `%APPDATA%\Docker\settings-store.json` (backup:
`settings-store.json.bak-20261212`) and restarting Docker Desktop. The VM grows on demand (2.7 GB in use when idle),
so the 10 GB ceiling leaves Windows its share. 10 GB of 15.7 GB was chosen because native GPU services (Ollama,
ComfyUI, image service) also need Windows RAM.

### Root cause of "No NVIDIA GPU visible"
The Docker VMM engine has no NVIDIA/WSL GPU bridge. `docker run --rm --gpus all tufu-reel-studio:local ...` fails with
`nvidia-container-cli: initialization error: load library failed: libnvidia-ml.so.1`. On Windows, Docker passes an
NVIDIA GPU into Linux containers only with the **WSL2 engine**. This is not a driver problem: Windows `nvidia-smi` and
native CUDA work (below).

Switching the engine to WSL2 is possible now (virtualization is on) but was **not done**: it is a global change, the
WSL2 engine starts with an empty image/volume store (≈25 GB of images to rebuild/re-pull plus the Ollama volume), and
another application's container (`oracle12c`) lives in the current engine. It needs the owner's decision.

## GPU verification (real tests, not nvidia-smi alone)
| Runtime | Test | Result |
|---|---|---|
| Image service venv (`..\tufu-local-ai\imagegen-venv`, PyTorch 2.9.1+cu128) | allocate fp16 4096² tensors, 20 matmuls, read result, free | **CUDA works**: RTX 2050 4.0 GiB, cc 8.6, 3.23 GiB free, finite result, 40 MiB → 8 MiB after release |
| Native Ollama for Windows | gemma3:4b generation | **GPU used**: 1.49 of 3.25 GB in VRAM (partial offload; rest on CPU) |
| Native FFmpeg 9.1 | h264_nvenc / hevc_nvenc / av1_nvenc listed; 10 s 1080x1920 encode, ffprobe-verified H.264/HEVC yuv420p + AAC | **NVENC works natively** |
| Studio/worker containers | `nvidia-smi`, `/dev/nvidia*` | not available (Docker VMM, see above); CUDA test reports "no GPU" honestly |

## Profile selected
Inside Docker the app selects **CPU_ONLY** (correct: no GPU in the container) and encodes with **libx264**. GPU work
runs on Windows: Khmer writing is routed automatically to native GPU Ollama (see AI_MODEL_COMPATIBILITY.md); image and
video generation use the native image service/ComfyUI when started with `scripts\start-local-ai.ps1`. Natively the app
would choose NVIDIA_LOW_VRAM (4 GB).

## Waiting jobs
Two `real_video` jobs (`77af32be6b45`, created 2026-12-08 00:25; `df50c8f077d8`, 2026-12-08 10:52): status queued,
message "Paused (press Resume to continue)", 0 attempts, no error. They were paused by the owner and need ComfyUI.
Left untouched (not resumed, not deleted).
