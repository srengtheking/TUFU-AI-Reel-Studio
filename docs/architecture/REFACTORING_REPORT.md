# Refactoring report

Baseline `001e72d`. See [architecture](ARCHITECTURE.md) for the audit and responsibility map.

- Moved job dispatch and AI-video fallback functions from the worker lifecycle module into `app/job_handlers.py`. Persisted job names and the worker entry point still resolve the same handlers.
- Moved sidebar navigation and its local preferences into `frontend/src/components/SideNav.jsx`. Existing hash routes and language keys are retained.
- Fixed the worker’s service heartbeat during active jobs and added a regression check. The SQLite schema and all data directories retain their existing layout.
- Changed the HTTPS default to loopback, retaining explicit private-network configuration. Documented access controls for wider use and added a tracked credential-pattern check to CI.
- Added a root backup entry point for the existing data ZIP and reused verified GPU selection and readiness checks in setup. The encrypted import/export workflow still uses the migration scripts.
- Added request IDs and route-template diagnostics, and disabled raw access logs in the standard startup commands.

The initial focused baseline passed 57 tests, lint and the frontend build. See [test results](../testing/TEST_REPORT.md) for final verification. No performance optimization or model benchmark is claimed for these changes.

Remaining work includes queue claim fencing and attempt-specific output staging, splitting the legacy API and Master Agent at tested seams, normalizing capability and license metadata, moving scheduled orchestration out of the render lifecycle, and exercising restored production media on target NVIDIA hardware. Restoring data remains an explicit operation, with encrypted import into an empty target to keep the existing checkout and data recoverable.
