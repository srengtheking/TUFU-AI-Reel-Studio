# Restore a backup zip into data\. Refuses to overwrite a non-empty data folder unless -Force.
# Usage:  powershell -ExecutionPolicy Bypass -File scripts\restore.ps1 -Archive backups\tufu-data-XXXX.zip [-Force]
param([Parameter(Mandatory = $true)][string]$Archive, [switch]$Force)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$data = Join-Path $root "data"
if ((Test-Path $data) -and (Get-ChildItem $data -Force | Select-Object -First 1) -and -not $Force) {
  Write-Error "data\ is not empty. Back it up first, then re-run with -Force to overwrite."; exit 1
}
$Archive = (Resolve-Path -LiteralPath $Archive).Path
Push-Location $root

try {
  $running = @(& docker compose ps --services --status running studio worker telegram)
  if ($LASTEXITCODE -ne 0) { throw "Could not identify running data writers." }
  if ($running.Count) {
    & docker compose stop @running
    if ($LASTEXITCODE -ne 0) { throw "Could not stop all data writers. No files were restored." }
  }
  if ($Force -and (Test-Path $data)) {
    $old = "$data-before-restore-$(Get-Date -Format yyyyMMdd-HHmmss)"
    Rename-Item $data $old
    Write-Host "Previous data kept at $old"
  }
  Expand-Archive -Path $Archive -DestinationPath $data
  Write-Host "Restored $Archive into $data"
  if ($running.Count) {
    & docker compose start @running
    if ($LASTEXITCODE -ne 0) { throw "The original services could not all be restarted." }
  }
} finally {
  Pop-Location
}
