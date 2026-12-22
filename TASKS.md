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
