# Shared helpers for the TUFU AI Studio Windows scripts (dot-source: . "$PSScriptRoot\lib\tufu-common.ps1").
# Windows PowerShell 5.1 compatible. No secrets are written to logs.

$script:TufuRoot = Split-Path -Parent (Split-Path -Parent $PSCommandPath)
if ((Split-Path -Leaf $script:TufuRoot) -eq "scripts") { $script:TufuRoot = Split-Path -Parent $script:TufuRoot }

function Get-TufuRoot { return $script:TufuRoot }

function Write-TufuLog([string]$Message, [string]$LogName = "scripts") {
  $line = "{0}  {1}" -f (Get-Date -Format "yyyy-MM-dd HH:mm:ss"), $Message
  Write-Host $line
  try {
    $dir = Join-Path (Get-TufuRoot) "data\logs"
    New-Item -ItemType Directory -Force -Path $dir | Out-Null
    Add-Content -Path (Join-Path $dir "$LogName.log") -Value $line -Encoding UTF8
  } catch { }
}

function Test-DockerReady {
  $null = & docker info --format "{{.ServerVersion}}" 2>$null
  return ($LASTEXITCODE -eq 0)
}

function Wait-Docker([int]$TimeoutSec = 300, [switch]$StartDesktop) {
  if (Test-DockerReady) { return $true }
  if ($StartDesktop) {
    # Machine-wide install, or the per-user install (Docker Desktop installed without admin rights)
    $exe = @((Join-Path $env:ProgramFiles "Docker\Docker\Docker Desktop.exe"),
             (Join-Path $env:LOCALAPPDATA "Programs\DockerDesktop\Docker Desktop.exe")) | Where-Object { Test-Path $_ } | Select-Object -First 1
    if ($exe) { Write-TufuLog "Starting Docker Desktop"; Start-Process -FilePath $exe | Out-Null }
  }
  $deadline = (Get-Date).AddSeconds($TimeoutSec)
  while ((Get-Date) -lt $deadline) {
    Start-Sleep -Seconds 5
    if (Test-DockerReady) { return $true }
  }
  return $false
}

function Wait-StudioHealth([int]$Port = 8090, [int]$TimeoutSec = 180) {
  $deadline = (Get-Date).AddSeconds($TimeoutSec)
  while ((Get-Date) -lt $deadline) {
    try {
      $r = Invoke-WebRequest -UseBasicParsing -TimeoutSec 5 -Uri "http://127.0.0.1:$Port/api/health"
      if ($r.StatusCode -eq 200) { return $true }
    } catch { }
    Start-Sleep -Seconds 3
  }
  return $false
}

function Restore-ContainerCpu([string]$Folder = (Get-TufuRoot)) {
  # After Windows slept (laptop lid closed), a container with a CPU limit can stay at 0 % for ever: not even "docker kill" ends it.
  # Setting the limit again releases it (seen and tested with Docker VMM). Only containers started from $Folder are touched.
  $done = @()
  foreach ($id in @(& docker ps -q --no-trunc --filter "label=com.docker.compose.project.working_dir=$Folder" 2>$null)) {
    $c = "$(& docker inspect --format '{{.Name}} {{.HostConfig.NanoCpus}}' $id 2>$null)" -split ' '
    $cpus = [double]$c[1] / 1e9
    if ($cpus -le 0) { continue }
    foreach ($n in @(($cpus + 0.5), $cpus)) { $null = & docker update --cpus ($n.ToString([Globalization.CultureInfo]::InvariantCulture)) $id 2>$null }
    $done += $c[0].TrimStart('/')
  }
  return $done
}

function Get-ComposeFiles([switch]$Gpu) {
  $files = @("-f", "compose.yaml")
  if ($Gpu) { $files += @("-f", "compose.gpu.yaml") }
  return $files
}

function Get-DockerDesktopSettings {
  # Docker Desktop's own settings file; $null when it is not there (other Docker installs)
  $f = Join-Path $env:APPDATA "Docker\settings-store.json"
  if (-not (Test-Path -LiteralPath $f)) { return $null }
  try { return (Get-Content -Raw -LiteralPath $f | ConvertFrom-Json) } catch { return $null }
}

