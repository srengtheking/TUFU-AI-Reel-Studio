# Back up TUFU AI Reel Studio data (database, library assets, rendered outputs) to a zip.
# Usage:  powershell -ExecutionPolicy Bypass -File scripts\backup.ps1 [-Destination backups]
param([string]$Destination = "backups", [switch]$NoStop)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$data = Join-Path $root "data"
if (-not (Test-Path $data)) { Write-Error "No data folder at $data"; exit 1 }
New-Item -ItemType Directory -Force -Path (Join-Path $root $Destination) | Out-Null
$stamp = Get-Date -Format "yyyyMMdd-HHmmss"
$zip = Join-Path (Join-Path $root $Destination) "tufu-data-$stamp.zip"
if (-not $NoStop) { Push-Location $root; docker compose stop studio worker; Pop-Location }
try {
  Compress-Archive -Path (Join-Path $data "*") -DestinationPath $zip -CompressionLevel Optimal
  Write-Host "Backup written to $zip"
} finally {
  if (-not $NoStop) { Push-Location $root; docker compose start studio worker; Pop-Location }
}
