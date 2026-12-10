# Development guide

Work on a branch, with isolated data (`DATA_DIR=data-dev` or a temp folder) and publishing/Telegram disabled.
Native development needs Python 3.12+ (`.venv`), Node 22 and FFmpeg; see [README](README.md) and [setup](SETUP_GUIDE.md).

## Checks (same as CI)

```powershell
.\.venv\Scripts\ruff.exe check app tests scripts
.\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider -m "not online and not ollama"
npm.cmd --prefix frontend run build
.\setup.ps1 -Cpu -ValidateOnly -NoRestore
.\setup.ps1 -Gpu -Https -ValidateOnly -NoRestore
```

The full suite takes about 18 minutes on a 4-core CPU (real FFmpeg renders). For a change, run the focused files
first (`pytest -q tests/test_<area>.py`). Markers: `slow` (real renders), `online` (Edge TTS, internet),
`ollama` (needs a running model). Tests use a temporary `DATA_DIR`, an unreachable Ollama URL, no Whisper, no
credentials, and generated media only; they never publish or poll Telegram.

## Running locally

```powershell
.\scripts\dev.ps1                         # native: builds the UI, runs uvicorn on 127.0.0.1:8090 with data-dev
.\scripts\start-studio.ps1 -Cpu           # Docker, CPU profile
```

For a second instance next to a running studio use another port and data folder, e.g.
`$env:DATA_DIR="data-dev"; $env:WORKER_MODE="embedded"; .\.venv\Scripts\python.exe -m uvicorn app.main:app --port 8097`.
Docker smoke tests use a separate container/volume (`docker run -p 127.0.0.1:8098:8090 -v <scratch-volume>:/data ...`).

## Rules that keep the project consistent

- Put code in the owning feature package ([structure](PROJECT_STRUCTURE.md)); reuse the worker, job kinds,
  `app/hardware.py`, `app/heavy.py`, provider adapters and `app/languages.py` instead of adding new ones.
- New long work = a new job kind in `app/job_handlers.py`, run by the existing worker (never a new thread pool or queue).
- New AI provider: follow [AI engine guide](AI_ENGINE_GUIDE.md) and add it to the inventory.
- Schema changes: append a migration in `app/db.py`, test upgrade from the previous version and reopen.
- Keep API paths, response fields, job kinds and hash routes compatible; add fields rather than renaming them.
- Record test evidence in `TEST_REPORT.md`, progress in `PROGRESS.md`, the next concrete step in `NEXT_TASK.md`.
- Only one agent edits a working folder at a time. Parallel agents use their own git worktree and never switch the
  branch of, or clean, a folder another agent is using.
