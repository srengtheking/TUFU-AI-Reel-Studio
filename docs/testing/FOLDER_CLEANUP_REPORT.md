# Folder cleanup report (2026-12-10)

Scope: folder organization only. No business logic, API, database schema, UI or dependency changes.
Branch: `chore/project-folder-cleanup`, created from `origin/main` at `001e72d` (the session worktree started on the
auto-named branch `claude/tufu-folder-cleanup-02431a`; no other branch was created).
Layout reference: [PROJECT_STRUCTURE.md](../architecture/PROJECT_STRUCTURE.md).

## Original structure (before)

- `app/` (FastAPI package, 147 files), `tests/` (48 files), `frontend/` (React), `services/` (3 sidecar images),
  `scripts/` (flat, 31 files + `lib/`, `tutorials/`), `docs/user-guide/` (Word/PDF guides).
- `Dockerfile`, `compose*.yaml`, `setup.ps1`, requirements, `pyproject.toml` in the root.
- 56 Markdown files in the root (guides, reports, status pages next to README/AGENTS/CLAUDE/PROGRESS/NEXT_TASK/TASKS).

## Files moved (273, all with `git mv`)

| Original | New location |
|---|---|
| `app/` (whole folder, 147 files) | `backend/app/` |
| `docs/user-guide/` (whole folder, 4 files) | `docs/guides/user-guide/` |
| `services/` (whole folder, 7 files) | `infrastructure/docker/services/` |
| `tests/` (whole folder, 48 files) | `backend/tests/` |
| `AI_AGENT_GUIDE.md` | `docs/features/AI_AGENT_GUIDE.md` |
| `AI_MOVIE_DIRECTOR_GUIDE.md` | `docs/features/AI_MOVIE_DIRECTOR_GUIDE.md` |
| `AI_MOVIE_STUDIO_GUIDE.md` | `docs/features/AI_MOVIE_STUDIO_GUIDE.md` |
| `AI_SOUND_DIRECTOR_GUIDE.md` | `docs/features/AI_SOUND_DIRECTOR_GUIDE.md` |
| `AI_VOICE_CLEANER_GUIDE.md` | `docs/features/AI_VOICE_CLEANER_GUIDE.md` |
| `AUTO_PUBLISHER_GUIDE.md` | `docs/features/AUTO_PUBLISHER_GUIDE.md` |
| `CINEMATIC_AUDIO_TEST_REPORT.md` | `docs/testing/CINEMATIC_AUDIO_TEST_REPORT.md` |
| `DIRECTOR_ACCEPTANCE_REPORT.md` | `docs/testing/DIRECTOR_ACCEPTANCE_REPORT.md` |
| `Dockerfile` | `infrastructure/docker/Dockerfile` |
| `FEATURES.md` | `docs/features/FEATURES.md` |
| `FINAL_PRODUCTION_STATUS.md` | `docs/testing/FINAL_PRODUCTION_STATUS.md` |
| `FREE_VIDEO_API_SETUP.md` | `docs/guides/FREE_VIDEO_API_SETUP.md` |
| `HARDWARE_BENCHMARK_REPORT.md` | `docs/testing/HARDWARE_BENCHMARK_REPORT.md` |
| `HARDWARE_OPTIMIZATION_STATUS.md` | `docs/testing/HARDWARE_OPTIMIZATION_STATUS.md` |
| `IMPLEMENTATION_PLAN.md` | `docs/architecture/IMPLEMENTATION_PLAN.md` |
| `KHMER_VIDEO_TUTORIALS.md` | `docs/tutorials/KHMER_VIDEO_TUTORIALS.md` |
| `LANGUAGE_REMOVAL_TEST_REPORT.md` | `docs/testing/LANGUAGE_REMOVAL_TEST_REPORT.md` |
| `LANGUAGE_SUPPORT_GUIDE.md` | `docs/features/LANGUAGE_SUPPORT_GUIDE.md` |
| `LIVE_INTEGRATION_STATUS.md` | `docs/testing/LIVE_INTEGRATION_STATUS.md` |
| `MIGRATION_GUIDE.md` | `docs/migration/MIGRATION_GUIDE.md` |
| `MONETIZATION_GUIDE.md` | `docs/features/MONETIZATION_GUIDE.md` |
| `MOVIE_GENERATION_TEST_REPORT.md` | `docs/testing/MOVIE_GENERATION_TEST_REPORT.md` |
| `NEW_COMPUTER_MIGRATION_GUIDE.md` | `docs/migration/NEW_COMPUTER_MIGRATION_GUIDE.md` |
| `NVIDIA_GPU_SETUP_GUIDE.md` | `docs/guides/NVIDIA_GPU_SETUP_GUIDE.md` |
| `PRODUCTION_AUTOPILOT_GUIDE.md` | `docs/features/PRODUCTION_AUTOPILOT_GUIDE.md` |
| `PROVIDERS.md` | `docs/architecture/PROVIDERS.md` |
| `QUALITY_CONTROL_GUIDE.md` | `docs/features/QUALITY_CONTROL_GUIDE.md` |
| `REALISTIC_MOVIE_TEST_REPORT.md` | `docs/testing/REALISTIC_MOVIE_TEST_REPORT.md` |
| `REALISTIC_VIDEO_ENGINE_GUIDE.md` | `docs/features/REALISTIC_VIDEO_ENGINE_GUIDE.md` |
| `SETUP_GUIDE.md` | `docs/guides/SETUP_GUIDE.md` |
| `SEVEN_DAY_PRODUCTION_GUIDE.md` | `docs/guides/SEVEN_DAY_PRODUCTION_GUIDE.md` |
| `SOCIAL_ACCOUNT_SETUP.md` | `docs/guides/SOCIAL_ACCOUNT_SETUP.md` |
| `SOCIAL_MEDIA_SETUP.md` | `docs/guides/SOCIAL_MEDIA_SETUP.md` |
| `TELEGRAM_BOT_SETUP.md` | `docs/guides/TELEGRAM_BOT_SETUP.md` |
| `TELEGRAM_BOT_TEST_REPORT.md` | `docs/testing/TELEGRAM_BOT_TEST_REPORT.md` |
| `TEST_REPORT.md` | `docs/testing/TEST_REPORT.md` |
| `URL_IMPORT.md` | `docs/features/URL_IMPORT.md` |
| `USER_GUIDE.md` | `docs/guides/USER_GUIDE.md` |
| `USER_GUIDE_KM.md` | `docs/guides/USER_GUIDE_KM.md` |
| `VIDEO_GENERATION_BENCHMARK.md` | `docs/testing/VIDEO_GENERATION_BENCHMARK.md` |
| `VIDEO_MODEL_COMPATIBILITY.md` | `docs/architecture/VIDEO_MODEL_COMPATIBILITY.md` |
| `VOICE_EMOTION_STYLE_TEST_REPORT.md` | `docs/testing/VOICE_EMOTION_STYLE_TEST_REPORT.md` |
| `VOXCPM2_AUTO_CLONE_GUIDE.md` | `docs/features/VOXCPM2_AUTO_CLONE_GUIDE.md` |
| `VOXCPM_VOICE_CLONE_TEST_REPORT.md` | `docs/testing/VOXCPM_VOICE_CLONE_TEST_REPORT.md` |
| `frontend/src/api.js` | `frontend/src/services/api.js` |
| `frontend/src/i18n.jsx` | `frontend/src/i18n/i18n.jsx` |
| `frontend/src/i18n_assistant.js` | `frontend/src/i18n/i18n_assistant.js` |
| `frontend/src/i18n_director.js` | `frontend/src/i18n/i18n_director.js` |
| `frontend/src/i18n_hardware.js` | `frontend/src/i18n/i18n_hardware.js` |
| `frontend/src/i18n_master.js` | `frontend/src/i18n/i18n_master.js` |
| `frontend/src/i18n_movie.js` | `frontend/src/i18n/i18n_movie.js` |
| `frontend/src/i18n_realvideo.js` | `frontend/src/i18n/i18n_realvideo.js` |
| `frontend/src/i18n_sound.js` | `frontend/src/i18n/i18n_sound.js` |
| `frontend/src/i18n_telegram.js` | `frontend/src/i18n/i18n_telegram.js` |
| `frontend/src/i18n_voiceclean.js` | `frontend/src/i18n/i18n_voiceclean.js` |
| `scripts/bench_khmer_app_asr.py` | `scripts/testing/bench_khmer_app_asr.py` |
| `scripts/bench_khmer_asr.py` | `scripts/testing/bench_khmer_asr.py` |
| `scripts/bench_khmer_script.py` | `scripts/testing/bench_khmer_script.py` |
| `scripts/bench_render.py` | `scripts/testing/bench_render.py` |
| `scripts/bench_voxcpm.py` | `scripts/testing/bench_voxcpm.py` |
| `scripts/build_user_guide.js` | `scripts/maintenance/build_user_guide.js` |
| `scripts/convert_khmer_whisper.sh` | `scripts/maintenance/convert_khmer_whisper.sh` |
| `scripts/export_user_guide_pdf.ps1` | `scripts/maintenance/export_user_guide_pdf.ps1` |
| `scripts/fit_grades.py` | `scripts/maintenance/fit_grades.py` |
| `scripts/regress_live.py` | `scripts/testing/regress_live.py` |
| `scripts/sample_render.py` | `scripts/testing/sample_render.py` |
| `scripts/sound_acceptance.py` | `scripts/testing/sound_acceptance.py` |

