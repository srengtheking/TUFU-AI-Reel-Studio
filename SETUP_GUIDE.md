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
- Ollama and other AI model weights are opt-in. See [provider setup](PROVIDERS.md).
- For a move with existing data, read the [migration guide](MIGRATION_GUIDE.md) before starting the new copy.

## HTTPS on your local network

Place a PEM certificate chain at `tls/cert.pem` and its unencrypted private key at `tls/key.pem`. Use a certificate clients trust with a Subject Alternative Name matching the hostname or LAN IP they use. You can set `STUDIO_TLS_DIR` in `.env` to point to another certificate directory.

```powershell
.\setup.ps1 -Https          # this computer only: https://localhost:8090
.\setup.ps1 -Https -Lan     # phones and other PCs on your network, with an access password
```

Without `-Lan`, HTTPS listens on `https://localhost:8090` only. With `-Lan` the studio listens on all interfaces and
creates a random access password (`STUDIO_ACCESS_TOKEN` in `.env`, shown once on screen). Open
`https://<studio-hostname-or-LAN-IP>:8090` on the other device and enter the password once per browser. Both settings
stay in `.env`, so later starts (`.\scripts\start-studio.ps1 -Https`, Windows autostart) keep them. Starting with
`STUDIO_BIND=0.0.0.0` but without a password is refused. Add `-Gpu` when using the NVIDIA configuration. To go back to
this computer only, set `STUDIO_BIND=127.0.0.1` in `.env` and restart. Never forward the port to the internet; see
[security](SECURITY_GUIDE.md).
