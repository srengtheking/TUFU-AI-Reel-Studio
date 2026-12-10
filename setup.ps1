# Build and start a fresh Windows checkout after Docker Desktop is installed.
[CmdletBinding()]
param([switch]$Gpu, [switch]$Cpu, [switch]$Https, [switch]$Lan, [switch]$ValidateOnly, [switch]$NoBrowser)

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

    $envFile = Join-Path $PSScriptRoot ".env"
    if (-not (Test-Path -LiteralPath $envFile)) {
        [IO.File]::Copy((Join-Path $PSScriptRoot ".env.example"), $envFile, $false)
    }
    & ".\scripts\start-studio.ps1" -Build -Cpu:(-not $useGpu) -Gpu:$useGpu -Https:$Https -Lan:$Lan -OpenBrowser:(-not $NoBrowser)
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
} finally {
    Pop-Location
}
