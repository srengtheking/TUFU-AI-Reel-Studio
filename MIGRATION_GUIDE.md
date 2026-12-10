# Moving TUFU AI Studio to a new Windows computer

## Recommended: backup, clone, setup

**Old computer** (in the project folder, PowerShell):

```powershell
.\backup.ps1 -Destination E:\tufu-backups
```

- Packs `data\` (database, projects, characters, movie projects, media, voices and voice references, Sound Director
  assets, tutorials, publishing and approval history, pending jobs, logs), `.env`, `tls\` and local AI models under
  `data\models`, then encrypts everything into one file with a passphrase you choose (12+ characters).
- Writes `tufu-backup-<time>.json` (manifest with checksums) and `tufu-backup-<time>-data.enc`.
- The studio, worker and Telegram bot are stopped while packing (consistent database) and started again.
- Options: `-ExcludeModels` (smaller; re-install models later), `-IncludeOllama` (adds the Ollama model volume),
  `-Destination backups` (default: inside the project, `backups\`).

**Stop the studio on the old computer** before you start the new one (`scripts\stop-studio.ps1`): two computers must
never run the same Telegram bot or publisher.

**New computer** (Docker Desktop and Git installed):

```powershell
git clone <repository-url>
cd tufu-ai-reel-studio
.\setup.ps1
```

`setup.ps1` finds the newest backup in `<project>\backups\`, `..\tufu-backups\` or `X:\tufu-backups\` on any drive
(the external disk), asks once, verifies checksums and the encryption tag, asks for the passphrase and restores:

- `data\` goes back exactly as it was (same paths and ids, so media links, projects and jobs keep working);
- `.env` and `tls\` are restored only if the new checkout does not have them yet;
- an existing database is never overwritten (`scripts\restore-backup.ps1 -Force` keeps the old folder as
  `data-before-restore-<time>`).

It then detects the GPU (verified NVIDIA → GPU profile, otherwise CPU), builds the images, starts the services,
checks `/api/health` and opens the studio. Options: `-Restore <manifest>`, `-NoRestore`, `-Yes`, `-Cpu`, `-Gpu`,
`-Https`, `-Lan` ([security](SECURITY_GUIDE.md)).

After the restore the agent is **on hold** (no new work, no publishing). Check projects, media, voices and pending
approvals, then press *Resume* in AI Master Agent. On an NVIDIA computer run `scripts\check-gpu.ps1` once to verify
the GPU inside Docker; the old computer's GPU verification is not carried over. With `-IncludeOllama` restore the
Ollama volume with `scripts\restore-backup.ps1 -Manifest <file> -RestoreOllama -Force` after the first build, or pull
the models again (`docker compose exec ollama ollama pull qwen2.5:3b`).

## Other paths

- **Full encrypted migration including the source snapshot** (old computer is marked as migrated and refuses to
  start): [NEW_COMPUTER_MIGRATION_GUIDE.md](NEW_COMPUTER_MIGRATION_GUIDE.md) with `scripts\export-migration.ps1` and
  `scripts\import-migration.ps1` (imports into an empty folder).
- **Old unencrypted data ZIPs** (`backups\tufu-data-*.zip` from `scripts\backup.ps1` or `backup.ps1 -Plain`): restore
  with `scripts\restore.ps1 -Archive backups\<file>.zip`. They do not contain `.env`; ZIP cannot hold files over 2 GB
  on Windows PowerShell 5.1, so use the encrypted backup when models are large.
- **Database snapshots** inside the app (`/api/backups`, `data/backups`) protect against a bad change on the same
  computer; they are not a migration.

Keep the old drive and the encrypted backup until the new computer has been checked.
