# Import a TUFU AI Studio migration package on the new computer (any drive letter).
# Verifies every checksum and the encryption integrity tag before unpacking. An existing non-empty target folder is
# kept (renamed) and only replaced with -Force. The imported agent stays in EMERGENCY STOP: nothing publishes until
# you check the new PC and resume it yourself.
#
# Usage (in the copied migration folder):
#   powershell -ExecutionPolicy Bypass -File import-migration.ps1 -Manifest tufu-XXXX-manifest.json -Target D:\tools\tufu-ai-reel-studio [-Force] [-RestoreOllama]
param(
  [Parameter(Mandatory = $true)][string]$Manifest,
  [Parameter(Mandatory = $true)][string]$Target,
  [switch]$Force,
  [switch]$RestoreOllama,
  [switch]$VerifyOnly
)
$ErrorActionPreference = "Stop"
. "$PSScriptRoot\lib\tufu-common.ps1"
$Manifest = (Resolve-Path $Manifest).Path
$pkgDir = Split-Path -Parent $Manifest
$m = Get-Content $Manifest -Raw -Encoding UTF8 | ConvertFrom-Json
if ($m.format -ne "tufu-migration-1") { throw "Unknown migration format: $($m.format)" }

Write-Host "Checking encrypted files ..."
foreach ($p in $m.parts) {
  $enc = Join-Path $pkgDir $p.file
  if (-not (Test-Path $enc)) { throw "Missing part: $($p.file)" }
  if ((Get-Sha256 $enc) -ne $p.enc_sha256) { throw "Checksum mismatch: $($p.file) is damaged (copy it again)" }
}
Write-Host "Encrypted files OK."
$pass = Read-TufuPassphrase "Migration passphrase"
$tmp = Join-Path $pkgDir ("decrypt-" + [guid]::NewGuid().ToString("N").Substring(0, 8))
New-Item -ItemType Directory -Force -Path $tmp | Out-Null
try {
  foreach ($p in $m.parts) {
    $tar = Join-Path $tmp $p.name
    Unprotect-TufuFile (Join-Path $pkgDir $p.file) $tar $pass
    if ((Get-Sha256 $tar) -ne $p.tar_sha256) { throw "Checksum mismatch after decryption: $($p.name)" }
    $entries = (& (Get-TufuTar) -tf $tar | Measure-Object).Count
    if ($entries -ne $p.entries) { throw "$($p.name): $entries entries, expected $($p.entries)" }
    Write-Host "$($p.name): decrypted and verified ($entries entries)."
  }
  if ($VerifyOnly) { Write-Host "Verify only: nothing was unpacked."; return }

  if ((Test-Path $Target) -and (Get-ChildItem $Target -Force | Select-Object -First 1)) {
    if (-not $Force) { throw "$Target is not empty. Choose an empty folder, or re-run with -Force (the old folder is kept, renamed)." }
    $old = "$Target-before-import-$(Get-Date -Format yyyyMMdd-HHmmss)"
    Rename-Item -LiteralPath $Target -NewName (Split-Path -Leaf $old)
    Write-Host "Existing folder kept as $old"
  }
  New-Item -ItemType Directory -Force -Path $Target | Out-Null
  & (Get-TufuTar) -xf (Join-Path $tmp "payload.tar") -C $Target
  if ($LASTEXITCODE -ne 0) { throw "Unpacking failed ($LASTEXITCODE)" }
  Remove-Item -LiteralPath (Join-Path $Target "data\MIGRATED_AWAY.txt") -ErrorAction SilentlyContinue
  foreach ($d in "tmp", "cache", "locks", "logs", "hardware") { New-Item -ItemType Directory -Force -Path (Join-Path $Target "data\$d") | Out-Null }
  # the old PC's GPU check result does not apply here
  Remove-Item -LiteralPath (Join-Path $Target "data\hardware\gpu-verified.json") -ErrorAction SilentlyContinue
  $info = [ordered]@{ imported = (Get-Date).ToString("o"); from = $m.source_computer; to = $env:COMPUTERNAME; package = (Split-Path -Leaf $Manifest) }
  $info | ConvertTo-Json | Set-Content -Path (Join-Path $Target "data\migration-imported.json") -Encoding UTF8

  $ollamaTar = Join-Path $tmp "ollama-volume.tar"
  if ($RestoreOllama -and (Test-Path $ollamaTar)) {
    Push-Location $Target
    try {
      & docker compose build studio
      & docker volume create tufu-reel-studio_ollama | Out-Null
      & docker run --rm -v "tufu-reel-studio_ollama:/dst" -v "${tmp}:/in:ro" --entrypoint tar tufu-reel-studio:local -xf /in/ollama-volume.tar -C /dst
      if ($LASTEXITCODE -ne 0) { throw "Could not restore the Ollama volume" }
      Write-Host "Ollama models restored."
    } finally { Pop-Location }
  }
  Write-Host "`nImported into $Target. Next:"
  Write-Host "  1. cd $Target; powershell -ExecutionPolicy Bypass -File scripts\check-gpu.ps1"
  Write-Host "  2. powershell -ExecutionPolicy Bypass -File scripts\start-studio.ps1"
  Write-Host "  3. Check http://localhost:8090 (Hardware page, projects, approvals), then resume the agent (AI Master Agent page or Telegram)."
  Write-Host "The old PC stays stopped (data\MIGRATED_AWAY.txt there)."
} finally {
  Remove-Item -LiteralPath $tmp -Recurse -Force -ErrorAction SilentlyContinue
}
