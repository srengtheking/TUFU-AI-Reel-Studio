# Build and start a fresh Windows checkout after Docker Desktop is installed.
[CmdletBinding()]
# On a fresh clone (no data\studio.db) it looks for an encrypted backup from .\backup.ps1 and offers to restore it:
# <project>\backups, ..\tufu-backups or X:\tufu-backups. -Restore <manifest> picks one; -NoRestore skips the search.
param([switch]$Gpu, [switch]$Cpu, [switch]$Https, [switch]$Lan, [switch]$ValidateOnly, [switch]$NoBrowser,
      [string]$Restore = "", [switch]$NoRestore, [switch]$Yes)

$ErrorActionPreference = "Stop"
Get-Command docker -ErrorAction Stop | Out-Null
if ($Gpu -and $Cpu) { throw "Choose either -Gpu or -Cpu." }
. "$PSScriptRoot\scripts\lib\tufu-common.ps1"
$useGpu = $Gpu -or (-not $Cpu -and (Test-GpuVerified))

Push-Location $PSScriptRoot
try {
    $compose = Get-ComposeFiles -Gpu:$useGpu
    if ($Https) { $compose += @("-f", "compose.https.yaml") }
    & docker compose @compose config --quiet
    if ($LASTEXITCODE -ne 0) { throw "Docker Compose configuration validation failed." }
    if ($ValidateOnly) { return }

    if (-not (Test-Path (Join-Path $PSScriptRoot "data\studio.db")) -and -not $NoRestore) {
        $manifest = if ($Restore) { Get-Item -LiteralPath $Restore } else { Find-TufuBackup }
        if ($manifest) {
            $info = Get-Content $manifest.FullName -Raw -Encoding UTF8 | ConvertFrom-Json
            Write-Host "Found backup $($manifest.FullName) (made $($info.created) on $($info.source_computer))."
            $answer = if ($Yes) { "y" } else { Read-Host "Restore it into this new installation? [Y/n]" }
            if ($answer -notmatch '^[nN]') {
                Write-Host "Make sure the studio on the old computer is stopped (one Telegram bot and publisher at a time)."
                & ".\scripts\restore-backup.ps1" -Manifest $manifest.FullName
                if (-not $?) { throw "Restore failed; nothing was started. Fix the problem and run .\setup.ps1 again." }
            }
        } elseif (Get-ChildItem -Path (Join-Path $PSScriptRoot "backups") -Filter "tufu-data-*.zip" -ErrorAction SilentlyContinue) {
            Write-Host "Older unencrypted data ZIPs are in backups\. Restore one with: scripts\restore.ps1 -Archive backups\<file>.zip"
        }
    }

    $envFile = Join-Path $PSScriptRoot ".env"
    if (-not (Test-Path -LiteralPath $envFile)) {
        [IO.File]::Copy((Join-Path $PSScriptRoot ".env.example"), $envFile, $false)
    }
    & ".\scripts\start-studio.ps1" -Build -Cpu:(-not $useGpu) -Gpu:$useGpu -Https:$Https -Lan:$Lan -OpenBrowser:(-not $NoBrowser)
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
} finally {
    Pop-Location
}
