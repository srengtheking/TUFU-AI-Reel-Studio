# TUFU AI Reel Studio test report

## Architecture refactor, 2026-12-10

Branch `refactor/architecture-standardization`. Details of the changes are in [REFACTORING_REPORT.md](REFACTORING_REPORT.md).

| Check | Result |
| --- | --- |
| Baseline on `main` (001e72d) before any change | 575 passed in 18 min 6 s. Ruff clean. |
| Fresh clone of the branch at e2bb86a: Ruff (`app tests scripts`) | Passed. |
| Same clone: `npm.cmd ci` and `npm.cmd run build` | Passed. |
| Same clone: `setup.ps1 -Cpu -ValidateOnly -NoRestore` and `-Gpu -Https -ValidateOnly -NoRestore` | Both exited 0. |
| Same clone: `pytest -q -p no:cacheprovider -m "not online and not ollama"` | 613 passed, 1 failed in 17 min 28 s. The failure was a source-text test that still looked for `sound_design` dispatch in `app/worker.py` after dispatch moved to `app/job_handlers.py`. The test was corrected in b6df0f5 and `tests/test_sound_director.py` then passed 16 of 16. |
| `docker compose config` for base, GPU, HTTPS and GPU plus HTTPS overlays | All valid. `STUDIO_BIND` override honoured. |
| Isolated Docker image `tufu-reel-studio:refactor-smoke`, 127.0.0.1:8098, scratch volume | Health ok, UI 200, `X-Request-ID` present, `/api/ai/providers` listed 18 providers. A Khmer text reel (8 s) rendered as H.264 1080x1920 yuv420p, 8.000 s. Container and volume removed. |
| Native dev server on 8097, browser | `/api/ai/providers` answered in 2269 ms. Publisher and Control pages using the new polling hook showed no console errors. |
| Backup and restore round trip in scratch folders | Work folders excluded, wrong passphrase refused, existing `.env` kept, TLS restored, second restore refused without `-Force`, `Find-TufuBackup` found the manifest. |
| Secret scan | Clean. |

Not tested in this pass: live Ollama generation, online Edge TTS, NVIDIA GPU rendering, a restore onto the real production data folder, and a native Khmer speaker's review of captions.

## Collaboration bridge

Live tests used Claude Code 2.1.337 and Codex CLI 0.174.0 on Windows with the existing sign-ins.

| Check | Result |
| --- | --- |
| Claude question and Codex answer | Codex explained the difference between an exclusive lock and checking whether a lock file exists. |
| Codex question and Claude answer | Codex asked how a retry should recognize work already completed. Claude described checks against durable completion records. |
| Delegation and implementation | Claude assigned a disposable Python probe. Codex created only the allow-listed file and reported passing the script and lint checks. |
| Code review and correction | Claude reviewed the actual Git diff and identified that Python optimization removes bare assertions. Codex added a negative-input check and retained validation under optimization. The probe passed independent normal, optimized, and Ruff runs. |
| Conflicting edits | A live delegation targeting already-dirty `app/assets.py` was refused before the Codex CLI launched. The automated suite also rejects a changed correction target and a second bridge worker. |
| Interruption recovery | The automated suite verifies that a live process blocks recovery and a terminated process is marked interrupted. Windows process ownership was tested with a separate process that continued running when the owned process exited. |
| Shared progress | Claude used an excerpt from `PROGRESS.md` to identify a stock retry improvement. The relevant stock code already had work in progress, so its files were preserved. |

Claude's text-only review claimed to have run tools. That claim was excluded from the evidence. The normal, optimized, and lint checks were executed separately. The corrected probe was moved to the Git-ignored bridge folder.

```powershell
./.venv/Scripts/python.exe -m pytest -q tests/test_ai_collaborate.py --basetemp .ai-bridge/pytest-bridge-4 -p no:cacheprovider --tb=short
./.venv/Scripts/ruff.exe check app tests scripts/ai_collaborate.py
```

The bridge suite passed 11 tests. Existing interactive terminals and account usage-limit behavior were not live-tested.

## Studio baseline

