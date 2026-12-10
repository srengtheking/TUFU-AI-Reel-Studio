# Security guide

HTTP and optional HTTPS bind to loopback by default. Certificates and keys are mounted read-only into the HTTPS service. Trust a certificate that covers the hostname or IP clients use. Keep keys and external account credentials out of Git and container build contexts. The normal build excludes local data and recognized backup files.

The UI has no login. For access from another device, run a reverse proxy on the studio host with identity enforcement and TLS, or use an authenticated private VPN with a firewall policy that admits only authorized devices. Keep the upstream on loopback and avoid direct port forwarding. Changing `STUDIO_BIND` makes access control the deployer’s responsibility. TLS protects transport and leaves application permissions unchanged.

Treat uploads, imported URLs, captions and provider errors as untrusted. Use generated local paths, signature and ffprobe validation, and the existing URL import checks. Third-party downloader egress and DNS behavior warrant further hardening. Keep Telegram paired-owner controls and approval checks enabled. Keep publisher tokens in the existing vault and store encrypted migration archives and passphrases separately.

CI checks common credential signatures and private-key markers. Review new credentials and sensitive artifacts separately because a pattern scan cannot establish their absence.

HTTP responses include a server-generated `X-Request-ID`. Debug-level request diagnostics use the route template, method, status and elapsed time. The Docker and development startup commands disable Uvicorn's raw access log so query values such as OAuth codes stay out of normal access logs.