function Test-DockerGpuEngine {
  # Only the WSL2 engine can pass an NVIDIA GPU into containers (not Docker VMM or Hyper-V). Unknown settings: let the real test decide.
  $s = Get-DockerDesktopSettings
  if (-not $s) { return $true }
  return [bool]($s.EngineTypeWindows -eq "wsl2" -or (-not $s.EngineTypeWindows -and $s.wslEngineEnabled -ne $false))
}

function Test-GpuVerified {
  # written by check-gpu.ps1 when Docker could really see the NVIDIA GPU; worthless after a change to another Docker engine
  return ((Test-Path (Join-Path (Get-TufuRoot) "data\hardware\gpu-verified.json")) -and (Test-DockerGpuEngine))
}

function Get-NvidiaGpu {
  # "name, memory, driver" of the first NVIDIA GPU that Windows sees, or ""
  if (-not (Get-Command nvidia-smi -ErrorAction SilentlyContinue)) { return "" }
  $o = @(& nvidia-smi --query-gpu=name,memory.total,driver_version --format=csv,noheader 2>$null)
  if ($LASTEXITCODE -ne 0 -or -not $o.Count) { return "" }
  return "$($o[0])".Trim()
}

function Get-ExecutionMode([switch]$DockerGpu) {
  # docker-gpu: containers use the GPU | hybrid: containers on the CPU, GPU AI as Windows programs | cpu: no usable NVIDIA GPU
  if ($DockerGpu) { return "docker-gpu" }
  if (Get-NvidiaGpu) { return "hybrid" }
  return "cpu"
}

function Get-LocalAiRoot { return (Join-Path (Split-Path -Parent (Get-TufuRoot)) "tufu-local-ai") }

function Test-NativeGpu([switch]$Force) {
  # Real CUDA calculation and NVENC encode on Windows (no Docker). Kept in data\hardware\native-gpu.json until the GPU or driver changes.
  $file = Join-Path (Get-TufuRoot) "data\hardware\native-gpu.json"
  $gpu = Get-NvidiaGpu
  if (-not $Force -and (Test-Path $file)) {
    try { $old = Get-Content -Raw $file | ConvertFrom-Json; if ($old.gpu -eq $gpu) { return $old } } catch { }
  }
  $r = [ordered]@{ tested_at = [DateTimeOffset]::Now.ToUnixTimeSeconds(); gpu = $gpu
    cuda = [ordered]@{ tested = $false; ok = $false; detail = "no NVIDIA GPU" }; nvenc = [ordered]@{ tested = $false; ok = $false; detail = "no NVIDIA GPU" } }
  if ($gpu) {
    $ai = Get-LocalAiRoot
    $py = @((Join-Path $ai "ComfyUI_windows_portable\python_embeded\python.exe"), (Join-Path $ai "imagegen-venv\Scripts\python.exe")) | Where-Object { Test-Path $_ } | Select-Object -First 1
    $tmp = [IO.Path]::GetTempFileName()
    $before = $ErrorActionPreference; $ErrorActionPreference = "Continue"
    try {
      if ($py) {
        $code = "import torch; x=torch.randn(512,512,device='cuda',dtype=torch.float16); y=(x@x).float().sum().item(); print('OK' if y==y else 'NaN', 'PyTorch', torch.__version__)"
        $o = (& $py -I -c $code 2>$tmp) -join " "
        $r.cuda = [ordered]@{ tested = $true; ok = ($LASTEXITCODE -eq 0 -and $o -match '^OK '); detail = $(if ($o) { $o } else { "$(Get-Content $tmp -Tail 1)" }) }
      } else { $r.cuda.detail = "no local AI Python found (LOCAL_GPU_SETUP.md)" }
      if (Get-Command ffmpeg -ErrorAction SilentlyContinue) {
        & ffmpeg -hide_banner -v error -f lavfi -i testsrc2=size=1080x1920:rate=30:duration=1 -c:v h264_nvenc -pix_fmt yuv420p -f null - 2>$tmp
        $r.nvenc = [ordered]@{ tested = $true; ok = ($LASTEXITCODE -eq 0); detail = $(if ($LASTEXITCODE -eq 0) { "h264_nvenc 1080x1920" } else { "$(Get-Content $tmp -Tail 1)" }) }
      } else { $r.nvenc.detail = "ffmpeg is not installed on Windows" }
    } finally { $ErrorActionPreference = $before; Remove-Item $tmp -Force -ErrorAction SilentlyContinue }
  }
  New-Item -ItemType Directory -Force -Path (Split-Path -Parent $file) | Out-Null
  [IO.File]::WriteAllText($file, ($r | ConvertTo-Json -Depth 4), (New-Object Text.UTF8Encoding $false))
  return ($r | ConvertTo-Json -Depth 4 | ConvertFrom-Json)
}

