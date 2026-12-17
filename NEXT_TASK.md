# Next task

**After the AI quality work** (2026-12-17, docs/PRODUCTION_ACCEPTANCE.md, docs/KHMER_QUALITY.md). Needs the owner:

1. Set `WIKIMEDIA_CONTACT` in `.env` (email or website). In Docker, Wikipedia refuses fact checks without it (HTTP 403, tested 2026-12-17).
   Docker Desktop runs again; keep `D:\Sreng-personal\tools\tufu-acceptance\studio` or remove it from Docker's file sharing list first.
2. Watch and listen: `data/acceptance/2026-12-17/film/`. Is the Khmer natural, are the voices good, is the title right (អ្នកផលិតខ្លុយ)?
3. Judge the Khmer benchmark: `data/bench/khmer-quality/results/owner_review.csv` (good / usable / wrong).
4. Watch `data/acceptance/2026-12-17/keep-look/`: "Keep the character's look" keeps clothes, hair and age closer, but not the face, and takes longer. Decide per film if it is worth it.
5. Decide when the Master Agent may work again: starting the real studio starts it. Keep it in assisted mode, every post waits for you.
6. The voice name "Vannda" is also the name of a known artist: rename it, unless it is your own voice.

Next for the developer: run the Sound Director automatically in the film workflow (today it is a separate button).

**Hardware: first start with the new code** (branch fix/complete-adaptive-hardware-optimization, 2026-12-16)

Decided: keep Docker VMM and run GPU AI on Windows (hybrid, docs/HARDWARE_OPTIMIZATION.md). Still to do on the real studio:

1. `.\setup.ps1` (one rebuild, then none until the code changes). Note: the Master Agent is switched on and starts its daily work.
2. `docker compose --profile voiceclean build voiceclean`: the speaker comparison fails in the old image on Docker VMM.
3. The two old `real_video` productions are checked (2026-12-16) and have nothing to approve: 77af32be6b45 has two clips, both rightly
   rejected because the runner is missing; df50c8f077d8 has no clips, its attempts hit the daily limit (that fault is fixed).
4. Optional, owner's choice: remove `tufu-reel-studio:before-redesign` and unused build cache. Never `docker system prune`: the Oracle database is inside its stopped container.

**Khmer video tutorials — owner review** (recorded 2026-12-08)

Watch the 8 lessons in `data/tutorials/` (01-overview … 08-master-agent). Note any Khmer wording to change in
`scripts/tutorials/tutorials.json` (`say` = narration and subtitle, `en` = English subtitle), then re-record only those:
`node scripts/tutorials/recorder.mjs 02-one-click-reel` and render them (KHMER_VIDEO_TUTORIALS.md). Once the GPU PC
is here, add lessons for voice cloning a new voice, local text-to-video and lip sync.

**AI Sound Director — listening check** (built 2026-12-08, live-tested)

Listen to `data/sound-acceptance/20261208-083006/master-16lufs.wav` and its stems. Then Movie Studio → the project →
Finish the movie → Sound = AI Sound Director scene mixes, and judge the result (CINEMATIC_AUDIO_TEST_REPORT.md).
Stable Audio Open / ACE-Step music and lip sync are prepared but wait for the NVIDIA PC and your download approval.

**VoxCPM2 auto clone — live acceptance with your own recordings** (built 2026-12-08, unit-tested; live tests pending)

You need: 2–3 recordings of your own voice (20–60 s each), one in Khmer and one in English. Also useful: one with
background music, one with two people talking, and short acted clips (neutral, happy, sad, angry, a whisper, fast and
slow speech). Start the services: `docker compose --profile voiceclean --profile voxcpm up -d`. Then: Voices → AI Voice
Cleaner → upload → Auto Clone (consent statement) → listen to the preview → check language, transcript, emotion (score),
style and similarity → try *Preview Voice* with Preserve / Detected / Custom. Record the results for tests 1–10 in
VOICE_EMOTION_STYLE_TEST_REPORT.md, reporting **Khmer and English emotion results separately**. Finally, give a movie
character your saved voice (Movie Studio → Cast) and render one horror and one documentary scene.

**AI Voice Cleaner — live cloning comparison** (built and cleaning-tested 2026-12-08)

Waiting for the owner's own authorised recording (10–60 s of your voice; a phone recording with some background is
fine). Then: Voices → AI Voice Cleaner → Upload recording → Clean voice → listen to Original / Cleaned / Removed →
tick consent + write the statement → *Compare original vs cleaned clone* with one Khmer and one English sentence →
record time, RAM and listening notes in VOXCPM_VOICE_CLONE_TEST_REPORT.md → *Save to Voice Library*.
Start the services first: `docker compose --profile voiceclean --profile voxcpm up -d`.
Speaker model (SpeechBrain ECAPA) is installed: when your recording has other people talking, check the voice
choice and the selected segments before cloning.


**AI Movie Director acceptance** (built 2026-12-08, plan tested live; generation blocked)

After the free quota resets (~2026-12-09 00:07) and the Test 3 re-run has finished: open AI Movie Director, pick the
directed production of storyboard v4 (59 shots), Start it for one scene first (short clip), look at the clips and the
review, then a 30–60 s Khmer cut via Finish the movie. A 3-minute directed movie needs the NVIDIA PC or many days of
quota. Record time/RAM/VRAM in DIRECTOR_ACCEPTANCE_REPORT.md.
Easiest path: switch on **Automatic workflow** on that production (AI Movie Director → Movie workflow): it runs
generate → finished movie → QC → trailer/posters/reels → Telegram review by itself and stops with the reason on any
problem. Publishing stays a separate request + approval.

**Owner check — A14 review on Telegram** (built 2026-12-08)

The trailer, reel 1 and the 9:16 poster of "អ្នកការពារប្រាសាទ…" (storyboard v4, preview) are waiting on Telegram with
Approve / Reject buttons. Press one on each, then open Movie Studio → Finish the movie → Owner review to see the
decision. Then: A15 per IMPLEMENTATION_PLAN.md. Optional: a separate Khmer subtitle track for trailer/reels.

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


## Migration handoff for 2026-12-10

Use TEST_REPORT.md for the candidate verification record. Before resuming live automation, validate an encrypted transfer on the destination computer, compare the restored projects and approval history, and check GPU access only if an NVIDIA device is available. Keep the original instance stopped during the handoff. Resume realistic movie quality, Khmer subtitle visual acceptance and live account integrations separately.
