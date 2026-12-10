# Windows migration

Choose a fresh install for the latest Git source. Use the encrypted transfer workflow when you need existing projects, settings, generated media, credentials, voice references or model files. The migration archive carries the source snapshot from the old computer along with its data.

1. Read the [full encrypted transfer procedure](NEW_COMPUTER_MIGRATION_GUIDE.md). Export to a private external drive. Use `-IncludeModels` for models under the project data directory and `-IncludeOllama` for the existing Ollama volume if needed. Keep the passphrase separately.
2. Verify the package with `scripts\import-migration.ps1 -Manifest <manifest> -Target <empty-folder> -VerifyOnly`, using the script copied with the archive. Import into an empty folder. Use `-RestoreOllama` only when intentionally restoring that model volume.
3. After import, keep the old instance stopped. Check the restored data and Git revision before starting the destination. Keep automation paused while checking pending approvals and publishing history. See [Windows setup](../guides/SETUP_GUIDE.md) for starting and GPU checks.
4. For a local data-only backup, run `.\backup.ps1` and restore it using `scripts\restore.ps1`. Treat the ZIP as private since it contains the data directory and may include the key needed to decrypt saved credentials. The scripts quiesce running data writers, including Telegram. Use the encrypted workflow for moving data and models between computers.

Verify projects, media, local models, backup integrity and pending approvals before relying on the new machine. Keep the original drive and encrypted backup until that check is complete.
