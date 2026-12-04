# Restore a backup zip into data\. Refuses to overwrite a non-empty data folder unless -Force.
# Usage:  powershell -ExecutionPolicy Bypass -File scripts\restore.ps1 -Archive backups\tufu-data-XXXX.zip [-Force]
param([Parameter(Mandatory = $true)][string]$Archive, [switch]$Force)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$data = Join-Path $root "data"
if ((Test-Path $data) -and (Get-ChildItem $data -Force | Select-Object -First 1) -and -not $Force) {
  Write-Error "data\ is not empty. Back it up first, then re-run with -Force to overwrite."; exit 1
}
Push-Location $root
docker compose stop studio worker
try {
  if ($Force -and (Test-Path $data)) {
    $old = "$data-before-restore-$(Get-Date -Format yyyyMMdd-HHmmss)"
    Rename-Item $data $old
    Write-Host "Previous data kept at $old"
  }
  Expand-Archive -Path $Archive -DestinationPath $data
  Write-Host "Restored $Archive into $data"
} finally {
  docker compose start studio worker
  Pop-Location
}
