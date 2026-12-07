# Realistic AI Video Engine — guide

The engine makes video from **generated motion**, shot by shot, and refuses to pass off a moving still picture as AI
video. Page: **Create → Realistic AI Video** (English / Khmer). API: `/api/realvideo/*`. Code: `app/realvideo/`.

## What it does

| Part | File | What it really does |
|---|---|---|
| Production modes and strict policy | `app/config.py`, `app/realvideo/production.py`, `app/movie.py` | `DEFAULT_MOVIE_MODE=REALISTIC_VIDEO`; with `REQUIRE_GENERATIVE_VIDEO=true` and both fallbacks `false`, realistic/animated productions never fall back to stills or a slideshow. The old AI movie job follows the same policy (`production_mode`). |
| Hardware profiles | `app/hardware.py` | AUTO, CPU_ONLY, GPU_LOW_VRAM, GPU_STANDARD, GPU_HIGH_VRAM, GPU_ADVANCED (the GPU_* names are aliases of the existing NVIDIA_* profiles; GPU_ADVANCED is new, for 24 GB and more). |
| Model catalogue | `app/realvideo/catalog.py` | 11 candidate models with licence, VRAM and native size **as stated on their model cards** (read 2026-12-07), and a verdict per model for this PC: local / remote / usable now. Nothing is downloaded. |
| Cinematic Director | `app/realvideo/director.py` | Turns a screenplay into shots: shot type, camera, characters with position, action (walking, sitting, fighting, talking…), expression, look, environment motion, light, time of day, objects, speech timing, lip-sync need, sound effects, start frame, and one video prompt per shot. |
| Motion check | `app/realvideo/motionqc.py` | Feature tracking (OpenCV) between frames 0.25 s apart: `generative_motion` (accepted), `layered_motion` (parallax / one rigid object — rejected), `camera_only` (zoom/pan/rotation over a still — rejected), `static`, `corrupt`. About a second per clip on the CPU. |
| Subject check | `app/realvideo/subjectqc.py` | OpenCV HOG person detector (local, no download) on ~20 frames. A full-body action shot of a person (walking, running, fighting, dancing; realistic/3D style; not a close-up) is rejected when **no** person is found in any frame — live Test 3 showed water and splashes passing the motion check without the runner. Weak detector, so it only catches a missing person, never proves the right one acts naturally. `VIDEO_SUBJECT_CHECK=true`. |
| Production job | `app/realvideo/production.py` (`real_video`) | Per shot: start picture (approved storyboard frame, or the last frame of the previous accepted shot for continuity), generate through the existing AI video providers (quotas, cache and free-only policy apply), motion check, up to `VIDEO_REPAIR_ATTEMPTS` (3) tries with a new seed and stronger motion wording, then **owner review**. Every attempt is kept. |
| Owner hold | worker | No permitted provider → the job is **held** (status queued, "owner decision needed") with the reason and options; nothing is generated, nothing replaced. Used-up free quota → paused until it resets. |
| Cutting | `production.py`, `moviestudio/scenerender.py`, `moviestudio/assembly.py` | Prompt productions: accepted shots joined, scaled to 720×1280 (preview) or 1080×1920 (final), an ambience bed added. Movie productions: per scene the shots are joined, then the normal scene render adds voices and burned-in Khmer captions; **Finish the movie** with `source: "real"` adds titles, credits, music, ambience and subtitle tracks. |

## Honest labels

- Every cut says which models made it and whether it was **upscaled** ("upscaled from 832x480 to 720x1280; not
  generated natively at this size").
- **No lip sync**: shots with dialogue are labelled "lip sync not applied". Mouths may move (prompt) but are not
  synchronised to the voice. MuseTalk (4 GB GPU) is the candidate; it is not installed.
- The motion check proves that something other than the camera moves. It does **not** judge natural motion,
  faces, hands or identity: look at every shot. An owner-accepted shot that failed the check is marked
  "accepted by you" with its verdict.
- Character consistency comes from the same look words in every prompt and from continuing each shot from the
  previous last frame. It is **not verified** automatically.

## Settings (`.env`)

| Setting | Default | Meaning |
|---|---|---|
| `DEFAULT_MOVIE_MODE` | `REALISTIC_VIDEO` | REALISTIC_VIDEO, ANIMATED_VIDEO, HYBRID_VIDEO or IMAGE_MOTION |
| `REQUIRE_GENERATIVE_VIDEO` | `true` | realistic / animated modes must be generated motion |
| `ALLOW_STATIC_IMAGE_FALLBACK` | `false` | `true` lets realistic mode use stills (labelled) |
| `ALLOW_SLIDESHOW_FALLBACK` | `false` | `true` lets realistic mode fall back to a slideshow (labelled) |
| `VIDEO_REPAIR_ATTEMPTS` | `3` | tries per shot before owner review (0–10) |
| `VIDEO_SUBJECT_CHECK` | `true` | reject full-body action shots in which no person is detected |
| `HARDWARE_PROFILE` | `AUTO` | see above |
| `FREE_ONLY` | `true` | only free providers |

## How to use

1. **Prompt:** write what happens (English works best), length and seconds per shot, then *Create and start*.
2. **Movie:** choose a movie project and storyboard version, *Show the director's plan*, then *Create and start*.
   The first shot of each scene starts from its storyboard picture only if that picture is approved.
3. Watch the shot table: each attempt shows its motion-check verdict and a ▶ link. Shots that failed all tries wait
   for you: *Accept anyway*, *Try again* (new attempts) or *Skip*. Any change removes the old cut.
4. When a production is **on hold**, read the reason and options; after fixing the cause press *Resume (check again)*.
5. Movie productions: open the movie in the Movie Studio and finish it with the AI video scenes.

## What this PC can do (2026-12-07)

CPU only (Intel i5-13500H, no NVIDIA GPU, Docker VM 7.8 GB RAM). **No video model can run locally.** Real video
comes only from the free Hugging Face ZeroGPU Spaces (LTX-Video text/image-to-video, Wan 2.2 image-to-video):
5 GPU-minutes per 24 hours with a free account token, so a few 5-second clips per day. A 3-minute movie needs about
66 shots — weeks of free quota. See VIDEO_MODEL_COMPATIBILITY.md and VIDEO_GENERATION_BENCHMARK.md.

**Exact hardware blocker:** no NVIDIA GPU and no local ComfyUI video server. The smallest text-to-video model whose
card states a 4 GB-class figure is CogVideoX-2B (720×480, 8 fps, 6 s; "not tested on devices other than A100/H100").
Benchmarks on the new NVIDIA PC (Phase B) decide what runs locally.
