# Realistic movie test report

Acceptance tests of the Realistic AI Video Engine brief, run on 2026-12-07/08 on this PC (CPU only, Docker).
Nothing below is estimated; untested items are marked as such.

| # | Test | Result |
|---|---|---|
| 1 | Fictional character walking through a forest with real motion | **Passed automatic checks; look is stylised, not photorealistic** (details below) |
| 2 | Two characters talking (dialogue, lip sync) | **Not run.** No lip-sync model is installed (MuseTalk needs a GPU and owner approval). Dialogue shots are planned and labelled "lip sync not applied". |
| 3 | Action scene (running) | **Failed** (1st run: runner missing, accepted by the motion check). Re-run with the subject check: both wrong clips correctly rejected; **paused by quota**, resumes 2026-12-09 ~00:07 |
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

## Test 3 — action: a man running along a riverbank (live, 2026-12-08)

- Production `112b42e86e59426aa2a48836b2651838`, job `d38a71fb…`, LTX-Video `ltx-fast` via the free HF Space, 2 shots × 5 s,
  94 s wall time.
- Shot 1 (text-to-video): `generative_motion` at the first try (outside two layers 0.447, camera shift 19.9 px).
- Shot 2 (image-to-video from shot 1's last frame): try 1 **rejected** as `layered_motion` (0.015 outside two layers),
  automatic repair with a new seed and stronger motion words → try 2 `generative_motion` (0.458). The repair loop
  worked live.
- Cut: 720×1280, H.264 30 fps, AAC ambience, 10.2 s, labelled upscaled from 480×832.
- **Viewed (10 frames): no running man.** Shot 1 is a tracking view of a riverbank and moving water; shot 2 adds
  water splashes and only a sliver of red at the frame edge in the last frames. The accepted "generated motion" is
  water, splashes and camera movement — **not character action**. Result: **failed**.
- Finding: the motion check proves generated motion, not that the requested subject is present or acting. A built-in
  OpenCV person detector (HOG, no download) found a person in 8 of 21 sampled frames of the Test 1 cut and in 0 of 21
  of this cut, so it can flag a missing subject, but it is weak (it missed most frames of a real walking figure seen
  from behind) and does not work on close-ups.
- **Fix added (2026-12-08): subject check** (`app/realvideo/subjectqc.py`, `VIDEO_SUBJECT_CHECK=true`). For full-body
  action shots of a person (walking, running, fighting, dancing; realistic or 3D style; not close-ups) a clip that
  passes the motion check is still rejected when no person is found in any of ~20 sampled frames; the repair
  prompt then asks for the person clearly visible in full body. Re-checked offline on the real clips: Test 1 shots
  pass (person in 5/22 and 10/22 frames); both Test 3 clips the motion check had accepted are now rejected (0/22).

## Test 3 re-run with the subject check (live, 2026-12-08) — paused by quota

- Production `0dda9bebdf6a47758d3bf208cf43f2f7`, job `77af32be…`, same prompt, new seeds.
- Shot 1 try 1: motion check `generative_motion` (0.067 outside two layers) but **rejected by the subject check**
  (person in 0 of 22 frames); try 2 (prompt adds "the person is clearly visible in full body…"): rejected by the
  motion check as `camera_only`.
- **Viewed both tries:** no runner in either — riverbank, water and splashes only (a red speck at the edge in try 1).
  Both rejections were **correct**; without the subject check try 1 would have been accepted as before.
- Try 3 was refused by Hugging Face ("free ZeroGPU quota… 120 s requested"): the job **paused itself** and resumes
  automatically about 2026-12-09 00:07 (it will spend tomorrow's quota on try 3 and shot 2; cancel it on the
  Realistic AI Video page to keep the quota). If try 3 fails too, the shot goes to owner review.
- Finding: LTX-Video "ltx-fast" text-to-video turns this prompt into a splash scene three times out of three
  (earlier run included). Next attempt idea: a shorter prompt without "splashing through water", or image-to-video
  from a picture that already shows the runner.

## Automated tests (`tests/test_realvideo.py`, 16 tests)

Motion check on synthetic clips (still, pan, zoom, independent motion, unreadable file); director (actions per
character, only the speaker talks, lip-sync flags, location in every prompt); model verdicts by hardware; profile
aliases; strict defaults; production with a fake provider (camera-only → repair → accepted, continuity from the last
frame, upscaling label, file serving and traversal 404); repair budget → owner review → accept → cut; no provider →
held; used-up quota → paused until reset; old movie job policy per mode; status/models endpoints; movie mode end to
end (storyboard frame start, scene cuts with voices, assembly with `source: real`, honest labels).

## Not verified

Lip sync, two-character interaction, a successful action shot (Test 3 failed), face identity across shots, Khmer realistic movie live, any
local GPU model, long-movie pause/resume over days of quota (the quota pause itself is tested).
