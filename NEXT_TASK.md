# Next task

**A14 — Trailer, poster and short reels from a finished movie** (A13 movie QC done 2026-12-08)

1. Trailer (30–60 s): pick the strongest scenes (QC must pass or warn only), cut with titles, music and a "coming
   soon"/title card, Khmer + English subtitles; labelled with the same honest sources as the movie.
2. Poster (1080×1920 and 1:1): a storyboard frame or a generated still with the Khmer + English title, shaped with
   libass/Noto Sans Khmer and checked by eye.
3. Reels: 15–60 s clips per scene or per dialogue moment through the existing Long Video to Reels path.
4. Never published automatically: each piece goes to the existing approval flow; QC first.

Realistic video (still open): the Test 3 re-run (production 0dda9beb…) resumes by itself about 2026-12-09 00:07 —
look at the result.

Earlier queue (unchanged):

**R — Realistic AI video: remaining live acceptance tests, then Phase B benchmarks**

0. Test 3 re-run (production 0dda9beb…) is paused by the free quota and resumes ~2026-12-09 00:07: look at its
   result (try 3 of shot 1, then shot 2). If the runner is still missing, try a shorter prompt without "splashing
   through water", or image-to-video from a picture of the runner.
1. One production per day within the free Hugging Face quota (5 GPU-min / 24 h): Test 3 again after the subject
   check, Test 4 environment (rain on a temple), Test 2 two characters talking (expect no lip sync;
   check that both characters stay distinct). Record verdicts, repairs and frames viewed in
   REALISTIC_MOVIE_TEST_REPORT.md. Prompts asking for "photorealistic" came out stylised (Test 1): try the Wan 2.2
   image-to-video preset from a photographic start picture.
2. Khmer realistic movie: a 30-second, 2-scene Khmer project (about 6–8 shots) as a movie production, then Finish the
   movie with `source: real`; check Khmer captions by eye.
3. Phase B (new NVIDIA PC only): ComfyUI + CogVideoX-2B (4 GB-class card figure) and MuseTalk lip sync —
   owner approves every download (size + licence first); benchmark into VIDEO_GENERATION_BENCHMARK.md; only then
   mark a model "usable locally".

Owner to do: look at the Test 1 cut (Create → Realistic AI Video → "Acceptance test 1: forest walk").

Earlier queue (unchanged):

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
