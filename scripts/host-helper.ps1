# Windows helper for the studio running in Docker. A container can neither see the NVIDIA GPU (Docker VMM engine) nor start
# Windows programs, so this small loop does both through files in data\host (no network port is opened):
#   status.json   written every 3 s: live GPU load, free memory of the PC, which local AI services run, the last start/stop
#   request.json  also {"id", "action": "read-text", "asset", "top", "bottom", "at"}: read-picture-text.ps1 for one library video
#   request.json  written by the studio: {"id", "action": "start"|"stop", "services": ["comfyui","imagegen","voxcpm"], "at"}
# Only these actions and these service names are accepted; nothing from the file is ever run as a command.
# After Windows slept it also renews the CPU limits of the studio's own containers, which can otherwise stay frozen.
# start-studio.ps1 starts it hidden. By hand:
#   powershell -ExecutionPolicy Bypass -File scripts\host-helper.ps1         (-Stop ends the running helper)
param([switch]$Stop, [int]$IntervalSec = 3)
. "$PSScriptRoot\lib\tufu-common.ps1"
$dir = Join-Path (Get-TufuRoot) "data\host"
New-Item -ItemType Directory -Force -Path $dir | Out-Null
$statusFile = Join-Path $dir "status.json"
$requestFile = Join-Path $dir "request.json"
$stopFile = Join-Path $dir "helper.stop"
if ($Stop) { Set-Content -Path $stopFile -Value "stop"; Write-Host "The helper stops within a few seconds."; exit 0 }

$mutex = New-Object System.Threading.Mutex($false, "Local\TufuHostHelper")
try { $mine = $mutex.WaitOne(0) } catch [System.Threading.AbandonedMutexException] { $mine = $true }
if (-not $mine) { Write-Host "The helper is already running."; exit 0 }
Remove-Item $stopFile -Force -ErrorAction SilentlyContinue

$localAi = Join-Path (Split-Path -Parent (Get-TufuRoot)) "tufu-local-ai"
$known = [ordered]@{
  comfyui  = @{ port = 8188; exe = (Join-Path $localAi "ComfyUI_windows_portable\python_embeded\python.exe") }
  imagegen = @{ port = 8110; exe = (Join-Path $localAi "imagegen-venv\Scripts\python.exe") }
  voxcpm   = @{ port = 8100; exe = (Join-Path $localAi "voxcpm-venv\Scripts\python.exe") }
}
$hasSmi = [bool](Get-Command nvidia-smi -ErrorAction SilentlyContinue)
$action = $null; $proc = $null

function Get-Now { return [DateTimeOffset]::Now.ToUnixTimeMilliseconds() / 1000 }
function ConvertTo-Number([string]$s) { $n = 0.0; if ([double]::TryParse($s, [Globalization.NumberStyles]::Float, [Globalization.CultureInfo]::InvariantCulture, [ref]$n)) { return $n } else { return $null } }

function Get-Gpu {
  if (-not $hasSmi) { return $null }
  $line = & nvidia-smi "--query-gpu=name,memory.total,memory.used,utilization.gpu,temperature.gpu" --format=csv,noheader,nounits 2>$null
  if ($LASTEXITCODE -ne 0 -or -not $line) { return $null }
  $line = @($line)[0]
  $f = $line -split ',\s*'
  return [ordered]@{ name = $f[0]; vram_total_mb = (ConvertTo-Number $f[1]); vram_used_mb = (ConvertTo-Number $f[2])
    utilization_pct = (ConvertTo-Number $f[3]); temperature_c = (ConvertTo-Number $f[4]) }
}

function Get-Services {
  $ports = @([Net.NetworkInformation.IPGlobalProperties]::GetIPGlobalProperties().GetActiveTcpListeners() | ForEach-Object { $_.Port })
  $out = [ordered]@{}
  foreach ($n in $known.Keys) { $out[$n] = [ordered]@{ installed = (Test-Path $known[$n].exe); running = ($ports -contains $known[$n].port) } }
  return $out
}

function Get-Memory {
  # Free RAM, and what programs may still ask for (RAM + page file). Windows ends programs when the second one is used up.
  try { $m = Get-CimInstance Win32_OperatingSystem -Property FreePhysicalMemory, FreeVirtualMemory -ErrorAction Stop } catch { return $null }
  return [ordered]@{ ram_free_gb = [math]::Round($m.FreePhysicalMemory / 1MB, 2); free_gb = [math]::Round($m.FreeVirtualMemory / 1MB, 2) }
}

function Write-Status($services) {
  $json = [ordered]@{ at = (Get-Now); pid = $PID; gpu = (Get-Gpu); memory = (Get-Memory); services = $services; action = $script:action } | ConvertTo-Json -Depth 5
  try {
    [IO.File]::WriteAllText("$statusFile.tmp", $json, (New-Object Text.UTF8Encoding $false))
    Move-Item -Force "$statusFile.tmp" $statusFile
  } catch { }  # the studio is reading the file right now: the next round writes it
}

