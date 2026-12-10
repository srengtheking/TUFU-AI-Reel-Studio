# TUFU AI Reel Studio architecture

TUFU AI Reel Studio is a **modular monolith**: one Python package (`app/`) shared by three processes, one SQLite
database and one local data folder, plus optional model services that run only when their Compose profile is
started. This keeps a single source of truth for jobs, projects and approvals, and lets every feature reuse the
same worker, hardware manager, heavy-model lock and provider adapters. Decisions below are based on what the
app does today on a 16 GB CPU PC and on the planned NVIDIA PC, not on architectural appearance.

```mermaid
flowchart LR
  UI["React studio (frontend/)"] -->|HTTP JSON, polling| API["studio: FastAPI (app/main.py, app/api*.py)"]
  API --> DB[("SQLite data/studio.db")]
  API --> FS[("data/ media, projects, models")]
  Worker["worker: python -m app.worker"] --> DB
  Worker --> Handlers["app/job_handlers.py -> feature pipelines"]
  Handlers --> Providers["provider adapters (app/providers, videogen, sound, voiceclean)"]
  Providers --> Lock["app/heavy.py one heavy model at a time"]
  Providers --> Ollama["ollama service"]
  Providers --> Opt["optional services: voxcpm, voiceclean, imagegen (Compose profiles)"]
  Handlers --> FFmpeg["FFmpeg / ffprobe (app/media)"]
  Telegram["telegram: python -m app.telegram.runner"] --> DB
  Worker -->|publisher tick, approvals, scheduler, supervisor| DB
  Inventory["app/ai/registry.py"] -.reads status of.-> Providers
```

## Processes and services (compose.yaml)

| Service | Command | Responsibility |
| --- | --- | --- |
| `studio` | `uvicorn app.main:app` | HTTP API, static UI, uploads, media serving, request IDs, optional LAN password (`app/access.py`). No rendering. |
| `worker` | `python -m app.worker` | The only job runner: atomic claims, heartbeats, claim fencing, retries, timeouts, pause/resume, recovery; also the publisher, approval, scheduler, Master Agent and supervisor ticks. |
| `telegram` | `python -m app.telegram.runner` | Owner approvals and reports over the official Bot API (long polling, one lease per token). |
| `ollama` | upstream image | Local LLM. |
| `voxcpm`, `voiceclean`, `imagegen` | `services/*` (profiles) | Heavy models in their own containers so their RAM is released when stopped. |

## Feature map (where each feature lives)

| Feature | Backend owner | API | UI |
| --- | --- | --- | --- |
| Reel Studio (text/image/long, one-click) | `app/media/render.py`, `app/media/long.py`, `app/autoreel.py`, `app/reels.py`, `app/visuals.py` | `app/api.py`, `app/api_reels.py` | `pages/Create*.jsx`, `ReelsAuto.jsx` |
| Story Writer / screenplay | `app/providers/script.py`, `app/moviestudio/screenplay.py` | `app/api_movies.py` | `CreateStory.jsx`, `MovieStudio.jsx` |
| Character Library | `app/moviestudio/characters.py`, `memory.py` | `app/api_movies.py` | `MovieStudio.jsx` |
| Poster Studio, trailer, reels of a movie | `app/moviestudio/promo.py` | `app/api_movies.py` | `MovieStudio.jsx` |
| Movie Studio (storyboard, scenes, assembly, QC) | `app/moviestudio/*` | `app/api_movies.py` | `MovieStudio.jsx` |
| Movie Director / Production Director | `app/realvideo/moviedirector.py`, `chain.py`, `production.py` | `app/api_director.py`, `app/api_realvideo.py` | `Director.jsx`, `RealVideo.jsx` |
| Video Generator (generative video) | `app/videogen/` (providers, quota), `app/job_handlers.py:_aivideo` | `app/api_video.py` | `AIVideo.jsx` |
| Sound Director | `app/sound/` | `app/api_sound.py` | `components/SoundDirector.jsx` |
| Voice Studio (TTS, presets) | `app/voices.py`, `app/providers/tts.py`, `piper.py`, `voxcpm.py` | `app/api.py` (`/api/voices/*`) | `Voices.jsx` |
| Voice Cleaner, Voice Cloning, Emotion/Style detection | `app/voiceclean/` + `services/voiceclean`, `services/voxcpm` | `app/api_voiceclean.py` | `VoiceCleaner.jsx`, `AutoClone.jsx` |
| Video Translator | `app/assistant/translate.py` | `app/api_assistant.py` | `Assistant.jsx` |
| Social Media Assistant, research, planner, comments | `app/assistant/*` | `app/api_assistant.py`, `app/api_research.py` | `Assistant.jsx`, `Planner.jsx`, `Research.jsx`, `Comments.jsx` |
| Publishing + approvals | `app/publish/`, `app/approvals.py`, `app/telegram/` | `app/api_publish.py`, `app/api_telegram.py` | `Publisher.jsx`, `Telegram.jsx` |
| Analytics, Monetization | `app/assistant/report.py`, `growth.py`, `money.py`, `payouts.py`, `paid.py` | `app/api_publish.py`, `app/api_assistant.py` | `Publisher.jsx`, `Money.jsx`, `Growth.jsx` |
| Master Agent | `app/master.py`, `app/agent.py`, `app/supervisor.py`, `app/trial.py` | `app/api_master.py` | `Master.jsx`, `Agent.jsx`, `Autopilot.jsx` |
| Hardware Manager | `app/hardware.py`, `app/heavy.py`, `app/storage.py` | `app/api_hardware.py` | `Hardware.jsx` |
| AI provider inventory | `app/ai/registry.py` | `GET /api/ai/providers` | (API; UI pages keep their own status cards) |
| Languages (en, km; Thai refused) | `app/languages.py`, `app/lexicon.py`, `app/textcheck.py` | `app/api_language.py` | `Language.jsx`, `i18n*.js` |
| Settings and secrets | `app/config.py` (env), `app/vault.py` (encrypted tokens) | per feature | per feature |
| Tutorial Studio | `scripts/tutorials/` | — | output in `data/tutorials` |
| Backup and migration | `backup.ps1`, `setup.ps1`, `scripts/restore-backup.ps1`, `scripts/*-migration.ps1` | `/api/backups` (SQLite snapshots) | `Manage.jsx` |