# ---------------------------------------------------------------- is a rebuild needed?
function Get-BuildHash {
  # Everything the studio image is built from. Same hash + image still there = nothing to rebuild.
  $root = Get-TufuRoot
  $files = @(Get-Item (Join-Path $root "Dockerfile"), (Join-Path $root "requirements.txt"), (Join-Path $root "requirements-ml.txt"), (Join-Path $root ".dockerignore"))
  $files += @(Get-ChildItem (Join-Path $root "app") -Recurse -File | Where-Object { $_.FullName -notmatch '\\__pycache__\\' })
  $files += @(Get-ChildItem (Join-Path $root "frontend") -File)
  foreach ($d in @(Get-ChildItem (Join-Path $root "frontend") -Directory | Where-Object { $_.Name -notin @("node_modules", "dist") })) { $files += @(Get-ChildItem $d.FullName -Recurse -File) }
  $lines = $files | Sort-Object FullName | ForEach-Object { "{0} {1}" -f $_.FullName.Substring($root.Length), (Get-Sha256 $_.FullName) }
  $sha = [Security.Cryptography.SHA256]::Create()
  try { return ([BitConverter]::ToString($sha.ComputeHash([Text.Encoding]::UTF8.GetBytes(($lines -join "`n")))) -replace '-', '').ToLowerInvariant() } finally { $sha.Dispose() }
}

function Get-ImageId([string]$Image) {
  $before = $ErrorActionPreference; $ErrorActionPreference = "Continue"
  try { $id = & docker image inspect --format "{{.Id}}" $Image 2>$null; if ($LASTEXITCODE -eq 0) { return "$id".Trim() } } finally { $ErrorActionPreference = $before }
  return ""
}

function Test-BuildNeeded([string]$Image) {
  $id = Get-ImageId $Image
  if (-not $id) { return $true }
  try {
    $b = Get-Content -Raw (Join-Path (Get-TufuRoot) "data\hardware\image-build.json") -ErrorAction Stop | ConvertFrom-Json
    return -not ($b.image -eq $Image -and $b.id -eq $id -and $b.source -eq (Get-BuildHash))
  } catch { return $true }
}

function Save-BuildRecord([string]$Image, [string]$Source) {
  $f = Join-Path (Get-TufuRoot) "data\hardware\image-build.json"
  New-Item -ItemType Directory -Force -Path (Split-Path -Parent $f) | Out-Null
  [IO.File]::WriteAllText($f, ([ordered]@{ image = $Image; id = (Get-ImageId $Image); source = $Source; built = (Get-Date).ToString("o") } | ConvertTo-Json), (New-Object Text.UTF8Encoding $false))
}

# ---------------------------------------------------------------- checksums
function Get-Sha256([string]$Path) { return (Get-FileHash -Algorithm SHA256 -LiteralPath $Path).Hash.ToLowerInvariant() }

# ---------------------------------------------------------------- encryption (AES-256-CBC + HMAC-SHA256, PBKDF2)
# File layout: "TUFUENC2" | hmac(32) | salt(16) | iv(16) | ciphertext. The HMAC covers salt + iv + ciphertext and is
# checked before anything is decrypted (wrong passphrase or damaged file is reported, nothing is written).
function Get-TufuKeys([string]$Passphrase, [byte[]]$Salt) {
  $kdf = New-Object System.Security.Cryptography.Rfc2898DeriveBytes($Passphrase, $Salt, 200000, [System.Security.Cryptography.HashAlgorithmName]::SHA256)
  $bytes = $kdf.GetBytes(64)
  $kdf.Dispose()
  return @{ Enc = [byte[]]$bytes[0..31]; Mac = [byte[]]$bytes[32..63] }
}

