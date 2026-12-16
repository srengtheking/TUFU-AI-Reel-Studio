# Report this PC's hardware for TUFU AI Studio: CPU, RAM, GPUs, disk, WSL, Docker, NVIDIA driver, and the profile
# the studio would choose. Read-only. Usage: powershell -ExecutionPolicy Bypass -File scripts\check-hardware.ps1 [-Json]
# -Snapshot writes data\hardware\host.json (Windows host facts a container cannot see; shown on the Hardware page).
# It runs only read-only queries and stores no secrets. start-studio.ps1 refreshes it on every start.
param([switch]$Json, [switch]$Snapshot, [int]$Port = 8090)
. "$PSScriptRoot\lib\tufu-common.ps1"

function Get-DiskUse([string]$Path) {
  # GB really used on the drive. Docker's disk is a sparse file: its length is only the upper limit.
  if (-not ("Tufu.Disk" -as [type])) {
    Add-Type -Namespace Tufu -Name Disk -MemberDefinition '[DllImport("kernel32.dll", CharSet=CharSet.Unicode, SetLastError=true)] public static extern uint GetCompressedFileSizeW(string n, out uint high);'
  }
  $high = [uint32]0
  $low = [Tufu.Disk]::GetCompressedFileSizeW($Path, [ref]$high)
  return [math]::Round(($high * 4GB + $low) / 1GB, 1)
}

function Get-DockerDisk($DockerSettings) {
  # Where Docker keeps images, volumes and caches: the moved data folder if there is one, else the default place.
  $bases = @($DockerSettings.DataFolder, $DockerSettings.CustomWslDistroDir, (Join-Path $env:LOCALAPPDATA "Docker")) | Where-Object { $_ -and (Test-Path -LiteralPath $_) }
  $f = $bases | ForEach-Object { Get-ChildItem -LiteralPath $_ -Recurse -File -Include *.raw, *.vhdx -ErrorAction SilentlyContinue } | Sort-Object Length -Descending | Select-Object -First 1
  if (-not $f) { return $null }
  return [ordered]@{ path = $f.FullName; drive = $f.PSDrive.Name + ":"; used_gb = (Get-DiskUse $f.FullName); limit_gb = [math]::Round($f.Length / 1GB, 1) }
}

function Get-ModelStores {
  # AI model folders outside the studio's data folder
  $ollama = @($env:OLLAMA_MODELS, [Environment]::GetEnvironmentVariable("OLLAMA_MODELS", "User"), (Join-Path $env:USERPROFILE ".ollama\models")) | Where-Object { $_ } | Select-Object -First 1
  $comfy = Join-Path (Get-LocalAiRoot) "ComfyUI_windows_portable\ComfyUI\models"
  foreach ($s in @(@("ollama", $ollama), @("comfyui", $comfy))) {
    if (-not (Test-Path -LiteralPath $s[1])) { continue }
    $sum = (Get-ChildItem -LiteralPath $s[1] -Recurse -File -ErrorAction SilentlyContinue | Measure-Object Length -Sum).Sum
    [ordered]@{ id = $s[0]; path = $s[1]; drive = (Split-Path -Qualifier $s[1]); used_gb = [math]::Round($sum / 1GB, 1) }
  }
}

