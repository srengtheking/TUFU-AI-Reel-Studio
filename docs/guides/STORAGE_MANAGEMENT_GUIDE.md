# Storage management guide / មគ្គុទ្ទេសក៍ទំហំផ្ទុក

## What exists
- **Hardware page → Storage**: usage per category of `DATA_DIR` (models, projects, assets, cache, backups, tests) with
  soft budgets (`STORAGE_BUDGET_<CATEGORY>_GB`), free space of the data drive and the reserve.
- **Hardware page → Drives (Windows)**: every fixed drive with total/free GB from the host snapshot (★ = project drive),
  the physical disks, and Docker's own disk use (images, containers, volumes, build cache).
- **Free-space guard**: below `MIN_FREE_DISK_GB` (default 30 GB) heavy jobs pause with a clear message and resume by
  themselves when space returns. Lower it on a small disk, raise it before big model downloads.
- **Cleanup**: "Preview" lists exactly what would be deleted (temporary files older than 24 h, caches older than 14 days)
  before anything happens; "Clean" needs a click. Finished videos, approved/published content, uploads, characters,
  voice references, backups, models, databases and credentials are never touched.

## Rules
- Nothing is moved between drives automatically. To move `data\`, stop the studio, copy, verify, change the Compose
  bind mount, start, and keep the old copy until verified (see MIGRATION_GUIDE.md).
- Never run `docker system prune -a --volumes`: it would also delete other applications' containers and volumes (this PC
  has an `oracle12c` container). Use `docker builder prune` only for build cache if needed.
- New model downloads need the owner's approval (`MODEL_DOWNLOAD_APPROVAL_REQUIRED`).

## Measured on 2026-12-12
Data drive D: 220 GB, 81.1 GB free (reserve 30 GB). `data\`: models 10.0 GB, projects 2.63 GB, assets 0.86 GB,
cache 0.13 GB, backups 0, tests 0.45 GB. Docker: images 24.9 GB, containers 5.3 GB (reclaimable 5.3 GB is the stopped
`oracle12c` container of another app: **keep**), volumes 1.93 GB, build cache 7.85 GB (590 MB reclaimable).
`data\` in total (du): 16 GB. Native AI outside `data\`: ComfyUI models 9.2 GB (Wan 2.1 T2V 1.3B),
`..\tufu-local-ai\imagegen-venv` 4.6 GB, native Ollama models 3.2 GB (gemma3:4b). Development: `.venv` 389 MB,
`.venv312` 397 MB, `.venv-oldpc` 584 MB, `frontend\node_modules` 119 MB, `.git` 6 MB.
Built-in cleanup preview: 0 files to clean (no temporary files older than 24 h, no caches older than 14 days).
Manual cleanup candidates (owner decision, nothing deleted): `.venv312` (same Python 3.12 environment as the rebuilt
`.venv`, ~0.4 GB), `.venv-oldpc` (old PC's environment, ~0.6 GB), `.venv-broken-20261212` (empty stub), two incomplete
faster-whisper folders (`data\models\models--Systran--faster-whisper-base` and `-small`, 5 MB each: config/tokenizer
only, no `model.bin`), Docker build cache (590 MB reclaimable with `docker builder prune`).

## ខ្មែរ (សង្ខេប)
- ទំព័រ Hardware បង្ហាញទំហំដែលប្រើតាមប្រភេទ និងថាសទាំងអស់របស់ Windows។
- បើទំហំទំនេរតិចជាង 30 GB ការងារធ្ងន់ផ្អាក ហើយបន្តវិញដោយខ្លួនឯង។
- ការសម្អាតបង្ហាញបញ្ជីឯកសារមុនលុបជានិច្ច ហើយមិនដែលលុបវីដេអូ ម៉ូដែល សំឡេងយោង ឬ backup ឡើយ។
- កុំប្រើ `docker system prune -a --volumes` ព្រោះវាលុបទិន្នន័យកម្មវិធីផ្សេងទៀតផង។
