# AI performance benchmark (measured 2026-12-12)

Same PC as [NEW_COMPUTER_HARDWARE_REPORT.md](NEW_COMPUTER_HARDWARE_REPORT.md). Heavy tests ran one at a time. Windows
CPU load from other apps was 9–56 % during the session, so timings vary by ±50 %; treat them as ranges.

## Video encoding (native FFmpeg 9.1, 1080x1920 30 fps testsrc2)
| Encoder | 10 s clip + AAC | Repeat 1 | Repeat 2 | Output (ffprobe) |
|---|---|---|---|---|
| libx264 veryfast crf 21 | 3.55 s, 8.95 MB | 2.02 s | 5.42 s | h264 1080x1920 yuv420p + aac |
| h264_nvenc p5 cq 23 | 5.62 s, 14.25 MB | 2.83 s | 5.48 s | h264 1080x1920 yuv420p + aac |
| hevc_nvenc p5 cq 25 | 2.44 s, 11.33 MB | – | – | hevc 1080x1920 yuv420p + aac |

Conclusion: on the RTX 2050 h264_nvenc is **not faster** than libx264 and makes larger files (same finding as the
2026-12-11 full-reel benchmark: 21.2 s NVENC vs 12.3 s libx264). The app keeps libx264; `NVENC_ENABLED=AUTO` only
switches to NVENC where this machine's own measured benchmark says it is faster.

## Text generation (Ollama, 120 tokens)
| Route | Model | English tok/s | Khmer tok/s | Load | Placement |
|---|---|---|---|---|---|
| Docker container (CPU) | qwen2.5:3b | 13.9 | 13.3 | 5.9 s | 2.02 GB RAM |
| Native Ollama, GPU auto | gemma3:4b | 11.8 / 11.0 | 10.8 | 13.4 s cold | 1.49 GB VRAM + rest RAM |
| Native Ollama, CPU only (`num_gpu: 0`) | gemma3:4b | 8.5 | – | 8.1 s cold | RAM |

Same-model comparison (gemma3:4b): GPU ≈ **+30 % generation speed** over CPU on this 4 GB card; prompt processing was
slower on the GPU path in this short test. The real gain is that the Khmer model (gemma3:4b, which wrote coherent
Khmer in the 2026-12-04 benchmark while qwen2.5:3b did not) is now usable from Docker at all: it is installed only in
native Ollama.

End-to-end through the app (worker container → `script.khmer_settings` → native GPU Ollama, JSON schema, heavy-AI
lock): Khmer title + 2 lines in 40.0 s including the cold model load; `/api/hardware/unload` then freed it.
Quality note: the output contained a few non-Khmer characters (Telugu letters, the Latin word "Khmer"); the existing
Khmer proofreading flags these for review.

## CUDA (image service runtime)
fp16 4096² matmul ×20: 1.83 TFLOPS including first-call warm-up; CPU fp32 2048² matmul: 43.7 GFLOPS (PyTorch CPU).

## Not measured this session
Image generation, VoxCPM2 voice, Whisper transcription and ComfyUI video timings were not re-run (services not
started; earlier numbers are in HARDWARE_BENCHMARK_REPORT.md and VIDEO_GENERATION_BENCHMARK.md). No before/after claim
is made for them.