254 of the 273 moved files are byte-identical renames (git similarity 100 %). Total files touched in the commit: see
`git show --stat` of the cleanup commit.

## Files whose content changed, and why

| File | Change | Reason |
|---|---|---|
| `backend/app/main.py` | `FRONTEND = …parent.parent…` → `…parents[2]…` | the module is one folder deeper; still resolves to `<repo>/frontend/dist` natively and `/studio/frontend/dist` in the image |
| `backend/tests/test_ai_collaborate.py` | `parents[1]` → `parents[2]` | test file is one folder deeper; still loads `scripts/ai_collaborate.py` |
| `pyproject.toml` | ruff per-file-ignore paths, `testpaths = ["backend/tests"]`, `pythonpath = ["backend"]` | test discovery and lint config for the new paths |
| `infrastructure/docker/Dockerfile` | `COPY backend/app ./backend/app`, `ENV … PYTHONPATH=/studio/backend` | image mirrors the repository layout; `uvicorn app.main:app`, `python -m app.worker`, `python -m app.telegram` unchanged |
| `compose.yaml`, `compose.gpu.yaml` | `dockerfile: infrastructure/docker/Dockerfile`; sidecar build contexts → `infrastructure/docker/services/*` | build paths only; services, ports, env, volumes, GPU and profiles unchanged (resolved `docker compose config` differs only in these paths) |
| `.github/workflows/ci.yml` | `ruff check backend scripts`; `docker build -f infrastructure/docker/Dockerfile` | CI paths |
| `.claude/launch.json`, `scripts/dev.ps1` | `--app-dir backend` added to the uvicorn command | native start from the repo root (keeps `DATA_DIR=data`/`data-dev` relative to the root) |
| `scripts/testing/bench_*.py`, `sample_render.py`, `bench_render.py` | `sys.path` points at `<repo>/backend` (and usage lines show the new path) | scripts are one folder deeper and import `app` |
| `scripts/testing/regress_live.py`, `sound_acceptance.py`, `scripts/maintenance/fit_grades.py` | usage line in the docstring only | shows the new command path |
| `scripts/maintenance/build_user_guide.js` | `ROOT` one level up, guide sources `docs/guides/USER_GUIDE*.md`, output `docs/guides/user-guide` | script and docs moved |
| `scripts/maintenance/export_user_guide_pdf.ps1` | folder `..\..\docs\guides\user-guide`, usage line | script and docs moved |
| `scripts/codex_task.ps1` | the test/lint command line in the prompt sent to Codex | otherwise Codex would run `ruff check app tests` on paths that no longer exist |
| `frontend/src/**` (38 files) | 76 import lines: `../api.js` → `../services/api.js`, `../i18n.jsx` → `../i18n/i18n.jsx` (and `./` forms in `main.jsx`, `i18n/i18n.jsx`) | files moved; the production bundle is **byte-identical** before and after (`app.js` sha256 `bfea896b3b1c810c…`, `app.css` `24e199bc6d757d07…`) |
| `.env.example` | three comments now name `backend/app/…`, `infrastructure/docker/services/…`, `docs/testing/…` | comment pointers only; no variable changed |
| `README.md`, `AGENTS.md`, `CLAUDE.md`, `docs/**/*.md` | 30 Markdown links rewritten; commands updated; new "Project layout" / "Folder layout" sections | documentation links and commands |

