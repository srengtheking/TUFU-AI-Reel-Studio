# Security guide

## Network access

- **Default: this computer only.** HTTP and HTTPS bind to `127.0.0.1` (`STUDIO_BIND`). The UI has no user accounts.
- **Private network (phone, second PC):** run `.\setup.ps1 -Https -Lan` (or `scripts\start-studio.ps1 -Https -Lan`).
  It sets `STUDIO_BIND=0.0.0.0` and creates a random `STUDIO_ACCESS_TOKEN` in `.env` (shown once on screen, never
  logged). Every request then needs the access password: browsers enter it once on `/access` (HttpOnly,
  SameSite=Lax cookie holding an HMAC of the password, Secure over HTTPS, 30 days); scripts send
  `Authorization: Bearer <token>`. `/api/health` stays open for Docker health checks. Wrong passwords are slowed down.
- Starting with a non-loopback `STUDIO_BIND` and no password of 12+ characters is **refused** by the start scripts,
  and the app refuses a password shorter than 12 characters.
- Use HTTPS with `-Lan` (the password crosses the network). Put `tls/cert.pem` and `tls/key.pem` in place first
  ([setup](SETUP_GUIDE.md)). Never forward the port on your router or expose the studio to the internet: the password
  protects a trusted home/office network, not a public server. For access from outside, use a VPN to your network.
- Undo LAN mode: set `STUDIO_BIND=127.0.0.1` in `.env` and restart.

## Secrets

- `.env`, `tls/`, `data/` (database, vault key, voices, media), backups and migration payloads are gitignored and
  excluded from the Docker build context. CI scans tracked files for private keys and token patterns.
- Account tokens are stored encrypted in the vault (`app/vault.py`); the Telegram bot token is never logged
  (httpx request logging is lowered). `Settings` hides `STUDIO_ACCESS_TOKEN` from `repr`.
- Backups made by `backup.ps1` are encrypted (AES-256-CBC + HMAC-SHA256, PBKDF2 200 000 rounds). Keep the passphrase
  apart from the drive that holds the backup. `backup.ps1 -Plain` makes an unencrypted ZIP: treat it as private.

## Requests, uploads and URLs

- Responses carry `X-Request-ID`, `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`,
  `X-Frame-Options: SAMEORIGIN`. Unhandled errors return a generic message; details and traceback stay in the server
  log with the request id and failure category. Uvicorn access logs are off (OAuth codes appear in query strings).
- Uploads: signature + ffprobe validation, size/count/duration limits, generated storage paths, original files kept.
  Media is served only from intended output folders (no path traversal).
- URL import (`app/net.py`, `app/importer.py`) checks scheme and resolved addresses. Third-party downloader egress and
  DNS rebinding hardening remain open items (see the refactoring report).

## Publishing and automation

- Nothing is published without approval (`REQUIRE_PUBLISH_APPROVAL=true`, Telegram-only approval channel by
  default, paired owner ids only). Emergency stop blocks new work and uploads.
- A restored backup starts with the agent **held** (no new work, no publishing) until the owner resumes it, so two
  computers never publish from the same data. Stop the old computer's studio before starting the new one.
- Voice cloning requires the owner's consent statement; paid AI and paid promotion are off by default.
