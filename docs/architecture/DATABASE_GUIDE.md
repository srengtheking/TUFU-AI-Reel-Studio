# Database and storage guide

SQLite is the authoritative store for jobs, projects and approvals. `app/db.py` owns the migration list and connection helpers. `app/repository.py` owns job and asset access. Feature modules own their domain queries. The worker claims jobs inside an immediate transaction and records a job heartbeat. The worker also refreshes its service-health file during active renders.

Append migrations, preserve record IDs and test both old-schema upgrades and fresh installs. Keep database paths relative to configured `DATA_DIR`; preserve the paths that existing media and workflow records depend on. Source files, original uploads, generated outputs and caches have different lifetimes. Use existing storage helpers before adding an independent cache or cleanup policy.

See [migration](../migration/MIGRATION_GUIDE.md) for backups and restores.
