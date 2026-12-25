# Hardware optimisation

How the studio adapts to the computer, and what was measured on this one on 2026-12-15 and 2026-12-16. Older measurements: [HARDWARE_BENCHMARK_REPORT.md](../HARDWARE_BENCHMARK_REPORT.md), [VIDEO_GENERATION_BENCHMARK.md](../VIDEO_GENERATION_BENCHMARK.md).

## Detected computer

| Part | Value | Effect |
|---|---|---|
| CPU | Intel i5-12450H, 8 cores, 12 threads | FFmpeg works on two clips at a time |
| Memory | 15.7 GB, about 2 to 3 GB free while testing | One large AI model at a time |
| GPU | NVIDIA RTX 2050, 4 GB | Profile `NVIDIA_LOW_VRAM`, chosen automatically |
| Video encoder | NVENC, test encode passed | Used for exports when the studio runs directly on Windows |
| Drive | 256 GB, about 94 to 101 GB free | Heavy jobs pause below `MIN_FREE_DISK_GB` (30 GB by default) |

## Where work runs

| Mode | When | What runs where |
|---|---|---|
| `hybrid` (this computer) | Windows has an NVIDIA GPU, Docker cannot use it | Studio, worker, Whisper, voices and video encoding in Docker on the CPU. Ollama, pictures and ComfyUI as Windows programs on the GPU |
| `docker-gpu` | Docker uses the WSL2 engine and `scripts\check-gpu.ps1` passed | Everything in Docker |
| `native-gpu` | The studio runs directly on Windows | Everything on Windows |
| `cpu` | No usable NVIDIA GPU, or `GPU_ENABLED=false` | Everything on the CPU |

`.\setup.ps1` chooses the mode itself. It rebuilds the studio image only when its source files changed. `-Cpu` keeps the containers on the CPU, `-Gpu` asks for the GPU inside Docker (ignored with a message when the engine cannot do it), `-Rebuild` forces a build.

From a container the Windows services are reached through `host.docker.internal`; they listen on 127.0.0.1 only. `OLLAMA_GPU_URL`, `IMAGEGEN_GPU_URL` and `COMFYUI_URL` are found automatically with the value `auto`. While the Windows picture service is off, `IMAGEGEN_URL` (Docker, CPU) is used.

## What happens automatically

- **Profile**: `HARDWARE_PROFILE=AUTO` picks CPU only, low, standard or high VRAM. It sets image size, batch size, precision and memory saving. You can choose another profile on the Hardware page.
- **Encoder**: a GPU encoder is used only after a real test encode succeeds. Otherwise the CPU encoder is used.
- **One heavy model at a time**: text, speech, voice, image and video models wait for each other, also across Windows and Docker (`app/heavy.py`). Local ComfyUI clips take part since 2026-12-16: a text request sent during a clip waits until the clip is finished.
- **Memory is handed over**: when another AI engine takes its turn, the previous one is asked to unload its model. Programs are never ended.
- **Models**: the Model Manager compares size and memory with this computer before anything is downloaded, and asks for confirmation.
- **Model space**: free space is read from the drive that really holds Docker's disk or the Windows Ollama models, not from C: by assumption.
- **Storage**: the dashboard warns when the drive is nearly full. New heavy jobs wait for free space instead of failing.

- **Waiting is not working**: a job waiting for the AI turn shows its place, can be cancelled, and does not use up its time limit. A holder that stops reporting is replaced.
- **After sleep**: `scripts\host-helper.ps1` sets the CPU limit of the studio's own containers again. Docker VMM can otherwise leave them frozen at 0 %.

## Measured

Voice, video, voice cleaning and speech recognition are in [PRODUCTION_ACCEPTANCE.md](PRODUCTION_ACCEPTANCE.md).

| What | Result |
|---|---|
| AI Model Manager page | 7.3 s before, 1.0 s after. On Windows, `localhost` tries IPv6 first and waits about 2 s per call; the studio now uses 127.0.0.1 for local model servers |
| Script with gemma3:4b (five scenes) | 51 s including loading the model |
| Khmer translation and subtitled video (7 s reel) | 22 to 31 s |
| One-click reel, 7 s, online voice | 39 s |
| Khmer 4:5 video, 8 s, in Docker on the CPU | 5 s |
| Encoding 20 s of 1080×1920 test video | CPU (x264 veryfast, 2 threads) 4.2 to 4.3 s; NVENC 4.0 to 5.1 s |