- `docker compose ps` listed the existing studio, worker, image generator, and VoxCPM services as healthy. Ollama was up.
- `curl.exe --silent --max-time 5 http://localhost:8090/api/health` reported version 0.4.7 and a live external worker.
- `npm.cmd run build` in `frontend/` passed.
- `./.venv/Scripts/python.exe -m pytest -q --tb=short -p no:cacheprovider --basetemp .ai-bridge/pytest-baseline` passed 115 tests and failed two stock tests in the pre-existing working tree. `test_one_click_with_stock_writes_credits` did not produce `CREDITS.txt`. `test_selection_rules_coverage_title_crop_and_trim` returned a search variant for a generic-only query.

## AI Social Media Assistant (Claude, 2026-12-06)

- `.venv\Scripts\ruff.exe check app tests`: passed.
- Full suite, with the two known stock tests deselected: 299 passed. `tests/test_assistant.py` alone: 48 passed after the hashtag fixes.
- Mock-tested, with text AI and TTS mocked on a real reel rendered from a fixture:
  - prompt-injection quoting;
  - paid promotion disabled by default, exact-budget approval, and no ads API calls;
  - chat never publishes or schedules;
  - analytics distinguish missing metrics from zero;
  - posting times;
  - translation and revision jobs leave the original unchanged;
  - cover → YouTube thumbnail and TikTok timestamp.
- Live-tested in Docker on real reels:
  - Gemini and gemma3 vision review;
  - EN→KM translation with a live Edge TTS dub (Khmer captions checked visually);
  - hook revision;
  - covers;
  - Facebook preview;
  - chat, including refusal of an injected "publish" command;
  - organic plan;
  - paid promotion returning 403.
- Not tested: real publishing, real analytics, or paid activity (no connected accounts, not authorised).

## Creator business platform (Claude, 2026-12-06 to 2026-12-07)

Commands, run from the repository root:

```powershell
.\.venv\Scripts\ruff.exe check app tests
.\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider --deselect tests/test_visuals.py::test_one_click_with_stock_writes_credits --deselect tests/test_visuals.py::test_selection_rules_coverage_title_crop_and_trim
cd frontend; npm.cmd run build
```

- Ruff passed. Frontend build passed. Full suite: **366 passed, 2 deselected** (the two stock tests above, which belong to the open Codex stock-relevance work in `tests/test_visuals.py`).
- New test files: `test_weekly_report.py` (5), `test_trends.py` (9), `test_comments.py` (8), `test_research_planner.py` (14), `test_rights.py` (7), `test_money.py` (5). Platform and Wikimedia HTTP calls are mocked in these tests; nothing is posted.

| Feature | Live-tested | Mock-tested only | Not tested / blocked |
| --- | --- | --- | --- |
| Weekly report + automatic analytics refresh | Docker: auto report for 2026-11-23; real YouTube metrics for 2026-11-30 | Week-over-week maths, Markdown en/km | Facebook/TikTok metrics (extra permissions not requested) |
| Trend Finder | Docker: KH trending (49 videos), keyword search (24 videos), quota ledger 104/1000, AI ideas from Ollama (~3.5 min) | Quota budget, cache | — |
| Comment replies | Docker: Google returned 403 with `youtube.readonly`, which led to the `youtube.force-ssl` "Allow comment access" design | Fetch, triage, drafts, reply confirm/caps/quota | Reading real comments and posting a reply (waits for you to grant comment access) |
| Content research | Native, real Wikimedia: Khmer and English top lists, "Angkor Wat" interest (14,997 views/7 days), Khmer keyword អង្គរវត្ត, fact check (a wrong province flagged as partial, decimals kept), Research page in the browser | Public channel analysis (3 units), YouTube options | Live public channel analysis (needs your API key) |
| Content planner | Native: plan with Wikipedia sources at 07:00/12:00/19:00, offline script from the source, browser checked | Make reel → `auto` job with script and schedule | AI-written plan scripts (Ollama not running); rendering a plan item (uses the earlier live-tested `auto` pipeline) |
| Rights & monetization | Native, dev data: long-video reel blocked until rights confirmed; confirm/withdraw in the UI; story reel 16 frames hashed, no duplicates | Licence classes, NC/ND, publish gate (approve and auto-approve hold), duplicate vs different FFmpeg clips | Real uploaded music licences; platform AI labels inside the apps |
| Monetization & revenue | Native: numbers entered in the UI (lower tier "one of" met, rest unknown); revenue entry added; test data removed | Unknown ≠ zero, actual/reported/estimate kept apart, per-currency totals, formula-safe CSV export, CSV import dry-run | A real YouTube Studio revenue export |

