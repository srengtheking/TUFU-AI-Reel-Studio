# Refactoring report (2026-12-10)

Baseline `001e72d` (main). Branch `refactor/architecture-standardization`, built on Codex's unmerged
`codex/architecture-refactor` (3 commits, reviewed and kept). See [architecture](ARCHITECTURE.md) for the audit,
feature map and decisions, and [test results](TEST_REPORT.md) for evidence.

## Structure: what moved, what did not

The project already was a modular monolith with feature packages. Large moves (`backend/`, `app/modules/...`) were
rejected: imports, the Docker build context, scripts, user guides and data paths depend on the current layout and a
move would add risk without behaviour gain. Moves were limited to separating responsibilities:

| Change | From → to |
| --- | --- |
| Job dispatch and AI-video fallback (Codex) | `app/worker.py` → `app/job_handlers.py` |
| Sidebar navigation and its preferences (Codex) | `frontend/src/main.jsx` → `frontend/src/components/SideNav.jsx` |
| Polling hook (two copies) | `pages/Publisher.jsx`, `pages/Autopilot.jsx` → `frontend/src/hooks/usePolling.js` |
| Memory detection (duplicate) | `app/supervisor.py` → `app/hardware.memory()` |

New shared modules: `app/ai/registry.py` (provider inventory), `app/errors.py` (failure categories),
`app/access.py` (LAN password), `scripts/restore-backup.ps1`; `backup.ps1` reimplemented.

## Changes

- **AI provider inventory** — `GET /api/ai/providers[?capability=]`: one record per provider (FFmpeg, Ollama, Gemini,
  Edge TTS, Piper, VoxCPM2, Whisper, Demucs, ECAPA, emotion model, AI image, each AI-video provider, sound and
  lip-sync models) with capabilities, languages, runtime, hardware, licence, model and the real state with reason.
  Status checks run in parallel and are isolated. No model loading or downloads.
- **Job reliability** — claim fencing: `finish`/`fail`/`pause`/`requeue` only change a job the worker still owns;
  the heartbeat detects a lost claim and the job stops with `ClaimLost` instead of overwriting the re-claimed attempt.
  (Codex) the service heartbeat is refreshed during long renders.
- **Error handling and logging** — failure categories stored as `result.error_category` on failed jobs and logged
  with kind, attempt and duration; unhandled API errors keep their traceback in the server log with request id and
  category (Codex's version had dropped the traceback). (Codex) `X-Request-ID`, route-template diagnostics, raw
  access logs off.
- **Security** — (Codex) HTTPS on loopback by default. Optional LAN password `STUDIO_ACCESS_TOKEN` (cookie holds an
  HMAC, constant-time checks, slowed wrong attempts, health stays open, min 12 chars validated at start, hidden from
  `repr`). `setup.ps1 -Lan` creates it; start scripts refuse a network binding without it. (Codex) CI secret scan
  and Compose validation of all overlays.
- **Backup and migration** — `backup.ps1` now makes one encrypted file with data, `.env`, TLS and models (optional
  Ollama volume) using Windows tar (no 2 GB ZIP limit) and a checksum manifest; `setup.ps1` discovers it on a fresh
  clone (`backups\`, `..\tufu-backups`, `X:\tufu-backups`) and restores it; existing data is never overwritten;
  the agent starts on hold after a restore (nothing cancelled). All scripts call Windows' own `tar.exe` (a GNU tar
  from Git Bash on PATH broke `C:\` paths). (Codex) setup picks the verified GPU profile, `-Cpu`, `-NoBrowser`.
- **Docs** — architecture/feature map/decisions, structure, AI engine, security, migration, development guides,
  documentation index, shared Claude/Codex rules in `AGENTS.md` and `CLAUDE.md`.

## Bugs fixed

1. Late job writes after stale recovery could overwrite a newer attempt (fencing).
2. Worker service health aged out during long renders (Codex).
3. HTTPS exposed the no-login UI on all interfaces by default (Codex: loopback; now LAN needs a password).
4. Root `backup.ps1` (ZIP) could not back up files over 2 GB (models, 10 GB here) and did not include settings.
5. Migration/backup scripts failed when a GNU tar was earlier on PATH (`tar: Cannot connect to C: resolve failed`).
6. Unhandled API errors lost their traceback in logs.

## Compatibility

- API: no route, field or status code removed or renamed. Added `/api/ai/providers`, `/access`, `result.error_category`.
- Database: **no schema change**; record ids, job kinds and history untouched. `fail()` merges `error_category` into an
  existing JSON result with SQLite `json_set` (partial results stay).
- Storage: no path moved; everything still derives from `DATA_DIR`. Restore puts `data\` back at the same place, so
  stored relative paths keep working without repair.
- Configuration: all existing variables unchanged; new optional `STUDIO_ACCESS_TOKEN`. Note: HTTPS is now
  localhost-only unless `-Lan` (or `STUDIO_BIND` + token) is used.
- Migration: `scripts\export-migration.ps1` / `import-migration.ps1` and `scripts\restore.ps1` (old ZIPs) still work.

## Performance

No speculative optimisation. Measured: the provider inventory answers in about 2.3 s natively when Ollama is
unreachable (bounded by the adapters' own timeouts; parallel checks instead of sequential). The polling hook stops
refreshing in hidden tabs (fewer API/SQLite reads; not benchmarked). No model loading or FFmpeg path was changed.

## Remaining technical debt

- Attempt-specific work/output folders (a lost-claim worker still shares `data/jobs/<id>/work` until it stops).
- `app/api.py` (962 lines), `app/master.py` (949), `app/approvals.py` (1021), `app/telegram/handlers.py` (1132) and
  `frontend/src/pages/MovieStudio.jsx` (1297) are large; split at tested seams with route-contract tests.
- Scheduled ticks (publisher, approvals, scheduler, supervisor) run in the worker process; consider a separate
  scheduler loop if render load delays them.
- Frontend: more pages still poll with their own `setInterval`; move them to `usePolling` page by page.
  UI language strings are split over several `i18n_*.js` files; backend and frontend each list languages.
- The UI does not yet show `/api/ai/providers` or `error_category` (API only).
- URL-import downloader egress/DNS-rebinding hardening; LAN password is a shared secret, not per-user accounts.
- No frontend unit tests or type checks are configured.
