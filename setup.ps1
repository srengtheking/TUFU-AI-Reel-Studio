# Build (only when needed) and start the studio on Windows after Docker Desktop is installed.
#   .\setup.ps1            automatic: GPU inside Docker only when check-gpu.ps1 verified it; otherwise the containers use the CPU and
#                          GPU AI runs as Windows programs (hybrid), or everything uses the CPU without an NVIDIA GPU
#   .\setup.ps1 -Cpu       containers on the CPU     -Gpu  ask for the GPU inside Docker (needs the WSL2 engine)
#   .\setup.ps1 -Rebuild   build again even when nothing changed     -Https  serve HTTPS     -ValidateOnly  only check the files
[CmdletBinding()]
param([switch]$Gpu, [switch]$Cpu, [switch]$Https, [switch]$ValidateOnly, [switch]$Rebuild)

$ErrorActionPreference = "Stop"
if ($Gpu -and $Cpu) { throw "Use -Gpu or -Cpu, not both." }
Get-Command docker -ErrorAction Stop | Out-Null

Push-Location $PSScriptRoot
try {
    $compose = @("-f", "compose.yaml")
    if ($Gpu) { $compose += @("-f", "compose.gpu.yaml") }
    if ($Https) { $compose += @("-f", "compose.https.yaml") }
    & docker compose @compose config --quiet
    if ($LASTEXITCODE -ne 0) { throw "Docker Compose configuration validation failed." }
    if ($ValidateOnly) { return }

    $envFile = Join-Path $PSScriptRoot ".env"
    if (-not (Test-Path -LiteralPath $envFile)) {
        [IO.File]::Copy((Join-Path $PSScriptRoot ".env.example"), $envFile, $false)
    }
    & ".\scripts\start-studio.ps1" -Build:$Rebuild -BuildIfNeeded -Cpu:$Cpu -Gpu:$Gpu -Https:$Https
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
} finally {
    Pop-Location
}
