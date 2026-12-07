# Report this PC's hardware for TUFU AI Studio: CPU, RAM, GPUs, disk, WSL, Docker, NVIDIA driver, and the profile
# the studio would choose. Read-only. Usage: powershell -ExecutionPolicy Bypass -File scripts\check-hardware.ps1 [-Json]
param([switch]$Json, [int]$Port = 8090)
. "$PSScriptRoot\lib\tufu-common.ps1"
$cpu = Get-CimInstance Win32_Processor | Select-Object -First 1
$os = Get-CimInstance Win32_OperatingSystem
$gpus = @(Get-CimInstance Win32_VideoController | ForEach-Object { [ordered]@{ name = $_.Name; driver = $_.DriverVersion } })
$drive = (Get-Item (Get-TufuRoot)).PSDrive
$smi = $null
if (Get-Command nvidia-smi -ErrorAction SilentlyContinue) {
  $smi = (& nvidia-smi --query-gpu=name,memory.total,driver_version --format=csv,noheader 2>$null) -join "; "
}
$r = [ordered]@{
  computer = $env:COMPUTERNAME; os = $os.Caption + " " + $os.Version
  cpu = $cpu.Name.Trim(); cores = $cpu.NumberOfCores; threads = $cpu.NumberOfLogicalProcessors
  ram_gb = [math]::Round($os.TotalVisibleMemorySize / 1MB, 1); ram_free_gb = [math]::Round($os.FreePhysicalMemory / 1MB, 1)
  gpus = $gpus; nvidia_smi = $smi
  disk = "{0}: {1} GB free of {2} GB" -f $drive.Name, [math]::Round($drive.Free / 1GB, 1), [math]::Round(($drive.Used + $drive.Free) / 1GB, 1)
  docker = $(if (Test-DockerReady) { (& docker version --format "{{.Server.Version}}" 2>$null) } else { "not running" })
  wsl = ((& wsl.exe --status 2>$null) -join " " -replace "`0", "").Trim()
  gpu_verified_in_docker = (Test-GpuVerified)
  expected_profile = $(if ($smi) { "NVIDIA (verify with scripts\check-gpu.ps1)" } else { "CPU_ONLY" })
}
try { $h = Invoke-RestMethod -TimeoutSec 15 -Uri "http://127.0.0.1:$Port/api/hardware"; $r.studio_profile = $h.profile.name; $r.studio_encoder = $h.encoder } catch { $r.studio_profile = "studio not running" }
if ($Json) { $r | ConvertTo-Json -Depth 4 } else { $r.GetEnumerator() | ForEach-Object { "{0,-24} {1}" -f $_.Key, (($_.Value | ForEach-Object { if ($_ -is [System.Collections.IDictionary]) { "$($_.name) ($($_.driver))" } else { $_ } }) -join ", ") } }
