# Windows setup

Install Git and Docker Desktop with Linux containers enabled. Start Docker Desktop and wait for the engine to report ready. From PowerShell:

```powershell
git clone https://github.com/srengtheking/TUFU-AI-Reel-Studio.git
cd TUFU-AI-Reel-Studio
.\setup.ps1
curl.exe --fail http://localhost:8090/api/health
```

Open http://localhost:8090. The setup command validates Compose, copies the safe configuration template on first run, detects the hardware, builds the image when it is missing or its source changed, and starts the stack. It uses your existing configuration on later runs. Allow network access for the first base-image and dependency downloads. Manual rendering can use your own script and media with narration disabled.

- Run `.\setup.ps1 -ValidateOnly` to validate the CPU Compose configuration without writing settings or starting services.
- For an NVIDIA machine, verify Docker GPU access with `.\scripts\check-gpu.ps1` first; `.\setup.ps1` then uses it by itself. Without GPU access in Docker, GPU AI runs as Windows programs ([hardware](docs/HARDWARE_OPTIMIZATION.md)). See [NVIDIA setup](NVIDIA_GPU_SETUP_GUIDE.md).
- Ollama and other AI model weights are opt-in. See [provider setup](PROVIDERS.md).
- For a move with existing data, read the [migration guide](MIGRATION_GUIDE.md) before starting the new copy.

## HTTPS on this computer

Place a PEM certificate chain at `tls/cert.pem` and its unencrypted private key at `tls/key.pem`. Use a certificate clients trust with a Subject Alternative Name matching the hostname or LAN IP they use. You can set `STUDIO_TLS_DIR` in `.env` to point to another certificate directory.

```powershell
.\setup.ps1 -Https
```

HTTPS opens on this computer only: `https://localhost:8090`. For later starts, use `.\scripts\start-studio.ps1 -Https`. Add `-Gpu` when using the NVIDIA configuration.

The studio has no login and refuses to answer when its port is open to a network. If using OAuth callbacks, configure `PUBLIC_BASE_URL` and the provider’s registered redirect URI for the address you use.
