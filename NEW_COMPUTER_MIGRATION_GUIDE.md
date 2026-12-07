# Moving TUFU AI Studio to a new computer

Tested 2026-12-07 on a small sample project (export → copy → import into a different folder, wrong passphrase
rejected, existing folder kept). **Not yet run with the real data or on the new PC.**

## What moves

One encrypted file (AES-256-CBC, HMAC-SHA256 integrity tag, key from your passphrase with PBKDF2-SHA256 200,000
rounds) plus a checksum manifest:

- Source code (without `.venv`, `node_modules`, build output, caches).
- `data\studio.db`: movie projects, screenplays, story memory, characters, agent memory, approvals, publishing history,
  analytics, revenue records, Telegram pairing, social account connections (tokens stay encrypted with
  `data\secret.key`, which moves too).
- `.env` (settings and secrets), finished videos and reels, uploaded assets.
- Optional: `-IncludeModels` (data\models, about 9.5 GB here) and `-IncludeOllama` (Ollama models volume), so the new
  PC needs no model downloads.

Not moved: temporary files, caches, per-job work folders, test renders, logs.

## On the old PC

```powershell
powershell -ExecutionPolicy Bypass -File scripts\export-migration.ps1 -Destination E:\tufu-move -IncludeModels -IncludeOllama
```

The script, in order:

1. Puts the agent in **emergency stop** (nothing publishes, no new work) and stops the studio, worker and Telegram bot,
   so the old PC cannot publish or answer approvals any more. This prevents duplicate publishing.
2. Packs and encrypts. Asks for a passphrase (12+ characters). Keep it safe; it is not stored anywhere.
3. Writes `data\MIGRATED_AWAY.txt`: `scripts\start-studio.ps1` then refuses to start on the old PC.

Copy the whole destination folder (it contains `import-migration.ps1` and `lib\`) to the new PC.

## On the new PC

1. Install Docker Desktop (WSL2 engine) and, for the GPU, the NVIDIA driver (see NVIDIA_GPU_SETUP_GUIDE.md).
2. Import (any drive letter):

```powershell
powershell -ExecutionPolicy Bypass -File import-migration.ps1 -Manifest tufu-XXXX-manifest.json -Target D:\tools\tufu-ai-reel-studio -RestoreOllama
```

   It checks every file's SHA-256, verifies the integrity tag before decrypting, compares the file count, and only then
   unpacks. A non-empty target is refused unless `-Force` (then the old folder is kept, renamed). `-VerifyOnly` checks
   without unpacking.

3. Check and start:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\check-gpu.ps1
```

```powershell
powershell -ExecutionPolicy Bypass -File scripts\start-studio.ps1
```

4. Open http://localhost:8090: Hardware page, movie projects, approval history, Telegram page.
5. Resume the agent yourself (AI Master Agent page or Telegram). It stays stopped until you do.
6. Optional: `scripts\install-autostart.ps1`.

## Rollback (stay on the old PC)

On the old PC: delete `data\MIGRATED_AWAY.txt`, run `scripts\start-studio.ps1`, resume the agent. Do not run both PCs
with the same Telegram bot and social accounts at the same time.

## Autostart and daily control

| Script | What it does |
|---|---|
| `scripts\start-studio.ps1` | waits for Docker Desktop (starts it), picks CPU or verified NVIDIA, starts studio/worker/telegram/ollama, waits for `/api/health`; log `data\logs\startup.log` |
| `scripts\stop-studio.ps1` | graceful stop; running jobs are re-queued and resume next start |
| `scripts\restart-studio.ps1` | stop + start |
| `scripts\install-autostart.ps1` | Task Scheduler task at your Windows login (current user, no password stored, 60 s delay) |
| `scripts\remove-autostart.ps1` | removes that task |
| `scripts\check-hardware.ps1` | CPU, RAM, GPUs, disk, WSL, Docker, expected profile |
| `scripts\check-gpu.ps1` | NVIDIA driver → WSL2 → Docker GPU → NVENC, step by step |
| `scripts\benchmark-hardware.ps1` | measured encode speed (CPU/NVENC), Ollama tokens/s, CUDA test |

After a restart, queued and interrupted jobs continue (scene and chapter checkpoints are kept), pending Telegram
approvals stay pending, and the publishing queue continues. An agent you paused or stopped stays paused or stopped.
Port 8090 is bound to 127.0.0.1 only.
