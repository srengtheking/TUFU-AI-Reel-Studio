# Windows setup

Install Git and Docker Desktop with Linux containers enabled. Start Docker Desktop and wait for the engine to report ready. From PowerShell:

```powershell
git clone https://github.com/srengtheking/TUFU-AI-Reel-Studio.git
cd TUFU-AI-Reel-Studio
.\setup.ps1
curl.exe --fail http://localhost:8090/api/health
```

Setup validates Compose, copies the safe configuration template on first run, builds and starts the studio, and opens it after the health check. Fresh installs use CPU. Setup uses the saved GPU verification on later runs. Use `-Cpu` to force CPU or `-NoBrowser` for unattended startup. Allow network access for the first base-image and dependency downloads.

- Run `.\setup.ps1 -Cpu -ValidateOnly` to validate the CPU Compose configuration without writing settings or starting services.
- For an NVIDIA machine, verify Docker GPU access with `.\scripts\check-gpu.ps1` before using `.\setup.ps1 -Gpu`. See [NVIDIA setup](NVIDIA_GPU_SETUP_GUIDE.md).
- Ollama and other AI model weights are opt-in. See [provider setup](../architecture/PROVIDERS.md).
- For a move with existing data, read the [migration guide](../migration/MIGRATION_GUIDE.md) before starting the new copy.

## HTTPS on your local network

Place a PEM certificate chain at `tls/cert.pem` and its unencrypted private key at `tls/key.pem`. Use a certificate clients trust with a Subject Alternative Name matching the hostname or LAN IP they use. You can set `STUDIO_TLS_DIR` in `.env` to point to another certificate directory.

```powershell
.\setup.ps1 -Https
```

HTTPS defaults to `https://localhost:8090` with a certificate for `localhost`. For later starts, use `.\scripts\start-studio.ps1 -Https`. Add `-Gpu` when using the NVIDIA configuration.

The studio has no login. For remote access, keep the studio bound to loopback and put an authenticated HTTPS reverse proxy on the same host. Restrict the firewall to the proxy or a private VPN. The `STUDIO_BIND=0.0.0.0` override is available for controlled deployments with access enforced before traffic reaches the studio. See [security](../architecture/SECURITY_GUIDE.md) for the boundary, including OAuth callbacks.
