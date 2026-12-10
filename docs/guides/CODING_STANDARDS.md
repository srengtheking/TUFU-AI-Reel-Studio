# Coding standards

- Add work to the owning feature package. Reuse provider adapters, the existing worker, hardware profiles and the language registry.
- Keep API handlers focused on request validation and response mapping. Use typed Pydantic schemas for new boundaries and preserve response fields, status codes and hash routes.
- Prefer SQLite parameter binding and short explicit transactions. Append migrations and test upgrading an older schema and reopening it.
- Keep original uploads intact. Use generated identifiers, validated paths and argument arrays for media processes. Keep model weights and TLS files outside Git.
- Add regression tests for behavior changes. Run Ruff, focused tests and the frontend build where applicable, then the full regression suite before merging.
- Record evidence in TEST_REPORT.md and leave a concrete next task in NEXT_TASK.md.
