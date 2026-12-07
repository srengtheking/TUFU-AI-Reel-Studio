# Verify NVIDIA support step by step (Windows driver, WSL2, Docker GPU access, CUDA, NVENC). Read-only, except that
# on success it writes data\hardware\gpu-verified.json so start-studio.ps1 uses compose.gpu.yaml.
# No images are downloaded: the Docker test uses the studio's own local image.
# Usage: powershell -ExecutionPolicy Bypass -File scripts\check-gpu.ps1
param([string]$Image = "tufu-reel-studio:local")
. "$PSScriptRoot\lib\tufu-common.ps1"
$ok = $true
function Step([string]$name, [bool]$pass, [string]$detail) {
  "{0,-34} {1}  {2}" -f $name, $(if ($pass) { "OK  " } else { "FAIL" }), $detail
  if (-not $pass) { $script:ok = $false }
}
$smi = Get-Command nvidia-smi -ErrorAction SilentlyContinue
$out = if ($smi) { (& nvidia-smi --query-gpu=name,memory.total,driver_version --format=csv,noheader 2>&1) -join "; " } else { "nvidia-smi not found: install the NVIDIA Windows driver" }
Step "1. NVIDIA Windows driver" ([bool]$smi -and $LASTEXITCODE -eq 0) $out
$st = ((& wsl.exe --status 2>&1) -join " " -replace "`0", "")
Step "2. WSL status" ($LASTEXITCODE -eq 0) ($st.Trim().Substring(0, [Math]::Min(120, $st.Trim().Length)))
$lv = ((& wsl.exe --list --verbose 2>&1) -join " | " -replace "`0", "")
Step "3. WSL distributions (version 2)" ($lv -match "\s2\s*") $lv.Trim()
Step "4. Docker running" (Test-DockerReady) ""
if ($ok) {
  $d = (& docker run --rm --gpus all --entrypoint nvidia-smi $Image --query-gpu=name,memory.total --format=csv,noheader 2>&1) -join " "
  Step "5. GPU visible inside Docker" ($LASTEXITCODE -eq 0) $d
}
if ($ok) {
  $n = (& docker run --rm --gpus all -e NVIDIA_DRIVER_CAPABILITIES=compute,utility,video --entrypoint ffmpeg $Image -hide_banner -v error -f lavfi -i testsrc2=size=1080x1920:rate=30:duration=1 -c:v h264_nvenc -f null - 2>&1) -join " "
  Step "6. NVENC test encode in Docker" ($LASTEXITCODE -eq 0) $(if ($n) { $n.Substring(0, [Math]::Min(160, $n.Length)) } else { "h264_nvenc works" })
}
$hw = Join-Path (Get-TufuRoot) "data\hardware"
New-Item -ItemType Directory -Force -Path $hw | Out-Null
if ($ok) {
  [ordered]@{ verified = (Get-Date).ToString("o"); computer = $env:COMPUTERNAME; gpu = $out } | ConvertTo-Json | Set-Content (Join-Path $hw "gpu-verified.json") -Encoding UTF8
  "`nGPU verified in Docker. start-studio.ps1 will now use compose.gpu.yaml (building the GPU images downloads CUDA libraries: several GB)."
  "PyTorch CUDA (image service) and faster-whisper CUDA are tested separately on the Hardware page (Run CUDA test) after the GPU build."
} else {
  Remove-Item (Join-Path $hw "gpu-verified.json") -ErrorAction SilentlyContinue
  "`nNVIDIA acceleration is NOT available here; the studio runs in CPU mode (this is expected on a PC without an NVIDIA GPU)."
}
exit $(if ($ok) { 0 } else { 1 })