## Intentionally left in place

See "Left in place on purpose" in [PROJECT_STRUCTURE.md](../architecture/PROJECT_STRUCTURE.md): modules inside
`backend/app/`, compose files (names and location), requirements/pyproject, `TASKS.md`, `note.txt`, and all operator
PowerShell commands in `scripts\` (start/stop/restart, backup/restore, export/import migration, GPU/hardware checks,
autostart, release, Codex wrapper, `ai_collaborate.py`). Moving those would break existing commands, the Windows
autostart task (absolute path to `scripts\start-studio.ps1`), the migration package layout (`import-migration.ps1`
next to `lib\`), and the uncommitted root `backup.ps1` in the main checkout, which calls `scripts\backup.ps1`.

Not changed on purpose (stale-but-harmless text): Python/Dockerfile comments that mention `services/voxcpm` or a doc
name such as `PROVIDERS.md`, and commands recorded inside historical test reports and `PROGRESS.md` (they describe
what was run at the time).

## Persistent data safety

No runtime data was moved, copied or modified. `data\`, `.env`, `tls\`, backups and the Ollama volume are untouched
and remain gitignored. All tests used pytest temp folders, a scratch `DATA_DIR` outside the repository, and a
separately tagged image/container (`tufu-reel-studio:cleanup-test`, port 18090, removed afterwards). No Telegram poller,
publisher or production container was started. The uncommitted `backup.ps1` in the main checkout was not touched or
committed.

## Test results

| Check | Before (001e72d) | After |
|---|---|---|
| `ruff check` (app tests scripts → backend scripts; also bare `ruff check`) | All checks passed | All checks passed |
| `pytest -q` (Windows, Python 3.14.7) | **575 passed** in 1053.98 s | **575 passed** in 986.28 s |
| `npm.cmd ci` + `npm.cmd run build` | ok | ok, bundle byte-identical to before |
| `docker compose config` (CPU; +GPU; +HTTPS; all profiles) | ok | ok; resolved config differs only in build paths |
| `.\setup.ps1 -ValidateOnly` and `-ValidateOnly -Gpu -Https` | — | exit 0 / exit 0 |
| `docker build -f infrastructure/docker/Dockerfile` (test tag) | — | ok |
| Test container (scratch `/data`, embedded worker) | — | `/api/health` ok (worker alive, ffmpeg 5.1.9), `/` 200, logo 200, Docker healthcheck **healthy**, `import app.worker, app.telegram` ok, `studio.db` created in scratch data |
| Native `uvicorn app.main:app --app-dir backend` (scratch DATA_DIR) | — | `/api/health` ok, `/` 200, `/api/languages` 200 |
| Python imports (`app.main`, `app.worker`, `app.telegram`), `py_compile` of every script, `node --check` | — | ok |
| PowerShell parse of every `.ps1` | — | 0 errors |
| Relative Markdown links | — | 42 checked, 0 broken |

Not run (would touch production or external services): `start-studio.ps1`, `backup.ps1`, restore/migration,
sidecar image builds (multi-GB PyTorch downloads; only their build context paths changed), live Ollama/TTS/Telegram.

## Merge status

Not merged into `main`, at the owner's instruction. The branch is based on `001e72d`; `origin/main` (`11a8ca4`, the
revert of the refactor merge `63a0c2c`) has the same tree, so the branch applies cleanly when the owner decides to merge.
