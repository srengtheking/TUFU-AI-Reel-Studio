# Restore an encrypted backup made by .\backup.ps1 into this checkout (setup.ps1 calls this automatically on a
# fresh clone). Verifies checksums and the encryption integrity tag before anything is written. An existing
# non-empty data folder is never overwritten: it is kept as data-before-restore-<time> only with -Force.
# Existing .env / tls are kept; the backup's copies are restored only where none exist yet.
# The restored studio starts with the agent on hold (no new work, no publishing) until you check it and resume.
#
#   powershell -ExecutionPolicy Bypass -File scripts\restore-backup.ps1 -Manifest X:\tufu-backups\tufu-backup-XXXX.json [-Force]
param([Parameter(Mandatory = $true)][string]$Manifest, [switch]$Force, [switch]$RestoreOllama)
$ErrorActionPreference = "Stop"
. "$PSScriptRoot\lib\tufu-common.ps1"
$root = Get-TufuRoot
$Manifest = (Resolve-Path -LiteralPath $Manifest).Path
$pkgDir = Split-Path -Parent $Manifest
$m = Get-Content $Manifest -Raw -Encoding UTF8 | ConvertFrom-Json
if ($m.format -ne "tufu-backup-1") { throw "Not a TUFU backup manifest (format '$($m.format)'). Migration packages use scripts\import-migration.ps1." }
$data = Join-Path $root "data"
if ((Test-Path (Join-Path $data "studio.db")) -and -not $Force) {
    throw "data\ already holds a studio database. Nothing was restored. Use -Force to keep it as data-before-restore-<time> and restore."
}
foreach ($p in $m.parts) {
    $enc = Join-Path $pkgDir $p.file
    if (-not (Test-Path -LiteralPath $enc)) { throw "Missing part: $($p.file)" }
    if ((Get-Sha256 $enc) -ne $p.enc_sha256) { throw "Checksum mismatch: $($p.file) is damaged (copy it again)." }
}
Write-TufuLog "Backup files verified: $(Split-Path -Leaf $Manifest)" "restore"
$pass = Read-TufuPassphrase "Backup passphrase"
$tmp = Join-Path $root ("restore-tmp-" + [guid]::NewGuid().ToString("N").Substring(0, 8))
New-Item -ItemType Directory -Force -Path $tmp | Out-Null
try {
    foreach ($p in $m.parts) {
        $tar = Join-Path $tmp $p.name
        Unprotect-TufuFile (Join-Path $pkgDir $p.file) $tar $pass
        if ((Get-Sha256 $tar) -ne $p.tar_sha256) { throw "Checksum mismatch after decryption: $($p.name)" }
    }
    $unpacked = Join-Path $tmp "unpacked"
    New-Item -ItemType Directory -Force -Path $unpacked | Out-Null
    & (Get-TufuTar) -xf (Join-Path $tmp "data.tar") -C $unpacked
    if ($LASTEXITCODE -ne 0) { throw "Unpacking failed ($LASTEXITCODE)" }
    # no logging between moving the old folder away and moving the restored one in (the log lives in data\logs)
    $old = $null
    if (Test-Path $data) {
        $old = "$data-before-restore-$(Get-Date -Format yyyyMMdd-HHmmss)"
        Rename-Item $data $old
    }
    Move-Item (Join-Path $unpacked "data") $data
    if ($old) { Write-TufuLog "Previous data folder kept at $old" "restore" }
    foreach ($extra in @(".env", "tls")) {
        $src = Join-Path $unpacked $extra
        if ((Test-Path $src) -and -not (Test-Path (Join-Path $root $extra))) {
            Move-Item $src (Join-Path $root $extra)
            Write-TufuLog "Restored $extra" "restore"
        } elseif (Test-Path $src) { Write-TufuLog "Kept the existing $extra (the backup's copy was not applied)" "restore" }
    }
    $note = "Restored from $(Split-Path -Leaf $Manifest) (made $($m.created) on $($m.source_computer)) at $(Get-Date -Format o)."
    Set-Content -Path (Join-Path $data "RESTORED_FROM_BACKUP.txt") -Value $note -Encoding UTF8
    if ($RestoreOllama -and (Test-Path (Join-Path $tmp "ollama-volume.tar"))) {
        & docker volume create tufu-reel-studio_ollama | Out-Null
        & docker run --rm -v "tufu-reel-studio_ollama:/dst" -v "${tmp}:/in:ro" --entrypoint tar tufu-reel-studio:local -xf /in/ollama-volume.tar -C /dst
        if ($LASTEXITCODE -ne 0) { Write-TufuLog "Ollama volume not restored (build the image first, then re-run with -RestoreOllama)" "restore" }
    }
    Write-TufuLog "Restore complete. The agent starts on hold: check projects and pending approvals, then press Resume." "restore"
} finally {
    Remove-Item -LiteralPath $tmp -Recurse -Force -ErrorAction SilentlyContinue
}
