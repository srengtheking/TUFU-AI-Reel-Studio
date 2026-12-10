# Windows setup

Install Git and Docker Desktop with Linux containers enabled. Start Docker Desktop and wait for the engine to report ready. From PowerShell:

```powershell
git clone https://github.com/srengtheking/TUFU-AI-Reel-Studio.git
cd TUFU-AI-Reel-Studio
.\setup.ps1
curl.exe --fail http://localhost:8090/api/health
```

Open http://localhost:8090. The setup command validates Compose, copies the safe configuration template on first run, and builds and starts the CPU stack. It uses your existing configuration on later runs. Allow network access for the first base-image and dependency downloads. Manual rendering can use your own script and media with narration disabled.

- Run `.\setup.ps1 -ValidateOnly` to validate the CPU Compose configuration without writing settings or starting services.
- For an NVIDIA machine, verify Docker GPU access with `.\scripts\check-gpu.ps1` before using `.\setup.ps1 -Gpu`. See [NVIDIA setup](NVIDIA_GPU_SETUP_GUIDE.md).
- Ollama and other AI model weights are opt-in. See [provider setup](PROVIDERS.md).
- For a move with existing data, read the [migration guide](MIGRATION_GUIDE.md) before starting the new copy.
