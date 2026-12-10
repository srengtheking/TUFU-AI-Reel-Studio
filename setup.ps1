# Build and start a fresh Windows checkout after Docker Desktop is installed.
[CmdletBinding()]
param([switch]$Gpu, [switch]$Https, [switch]$ValidateOnly)

$ErrorActionPreference = "Stop"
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
    & ".\scripts\start-studio.ps1" -Build -Cpu:(-not $Gpu) -Gpu:$Gpu -Https:$Https
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
} finally {
    Pop-Location
}
