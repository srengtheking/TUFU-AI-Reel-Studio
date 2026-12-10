# TUFU AI Reel Studio architecture

## Baseline audit

The starting revision for this audit is `001e72d`. The application already operates as a modular monolith. FastAPI and a separate worker share SQLite and a local data directory. A dedicated Telegram process handles approvals. Docker Compose starts these services, while optional service profiles isolate resource-intensive inference. Retaining these boundaries avoids moving project files, duplicating model caches or changing SQLite IDs.

```mermaid
flowchart LR
  UI[React studio] --> API[FastAPI]
  API --> DB[(SQLite)]
  Worker[Render worker] --> DB
  Telegram[Telegram approval service] --> DB
  Worker --> Providers[Provider adapters and resource lock]
  Providers --> Models[Optional inference services]
  Worker --> Media[FFmpeg and local media]
  API --> Media
```

| Existing boundary                                                              | Responsibility and audit finding                                                                                                                                                                                                                                                  |
| ------------------------------------------------------------------------------ | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `app/main.py`, `api*.py`, `schemas.py`                                         | Assemble routers and validate public requests. `api.py` mixes legacy multipart, media and job routes. Preserve their paths and extract handlers only with route-level tests.                                                                                                      |
| `app/worker.py`, `context.py`, `repository.py`                                 | Durable FIFO queue, atomic claims, retry, cancellation and recovery. The worker combines lifecycle, feature dispatch and scheduled orchestration. Its service heartbeat can age out during a long render. Recovered jobs still need fencing against late writes by an old worker. |
| `app/moviestudio/`, `realvideo/`, `sound/`, `voiceclean/`, `assistant/`        | Existing feature packages for the director and production chain, cinematic sound, consented voice workflows, reels, translation, social planning, analytics and monetization. Poster outputs belong to the movie promotion pipeline.                                              |
| `app/providers/`, `videogen/`, `hardware.py`, `heavy.py`, `services/`          | Provider adapters, hardware profiles and a cross-process heavy-model lock already exist. Individual runtimes load and cache their own models. A uniform capability and license inventory remains partial.                                                                         |
| `app/master.py`, `realvideo/chain.py`, `publish/`, `approvals.py`, `telegram/` | Persistent daily and movie workflows and separate approval and publishing states. Preserve the configured Telegram-only approval path. Live provider and account evidence is recorded in the production status and test reports.                                                  |
| `app/db.py`, `storage.py`, `config.py`                                         | Versioned SQLite migrations and configurable shared storage. Existing releases support concurrent migration startup. Keep the current directories and schema while refactoring orchestration.                                                                                     |
| `frontend/src/`                                                                | React feature pages, shared widgets and one API client. Main currently owns rendering, route selection and sidebar navigation. Navigation can move independently of feature screens and hash paths.                                                                               |
| `setup.ps1`, `scripts/`, Compose and CI                                        | Existing installation, encrypted transfer, backup and optional GPU/TLS support. HTTPS currently binds all interfaces by default even though the UI has no login. CI tests and builds but lacks Compose configuration and secret checks.                                           |

The [production-status audit](../testing/FINAL_PRODUCTION_STATUS.md) covers provider and feature availability. The [refactoring report](REFACTORING_REPORT.md) records implemented changes, verification and remaining work.
