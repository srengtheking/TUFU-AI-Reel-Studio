# Project structure

The layout is kept stable on purpose: Docker build context, imports, scripts, user guides and existing data paths
depend on it. Add new code to the owning package below; do not create parallel `backend/` or `modules/` trees.

```
tufu-ai-reel-studio/
  app/                      FastAPI app, worker, Telegram runner (one Python package)
    main.py                 app factory, middleware (request id, security headers, LAN password), routers
    api.py, api_*.py        HTTP routes per area (keep handlers thin)
    schemas.py              Pydantic request/response models
    config.py               all settings from env/.env (single authority), validation
    db.py, repository.py    SQLite connection, migrations, job/asset/preset repositories
    worker.py, job_handlers.py, context.py   job lifecycle, dispatch by job kind, per-job context
    errors.py               failure categories
    access.py               optional LAN access password
    ai/registry.py          normalized AI provider inventory
    hardware.py, heavy.py, storage.py        hardware authority, heavy-model lock, disk guard
    providers/              text, speech, transcription, image, stock adapters
    videogen/, realvideo/   generative video providers, movie director and production chain
    media/                  FFmpeg, rendering, captions, long-video tools
    moviestudio/            screenplay, characters, storyboard, scenes, assembly, QC, promo, review
    sound/                  Sound Director (synth, models, director)
    voiceclean/             voice cleaning, auto clone, emotion/style (client of services/voiceclean)
    assistant/              social assistant, translator, planner, research, analytics, monetization
    publish/, approvals.py, telegram/        publishing, approvals, Telegram bot
    master.py, agent.py, supervisor.py, scheduler.py   Master Agent, agent state, health supervisor
    languages.py, lexicon.py, textcheck.py   language registry (en, km; Thai refused)
  services/                 optional heavy model containers (voxcpm, voiceclean, imagegen)
  frontend/                 React UI (esbuild): src/pages (features), src/components (shared UI),
                            src/hooks (shared hooks), src/api.js (client), src/i18n*.js (English/Khmer copy)
  tests/                    pytest suite (isolated DATA_DIR per test, mocked providers, real FFmpeg)
  scripts/                  Windows operations (start/stop, backup/restore, migration, GPU checks, tutorials,
                            benchmarks); scripts/lib/tufu-common.ps1 shared helpers
  docs/                     documentation index and the user guide documents
  data/                     runtime data, never committed (database, media, models, logs)
  setup.ps1, backup.ps1     one-command install/restore and encrypted backup
  compose.yaml (+ compose.gpu.yaml, compose.https.yaml)   Docker services and overlays
```

| Data folder | Content |
| --- | --- |
| `data/studio.db` | SQLite (jobs, projects, approvals, settings, vault) |
| `data/assets`, `data/jobs/<id>/out` | library media, rendered outputs (`work/` is temporary) |
| `data/movies`, `data/sound`, `data/voiceclean`, `data/tutorials` | movie projects, Sound Director, voices, tutorials |
| `data/models`, `data/cache` | local model weights, caches |
| `data/logs`, `data/backups`, `data/tmp`, `data/locks` | logs, in-app DB snapshots, temporary uploads, locks |

All paths derive from `DATA_DIR` (no drive letters). See [architecture](ARCHITECTURE.md).
