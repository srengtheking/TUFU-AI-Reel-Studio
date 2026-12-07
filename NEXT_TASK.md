# Next task

**A11 — Storyboard and scene rendering with a cache** (IMPLEMENTATION_PLAN.md).

1. Storyboard version per screenplay version: one frame per scene (shot, camera, characters present, visual prompt
   built from the scene + each character's fixed look and seed). Editable; versions kept like screenplays.
2. Scene render job (`scene_render`): visual (local AI image when available, else uploads / stock / templates —
   labelled honestly), animated still (zoom/pan — not generative motion), narration + dialogue in each character's
   voice, captions. Cache key = hash of scene text, look, voice and settings: an unchanged scene is never re-rendered.
3. Pause / resume (storage guard and heavy-AI lock already exist), single-scene regeneration, progress per scene.
4. Tests with fakes; then a live 3-minute Khmer test on project `cd31354d45df415eb0db771b7d137508` (v2; all 37 lines
   are now hand-written Khmer — ideally reviewed by a native speaker first).

Still open from A10: VoxCPM voices per character (only when its service is reachable) and an uploaded voice clip per
character. Child characters must stay age-appropriate in every generated image (rule in `characters.reference_prompt`;
reuse it for storyboard frames).

Before the move to the new PC: run `scripts\export-migration.ps1 -Destination <external drive> -IncludeModels
-IncludeOllama` on the real data (owner present: it stops the agent and the studio). On the new PC: import, then
`scripts\check-gpu.ps1` and `scripts\benchmark-hardware.ps1`, and fill in HARDWARE_BENCHMARK_REPORT.md.

Open items to keep in mind: held live video 250cac56 awaits owner review; Facebook/TikTok not connected; Edge TTS
Khmer voice Sreymom was refused for a few minutes on 2026-12-07 (worked again afterwards); the garbled-Khmer topic fix
is tested with fakes but not yet observed live.
