# TUFU AI Reel Studio — Shared task board

Owned by Claude Code (lead). Codex (assistant) reads it but does not edit it. Evidence goes into `PROGRESS.md`.
Status: `todo` · `codex` (delegated, running) · `review` (Codex done, lead reviewing) · `done` · `blocked`.
Delegation: `scripts\codex_task.ps1` (see "Codex assistant workflow" in CLAUDE.md). Logs: `.codex-runs/`.

## Active

| # | Task | Owner | Sandbox / files | Status | Notes |
|---|---|---|---|---|---|
| T1 | Codex workflow setup: wrapper, docs, smoke test, guard test | Claude | — | done | 2026-12-06: read-only smoke test OK; dirty-file guard refused `app/assets.py` |
| T2 | Analyse stock relevance for loosely described / Khmer scenes | Codex | read-only | done | 55 s; claims verified by lead (variant-based coverage, top-4 cut, Pexels video untitled). Lead changed one proposal: metadata-free items demoted, not banned |
| T3 | Implement offline stock relevance improvement + unit tests | Codex → Claude review | workspace-write: app/providers/stock.py, app/visuals.py, app/providers/keywords.py, tests/test_visuals.py | done | Landed; both stock tests pass in the 2026-12-11 suite (575 passed) |
| T4 | New PC (MSI Thin 15, RTX 2050 4 GB): native env, hardware benchmarks | Claude | — | done | 2026-12-11, see PROGRESS.md |
| T5 | Local GPU video: ComfyUI portable + Wan 2.1 T2V 1.3B template, benchmark, production test | Claude | — | in progress | owner approved downloads 2026-12-11 |
| T6 | Local GPU images (imagegen native) + Ollama gemma3:4b Khmer writing benchmark | Claude | — | in progress | |
| T7 | Complete interface redesign | Claude | — | done | 2026-12-15, see docs/IMPLEMENTATION_PROGRESS.md |
| T8 | Review of the redesign and bug fixes | Claude + Codex (read-only) | — | done | 2026-12-15, see docs/CODEX_REVIEW_REPORT.md |
| T9 | Movie dubbing V3: finish the full film (EP10 to EP17) | Claude | — | blocked | EP01 to EP09 finished as drafts. Text waits for the free Gemini limit (about 15:00). docs/FULL_MOVIE_REVIEW_REPORT.md |
| T10 | Second model checks the 67 lines by Claude | Claude | — | blocked | marked as unchecked in the review center; waits for the Gemini limit |
| T11 | Speaker recognition to 95 % | Claude | — | not reached | 90.8 % at best; lines settled by voice and dialogue 98.5 % right |
| T12 | GPU sound separation in the studio | Claude | — | done | 3.3 s instead of 24.9 s per 30 s, tested from the container |
| T13 | New image with a copy of the real data | Claude | — | done | tested without network on a copy; the real studio is not updated yet |
| T14 | Native Khmer listening | User | — | todo | review center: 243 lines pending |

## Backlog (from PROGRESS.md "Next action")
- Footage cut per sentence inside a long scene (one-click pacing follow-up).
- Khmer word segmenter for caption line breaks (needs licence check + approval for any model/dictionary).
- (User) Optional Pexels/Pixabay keys → live-test providers.
- (User) Judge VoxCPM2 Khmer pronunciation from `data/bench/voxcpm/service/*.wav`.
- (Approval) ComfyUI + small CPU model for end-to-end AI images.
- Face tracking with a real talking-head clip; CI once a remote exists.

## Notes
- 2026-12-11: Codex CLI is not installed on the new PC, so nothing can be delegated until it is installed and logged in. `.codex-runs/codex.lock` (empty, 2026-12-06) is left over from the old PC.
- `app/assets.py`, `app/media/long.py` have uncommitted formatting-only changes from the user's editor (AST identical to HEAD, wrapped at ~88 cols while ruff uses 160). Left untouched; not delegated.

## Movie Dubbing V2 | 2026-12-21
Baseline 07743bb matches GitHub HEAD. Plan in order
1. Remove voice inference from numeric labels, add explicit character casting and bounded scene mixing.
2. Share casting with Translator, persist scene state and context, validate recovery and provider limits.
3. Exercise real long media, review Khmer performance with a native listener and verify exports.
Baseline Windows sandbox denied pytest temporary directories. Outside sandbox, .\.venv\Scripts\python.exe -m pytest -q tests/test_anime.py tests/test_anime_auto.py tests/test_dub_translation.py tests/test_dub_fit.py --basetemp=".pytest_cache/test-$([guid]::NewGuid())" --tb=line passed 41 tests. .\.venv\Scripts\ruff.exe check app tests passed.

