# Project structure

Keep application packages in `app/`, React in `frontend/`, Docker Compose and entry points at the root, PowerShell operations in `scripts/`, and test modules in `tests/`. Existing feature guides remain at their current URLs.

| Location | Ownership |
| --- | --- |
| `app/api*.py` | HTTP requests, validation and compatible response shapes |
| `app/job_handlers.py`, `worker.py`, `context.py` | Feature dispatch, process lifecycle and per-job execution context |
| `app/moviestudio/`, `realvideo/`, `sound/`, `voiceclean/`, `assistant/` | Feature rules and pipelines |
| `app/providers/`, `videogen/`, `services/` | Provider adapters and optional model processes |
| `frontend/src/pages/`, `components/` | Feature screens and reusable UI |
| `frontend/src/api.js`, `i18n*.js*` | HTTP client and UI copy |
| `data/` | Private runtime state, never committed |

See [architecture](ARCHITECTURE.md) before changing package boundaries.