function Get-HostSnapshot {
  $cpu = Get-CimInstance Win32_Processor | Select-Object -First 1
  $os = Get-CimInstance Win32_OperatingSystem
  $cs = Get-CimInstance Win32_ComputerSystem
  $snap = [ordered]@{
    taken_at = [DateTimeOffset]::Now.ToUnixTimeSeconds(); computer = $env:COMPUTERNAME
    os = ($os.Caption + " " + $os.Version).Trim()
    cpu = [ordered]@{ model = $cpu.Name.Trim(); manufacturer = $cpu.Manufacturer; cores = $cpu.NumberOfCores; threads = $cpu.NumberOfLogicalProcessors; utilization_pct = $cpu.LoadPercentage }
    memory = [ordered]@{ total_gb = [math]::Round($cs.TotalPhysicalMemory / 1GB, 1); available_gb = [math]::Round($os.FreePhysicalMemory / 1MB, 1)
      pagefile = @(Get-CimInstance Win32_PageFileUsage | ForEach-Object { [ordered]@{ path = $_.Name; allocated_mb = $_.AllocatedBaseSize; peak_mb = $_.PeakUsage } }) }
    hypervisor_present = [bool]$cs.HypervisorPresent
    power_plan = ((& powercfg /getactivescheme 2>$null) -join " " -replace '^.*\((.*)\)\s*$', '$1').Trim()
    display_adapters = @(Get-CimInstance Win32_VideoController | ForEach-Object { [ordered]@{ name = $_.Name; driver = $_.DriverVersion } })
    nvidia = @(); drives = @(); disks = @(); docker = [ordered]@{}; native_services = [ordered]@{}
  }
  if (Get-Command nvidia-smi -ErrorAction SilentlyContinue) {
    $q = "name,memory.total,memory.used,memory.free,driver_version,temperature.gpu,utilization.gpu,compute_cap,driver_model.current"
    $cudaVer = $null
    if (((& nvidia-smi 2>$null) -join " ") -match 'CUDA (?:UMD )?Version:\s*([0-9.]+)') { $cudaVer = $Matches[1] }
    $snap.nvidia = @(& nvidia-smi "--query-gpu=$q" --format=csv,noheader,nounits 2>$null | ForEach-Object {
      $f = $_ -split ',\s*'
      [ordered]@{ name = $f[0]; vram_total_mb = [int]$f[1]; vram_used_mb = [int]$f[2]; vram_free_mb = [int]$f[3]; driver = $f[4]
        temperature_c = $f[5]; utilization_pct = $f[6]; compute_capability = $f[7]; driver_model = $f[8]; cuda_driver_version = $cudaVer }
    })
  }
  $snap.drives = @(Get-Volume | Where-Object { $_.DriveLetter -and $_.Size -gt 0 } | ForEach-Object {
    [ordered]@{ letter = "$($_.DriveLetter):"; label = $_.FileSystemLabel; filesystem = $_.FileSystem; type = "$($_.DriveType)"
      total_gb = [math]::Round($_.Size / 1GB, 1); free_gb = [math]::Round($_.SizeRemaining / 1GB, 1) } })
  $snap.disks = @(Get-PhysicalDisk | ForEach-Object { [ordered]@{ name = $_.FriendlyName; media = "$($_.MediaType)"; bus = "$($_.BusType)"; size_gb = [math]::Round($_.Size / 1GB) } })
  $root = Get-TufuRoot
  $snap.project = [ordered]@{ path_drive = (Split-Path -Qualifier $root); data_dir = (Join-Path $root "data") }
  $j = Get-DockerDesktopSettings  # only the resource keys below are kept
  if ($j) {
    $snap.docker.engine = $j.EngineTypeWindows; $snap.docker.memory_mib_setting = $j.MemoryMiB; $snap.docker.cpus_setting = $j.Cpus; $snap.docker.swap_mib_setting = $j.SwapMiB
    $snap.docker.wsl2_engine = [bool]($j.EngineTypeWindows -eq "wsl2" -or ($null -eq $j.EngineTypeWindows -and $j.wslEngineEnabled))
  }
  $snap.docker.gpu_engine = (Test-DockerGpuEngine)
  $snap.docker.disk = Get-DockerDisk $j
  $snap.execution = Get-ExecutionMode -DockerGpu:(Test-GpuVerified)
  $snap.stores = @(Get-ModelStores)
  $ng = Join-Path $root "data\hardware\native-gpu.json"
  if (Test-Path $ng) { try { $snap.native_gpu = Get-Content -Raw $ng | ConvertFrom-Json } catch { } }
  $snap.docker.wslconfig_present = Test-Path (Join-Path $env:USERPROFILE ".wslconfig")
  if (Test-DockerReady) {
    $info = (& docker info --format "{{.MemTotal}}|{{.NCPU}}|{{.ServerVersion}}|{{.OperatingSystem}}" 2>$null) -split '\|'
    if ($info.Count -ge 4) { $snap.docker.vm_memory_gb = [math]::Round([double]$info[0] / 1GB, 1); $snap.docker.vm_cpus = [int]$info[1]; $snap.docker.version = $info[2]; $snap.docker.os = $info[3] }
    $snap.docker.compose_version = ((& docker compose version --short 2>$null) -join "").Trim()
    $snap.docker.disk_usage = @(& docker system df --format "{{.Type}}|{{.Size}}|{{.Reclaimable}}" 2>$null | ForEach-Object { $f = $_ -split '\|'; [ordered]@{ type = $f[0]; size = $f[1]; reclaimable = $f[2] } })
  } else { $snap.docker.version = "not running" }
  foreach ($svc in @(@("ollama", 11434, "/api/version"), @("comfyui", 8188, "/system_stats"), @("imagegen", 8110, "/health"), @("voxcpm", 8100, "/health"))) {
    try { Invoke-WebRequest -UseBasicParsing -TimeoutSec 2 -Uri ("http://127.0.0.1:{0}{1}" -f $svc[1], $svc[2]) | Out-Null; $snap.native_services[$svc[0]] = "running" }
    catch { $snap.native_services[$svc[0]] = "not running" }
  }
  return $snap
}

if ($Snapshot) {
  $out = Join-Path (Get-TufuRoot) "data\hardware"
  New-Item -ItemType Directory -Force $out | Out-Null
  $snapJson = (Get-HostSnapshot) | ConvertTo-Json -Depth 6
  [IO.File]::WriteAllText((Join-Path $out "host.json.tmp"), $snapJson, (New-Object Text.UTF8Encoding $false))
  Move-Item -Force (Join-Path $out "host.json.tmp") (Join-Path $out "host.json")
  if ($Json) { $snapJson } else { Write-Output "Host snapshot written: $(Join-Path $out 'host.json')" }
  return
}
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
  execution = (Get-ExecutionMode -DockerGpu:(Test-GpuVerified))
}
try { $h = Invoke-RestMethod -TimeoutSec 15 -Uri "http://127.0.0.1:$Port/api/hardware"; $r.studio_profile = $h.profile.name; $r.studio_encoder = $h.encoder } catch { $r.studio_profile = "studio not running" }
if ($Json) { $r | ConvertTo-Json -Depth 4 } else { $r.GetEnumerator() | ForEach-Object { "{0,-24} {1}" -f $_.Key, (($_.Value | ForEach-Object { if ($_ -is [System.Collections.IDictionary]) { "$($_.name) ($($_.driver))" } else { $_ } }) -join ", ") } }