- Docker Desktop was not running on 2026-12-07, so the research, planner, rights and money checks ran on the native dev server (`http://localhost:8091`, separate `data-dev` folder), not on `http://localhost:8090`.
- Policy and requirement sources were checked on 2026-12-07 and are linked inside the app; they change over time, so re-check before relying on exact thresholds.

## AI Master Agent, Payout Center, reports, backups (Claude, 2026-12-07)

- Ruff passed. Frontend build passed. Full suite: **393 passed, 2 deselected** (417 s; same two deselected stock tests as above). New: `tests/test_master.py` (14): daily workflow, no filler video, copied script waits, manual mode, held video + release, autonomous only with env permission (TikTok stays waiting), recovery/retry/backoff/failure, emergency stop and pause, readiness, target day, Payout Center masking, backup, waiting item status, continue after manual Make reel.
- Docker: `docker compose up -d --build studio worker`; `/api/health` ok, `/api/master` 200 on `http://localhost:8090`; the agent stays **off** in your real data.
- Live end-to-end (Docker image, separate throwaway worker container with `DATA_DIR=/tmp/e2e`, real Ollama qwen2.5:3b, real Wikimedia, no accounts): one English slot at 12:30 → analyze (no metrics yet, category order kept) → research → plan "Ancient Khmer Architecture and Temples" → Ollama script (472 chars) → fact check → render (`reel.mp4` 1080x1920 H.264 yuv420p 30 fps + AAC, 31.4 s, ffprobe) → quality and rights pass → Ollama title/hashtags → no post (no connected account; notification) → daily report. The container was removed afterwards.
- Found in that run: Wikimedia's English top list had no item for the Cambodian-history category, so the plan used the planner's own topic without a Wikipedia source and the fact check found evidence for **0 of 6** claims. Fixed afterwards at your request: a video whose fact check finds evidence for none of its statements is now held for review (`test_no_fact_evidence_holds_video`, `test_no_checkable_claims_is_not_held`).
- Native dev (`data-dev`, no text AI): Khmer plan from real Wikimedia, copied-source script waits for your rewrite, template script skipped (no filler), wizard, control center, Payout Center, Business reports and Backup pages checked in the browser.

| Feature | Live-tested | Mock-tested only | Not tested / blocked |
| --- | --- | --- | --- |
| Master Agent daily run | Docker scratch run above; native dev Khmer run | Every mode, gate, retry and stop path | Running for several days; a held video released by a person |
| Auto publishing by the agent | — | Assisted waits; autonomous only with env + per-account permission; TikTok inbox | Any real post by the agent (no account allowed in tests) |
| Payout Center | Native: profile with last 4 characters, payout record | Masking, refusal of full numbers, no double counting | No platform payout API exists; nothing to integrate |
| Daily report | Docker scratch + native | Missing data stays missing | Revenue from YouTube Analytics (revenue scopes not requested) |
| Backups | Native: 504 KB SQLite backup | Retention 20 | Restore (manual, documented) |

## Production autopilot (Claude, 2026-12-07)

| Command | Result |
|---|---|
| `.venv/Scripts/ruff.exe check app tests` | All checks passed |
| `python -m pytest -q -p no:cacheprovider` (no deselects) | **431 passed** in 460 s |
| `npm.cmd run build` | ok |
| `docker compose up -d --build studio worker telegram` | studio, worker, telegram healthy |
| `POST /api/supervisor/check` (live) | database, worker, telegram, ollama, disk, accounts, stuck: ok |
| `GET /api/qc/<job>` (live) | 096f722c silent on purpose (info); 9fede49b -21.2 LUFS (warn), 40% silence (warn) |