function Get-TufuMac([string]$Path, [byte[]]$MacKey) {
  $hmac = New-Object System.Security.Cryptography.HMACSHA256(,$MacKey)
  $fs = [System.IO.File]::OpenRead($Path)
  try { $fs.Seek(40, [System.IO.SeekOrigin]::Begin) | Out-Null; return $hmac.ComputeHash($fs) } finally { $fs.Dispose(); $hmac.Dispose() }
}

function Protect-TufuFile([string]$InPath, [string]$OutPath, [string]$Passphrase) {
  if ($Passphrase.Length -lt 12) { throw "Use a passphrase of at least 12 characters." }
  $rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
  $salt = New-Object byte[] 16; $rng.GetBytes($salt); $rng.Dispose()
  $k = Get-TufuKeys $Passphrase $salt
  $aes = [System.Security.Cryptography.Aes]::Create()
  $aes.KeySize = 256; $aes.Mode = "CBC"; $aes.Padding = "PKCS7"; $aes.Key = $k.Enc; $aes.GenerateIV()
  $out = [System.IO.File]::Create($OutPath)
  $head = [System.Text.Encoding]::ASCII.GetBytes("TUFUENC2") + (New-Object byte[] 32) + $salt + $aes.IV
  $out.Write($head, 0, $head.Length)
  $cs = New-Object System.Security.Cryptography.CryptoStream($out, $aes.CreateEncryptor(), [System.Security.Cryptography.CryptoStreamMode]::Write)
  $inp = [System.IO.File]::OpenRead($InPath)
  try { $inp.CopyTo($cs, 4MB); $cs.FlushFinalBlock() } finally { $inp.Dispose(); $cs.Dispose(); $aes.Dispose() }
  $tag = Get-TufuMac $OutPath $k.Mac
  $fs = [System.IO.File]::OpenWrite($OutPath)
  try { $fs.Seek(8, [System.IO.SeekOrigin]::Begin) | Out-Null; $fs.Write($tag, 0, 32) } finally { $fs.Dispose() }
}

function Unprotect-TufuFile([string]$InPath, [string]$OutPath, [string]$Passphrase) {
  $fs = [System.IO.File]::OpenRead($InPath)
  try {
    $head = New-Object byte[] 72
    if ($fs.Read($head, 0, 72) -ne 72 -or [System.Text.Encoding]::ASCII.GetString($head, 0, 8) -ne "TUFUENC2") { throw "Not a TUFU encrypted migration file." }
  } finally { $fs.Dispose() }
  $k = Get-TufuKeys $Passphrase ([byte[]]$head[40..55])
  $tag = Get-TufuMac $InPath $k.Mac
  if ([System.BitConverter]::ToString($tag) -ne [System.BitConverter]::ToString([byte[]]$head[8..39])) {
    throw "Wrong passphrase or damaged migration file (integrity check failed)."
  }
  $aes = [System.Security.Cryptography.Aes]::Create()
  $aes.KeySize = 256; $aes.Mode = "CBC"; $aes.Padding = "PKCS7"; $aes.Key = $k.Enc; $aes.IV = [byte[]]$head[56..71]
  $inp = [System.IO.File]::OpenRead($InPath)
  $inp.Seek(72, [System.IO.SeekOrigin]::Begin) | Out-Null
  $cs = New-Object System.Security.Cryptography.CryptoStream($inp, $aes.CreateDecryptor(), [System.Security.Cryptography.CryptoStreamMode]::Read)
  $out = [System.IO.File]::Create($OutPath)
  try { $cs.CopyTo($out, 4MB) } finally { $out.Dispose(); $cs.Dispose(); $aes.Dispose() }
}

function Read-TufuPassphrase([string]$Prompt = "Migration passphrase (12+ characters)") {
  if ($env:TUFU_MIGRATION_PASSPHRASE) { return $env:TUFU_MIGRATION_PASSPHRASE }
  $s = Read-Host -AsSecureString $Prompt
  $p = [Runtime.InteropServices.Marshal]::PtrToStringAuto([Runtime.InteropServices.Marshal]::SecureStringToBSTR($s))
  return $p
}
