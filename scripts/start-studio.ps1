# Start TUFU AI Studio (HTTP by default, HTTPS with -Https). Used by Windows autostart too.
# - waits for Docker Desktop (starts it if needed)
# - adds compose.gpu.yaml only when scripts\check-gpu.ps1 has verified the NVIDIA GPU inside Docker (or -Gpu / -Cpu)
# - refuses to start on a PC that was migrated away (data\MIGRATED_AWAY.txt) unless -Force
# Jobs, scene renders, approvals and the publishing queue resume by themselves; an agent you paused or stopped
# stays paused/stopped.
param([switch]$Gpu, [switch]$Cpu, [switch]$Force, [switch]$Build, [switch]$Https, [int]$DockerWaitSec = 600)
$ErrorActionPreference = "Stop"
. "$PSScriptRoot\lib\tufu-common.ps1"
$root = Get-TufuRoot
if ((Test-Path (Join-Path $root "data\MIGRATED_AWAY.txt")) -and -not $Force) {
  Write-TufuLog "Not starting: this PC was migrated away (data\MIGRATED_AWAY.txt). Use -Force only to roll back." "startup"; exit 2
}
if (-not (Wait-Docker -TimeoutSec $DockerWaitSec -StartDesktop)) { Write-TufuLog "Docker is not running after $DockerWaitSec s" "startup"; exit 1 }
# Windows host facts for the Hardware page (a container cannot see them); never blocks startup.
try { & "$PSScriptRoot\check-hardware.ps1" -Snapshot | Out-Null } catch { Write-TufuLog "Host snapshot skipped: $($_.Exception.Message)" "startup" }
# Live GPU readings and the Start/Stop buttons for local AI (a second copy ends itself).
try {
  Start-Process -FilePath "powershell.exe" -WindowStyle Hidden -ArgumentList "-NoProfile -ExecutionPolicy Bypass -File `"$PSScriptRoot\host-helper.ps1`"" | Out-Null
} catch { Write-TufuLog "Windows helper not started: $($_.Exception.Message)" "startup" }
$useGpu = $Gpu -or ((-not $Cpu) -and (Test-GpuVerified))
$files = Get-ComposeFiles -Gpu:$useGpu
if ($Https) { $files += @("-f", "compose.https.yaml") }
Push-Location $root
try {
  $args2 = $files + @("up", "-d") + $(if ($Build) { @("--build") } else { @() }) + $(if ($Https) { @("--wait", "--wait-timeout", "240") } else { @() }) + @("studio", "worker", "telegram", "ollama")
  Write-TufuLog ("Starting ({0}): docker compose {1}" -f $(if ($useGpu) { "NVIDIA" } else { "CPU" }), ($args2 -join " ")) "startup"
  & docker compose @args2
  if ($LASTEXITCODE -ne 0) { Write-TufuLog "docker compose up failed ($LASTEXITCODE)" "startup"; exit 1 }
  $binding = & docker compose @files port studio 8090
  if ($LASTEXITCODE -ne 0 -or $binding -notmatch '^(?:127\.0\.0\.1|0\.0\.0\.0):(\d+)$') {
    Write-TufuLog "Could not determine the studio's localhost port" "startup"; exit 1
  }
  $port = [int]$Matches[1]
} finally { Pop-Location }
if ($Https) { Write-TufuLog "TUFU AI Studio is up on HTTPS port $port" "startup"; return }
if (Wait-StudioHealth -Port $port -TimeoutSec 240) { Write-TufuLog "TUFU AI Studio is up: http://localhost:$port" "startup" }
else { Write-TufuLog "Studio did not answer /api/health within 4 minutes; see: docker compose logs --tail=100 studio" "startup"; exit 1 }
