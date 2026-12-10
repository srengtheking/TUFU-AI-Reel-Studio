# Native development (no Docker): creates .venv, installs pinned deps, builds the UI and runs the API with an embedded worker.
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Push-Location $root
try {
  if (-not (Test-Path .venv)) { python -m venv .venv }
  .\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
  Push-Location frontend; npm install; npm run build; Pop-Location
  $env:DATA_DIR = "data-dev"; $env:WORKER_MODE = "embedded"
  .\.venv\Scripts\python.exe -m uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8090
} finally { Pop-Location }