The two stock tests that were deselected earlier failed for real reasons (fixture text and weak keywords), not network;
both are fixed. New tests: `tests/test_qc.py` (7, real FFmpeg), `tests/test_supervisor.py` (5), 3 new Telegram
channel/QC tests. Not run live yet: QC/auto-repair on a new agent video, the 7-day trial.

### Live agent video with QC (2026-12-07)

One Master Agent video (Khmer) driven through script, fact check, render, review: QC measured -20.3 LUFS, repaired
automatically to -14.3 LUFS / -2.2 dBTP (original kept), then held for the owner because the fact check found no
evidence and the Khmer text was not checked by a person; no approval card was sent. Bugs found live and fixed:
captions.srt not recognised by QC/review, stale review cache on QC refresh (`test_story_captions_file_counts_as_subtitles`).

## Thai removal (Claude, 2026-12-07)

| Command | Result |
|---|---|
| `python -m pytest -q tests/test_languages.py` | 20 passed |
| `python -m pytest -q` (full, nothing deselected) | **453 passed** in 518 s |
| `ruff check app tests` / `npm.cmd run build` | clean / ok |
| live `GET /api/languages`, `POST /api/assistant/translate` with `th-TH` | no Thai listed / 422 with the policy message |

Also fixed: `test_pause_and_emergency_stop` depended on the time of day (now pinned to 11:00 local).

## Movie Studio A10, hardware manager, migration scripts (Claude, 2026-12-07)

| Check | Command / method | Result |
|---|---|---|
| Unit + integration tests | `.venv\Scripts\python.exe -m pytest -q` | 488 passed (475 s) |
| Lint | `.venv\Scripts\ruff.exe check app tests` | clean |
| Frontend | `npm.cmd run build` | ok |
| Docker | `docker compose up -d --build studio worker telegram`; `/api/health` | ok |
| Hardware page, Cast section | in-app browser | ok (CPU_ONLY, libx264, AI reference sheets shown) |
| Khmer screenplay translation (live) | project cd31354d…, v2 | 18 of 37 lines clean Khmer, 19 kept in English (MOVIE_GENERATION_TEST_REPORT.md) |
| Voice previews (live, Edge TTS) | 4 characters | 200 OK |
| AI reference sheets (live, CPU) | 9 images | ok; child-character prompt fixed after a live finding |
| Benchmarks (live) | `/api/hardware/benchmark?ollama=true`, `bench_render.py` | encode 3.3× real time, 9.3 tok/s, 24 s reel in 23.0 s |
| check-gpu.ps1 | on this PC | fails at step 1 (no NVIDIA driver) — expected |
| Migration export/import | sample data | wrong passphrase rejected, checksums ok, old folder kept |
| Not tested | — | any NVIDIA path; migration of the real data; autostart at a real logon |

## Movie Studio A11 — storyboard + scene render with cache (Claude, 2026-12-07)

| Check | Command / method | Result |
|---|---|---|
| Unit + integration tests | `.venv\Scripts\python.exe -m pytest -q` | 497 passed (643 s); `tests/test_storyboard.py` 7 passed |
| Lint / frontend | `.venv\Scripts\ruff.exe check app tests` / `npm.cmd run build` | clean / ok |
| Storyboard frames (live, CPU AI images) | project cd31354d…, v4 | 9 frames in 523 s; frame 4 unsuitable → redrawn (60 s); unsuitable images deleted |
| Approval gate | render before approval | refused (409 API, worker check) — also in tests |
| Preview render (live, Edge TTS) | 3 runs | 2 temporary Edge TTS failures, resumed from 1 then 5 saved scenes; last run 53 s with 5 from cache |
| Rough cut | ffprobe | 720×1280 H.264 yuv420p 30 fps + AAC 48 kHz, 272.7 s |
| Single-scene redo | scene 3 move changed, `seqs:[3]` | 22 s, only scene 3 re-rendered, rough cut re-joined |
| Khmer captions | frame grabs viewed | shaped correctly (Noto Sans Khmer, libass) |
| UI | in-app browser | Storyboard panel with rough cut and 9 clips; media 206, traversal 404 |
| Not tested | — | final 1080p render, voices by ear, NVIDIA |