The Master Agent orchestrates; it calls the same feature functions and job kinds the UI uses and never runs
inference itself. Publishing always passes through `approvals.py` (Telegram-only approval channel by default).

## Cross-cutting building blocks

- **Jobs** (`app/repository.py`, `app/worker.py`, `app/context.py`, `app/job_handlers.py`): one durable SQLite queue.
  `claim_next` is an immediate transaction; the claim is fenced (`worker_id` on every state write) so a worker that
  was presumed dead cannot overwrite an attempt that was recovered and re-claimed (`ClaimLost`). Heartbeat every 5 s,
  stale recovery after `HEARTBEAT_STALE_S`, `MAX_ATTEMPTS`, `JOB_TIMEOUT_S`, cancellation, pause/hold/resume,
  quota and low-disk pauses. Failed jobs store `result.error_category`.
- **Failure categories** (`app/errors.py`): `cancelled`, `timeout`, `validation`, `model_unavailable`,
  `hardware_incompatible`, `insufficient_memory`, `insufficient_storage`, `network`, `authorization`, `quota`,
  `provider`, `media`, `database`, `application`. Used in job results and worker / API error logs.
- **AI providers** (`app/ai/registry.py`): one read-only inventory over every adapter with capabilities, languages,
  hardware, licence and the actual state (`ready` / `unavailable` / `disabled` / `error`) and reason. Model loading
  stays inside the runtime that owns the cache; `app/heavy.py` serialises heavy inference across processes.
- **Hardware** (`app/hardware.py`): the single detection authority (CPU, RAM, NVIDIA/VRAM, CUDA, NVENC, Docker GPU,
  disk, profiles). Other modules call it (the supervisor no longer has its own memory probe).
- **Configuration** (`app/config.py`): every setting from the environment / `.env`, validated at start
  (e.g. `STUDIO_ACCESS_TOKEN` length). Secrets are hidden from `repr` and logs; account tokens live in the vault.
- **Access** (`app/access.py`): localhost-only by default. LAN mode requires the shared access password.
- **Requests and logs** (`app/main.py`): every response carries `X-Request-ID`; unhandled errors are logged with
  category, route template and traceback, clients get a generic message. Raw access logs are off (OAuth codes).

## Decisions

| Decision | Reason |
| --- | --- |
| Keep SQLite | Single-user local app; WAL + immediate-transaction claims are measured to work for API + worker + Telegram. PostgreSQL would add a service and a migration risk with no measured need. |
| No message broker / microservices | The SQLite queue already gives durable claims, recovery and history. Heavy models are separate containers only because of RAM. |
| Keep files where they are (`app/`, root docs) | Imports, Docker build context, user guides, scripts and existing data paths depend on them; moving would break links and migrations without functional gain. New shared code goes in small packages (`app/ai`). |
| Inventory instead of rewriting providers | Providers differ by modality (video quota, voice consent, sound licences). A shared read model gives one view without risking working pipelines. |
| Fencing instead of more locks | Prevents the real failure (late write after recovery) with one SQL clause per write. |
| Encrypted single-file backup | The user's migration path is `backup.ps1` then clone + `setup.ps1`; data contains tokens and private voices, so the archive is encrypted. Windows `tar.exe` handles multi-GB models (Compress-Archive cannot). |

See [project structure](PROJECT_STRUCTURE.md), [AI engine](AI_ENGINE_GUIDE.md), [security](SECURITY_GUIDE.md),
[migration](MIGRATION_GUIDE.md) and the [refactoring report](REFACTORING_REPORT.md).

## Baseline audit (2026-12-10, `001e72d`)

| Existing boundary | Audit finding |
| --- | --- |
| `app/main.py`, `api*.py`, `schemas.py` | Routers assembled in `main.py`; `api.py` mixes legacy multipart, media and job routes. Paths preserved; split only with route-level tests. |
| `app/worker.py`, `context.py`, `repository.py` | Durable queue with atomic claims. Dispatch was mixed with lifecycle (moved to `job_handlers.py`); service heartbeat aged during long renders (fixed); late writes after recovery were possible (fenced). |
| Feature packages | `moviestudio/`, `realvideo/`, `sound/`, `voiceclean/`, `assistant/`, `publish/`, `telegram/` already exist with clear owners. |
| Providers, hardware | Adapters, hardware profiles and the heavy lock existed; capability/licence data was spread over status functions (now normalised by the inventory). |
| `app/db.py` | Versioned migrations, concurrent-start safe. Schema unchanged by this refactor. |
| Frontend | Feature pages plus shared `components/ui.jsx`; navigation extracted to `SideNav.jsx`; duplicated polling hooks replaced by `hooks/usePolling.js`. |
| Scripts and Compose | Setup, encrypted migration export/import, GPU/TLS overlays. HTTPS bound to all interfaces without a login (now loopback by default, LAN only with a password). |