- [x] Remove numeric gender inference, support character voice selection in both existing editors, validate clone permission and reject unresolved timing overruns.
- [x] Bound episode mixer groups, stream speaker samples, reuse completed takes on same-job retry and test 1,001-line casting.
- [x] Implement project-scoped, user-owned character and story records shared by Translator and Anime. Preserve line overrides, source consent and dictionary review across imports.
- [x] Add continuous diarization, project timeline, editable scene boundaries, explicit pause/resume and durable scene manifests.
- [ ] Benchmark 30-minute and two-hour licensed samples with real sound, authorized voices, Gemini and native Khmer review. Confirm timing, pronunciation, performance, background and frame identity.

## Movie Dubbing V2 phase 2
Continue existing edits. Sequence owner-scoped storage and revision conflicts, shared casting and memory, recovery, local speaker analysis, editor integration and isolated tests. Keep live provider assessment separate.

- [x] Translation memory, per-line take states and a scene list with per-scene retry (migration 33).
- [x] Gemini movie director: story notes and missing Khmer, bounded context, resumable, proposals only.
- [x] Known characters keep identity and voice in a new analysis, also after a merge.
- [x] Delivery editor (emotion, intensity, manner, pace) limited to what each voice engine supports.
- [x] Workspace in both editors: scene list, character auditions, delivery editor, saved quality reports.
- [ ] Live Gemini run of the movie director on authorized dialogue (needs the owner's OK: it uses their quota).
- [ ] ECAPA identity check on real film audio: rebuild `tufu-voiceclean`, then measure wrong merges and splits on a licensed scene.
- [ ] VoxCPM2: listen whether emotion, crying, laughing and whispering descriptions are followed in Khmer (native listener).
- [x] Container kill and restart check in isolation: `scripts\dubbing_restart_check.ps1` (simulated voice).

## Movie Dubbing V2 phase 3
- [x] Backup, migration rehearsal, rebuilt images, isolated test stack.
- [x] Speaker accuracy on a real film against labelled lines.
- [x] Live Gemini story notes, translation and film review.
- [x] Clone, designed voice and Edge compared on the same Khmer lines.
- [x] Separation, sync, loudness and a complete review film of 10:54.
- [x] Container killed during real voice generation.
- [ ] (User) Listen to the review film with a native Khmer speaker and note wrong lines.
- [x] 5 and 30 minutes of a drama with eleven speakers.
- [ ] Full film of 2 h 54 min: 13 to 21 hours, needs the owner's OK.
- [ ] (User) Decide on a larger Whisper model: Chinese is recognised too weakly without subtitles.
- [ ] (User) Voice references with written consent for each character to be cloned, one of them not in Khmer.
- [ ] Follow acting instructions better in Khmer: "shouting" has no reliable effect in VoxCPM2.
- [ ] Two people speaking at once: not detected from the sound.

## Movie dubbing and episodes V3 | 2026-12-23
Report: docs/MORNING_DUBBING_REPORT.md. Codex is not installed on this PC, so Claude does all of it.
- [x] Backup and hardware check
- [x] Phase 2: the 47 missing lines (whole-film timing, `fit` task)
- [x] Phase 8: classes per line and scene, review center with saved decisions
- [x] Phase 11, 12: episodes (plan, jobs, page, texts, ZIP)
- [ ] Phase 10: full film: analysis, story, Khmer, voices, episodes (limited by the free Gemini quota) | EP01 to EP09 of 17 done, start scripts again after the quota reset
- [x] Phase 6: subtitles from a file or read from the picture (English) as input of the analysis
- [x] Phase 13: Telegram review of finished episodes (words only, publishing stays off)
- [x] Film texts are written while another job renders
- [ ] Offer the graphics card for sound separation in the app (today: scratch script)
- [x] Phase 15: all test suites on the final code, new image
- [ ] (User) A Khmer speaker listens to the 59 marked lines and the film
- [ ] (User) Permission and recordings for voices that should be cloned

## Character Voice Director V3 | 2026-12-23
- [x] Audit: the two leads of the drama spoke with Piseth and Sreymom by choice at casting, 1,684 of 2,653 lines; no automatic fallback existed while dubbing
- [x] No implied stock voice any more (`Line.voice`, editor); Edge only when chosen
- [x] Designed voices from measured traits and notes, three versions, comparison, lock, history (`app/assistant/voice_cast.py`)
- [x] Report for every line: provider, model, voice, state, finished copy
- [x] Four more delivery styles; hints for distorted, flat and very fast takes
- [x] Page "Character voices" (English and Khmer); browser test
- [x] Scheduler: casts new characters, speaks finished episodes again with new voices
- [ ] Pilot on Episode 1 with ten or more characters against Piseth/Sreymom
- [ ] EP01 to EP09 again with the new voices, without translating again
- [ ] (User) A Khmer speaker listens to the voices and locks the good ones

## Movie Dubbing V4: characters and timing | 2026-12-23
- [x] Root causes in EP04 with evidence (speakers grouped by sound only, times from the translated subtitle, short subtitles skipped, stock voices for the leads)
- [x] Labels for EP04 (144 lines) and an unseen part (91 lines), made by Claude
- [x] Faces, mouths, voices and conversation (`faces.py`, `who_speaks.py`, `recognition.py`), page "Who is who", names and confirmed lines are kept
- [x] Exact speech times from the original-language subtitle (`speech_times.py`), page
- [x] Review center: who speaks, why, both sounds on one axis, speak one line again, ends too late or too early
- [x] EP04 corrected: 34 speakers, 7 missing lines, new voices, new times
- [x] EP04 in four versions, measured: starts better, ends not (docs/DUBBING_ACCEPTANCE.md)
- [ ] EP04: ends more than 0.5 s off (39 lines), 3.5 s of loud original speech
- [ ] 95 % right speakers on an unseen part (now 85.7 %)
- [ ] The same for EP05 to EP17: recognition, speech times, check, voices, render
- [x] Changing mouths in the picture (mode B): not done for real actors; reason and limits in docs/ANIME_KHMER_DUBBING.md
- [ ] (User) Name the faces, check uncertain lines
- [ ] (User) A Khmer speaker listens to EP04

## Daily episode production | 2026-12-23
- [x] Schedule and queue in SQLite (migration 36), settings, Start, Pause, Resume, Stop, Process next episode, try again
- [x] Daily workflow: Khmer lines, second model, voices, shorter lines, render, check of the file
- [x] Gemini count across restarts, own daily limit, wait until the time Google names, bounded retries; voices and rendering go on meanwhile
- [x] Page "Daily production" in the episode plan (English and Khmer)
- [x] Tests: days, limit, resume, crash and restart, no episode twice, continuity, owner's lines untouched
- [ ] Drama film: EP10 to EP17 through the schedule (test studio)
- [ ] (User) A Khmer speaker listens; approve or reject each episode
- [ ] (User) OK to update the studio on port 8090 (database 33 to 36, backup first)

## Movie Dubbing V6: quality on Episodes 1 to 3 | 2026-12-24
- [x] Development Mode on by default, stop behind episode 3 in the jobs themselves (`devmode.py`)
- [x] Acting per line from Gemini (`acting.py`), room, loudness, breath and pauses of the scene (`scene_sound.py`)
- [x] Check of the finished track: leaked words, missing room, speech without Khmer, clipping, picture unchanged
- [x] Unsteady voices found with a better pitch meter and spoken again
- [x] Clean original speech per character for listening (`references.py`); portrait and permission in the voice manager
- [x] A shorter line that loses a fact is never applied by itself
- [x] Voice program starts clean once after a lack of graphics memory
- [ ] (User) Listen to Episodes 1 to 3 and the short clips, decide the marked speakers
- [ ] (User) Decide about voice permission, Production Mode, Episode 4 and later, the update of the studio on port 8090, commit
- [ ] Not built: filters per scene, distance, left/right placement; mouth movement for real actors (permission and hardware)

## Movie Dubbing V7: dubbing quality on Episodes 1 to 3 | 2026-12-24
- [x] Exact speech times, 14 missing lines added, lines longer or shorter to end with the actor
- [x] Speakers from voice, face and conversation together: 94.5 % on Episodes 2 and 3
- [ ] 95 % right speakers (not reached); people talking at the same time
- [x] Doubtful lines spoken again; the old take stays unless the new one is better and worse on no side (`take_score.py`)
- [x] Own pronunciation per character, approved takes kept and reused, lead-in for short lines of deep voices
- [x] Tone, distance, left/right, music gives way, holes and leaks repaired at their place
- [x] Eight short scenes, then Episode 1, then Episodes 1 to 3; [V7_REPORT.md](V7_REPORT.md)
- [ ] Qin Xu (16 lines) and Colleague (3 lines) still jump; 30 lines end more than 0.5 s off
- [ ] (User) Listen to the eight clips and Episode 1; decide the 30 marked speakers
- [ ] (User) Decide about commit, voice permission, the studio on port 8090, Episode 4 and Production Mode

## Movie Dubbing V7.1: voice quality and reliability | 2026-12-24
- [x] Seven review points checked in the code, corrected and guarded by tests (`CODE_REVIEW_FIX_REPORT.md` does not exist)
- [x] More takes for lines off their pitch (31 to 20), unclear lines 55 to 42, wrong ends 31 to 22
- [x] Memory: model read piece by piece, free memory checked, a job without room stops and keeps its parts
- [x] Eight scenes, then Episodes 1 to 3; [V7_1_REPORT.md](V7_1_REPORT.md)
- [ ] 95 % right speakers (83.0 % on a new set of 47 lines); Qin Xu 12 and Colleague 2 lines still jump; trace at EP3 8:05.3
- [x] (User) Listened to seven of the eight clips: voices not good in all 7, timing in 6, words in 4, background in 2. **Not accepted**
- [ ] Find a voice the owner accepts on one short clip before any further tuning or rendering
- [ ] (User) Decide the 65 marked speakers
- [ ] (User) Decide about commit, Episode 4 and Production Mode

## Voice engine test on clip 01 | 2026-12-24
- [x] Engines compared on paper; six versions of clip 01 with the same text, timing and background ([docs/KHMER_VOICE_ENGINES.md](docs/KHMER_VOICE_ENGINES.md))
- [x] Timing fault found: pauses inside a line were ignored and the Khmer was too long
- [x] (User) Best version: A (VoxCPM2, new voices, all lines of a person in one go)
- [x] Voice A carried into new lines and an angry scene; six voices made for her
- [x] (User) Her voice: 4. His angry voice: Z is the best of three, not good yet
- [x] Whole-turn speech, voice-jump check and several pauses in the studio (`DUB_WHOLE_TURNS`, off)
- [x] (User) Studio version accepted; speakers corrected (docs/KHMER_VOICE_ENGINES.md)
- [x] (User) Voices chosen for seven characters; rival none
- [x] (User) Eight clips heard: better than V7.1 in all eight; father = new voice 2, rival = new voice 3
- [x] Episode 1 made with the chosen voices
- [x] Episodes 1 and 2 made again with speed C
- [ ] (User) Listen to Episode 1 with speed C: `data-scratch/phase3/review-episode-1/index.html`
- [x] Episode 2 made with the chosen voices
- [ ] (User) Listen to Episode 2 with speed C: `data-scratch/phase3/review-episode-2/index.html`
- [x] Eight clips made in the studio with the chosen voices
- [ ] (User) Optional: a permitted native Khmer recording; approval for the VoxPocket download (3.6 GB)

## After Episodes 1 and 2 are ready (owner, 2026-12-25)
- [x] Full tests, commit, push (cbdc4b0), rebuild; `/api/health` ok and the episode page opens on port 8090.
- [x] Deleted three of the four (C: 10 GB, D: 4 GB more free). The list was: the four items the owner approved, nothing else: Docker build cache (`docker builder prune` only); ~~`data-scratch/models`~~ (**never delete: it is a junction to the real `data/models`**, found before the clean-up; it holds no second copy); the two `film.wav` in `data-scratch/phase3/data/gpu/work` and `data-scratch/phase3/data/voiceclean/tmpovunqg6m`; the test-run folders in `.pytest_cache` (keep the loose km-*/review pictures and videos there).
- [x] The Drama project is in the real studio too (2026-12-25): 27 voices, 9 finished episodes, all recordings as hard links (no extra space), Episodes 1 and 2 with speed C, `DUB_WHOLE_TURNS=true` in `.env`. Database before: `backups/before-drama-20261225`. Two separate projects from now on: work in the real studio.
- Not approved, keep: `backups/phase3-20261222`, the uv cache, `.venv-oldpc`, `.venv312`.

## Script editor next to the episodes (owner's design, 2026-12-25)
- [x] `ScriptEditor.jsx` + `lib/script.js`: Khmer words and speaker per line, filters, play one line, sound picture, speak again, SRT, save, "Save and make episode again" (saves, speaks changed lines, then makes the episode; the page must stay open for that chain). No server change.
- [x] Unit tests (47 in all) and `tests/e2e/script.spec.mjs` passed. After that: refresh of the measurements when a new copy is ready, with one more check in the spec; the full browser tests ran after that (41 of 42 at first; the one failure was a real fault, a supplied recording was played faster by speed C, fixed in `timing.paced`; both changed specs then passed).
- Not built from the design: search in the episode list, the new order of the cards.