NVENC is **not faster** than the CPU setting in this test. Its benefit is that the CPU stays free for other work.

The tests ran while other programs and the backend test suite were using the computer, so treat the times as approximate.

## Useful settings (`.env`)

`HARDWARE_PROFILE`, `GPU_ENABLED`, `NVENC_ENABLED`, `RENDER_PARALLEL`, `FFMPEG_THREADS`, `MIN_FREE_DISK_GB`, `DISK_QUOTA_GB`, `HEAVY_WAIT`. See `.env.example`.

## Memory on this computer

- Docker showed 1.9 GB until 2026-12-12 because the Docker VMM engine starts with 2 GB and ignores `.wslconfig`. Docker Desktop is now set to 10 GB (9.8 GB visible). The limits in `compose.yaml` are maximums per container, not use.
- Measured 2026-12-16: studio 139 MB, worker 49 MB, VoxCPM2 4.8 GB while loaded in Docker (on the GPU: 3.6 GB VRAM and 2.5 GB RAM), voice cleaner up to 1.4 GB, Whisper base 0.6 GB and small 1.6 GB.
- Measured 2026-12-24: loading VoxCPM2 on the graphics card left as little as 73 MB of free memory for some seconds, because Windows counts the mapped 4.6 GB file as used. The loader now gives these pages back while it reads: at least 2.5 GB stayed free, and loading takes 16 instead of 10 s.
- **V7.1:** what runs out is Windows' virtual memory (memory plus page file), not only the 16 GB. The library reserves room for the whole 4.6 GB model file at once: free memory fell from 11.7 to 3.7 GB while loading. The loader now reads one tensor at a time: from 11.9 to 4.8 GB, and the speech is identical. Loaded and idle it keeps about 6.4 GB of it.
- Before loading, the voice program wants 8 GB free (`VOXCPM_LOAD_FREE_GB`), to load again in the same program 4.5 GB (`VOXCPM_AGAIN_FREE_GB`) and before each line 1.5 GB. Otherwise it answers 503 and frees itself. The worker then unloads the other AI programs, waits up to 10 minutes and tries again. If there is still no room, the job stops and keeps its finished parts, instead of losing line after line. If the program has ended, the Windows helper is asked to start it. A line that has no voice for another reason is reported, never replaced by another voice.
- `/health` shows the free memory. The Windows helper reports it too, and no heavy job starts below 2.5 GB. Without the helper only the voice program checks.
- Texts up to 140 letters use a smaller buffer: 3.6 instead of 4.2 GB of graphics memory, which leaves the 4 GB card room, and 5 to 14 s for a line instead of 15 to 75 s.
- After a lack of graphics memory the voice program unloads, loads again and repeats the line once. Only a second failure sends the line to the slow processor version.
- During a ComfyUI clip Windows had 1.2 GB free at the lowest point. Start VoxCPM2, the voice cleaner and other large containers only when needed.

## Storage

- Keep `MIN_FREE_DISK_GB=30`. Windows' page file on C: grew from 5 to 16 GB during one clip, and had reached 22 GB earlier the same week.
- Safe to free after asking the owner: the old image `tufu-reel-studio:before-redesign` (2.1 GB listed, most of it shared with the current one) and the unused build cache (about 1 to 3 GB).
- **Never delete the `oracle12c` container or run `docker system prune`.** Its database is inside the container itself (5.5 GB); its volume is empty.
- Models copied from another computer can lose their links and look incomplete. `python scripts\repair_model_links.py` shows this, `--apply --online` repairs it without downloading weights.

## Why Docker stays on its current engine

The WSL2 engine would give containers the GPU, but it starts with an empty store: about 25 GB of images to download or build again, CUDA libraries for four images on top, and the Oracle container would need an export and import. Windows already runs the GPU work, so there is no need for it now.
