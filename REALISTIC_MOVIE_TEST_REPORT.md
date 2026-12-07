# Realistic movie test report

Acceptance tests of the Realistic AI Video Engine brief, run on 2026-12-07/08 on this PC (CPU only, Docker).
Nothing below is estimated; untested items are marked as such.

| # | Test | Result |
|---|---|---|
| 1 | Fictional character walking through a forest with real motion | **Passed automatic checks; look is stylised, not photorealistic** (details below) |
| 2 | Two characters talking (dialogue, lip sync) | **Not run.** No lip-sync model is installed (MuseTalk needs a GPU and owner approval). Dialogue shots are planned and labelled "lip sync not applied". |
| 3 | Action scene (running / fighting) | **Not run** live (free quota). The director plans running/fighting shots; the model catalogue marks fighting as unreliable. |
| 4 | Environment motion (wind, water, rain) | Earlier live clips (Wan 2.2 river, LTX rain) pass the motion check as generated motion. No new run. |
| 5 | Khmer movie with realistic video | **Not run** end to end live: the 3-minute project plans 66 shots (weeks of free quota). The movie-mode pipeline (shots → scene cuts with Khmer voices and captions → titles/credits/music/subtitles) passes the automated test with a fake provider. |
| 6 | No slideshow fallback | **Passed** (automated): with no provider the job is held with reasons and options, nothing generated or replaced; a camera-only clip is rejected and repaired; the old AI movie job in strict mode forces AI video for every scene and holds instead of using stills. |

## Test 1 — forest walk (live)

- Production `6008578517614a29ac07927f5ad53551`, job `83af3acd…`, mode REALISTIC_VIDEO (strict), provider
  Hugging Face Spaces (free ZeroGPU), model LTX-Video `ltx-fast`.
- Prompt: a fictional young woman in a green raincoat with a brown backpack walks along a misty pine-forest path.
- Plan: 2 shots × 5 s. Shot 1 text-to-video; shot 2 image-to-video from shot 1's last frame (continuity).
- Both shots accepted at the first try (no repair needed): outside two layers 0.174 and 0.212 (`generative_motion`).
- Cut: 720×1280, H.264 yuv420p 30 fps, AAC (synthesised forest ambience bed), 10.2 s. Label: "upscaled from 480x832
  to 720x1280; not generated natively at this size"; "no voice, no lip sync".
- Wall time 71 s for the whole job.
- **Viewed (5 frames across both shots):** the character really walks — legs alternate, arms swing, the camera
  follows; same raincoat, backpack and shoes in both shots (continuity held here). The picture is a **stylised
  3D/CG look, not photorealistic**, and the mist asked for is barely visible. The face is never seen (back view),
  so face consistency was not tested.

## Automated tests (`tests/test_realvideo.py`, 16 tests)

Motion check on synthetic clips (still, pan, zoom, independent motion, unreadable file); director (actions per
character, only the speaker talks, lip-sync flags, location in every prompt); model verdicts by hardware; profile
aliases; strict defaults; production with a fake provider (camera-only → repair → accepted, continuity from the last
frame, upscaling label, file serving and traversal 404); repair budget → owner review → accept → cut; no provider →
held; used-up quota → paused until reset; old movie job policy per mode; status/models endpoints; movie mode end to
end (storyboard frame start, scene cuts with voices, assembly with `source: real`, honest labels).

## Not verified

Lip sync, two-character interaction, action shots, face identity across shots, Khmer realistic movie live, any
local GPU model, long-movie pause/resume over days of quota (the quota pause itself is tested).
