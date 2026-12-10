# Export TUFU AI Studio for a move to a new computer: source code, database (projects, characters, story memory,
# approvals, publishing history, analytics, revenue records, agent memory), settings (.env), media and, optionally,
# AI models and the Ollama models volume. Everything is in ONE encrypted file (AES-256 + HMAC, passphrase) with a
# checksum manifest next to it.
#
# Before packing, the agent is put in EMERGENCY STOP and the studio, worker and Telegram bot are stopped, so this PC
# can no longer publish or answer approvals. That prevents duplicate publishing once the new PC runs. This PC then
# refuses to start (data\MIGRATED_AWAY.txt) until you roll back on purpose.
#
# Usage (PowerShell, in the project folder):
#   powershell -ExecutionPolicy Bypass -File scripts\export-migration.ps1 -Destination E:\tufu-move [-IncludeModels] [-IncludeOllama]
# Rollback (stay on this PC): delete data\MIGRATED_AWAY.txt, run scripts\start-studio.ps1, resume the agent.
param(
  [string]$Destination = "migration",
  [switch]$IncludeModels,        # data\models (Whisper, image model, VoxCPM ...); large, but saves downloads
  [switch]$IncludeOllama,        # the Ollama models Docker volume (qwen2.5:3b about 2 GB)
  [switch]$NoStop,               # TESTING ONLY: do not stop services (database may be inconsistent)
  [string]$Root = "",
  [int]$Port = 8090
)
$ErrorActionPreference = "Stop"
. "$PSScriptRoot\lib\tufu-common.ps1"
if (-not $Root) { $Root = Get-TufuRoot }
$Root = (Resolve-Path $Root).Path
if (-not [IO.Path]::IsPathRooted($Destination)) { $Destination = Join-Path $Root $Destination }
New-Item -ItemType Directory -Force -Path $Destination | Out-Null
$stamp = Get-Date -Format "yyyyMMdd-HHmmss"
$work = Join-Path $Destination "staging-$stamp"
New-Item -ItemType Directory -Force -Path $work | Out-Null
$pass = Read-TufuPassphrase "Choose a migration passphrase (12+ characters; you need it on the new PC)"
if ($pass.Length -lt 12) { throw "Use a passphrase of at least 12 characters." }

Push-Location $Root
try {
  if (-not $NoStop) {
    try {
      $body = @{ mode = "stopped"; reason = "Migrating to a new computer ($stamp)" } | ConvertTo-Json
      Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:$Port/api/master/state" -ContentType "application/json" -Body $body -TimeoutSec 20 | Out-Null
      Write-TufuLog "Agent set to emergency stop (no publishing, no new work)" "migration"
    } catch { Write-TufuLog "Could not reach the studio to stop the agent ($($_.Exception.Message)); stopping containers anyway" "migration" }
    & docker compose stop studio worker telegram
    if ($LASTEXITCODE -ne 0) { throw "docker compose stop failed" }
    Write-TufuLog "Studio, worker and Telegram bot stopped" "migration"
  } else {
    Write-TufuLog "WARNING: -NoStop: services keep running; use only for tests" "migration"
  }

  $exclude = @(
    "./.venv", "./node_modules", "./frontend/node_modules", "./frontend/dist", "./.codex-runs", "./.git/lfs", "./backups",
    "./migration", "./data/tmp", "./data/cache", "./data/locks", "./data/regress", "./data/bench", "./data/logs",
    "./data/jobs/*/work", "./data/*.alive", "./data/MIGRATED_AWAY.txt", "*/__pycache__", "*.pyc"
  )
  if (-not $IncludeModels) { $exclude += "./data/models" }
  $destRel = $null
  if ($Destination.StartsWith($Root, [StringComparison]::OrdinalIgnoreCase)) { $destRel = "." + $Destination.Substring($Root.Length).Replace("\", "/") }
  if ($destRel) { $exclude += $destRel }
  $tarArgs = @("-cf", (Join-Path $work "payload.tar"))
  foreach ($e in $exclude) { $tarArgs += "--exclude=$e" }
  $tarArgs += @("-C", $Root, ".")
  Write-TufuLog "Packing project and data (models included: $IncludeModels)" "migration"
  & (Get-TufuTar) @tarArgs
  if ($LASTEXITCODE -ne 0) { throw "tar failed ($LASTEXITCODE)" }

  if ($IncludeOllama) {
    $vol = (& docker volume ls --format "{{.Name}}" | Where-Object { $_ -match "ollama$" } | Select-Object -First 1)
    if ($vol) {
      & docker run --rm -v "${vol}:/src:ro" -v "${work}:/out" --entrypoint tar tufu-reel-studio:local -cf /out/ollama-volume.tar -C /src .
      if ($LASTEXITCODE -ne 0) { throw "Could not export the Ollama volume $vol" }
      Write-TufuLog "Ollama volume $vol exported" "migration"
    } else { Write-TufuLog "No Ollama volume found; skipped" "migration" }
  }

  $files = Get-ChildItem $work -File
  $manifest = [ordered]@{ format = "tufu-migration-1"; created = (Get-Date).ToString("o"); source_computer = $env:COMPUTERNAME
    include_models = [bool]$IncludeModels; include_ollama = [bool]$IncludeOllama; agent_stopped = (-not $NoStop); parts = @() }
  foreach ($f in $files) {
    $enc = Join-Path $Destination ("tufu-$stamp-" + $f.BaseName + ".enc")
    $sha = Get-Sha256 $f.FullName
    $entries = (& (Get-TufuTar) -tf $f.FullName | Measure-Object).Count
    Write-TufuLog "Encrypting $($f.Name) ($([math]::Round($f.Length/1MB,1)) MB, $entries entries)" "migration"
    Protect-TufuFile $f.FullName $enc $pass
    $manifest.parts += [ordered]@{ name = $f.Name; file = (Split-Path -Leaf $enc); tar_sha256 = $sha; tar_bytes = $f.Length; entries = $entries
      enc_sha256 = (Get-Sha256 $enc); enc_bytes = (Get-Item $enc).Length }
    Remove-Item -LiteralPath $f.FullName
  }
  $mpath = Join-Path $Destination "tufu-$stamp-manifest.json"
  $manifest | ConvertTo-Json -Depth 5 | Set-Content -Path $mpath -Encoding UTF8
  # the import script travels with the package (the new PC has no project folder yet)
  Copy-Item "$PSScriptRoot\import-migration.ps1" $Destination -Force
  New-Item -ItemType Directory -Force -Path (Join-Path $Destination "lib") | Out-Null
  Copy-Item "$PSScriptRoot\lib\tufu-common.ps1" (Join-Path $Destination "lib") -Force
  Remove-Item -LiteralPath $work -Recurse -Force

  if (-not $NoStop) {
    $note = "Migrated to a new computer on $(Get-Date -Format o). This PC must not run TUFU AI Studio at the same time as the new one " +
            "(duplicate publishing). Rollback: delete this file, run scripts\start-studio.ps1, then resume the agent."
    Set-Content -Path (Join-Path $Root "data\MIGRATED_AWAY.txt") -Value $note -Encoding UTF8
  }
  Write-TufuLog "Migration package ready: $mpath" "migration"
  Write-Host "`nCopy the whole folder $Destination to the new PC, then run there:"
  Write-Host "  powershell -ExecutionPolicy Bypass -File import-migration.ps1 -Manifest $(Split-Path -Leaf $mpath) -Target D:\tools\tufu-ai-reel-studio"
} finally {
  Pop-Location
}