## Movie Studio A12 — finished movie: titles, music, ambience, subtitles (Claude, 2026-12-07)

| Check | Command / method | Result |
|---|---|---|
| Full suite | `.venv\Scripts\python.exe -m pytest -q` | 500 passed, 1 failed (658 s): `test_assistant_chat_refuses_thai` depended on whether finished videos existed; fixed (policy check first), then `tests/test_languages.py` + `tests/test_assistant*.py` 68 passed |
| New tests | `tests/test_assembly.py` | 4 passed (titles/credits/music/ambience/loudness/subtitle tracks, readiness checks, no-music variant, cards) |
| Lint / frontend | `ruff check app tests` / `npm.cmd run build` | clean / ok |
| Live preview movie | project cd31354d…, storyboard v4 | 288.9 s, 720×1280, picture copied, −15.8 LUFS / −1.4 dBTP, `khm` + `eng` subtitle tracks, ~60 s to assemble |
| Live final movie | same, 1080p | scene render 216.6 s + assembly 67.6 s; 1080×1920, 57.0 MB, −15.8 LUFS |
| Visual checks | frame grabs | title card, credits and captions: Khmer shaped correctly |
| UI | in-app browser | Finish the movie panel, player with subtitle tracks, downloads (MP4/SRT/VTT) |
| Not tested | — | listening (music level, ducking, ambience, voices); per-event SFX not built |

## AI Movie Director + movie workflow chain (Claude, 2026-12-08)

| Check | Command / method | Result |
|---|---|---|
| Full suite (director, before the chain) | `.venv\Scripts\python.exe -m pytest -q` | 537 passed (893 s); ruff clean |
| Full suite (with the chain) | same | 540 passed (895 s), including the prepare step; ruff clean |
| Director tests | `tests/test_moviedirector.py` | 5 passed (genre incl. negation, full per-shot direction, single-shot edit/improve/regenerate with revisions, no provider → held and no slideshow, Telegram commands confirm first) |
| Chain tests | `tests/test_movie_chain.py` | 3 passed (incl. a bare project prepared: screenplay → sheets → storyboard → directed plan, assisted stops for review) (generate → movie → QC → promo → review with real FFmpeg jobs + fake video; Master Agent decisions; publishing request waits for publishing approval, poster refused, duplicate refused, copy hash = approved hash; failed step stops, on again clears) |
| Frontend | `npm.cmd run build` | ok |
| Docker | `docker compose up -d --build studio worker telegram` | rebuilt; `/api/health` ok |
| Live plan | storyboard v4 of cd31354d… | 59 shots directed, restyled to fantasy, revision recorded; workflow off (owner decides) |
| UI | in-app browser `#/director` | engine card, workflow diagram with live box states, controls; no console errors |
| Not tested | — | any generation (no NVIDIA GPU; free quota used until ~2026-12-09 00:07), a live chain run, a live publish, lip sync |

## AI Voice Cleaner for VoxCPM2 cloning (Claude, 2026-12-08)

