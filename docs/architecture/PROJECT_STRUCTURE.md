# Project structure

Folder layout after the 2026-12-10 folder cleanup (branch `chore/project-folder-cleanup`). Files were moved, not
rewritten. See [FOLDER_CLEANUP_REPORT.md](../testing/FOLDER_CLEANUP_REPORT.md) for the full move list and test evidence.

```
tufu-ai-reel-studio/
|-- backend/
|   |-- app/                  FastAPI application (Python package "app"; modules unchanged inside)
|   `-- tests/                pytest suite (run from the repo root: pytest -q)
|-- frontend/
|   |-- build.mjs, package.json, package-lock.json
|   |-- public/               index.html, logo
|   `-- src/
|       |-- main.jsx, styles.css
|       |-- components/       shared React components
|       |-- pages/            one file per page
|       |-- services/         api.js (HTTP client + local storage helpers)
|       `-- i18n/             i18n.jsx + i18n_*.js (English / Khmer strings)
|-- infrastructure/
|   `-- docker/
|       |-- Dockerfile        studio / worker / telegram image (build context = repo root)
|       `-- services/         optional sidecar images: imagegen, voiceclean, voxcpm (Dockerfile + server.py each)
|-- scripts/                  operator commands (unchanged paths, see below)
|   |-- lib/tufu-common.ps1   shared PowerShell helpers
|   |-- maintenance/          user-guide build/export, colour-grade fitting, Khmer Whisper conversion
|   |-- testing/              benchmarks, sample renders, live regression, sound acceptance
|   `-- tutorials/            Khmer tutorial recorder
|-- docs/
|   |-- architecture/         this file, implementation plan, providers, video model compatibility
|   |-- features/             feature guides (agent, movie, sound, voice cleaner, publisher, ...)
|   |-- guides/               setup, user guides (EN/KM + Word/PDF in guides/user-guide/), account/bot/GPU setup
|   |-- migration/            migration and new-computer guides
|   |-- testing/              test reports, benchmarks, status reports
|   `-- tutorials/            Khmer video tutorials
|-- compose.yaml, compose.gpu.yaml, compose.https.yaml
|-- setup.ps1
|-- requirements.txt, requirements-ml.txt, requirements-dev.txt, pyproject.toml
|-- .env.example, .gitignore, .dockerignore, .gitattributes
|-- README.md, AGENTS.md, CLAUDE.md, PROGRESS.md, NEXT_TASK.md, TASKS.md
`-- data/                     runtime data (gitignored, never moved)
```

## Running from the new layout

| What | Command |
|---|---|
| One-command setup | `.\setup.ps1` (`-Gpu`, `-Https`, `-ValidateOnly` unchanged) |
| Start / stop / restart | `.\scripts\start-studio.ps1`, `.\scripts\stop-studio.ps1`, `.\scripts\restart-studio.ps1` (unchanged) |
| Backup / restore / migration | `scripts\backup.ps1`, `scripts\restore.ps1`, `scripts\export-migration.ps1`, `scripts\import-migration.ps1` (unchanged) |
| Hardware checks | `scripts\check-gpu.ps1`, `scripts\check-hardware.ps1`, `scripts\benchmark-hardware.ps1` (unchanged) |
| Docker | `docker compose up -d --build` (compose files point at `infrastructure/docker/`) |
| Native API | `.\.venv\Scripts\python.exe -m uvicorn app.main:app --app-dir backend --port 8090` (run from the repo root so `DATA_DIR=data` still means `.\data`) |
| Tests / lint | `.\.venv\Scripts\python.exe -m pytest -q` and `.\.venv\Scripts\ruff.exe check backend scripts` |
| Frontend | `cd frontend; npm.cmd run build` |

Inside the image the layout mirrors the repository: `/studio/backend/app`, `/studio/frontend/dist`, with
`PYTHONPATH=/studio/backend`, so `uvicorn app.main:app`, `python -m app.worker` and `python -m app.telegram` are unchanged.

## Script categories

Operator commands stay at `scripts\` so existing commands, scheduled tasks (autostart), the migration package layout
(`import-migration.ps1` + `lib\` side by side) and existing documentation keep working. By category:

| Category | Files |
|---|---|
| setup | `setup.ps1` (root), `scripts\dev.ps1`, `scripts\start-studio.ps1`, `scripts\stop-studio.ps1`, `scripts\restart-studio.ps1`, `scripts\install-autostart.ps1`, `scripts\remove-autostart.ps1` |
| backup | `scripts\backup.ps1`, `scripts\restore.ps1`, `scripts\export-migration.ps1`, `scripts\import-migration.ps1` |
| hardware | `scripts\check-gpu.ps1`, `scripts\check-hardware.ps1`, `scripts\benchmark-hardware.ps1` |
| maintenance | `scripts\package-release.ps1`, `scripts\codex_task.ps1`, `scripts\ai_collaborate.py`, `scripts\maintenance\*` |
| testing | `scripts\testing\*` |

## Persistent data locations (not moved)

| Data | Location |
|---|---|
| Database, jobs, assets, voices, projects, logs, cache, tmp, models (VoxCPM2, Whisper, torch, hf-cache) | `.\data\` bind-mounted to `/data` (`DATA_DIR`) |
| Ollama models | Docker named volume `tufu-reel-studio_ollama` |
| Settings and secrets | `.\.env` (gitignored) |
| TLS certificate and key | `.\tls\` or `STUDIO_TLS_DIR` (gitignored) |
| Backups / migration packages | `.\backups\`, `.\migration\` or a chosen drive (gitignored) |

The application creates its own sub-folders under `data\`; the target names in the cleanup brief (`data\database`,
`data\media`, ...) were not introduced because moving live data needs a migration and explicit owner approval.

## Left in place on purpose

- **Modules inside `backend/app/`** were not regrouped into `api/`, `core/`, `modules/`, ...: that would rewrite
  hundreds of imports and test patch targets (and `app/api.py` collides with an `api/` package).
- **Compose files** keep their names (`compose.yaml` is Docker Compose's canonical name) and stay in the root because
  `setup.ps1`, `scripts\lib\tufu-common.ps1`, the migration tools and the docs call them by name, and relative paths
  in override files resolve from the project directory.
- **`requirements*.txt`, `pyproject.toml`** stay in the root (Docker build, CI and `dev.ps1` use them there).
- **`TASKS.md`** stays in the root (lead/assistant task board referenced by CLAUDE.md and the Codex wrapper).
- **`note.txt`** stays in the root (owner note; purpose not documented).
- Frontend folders `features/`, `hooks/`, `types/`, `utils/` were not created: no existing file belongs there and empty
  placeholder folders were not wanted.
