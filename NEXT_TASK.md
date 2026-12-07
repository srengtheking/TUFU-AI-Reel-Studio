# Next task

**A12 — Movie audio, subtitles, titles and credits** (IMPLEMENTATION_PLAN.md).

1. Movie audio mix on top of the A11 scene clips: music bed (user-owned or licensed tracks from the media library,
   source/licence recorded), optional SFX per scene, ducking under speech, fades between scenes, loudness
   normalisation for the whole movie (measure LUFS; the rough cut was −25.5 dB mean).
2. Khmer and English subtitles as separate SRT/VTT files (from the scene cue timings), plus burned-in captions as now;
   subtitle editor reuse where practical.
3. Title card and end credits (project title in Khmer + English, cast and voices, "made with AI images" honesty line,
   music credits). Styles from the brand settings.
4. Tests with fakes; live run on project `cd31354d45df415eb0db771b7d137508`, storyboard v4 (preview cut exists:
   `data/movies/<pid>/roughcut-sb4-preview.mp4`, 272.7 s).

Owner to do (not Claude): look at the 9 approved storyboard v4 pictures yourself (Claude approved them for the test
after viewing each one and redrawing frame 4); a native Khmer speaker should review the 37 lines; listen to the
voices. Optional: allow the ~1.2 GB image safety-checker download (until then, owner approval of every picture is
the safeguard).

Known: the 3-minute screenplay renders to 4.5 minutes in Khmer (A13: scene length check/trim). Edge TTS (unofficial,
online) dropped the connection twice during the live render; the render continued from the saved scenes each time.

Still open from A10: VoxCPM voices per character (only when its service is reachable) and an uploaded voice clip per
character.

Before the move to the new PC: run `scripts\export-migration.ps1 -Destination <external drive> -IncludeModels
-IncludeOllama` on the real data (owner present: it stops the agent and the studio). On the new PC: import, then
`scripts\check-gpu.ps1` and `scripts\benchmark-hardware.ps1`, and fill in HARDWARE_BENCHMARK_REPORT.md.

Open items to keep in mind: held live video 250cac56 awaits owner review; Facebook/TikTok not connected; the
garbled-Khmer topic fix is tested with fakes but not yet observed live; scene-render jobs appear in the dashboard's
"Recent projects" with an empty Download ZIP (cosmetic).
