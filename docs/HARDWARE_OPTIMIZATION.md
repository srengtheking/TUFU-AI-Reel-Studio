# Hardware optimisation

How the studio adapts to the computer, and what was measured on this one on 2026-12-15. Older measurements: [HARDWARE_BENCHMARK_REPORT.md](../HARDWARE_BENCHMARK_REPORT.md), [VIDEO_GENERATION_BENCHMARK.md](../VIDEO_GENERATION_BENCHMARK.md).

## Detected computer

| Part | Value | Effect |
|---|---|---|
| CPU | Intel i5-12450H, 8 cores, 12 threads | FFmpeg works on two clips at a time |
| Memory | 15.7 GB, about 2 to 3 GB free while testing | One large AI model at a time |
| GPU | NVIDIA RTX 2050, 4 GB | Profile `NVIDIA_LOW_VRAM`, chosen automatically |
| Video encoder | NVENC, test encode passed | Used for exports when the studio runs directly on Windows |
| Drive | 256 GB, about 94 to 101 GB free | Heavy jobs pause below `MIN_FREE_DISK_GB` (30 GB by default) |

## What happens automatically

- **Profile**: `HARDWARE_PROFILE=AUTO` picks CPU only, low, standard or high VRAM. It sets image size, batch size, precision and memory saving. You can choose another profile on the Hardware page.
- **Encoder**: a GPU encoder is used only after a real test encode succeeds. Otherwise the CPU encoder is used.
- **One heavy model at a time**: text, speech, voice, image and video models wait for each other (`app/heavy.py`).
- **Models**: the Model Manager compares size and memory with this computer before anything is downloaded, and asks for confirmation.
- **Storage**: the dashboard warns when the drive is nearly full. New heavy jobs wait for free space instead of failing.

## Measured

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