function Start-Reading($r) {
  $top = $r.top -as [int]; $bottom = $r.bottom -as [int]
  if ("$($r.id)" -notmatch '^[0-9a-f]{32}$' -or "$($r.asset)" -notmatch '^[0-9a-f]{32}$' -or $top -lt 0 -or $bottom -gt 100 -or $bottom -le $top) { Write-TufuLog "Request refused" "host-helper"; return }
  if ([math]::Abs((Get-Now) - [double]$r.at) -gt 120) { Write-TufuLog "Old request ignored" "host-helper"; return }
  $a = "-NoProfile -ExecutionPolicy Bypass -File `"$PSScriptRoot\read-picture-text.ps1`" -Asset $($r.asset) -Top $top -Bottom $bottom"
  Write-TufuLog "read-text: $($r.asset)" "host-helper"
  $script:action = [ordered]@{ id = "$($r.id)"; action = "read-text"; services = @(); asset = "$($r.asset)"; state = "running"; message = ""; started_at = (Get-Now); finished_at = $null }
  $script:proc = Start-Process -FilePath "powershell.exe" -ArgumentList $a -WindowStyle Hidden -PassThru -RedirectStandardError (Join-Path $dir "read-text.log")
  $null = $script:proc.Handle
}

function Read-Request {
  if (-not (Test-Path $requestFile)) { return }
  try { $r = Get-Content -Raw -LiteralPath $requestFile | ConvertFrom-Json } catch { $r = $null }
  Remove-Item $requestFile -Force -ErrorAction SilentlyContinue
  if (-not $r) { return }
  if ($r.action -ceq "read-text") { Start-Reading $r; return }
  $names = @($r.services | Where-Object { $known.Contains([string]$_) } | Select-Object -Unique)
  if ($r.action -cnotin @("start", "stop") -or -not $names.Count -or "$($r.id)" -notmatch '^[0-9a-f]{32}$') { Write-TufuLog "Request refused" "host-helper"; return }
  if ([math]::Abs((Get-Now) - [double]$r.at) -gt 120) { Write-TufuLog "Old request ignored" "host-helper"; return }
  $a = "-NoProfile -ExecutionPolicy Bypass -File `"$PSScriptRoot\start-local-ai.ps1`" -Services $($names -join ',')"
  if ($r.action -ceq "stop") { $a += " -Stop" }
  Write-TufuLog "$($r.action): $($names -join ', ')" "host-helper"
  $script:action = [ordered]@{ id = "$($r.id)"; action = "$($r.action)"; services = $names; state = "running"; message = ""; started_at = (Get-Now); finished_at = $null }
  $script:proc = Start-Process -FilePath "powershell.exe" -ArgumentList $a -WindowStyle Hidden -PassThru
  $null = $script:proc.Handle  # keeps the exit code readable
}

function Update-Action($services) {
  if (-not $script:proc -or -not $script:proc.HasExited) { return }
  if ($script:action.action -eq "read-text") {
    $script:action.state = $(if ($script:proc.ExitCode -eq 0) { "done" } else { "failed" })
    if ($script:proc.ExitCode -ne 0) { $script:action.message = [string](Get-Content (Join-Path $dir "read-text.log") -TotalCount 1 -ErrorAction SilentlyContinue) }
    $script:action.finished_at = Get-Now
    Write-TufuLog "read-text: $($script:action.state)" "host-helper"
    $script:proc = $null
    return
  }
  $want = ($script:action.action -eq "start")
  $wrong = @($script:action.services | Where-Object { $services[$_].running -ne $want })
  if ($wrong.Count) {
    $script:action.state = "failed"
    $log = Join-Path (Get-TufuRoot) "data\logs\local-ai.log"
    $script:action.message = [string](Get-Content $log -Tail 8 -Encoding UTF8 -ErrorAction SilentlyContinue | Where-Object { $_ -match "  $($wrong[0]):" } | Select-Object -Last 1)
  } else { $script:action.state = "done" }
  $script:action.finished_at = Get-Now
  Write-TufuLog "$($script:action.action): $($script:action.state) $($wrong -join ', ')" "host-helper"
  $script:proc = $null
}

Write-TufuLog "Helper started (pid $PID)" "host-helper"
$lastRound = Get-Date
try {
  while (-not (Test-Path $stopFile)) {
    if (((Get-Date) - $lastRound).TotalSeconds -gt 60) {  # the loop runs every few seconds: the PC was asleep
      Write-TufuLog "The PC was asleep since $($lastRound.ToString('HH:mm:ss'))" "host-helper"
      Start-Sleep -Seconds 5
      try { Write-TufuLog "CPU limits renewed: $((Restore-ContainerCpu) -join ', ')" "host-helper" } catch { Write-TufuLog "CPU limits not renewed: $($_.Exception.Message)" "host-helper" }
    }
    $lastRound = Get-Date
    if (-not $proc) { Read-Request }
    $services = Get-Services
    Update-Action $services
    Write-Status $services
    Start-Sleep -Seconds $IntervalSec
  }
} finally {
  Remove-Item $stopFile, $statusFile -Force -ErrorAction SilentlyContinue
  $mutex.ReleaseMutex()
}
