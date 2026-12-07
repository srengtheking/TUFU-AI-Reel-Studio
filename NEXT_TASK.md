# Next task

**A13 — Movie QC and automatic scene repair** (IMPLEMENTATION_PLAN.md; assembly itself was done in A12).

1. Movie QC on the finished movie (reuse `app/qc.py` / `assistant/review.measure` where possible): ffprobe streams,
   black/frozen frames, silences longer than planned, loudness (−16 LUFS ±2), subtitle coverage and timing (cue length,
   overlaps, cues after the end), Khmer text check on every line (the existing language gate), scene length against
   the screenplay's plan (the "3-minute" Khmer movie runs 4.8 minutes: report it and offer a fix, do not trim silently).
2. Per-scene problems lead to a targeted repair: re-render that scene (cache keys make this cheap), redraw a picture
   (always back to "not checked" — never auto-approve a new picture), re-voice a line, then re-assemble. Every repair
   is logged; nothing is published.
3. QC report in the Movie Studio page (pass / warn / fail with reasons) and in the job result.
4. Tests with fakes; live QC on project `cd31354d45df415eb0db771b7d137508`, storyboard v4 (movie files in
   `data/movies/<pid>/movie-sb4-*.mp4`).

Owner to do (not Claude): look at the 9 approved storyboard v4 pictures yourself; a native Khmer speaker should review
the 37 lines and the Khmer credits; listen to the movie (voices, music level, ducking, ambience) — none of the audio
was judged by ear. Optional: allow the ~1.2 GB image safety-checker download (until then, owner approval of every
picture is the safeguard).

Known: Edge TTS (unofficial, online) dropped the connection twice during the A11 render; renders continue from the
saved scenes. Ambience beds are simple synthesised textures (CC0), not recorded sound effects; there are no per-event
SFX (door, footsteps). Scene-render and movie jobs show in the dashboard's "Recent projects" with an empty Download ZIP
(cosmetic).

Still open from A10: VoxCPM voices per character (only when its service is reachable) and an uploaded voice clip per
character.

Before the move to the new PC: run `scripts\export-migration.ps1 -Destination <external drive> -IncludeModels
-IncludeOllama` on the real data (owner present: it stops the agent and the studio). On the new PC: import, then
`scripts\check-gpu.ps1` and `scripts\benchmark-hardware.ps1`, and fill in HARDWARE_BENCHMARK_REPORT.md.

Open items to keep in mind: held live video 250cac56 awaits owner review; Facebook/TikTok not connected; the
garbled-Khmer topic fix is tested with fakes but not yet observed live.
