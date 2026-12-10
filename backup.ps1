# Back up TUFU AI Studio on this computer: database, media, projects, voices, Sound Director assets, tutorials,
# settings (.env), TLS certificates and local AI models, in ONE encrypted file (AES-256 + HMAC, passphrase) with a
# small manifest next to it. A fresh clone restores it with .\setup.ps1 (see MIGRATION_GUIDE.md).
#
#   .\backup.ps1                                  # to .\backups (encrypted; asks for a passphrase)
#   .\backup.ps1 -Destination E:\tufu-backups     # straight to an external drive (setup.ps1 finds X:\tufu-backups)
#   .\backup.ps1 -ExcludeModels                   # smaller; models are re-installed on the new PC
#   .\backup.ps1 -IncludeOllama                   # also the Ollama model volume (qwen2.5 etc.)
#   .\backup.ps1 -Plain                           # old behaviour: unencrypted data ZIP without settings
#
# The studio, worker and Telegram bot are stopped while packing (consistent database) and started again afterwards.
[CmdletBinding()]
param(
    [string]$Destination = "backups",
    [switch]$ExcludeModels,
    [switch]$IncludeOllama,
    [switch]$NoStop,
    [switch]$Plain
)
$ErrorActionPreference = "Stop"
if ($Plain) {
    & "$PSScriptRoot\scripts\backup.ps1" -Destination $Destination -NoStop:$NoStop
    exit $LASTEXITCODE
}
. "$PSScriptRoot\scripts\lib\tufu-common.ps1"
$root = Get-TufuRoot
if (-not (Test-Path (Join-Path $root "data"))) { throw "No data folder at $root\data" }
if (-not [IO.Path]::IsPathRooted($Destination)) { $Destination = Join-Path $root $Destination }
New-Item -ItemType Directory -Force -Path $Destination | Out-Null
$Destination = (Resolve-Path $Destination).Path
$stamp = Get-Date -Format "yyyyMMdd-HHmmss"

$pass = Read-TufuPassphrase "Choose a backup passphrase (12+ characters; you need it to restore)"
if ($pass.Length -lt 12) { throw "Use a passphrase of at least 12 characters." }
if (-not $env:TUFU_MIGRATION_PASSPHRASE) {
    $again = Read-TufuPassphrase "Repeat the passphrase"
    if ($again -ne $pass) { throw "The passphrases do not match. Nothing was written." }
}

$work = Join-Path $Destination "staging-$stamp"
New-Item -ItemType Directory -Force -Path $work | Out-Null
$running = @()
Push-Location $root
try {
    if (-not $NoStop) {
        $running = @(& docker compose ps --services --status running studio worker telegram 2>$null)
        if ($LASTEXITCODE -ne 0) { $running = @() }
        if ($running.Count) {
            & docker compose stop @running
            if ($LASTEXITCODE -ne 0) { throw "Could not stop all data writers. No backup was created." }
            Write-TufuLog "Stopped for a consistent backup: $($running -join ', ')" "backup"
        }
    }
    $exclude = @("./data/tmp", "./data/cache", "./data/locks", "./data/regress", "./data/bench", "./data/jobs/*/work",
                 "./data/*.alive", "./data/MIGRATED_AWAY.txt", "./data/RESTORED_FROM_BACKUP*")
    if ($ExcludeModels) { $exclude += "./data/models" }
    $items = @("./data")
    foreach ($extra in @(".env", "tls")) { if (Test-Path (Join-Path $root $extra)) { $items += "./$extra" } }
    $tarArgs = @("-cf", (Join-Path $work "data.tar"))
    foreach ($e in $exclude) { $tarArgs += "--exclude=$e" }
    $tarArgs += @("-C", $root) + $items
    Write-TufuLog "Packing $($items -join ', ') (models included: $(-not $ExcludeModels))" "backup"
    & (Get-TufuTar) @tarArgs
    if ($LASTEXITCODE -ne 0) { throw "tar failed ($LASTEXITCODE)" }
    if ($IncludeOllama) {
        $vol = (& docker volume ls --format "{{.Name}}" | Where-Object { $_ -match "ollama$" } | Select-Object -First 1)
        if ($vol) {
            & docker run --rm -v "${vol}:/src:ro" -v "${work}:/out" --entrypoint tar tufu-reel-studio:local -cf /out/ollama-volume.tar -C /src .
            if ($LASTEXITCODE -ne 0) { throw "Could not export the Ollama volume $vol" }
        } else { Write-TufuLog "No Ollama volume found; skipped" "backup" }
    }
} finally {
    if ($running.Count) { & docker compose start @running | Out-Null; Write-TufuLog "Restarted: $($running -join ', ')" "backup" }
    Pop-Location
}

$commit = ""
try { $commit = (& git -C $root rev-parse HEAD 2>$null) } catch { }
$manifest = [ordered]@{ format = "tufu-backup-1"; created = (Get-Date).ToString("o"); source_computer = $env:COMPUTERNAME
    git_commit = "$commit"; include_models = (-not $ExcludeModels); include_ollama = [bool]$IncludeOllama; parts = @() }
foreach ($f in (Get-ChildItem $work -File)) {
    $enc = Join-Path $Destination ("tufu-backup-$stamp-" + $f.BaseName + ".enc")
    $sha = Get-Sha256 $f.FullName
    Write-TufuLog "Encrypting $($f.Name) ($([math]::Round($f.Length/1MB,1)) MB)" "backup"
    Protect-TufuFile $f.FullName $enc $pass
    $manifest.parts += [ordered]@{ name = $f.Name; file = (Split-Path -Leaf $enc); tar_sha256 = $sha; tar_bytes = $f.Length
        enc_sha256 = (Get-Sha256 $enc); enc_bytes = (Get-Item $enc).Length }
    Remove-Item -LiteralPath $f.FullName
}
Remove-Item -LiteralPath $work -Recurse -Force
$mpath = Join-Path $Destination "tufu-backup-$stamp.json"
$manifest | ConvertTo-Json -Depth 5 | Set-Content -Path $mpath -Encoding UTF8
Write-TufuLog "Encrypted backup ready: $mpath" "backup"
Write-Host ""
Write-Host "To move to a new computer: copy tufu-backup-$stamp.json and its .enc file(s) to <new project>\backups\"
Write-Host "or to a drive folder X:\tufu-backups\, then on the new computer: git clone ... ; cd tufu-ai-reel-studio ; .\setup.ps1"
Write-Host "Stop the studio on this computer before starting the new one (one Telegram bot and publisher at a time)."
