# Development guide

Use a dedicated branch and isolated data storage. For the Windows installation, see [setup](SETUP_GUIDE.md). Native development uses the existing Python 3.12+ requirements and Node package lock. The dependency installation and provider prerequisites are in [README](../../README.md).

Run the same checks used by CI:

```powershell
python -m ruff check app tests scripts
python -m pytest -q -m 'not online and not ollama'
npm.cmd --prefix frontend run build
.\setup.ps1 -Cpu -ValidateOnly
.\setup.ps1 -Cpu -Https -ValidateOnly
.\setup.ps1 -Gpu -Https -ValidateOnly
```

Use separate Compose project names, ports and volumes for integration checks. Keep account credentials absent, publishing disabled and Telegram polling disabled in test instances. Fixtures generate synthetic clips and use isolated SQLite databases. Record skipped hardware and live provider checks explicitly.
