# AI model compatibility on this PC (2026-12-12)

PC: i5-12450H, 15.7 GB RAM, RTX 2050 4 GB (cc 8.6), Docker VMM engine (no GPU in containers). "Verified" means a real
run on this PC on the date given; everything else is labelled honestly. Sizes are measured on disk.

| Model | Used by | Where / size | Runs on | Status | Notes |
|---|---|---|---|---|---|
| qwen2.5:3b (Ollama) | English/default text AI (fallback after Gemini if a key is saved) | Docker volume `tufu-reel-studio_ollama`, 1.9 GB | Docker CPU | **CPU verified 2026-12-12**: 13.9 tok/s EN, 13.3 tok/s KM | Weak Khmer (2026-12-04 benchmark) |
| gemma3:4b (Ollama) | Khmer writing (`OLLAMA_MODEL_KM`) | native Ollama for Windows, 3.35 GB | Windows GPU+CPU | **Hybrid verified 2026-12-12**: 1.49 GB VRAM, ~11 tok/s; CPU-only 8.5 tok/s; reached from Docker via `OLLAMA_GPU_URL` | Gemma terms of use; occasional stray non-Khmer characters (proofreader flags them) |
| LCM Dreamshaper v7 | AI Poster Studio, character/storyboard images | `data\models\LCM_Dreamshaper_v7`, 4.0 GB (unet 3.3 GB) | Windows GPU (native image service, fp16) | Compatible, CUDA runtime verified 2026-12-12; generation not re-timed this session (see HARDWARE_BENCHMARK_REPORT.md) | 512-px class native size, export upscaled |
| Wan 2.1 T2V 1.3B (ComfyUI) | AI video (genuine motion) | `..\tufu-local-ai\ComfyUI_windows_portable\ComfyUI\models`, 9.2 GB | Windows GPU (ComfyUI, model unload after each clip) | Verified 2026-12-11 (VIDEO_GENERATION_BENCHMARK.md); not re-run today | Apache-2.0; short low-res clips on 4 GB |
| VoxCPM2 | voice cloning / TTS | `data\models\VoxCPM2`, 4.7 GB | Docker CPU (`VOXCPM_LOWMEM=int8-lm`) | CPU path as documented in VOXCPM_VOICE_CLONE_TEST_REPORT.md; GPU not possible in Docker VMM | Does not fit 4 GB VRAM fully; untested natively on GPU |
| whisper-small-khmer-v2 (CT2) | Khmer transcription | `data\models\whisper-small-khmer-v2-ct2`, 240 MB | Docker CPU int8 | Compatible (earlier reports); not re-run today | |
| faster-whisper base / small | English transcription | `data\models\models--Systran--faster-whisper-*`, 5 MB each | – | **Incomplete download** (no `model.bin`) | Re-download needs approval |
| HTDemucs, DeepFilterNet, Silero VAD, SpeechBrain ECAPA + emotion, wav2vec2-base | Voice Cleaner, emotion/style | HF cache + blobs, ~1.1 GB | Docker CPU (voiceclean service) | Compatible (AI_VOICE_CLEANER_GUIDE.md); not re-run today | |
| Piper en_US-lessac-medium | offline English TTS | `data\models\piper`, 61 MB | CPU | Compatible | No offline Khmer voice verified |

No duplicate model copies were found (the HF cache holds only small metadata stubs for LCM and VoxCPM2).
Not installed and **not downloaded** (needs approval and real evidence): Wan 2.2, LTX-2 or any 5B+ video model; none is
claimed to run on 4 GB VRAM.

## Selection rules in the app
- English text: `OLLAMA_MODEL` on the main Ollama (Gemini first only if a key is saved and TEXT_PROVIDER allows).
- Khmer text: `OLLAMA_MODEL_KM` on the main Ollama if installed there, else on the GPU Ollama if it has it, else
  `OLLAMA_MODEL` (shown on the Hardware page as "Khmer writing uses … on the GPU Ollama").
- Images/video: the native GPU services when configured and running; otherwise the page says they are unavailable;
  a slideshow is never presented as AI video.
