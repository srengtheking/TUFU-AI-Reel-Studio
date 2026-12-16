# Video generation benchmark

Measured numbers only. PC: Intel i5-13500H, Docker Desktop WSL2 VM (7.8 GB RAM, 4 threads), **no NVIDIA GPU**.

## Motion check calibration (`app/realvideo/motionqc.py`, CPU)

Frames ~0.25 s apart; LK feature tracking; one similarity transform ("camera"), then a second rigid layer.
Thresholds: more than 5 % of points outside one transform = more than camera motion; more than 4.5 % still outside
two rigid layers = generated motion.

| Clip | Verdict | Outside 1 transform | Outside 2 layers | Time |
|---|---|---|---|---|
| still picture (frozen) | static | 0.000 | — | < 1 s |
| fast pan over a still | camera_only | 0.000 | — | < 1 s |
| fast zoom over a still | camera_only | 0.000 | — | < 1 s |
| Ken Burns (zoom + pan) | camera_only | 0.000 | — | < 1 s |
| 2.5D parallax still (two layers) | layered_motion (rejected) | 0.24 | 0.025 | < 1 s |
| Wan 2.2 I2V clip (river, HF Space) | generative_motion | 0.13 | 0.068 | 0.3–0.8 s |
| LTX-Video clip (rain, HF Space) | generative_motion | 0.20 | 0.133 | 0.3–0.8 s |
| LTX-Video clip (twilight, HF Space) | generative_motion | 0.23 | 0.106 | 0.3–0.8 s |
| A11 rough cut (8179 frames, animated stills) | camera_only | — | — | 14.8 s, ~16 MB peak |
| **Test 1 shot 1 (LTX, text-to-video)** | generative_motion | 0.338 | 0.174 | |
| **Test 1 shot 2 (LTX, image-to-video from shot 1's last frame)** | generative_motion | 0.456 | 0.212 | |
| **Test 1 joined cut (720×1280)** | generative_motion | — | 0.199 | |
| **Test 3 shot 1 (LTX, t2v, "man running")** | generative_motion — *but no runner visible* | 0.639 | 0.447 | |
| **Test 3 shot 2 try 1 (LTX, i2v)** | layered_motion (rejected, repaired) | 0.099 | 0.015 | |
| **Test 3 shot 2 try 2** | generative_motion — water/splashes only | 0.664 | 0.458 | |

Subject check (OpenCV HOG person detector, ~0.9 s per 5-second clip, 22 sampled frames), run offline on the
live clips: Test 1 shot 1 person in 5/22 → pass, shot 2 10/22 → pass; Test 3 shot 1 0/22 → **rejected**, shot 2
try 1 3/22 (already rejected by the motion check), try 2 0/22 → **rejected**. A synthetic scene without people: 0.

Synthetic unit-test clips (`tests/test_realvideo.py`): still → static, pan → camera_only, zoom → camera_only,
30 independently moving patches → generative_motion.

## Generation (free Hugging Face ZeroGPU Space, LTX-Video "ltx-fast")

| Run | Request | Output | Wall time |
|---|---|---|---|
| Test 1, 2026-12-08 | 2 shots × 5 s, 9:16, text-to-video then image-to-video | 2 clips 480×832, 5.1 s each, accepted at the first try | **71 s** for the whole job (both shots, motion checks, join, ambience) |
| Test 3, 2026-12-08 | 2 shots × 5 s, 9:16, running man | 3 clips (1 rejected + repaired), 480×832; subject missing on review | **94 s** |
| Test 3 re-run, 2026-12-08 | same, subject check on | 2 clips, both rejected (no person / camera only); 3rd call refused by ZeroGPU quota → paused | 83 s until pause |

Quota: ZeroGPU 5 GPU-minutes per 24 h with a free account token (the studio reserves time per call and counts it).

## Local: Wan 2.1 1.3B on the RTX 2050

Measured on 2026-12-16: [docs/PRODUCTION_ACCEPTANCE.md](docs/PRODUCTION_ACCEPTANCE.md). A 5 s shot takes 15 to 17 minutes.

## Not measured (old PC, no hardware)

Other local models (CogVideoX-2B, LTX-Video local, Wan 2.2 5B, MuseTalk). These need the NVIDIA PC
(Phase B); NVIDIA_GPU_SETUP_GUIDE.md lists the benchmark steps. A 3-minute movie (66 planned shots for project
cd31354d) was **not** attempted: at a few clips per day of free quota it would take weeks.