| Check | Command / method | Result |
|---|---|---|
| Voice cleaner tests | `tests/test_voiceclean.py` | 8 passed |
| Full suite | `.venv\Scripts\python.exe -m pytest -q` | 548 passed (1051 s); ruff clean |
| Frontend | `npm.cmd run build` | ok |
| Images | `docker compose --profile voiceclean build voiceclean`; `docker compose up -d --build studio worker telegram` | built; studio/worker/telegram/voiceclean healthy; `/api/voice-cleaner/status` reachable, CPU |
| Live cleaning, 8 cases | API on localhost:8090 (VOXCPM_VOICE_CLONE_TEST_REPORT.md) | all finished; music/noise cases cleaned (SI-SDR +5.7…+14.9 dB), clean cases skipped in ≈4 s; 37–77 s per noisy recording; peak RAM ≈1.9 GB |
| Speaker grouping | two-voice cases | pitch: Khmer + English separated, two similar male voices **not**; after adding SpeechBrain ECAPA (1.1.2, dry-run checked): all 8 cases grouped correctly, both two-voice cases separated; `tests/test_voiceclean.py` 8 passed again |
| Sequential RAM | VoxCPM2 synthesis without cloning after a cleaning | cleaner models unloaded first; unload frees 1.47 GB → 607 MB |
| UI | in-app browser, Voices page | upload/pick, settings, results, players, waveforms, measurements, speaker choice (live re-run), download link, consent-gated clone section; Khmer labels render; no console errors |
| Not tested | — | live clone comparison (waits for the owner's recording), GPU path, real microphone recordings, overlapping speech |

## VoxCPM2 auto voice cloning, emotion and style (Claude, 2026-12-08)

| Check | Command / method | Result |
|---|---|---|
| New tests | `tests/test_voice_autoclone.py` | 10 passed (models mocked) |
| Full suite | `.venv\Scripts\python.exe -m pytest -q` | 558 passed (895 s); ruff clean |
| Frontend | `npm.cmd run build` | ok |
| Images | `docker compose up -d --build studio worker telegram`; voiceclean image with transformers 5.27.0 | built and running; emotion model present (IEMOCAP, 4 labels) |
| Live API | localhost:8090 | auto-clone settings endpoint ok; migration v26 applied, the existing preset keeps delivery `preserve` and an empty profile; a request without consent is refused (422) |
| Emotion/analysis on 8 TTS cases | voiceclean service | 2.2–4.4 s / 3.1–7.3 s per recording; overconfident labels on TTS audio (VOICE_EMOTION_STYLE_TEST_REPORT.md) |
| UI | in-app browser, Voices → AI Voice Cleaner | Auto Clone panel, custom delivery fields, consent gating, Khmer labels; no console errors |
| Not tested | — | live auto clone with the owner's recordings (tests 1–10 pending), emotion accuracy (English and Khmer), control-text effect on cloned voices, Cast saved-voice select in the browser, GPU |

## AI Sound Director (Claude, 2026-12-08)

| Check | Command / method | Result |
|---|---|---|
| New tests | `tests/test_sound_director.py` | 16 passed (voices mocked; real FFmpeg/ffprobe) |
| Full suite | `.venv\Scripts\python.exe -m pytest -q` | 572 passed (1131 s) before the live fixes; after them and the tutorials: **574 passed (838 s)**; ruff clean; frontend build ok; studio/worker/telegram rebuilt, `/api/health` ok |
| Frontend | `npm.cmd run build` | ok |
| Images | `docker compose up -d --build studio worker telegram` (VoxCPM2 not rebuilt) | running; migration v27 applied; `/api/sound/models` reports procedural + no lip sync, GPU absent |
| Live scene | `scripts/sound_acceptance.py` in the worker, Vannda clone + designed voice, Khmer | QC ok (1 repair); voices within 0.3 dB; voice/background +15…+18 dB; master −16.4 LUFS, −1.5 dBTP; 378 s CPU (CINEMATIC_AUDIO_TEST_REPORT.md) |
| Live storyboard | job `sound_design`, 9 scenes, Edge voices | done in 93 s; 9/9 ok |
| Not tested | — | listening by the owner; full-movie assembly with `sound=director` live; lip sync; Stable Audio Open / ACE-Step; GPU |

## Khmer video tutorials (Claude, 2026-12-08)

| Check | Command / method | Result |
|---|---|---|
| Record | `node scripts/tutorials/recorder.mjs <ids>` against the live UI (Khmer) | 8/8 lessons recorded; real jobs: `auto` 2f9b010a (done), `reels` 9d833986 (done) |
| Render | `render.py` in the studio container | 8 MP4s, 1920×1080 h264 yuv420p 30 fps + mono AAC; 32.2–82.8 s; km + en SRT each |
| Visual check | frames from every lesson read by eye | Khmer shaping correct in subtitles and UI; Lesson 4 ends on the real clip |
| Not checked | — | native-speaker review of the narration wording; playback on a phone |


## 2026-12-10 migration release checks

Candidate parents: main `443288b` and movie director `d763955`. The older pacing branch `74b843f` was kept separately because main has the later fit-voice implementation. The original checkouts were clean. Verification used a separate clone and synthetic media. No public publishing, live Telegram polling or production data changes were performed.

| Check | Result |
| --- | --- |
| `npm.cmd --prefix frontend run build` and Docker Node 22 build | Passed. |
| `ruff check app tests` | Passed. |
| `.\setup.ps1 -ValidateOnly` and `.\setup.ps1 -Gpu -ValidateOnly` | Passed. |
| Native TestClient health and UI | Both endpoints returned 200 with isolated storage. |
| Clean CPU image and isolated Compose services | Image built with Python 3.12 and Node 22. Studio, worker and Telegram (disabled) reached healthy. UI and health returned 200 on a random localhost port. Noto Sans Khmer resolved in the container. |
| SQLite | Three concurrent v24 to v27 upgrades succeeded. Repeated migration, integrity and foreign key checks passed. |
| Backup and migration | Simulated Docker ZIP round trip preserved the fixture hash and resumed only previously running services. Encrypted export, verify-only, import and hash comparison passed with synthetic data. |
| English and Khmer captions | Sample frames from real FFmpeg renders showed readable captions within the frame. Khmer review covered shaping and placement on the synthetic sample only. |
| Git security checks | No matches for scanned credential signatures in the index or Git history. Tracked-path scan found only the configuration template in the private-file categories checked. |

The system Python baseline could not collect the full suite because NumPy was missing. Excluding that collection error revealed missing multipart support in that interpreter. The system Node command also lacked esbuild and system Python lacked Ruff. Candidate checks used the existing development environment or the clean image. The first focused run also exposed the Thai-language test's missing database fixture. The corrected migration and language group passed 21 tests.

NVIDIA execution, private credentials, live Edge TTS and Ollama generation, hosted model quotas, production restore, native-speaker Khmer review and live publishing were outside these isolated checks. Previous live evidence remains in the feature reports.

Additional native results: 111 passed in the focused movie, sound, voice, hardware, language, migration, Telegram and publisher group (332.29 s). The complete render API rerun passed 28 tests (55.70 s). ffprobe confirmed 30 fps H.264 yuv420p at 720x1280 (9 s text and 5 s long clip), 1080x1920 (6 s Khmer text) and 720x720 (5.5 s image). The latter three had AAC audio and the silent text preview had no audio stream. The PowerShell setup smoke used simulated Docker and checked the resolved health port at 18491. CI-equivalent `ruff check app tests scripts` passed. No separate frontend test or type-check command is configured.


The first full Windows run returned 573 passed and one error in the Thai chat fixture (19 min 26 s). That specific test passed in both corrected focused runs. The final clean-clone Python 3.12 Docker rerun of render API plus migration passed 29 tests (56.99 s), with one dependency deprecation warning. The committed clone contained the required setup, backup, migration, build and dependency files and built its CPU image successfully. The npm lockfile advisory audit reported zero vulnerabilities.


The full Linux Docker run using Python 3.12 and pytest 9.2.0 returned 564 passed, one skipped, zero failures in 940.96 s (`pytest -q -p no:cacheprovider -m "not online and not ollama"`). The skipped case is the Windows-only CLI bridge. The sole warning is a FastAPI dependency's OpenTelemetry deprecation. The Windows-focused release and render reruns cover the source fixes made during the earlier full Windows run.

OSV reported no matches for the 19 Python manifest pins. Scanning the clean image found 12 advisory records against its inherited pip 25.0.1. OSV reported zero matches for pip 26.3, which is now pinned in the studio, image generation, VoxCPM and voice cleaner Dockerfiles. Docker's build checks passed for the three optional images. Their heavy runtimes and weights were left untested.

The patched core image rebuilt from the clean clone. It reported pip 26.3, passed pip check and returned 200 for health and the UI in a fresh network-disabled container. A repeat OSV query found zero matches across its 78 installed Python packages.
