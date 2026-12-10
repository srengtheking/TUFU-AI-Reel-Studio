# API guide

The local FastAPI instance serves its schema at `/openapi.json` and documentation at `/docs`. HTTP defaults to `http://localhost:8090`. The optional HTTPS stack serves the same routes.

- `GET /api/health` reports local application and worker health.
- `POST /api/jobs` accepts the original multipart submission. The editor also uses feature-specific JSON endpoints and separate uploads.
- `GET /api/jobs/{id}` returns persistent status, progress and outputs. Preserve job identifiers across retries and restarts.
- Publish requests, owner decisions and platform delivery are separate operations. See [Telegram approval setup](../guides/TELEGRAM_BOT_SETUP.md).

Write new application behavior in the owning feature and keep HTTP handlers small. Preserve existing status codes, media URLs, supported language codes and compatible response fields. Extend OpenAPI through typed request and response declarations when introducing an endpoint.
