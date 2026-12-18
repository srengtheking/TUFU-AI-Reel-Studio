# Start TUFU AI Studio (HTTP by default, HTTPS with -Https). Used by Windows autostart too.
# - waits for Docker Desktop (starts it if needed)
# - adds compose.gpu.yaml only when scripts\check-gpu.ps1 has verified the NVIDIA GPU inside Docker (or -Gpu / -Cpu)
# - without a verified GPU in Docker the containers use the CPU; GPU AI then runs as Windows programs (hybrid mode)
# - -BuildIfNeeded (used by setup.ps1) builds only when the image is missing or its source files changed
# - refuses to start on a PC that was migrated away (data\MIGRATED_AWAY.txt) unless -Force
# Jobs, scene renders, approvals and the publishing queue resume by themselves; an agent you paused or stopped
# stays paused/stopped.
param([switch]$Gpu, [switch]$Cpu, [switch]$Force, [switch]$Build, [switch]$BuildIfNeeded, [switch]$Https, [int]$DockerWaitSec = 600, [switch]$InitLanLogin)
$ErrorActionPreference = "Stop"
. "$PSScriptRoot\lib\tufu-common.ps1"
$root = Get-TufuRoot
# The local LAN certificate opts this installation into the HTTPS override.
$lanTls = Join-Path $root "tls\lan"
if ($InitLanLogin) {
  $loginFile = Join-Path $lanTls "password.xml"
  $verifier = Join-Path $lanTls "studio.auth"
  if ((Test-Path $loginFile) -or (Test-Path $verifier)) { throw "Existing Studio login preserved" }
  $random = New-Object byte[] 24
  $rng = [Security.Cryptography.RandomNumberGenerator]::Create()
  try { $rng.GetBytes($random) } finally { $rng.Dispose() }
  $password = [Convert]::ToBase64String($random)
  $secure = ConvertTo-SecureString $password -AsPlainText -Force
  [PSCredential]::new("studio", $secure) | Export-Clixml -Path $loginFile -NoClobber
  $header = "Basic " + [Convert]::ToBase64String([Text.Encoding]::ASCII.GetBytes("studio:$password"))
  $sha = [Security.Cryptography.SHA256]::Create()
  try { $digest = $sha.ComputeHash([Text.Encoding]::ASCII.GetBytes($header)) } finally { $sha.Dispose() }
  [IO.File]::WriteAllText($verifier, [BitConverter]::ToString($digest).Replace("-", ""))
  return
}
if (Test-Path -LiteralPath $lanTls -PathType Container) {
  if (!(Test-Path "$lanTls\cert.pem") -or !(Test-Path "$lanTls\key.pem")) {
    throw "Incomplete LAN certificate in $lanTls"
  }
  $Https = $true
  $env:STUDIO_TLS_DIR = $lanTls
  $env:STUDIO_BIND = "0.0.0.0"
}
if ((Test-Path (Join-Path $root "data\MIGRATED_AWAY.txt")) -and -not $Force) {
  Write-TufuLog "Not starting: this PC was migrated away (data\MIGRATED_AWAY.txt). Use -Force only to roll back." "startup"; exit 2
}
if (-not (Wait-Docker -TimeoutSec $DockerWaitSec -StartDesktop)) { Write-TufuLog "Docker is not running after $DockerWaitSec s" "startup"; exit 1 }
# Real CUDA and NVENC test on Windows, once per GPU and driver; never blocks startup.
try { $null = Test-NativeGpu } catch { Write-TufuLog "Windows GPU test skipped: $($_.Exception.Message)" "startup" }
# Windows host facts for the Hardware page (a container cannot see them); never blocks startup.
try { & "$PSScriptRoot\check-hardware.ps1" -Snapshot | Out-Null } catch { Write-TufuLog "Host snapshot skipped: $($_.Exception.Message)" "startup" }
# Live GPU readings and the Start/Stop buttons for local AI (a second copy ends itself).
try {
  Start-Process -FilePath "powershell.exe" -WindowStyle Hidden -ArgumentList "-NoProfile -ExecutionPolicy Bypass -File `"$PSScriptRoot\host-helper.ps1`"" | Out-Null
} catch { Write-TufuLog "Windows helper not started: $($_.Exception.Message)" "startup" }
if ($Gpu -and -not (Test-DockerGpuEngine)) {
  Write-TufuLog "-Gpu ignored: this Docker engine cannot pass the GPU into containers. GPU AI runs on Windows instead (scripts\start-local-ai.ps1)." "startup"
  $Gpu = $false
}
$useGpu = $Gpu -or ((-not $Cpu) -and (Test-GpuVerified))
$mode = $(if ($Cpu) { "containers on the CPU, as asked" } else { Get-ExecutionMode -DockerGpu:$useGpu })
$files = Get-ComposeFiles -Gpu:$useGpu
if ($Https) { $files += @("-f", "compose.https.yaml") }
$image = $(if ($useGpu) { "tufu-reel-studio:gpu" } else { "tufu-reel-studio:local" })
if ($BuildIfNeeded -and -not $Build) {
  $Build = Test-BuildNeeded $image
  if (-not $Build) { Write-TufuLog "The image is up to date: no rebuild" "startup" }
}
$source = $(if ($Build) { Get-BuildHash } else { "" })
Push-Location $root
try {
  $args2 = $files + @("up", "-d") + $(if ($Build) { @("--build") } else { @() }) + $(if ($Https) { @("--wait", "--wait-timeout", "240") } else { @() }) + @("studio", "worker", "telegram", "ollama")
  Write-TufuLog ("Starting ({0}): docker compose {1}" -f $mode, ($args2 -join " ")) "startup"
  & docker compose @args2
  if ($LASTEXITCODE -ne 0) { Write-TufuLog "docker compose up failed ($LASTEXITCODE)" "startup"; exit 1 }
  if ($Build) { Save-BuildRecord $image $source }
  $binding = & docker compose @files port studio 8090
  if ($LASTEXITCODE -ne 0 -or $binding -notmatch '^(?:127\.0\.0\.1|0\.0\.0\.0):(\d+)$') {
    Write-TufuLog "Could not determine the studio's localhost port" "startup"; exit 1
  }
  $port = [int]$Matches[1]
} finally { Pop-Location }
$musePython = Join-Path $root "data\musetalk\runtime\Scripts\python.exe"
if ((Test-Path $musePython) -and (Test-Path (Join-Path $root "data\musetalk\TUFU_TESTED"))) {
  try {
    Start-Process -FilePath $musePython -WindowStyle Hidden -WorkingDirectory $root -ArgumentList "-I scripts\musetalk_host.py"
  } catch { Write-TufuLog "MuseTalk helper could not start: $($_.Exception.Message)" "startup" }
}
if ($Https) { Write-TufuLog "TUFU AI Studio is up on HTTPS port $port" "startup"; return }
if (Wait-StudioHealth -Port $port -TimeoutSec 240) { Write-TufuLog "TUFU AI Studio is up: http://localhost:$port" "startup" }
else { Write-TufuLog "Studio did not answer /api/health within 4 minutes; see: docker compose logs --tail=100 studio" "startup"; exit 1 }
