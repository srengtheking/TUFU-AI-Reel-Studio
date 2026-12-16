# Verify NVIDIA support: first on Windows (driver, CUDA, NVENC), then inside Docker (engine, GPU access, NVENC). Writes the Windows
# results to data\hardware\native-gpu.json, and data\hardware\gpu-verified.json when Docker works, so start-studio.ps1 uses compose.gpu.yaml.
# Exit code: 0 = the GPU works in Docker, 1 = it works on Windows only, or not at all (see the last lines).
# No images are downloaded: the Docker test uses the studio's own local image.
# Usage: powershell -ExecutionPolicy Bypass -File scripts\check-gpu.ps1
param([string]$Image = "tufu-reel-studio:local")
. "$PSScriptRoot\lib\tufu-common.ps1"
$ok = $true
function Step([string]$name, [bool]$pass, [string]$detail) {
  "{0,-34} {1}  {2}" -f $name, $(if ($pass) { "OK  " } else { "FAIL" }), $detail
  if (-not $pass) { $script:ok = $false }
}
$out = Get-NvidiaGpu
$native = Test-NativeGpu -Force
Step "1. NVIDIA Windows driver" ([bool]$out) $(if ($out) { $out } else { "no answer from nvidia-smi: install the NVIDIA Windows driver" })
Step "2. CUDA on Windows" $native.cuda.ok $native.cuda.detail
Step "3. NVENC on Windows" $native.nvenc.ok $native.nvenc.detail
$onWindows = [bool]$out -and ($native.cuda.ok -or $native.nvenc.ok)
$ok = [bool]$out  # the Docker steps depend on the driver, not on the Windows tests
$engine = (Get-DockerDesktopSettings).EngineTypeWindows
Step "4. Docker engine can pass the GPU" (Test-DockerGpuEngine) $(if ($engine) { "engine: $engine (only wsl2 can)" } else { "engine not stated in Docker's settings" })
if ($ok) { Step "   Docker running" (Test-DockerReady) "" }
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
  if ($onWindows) {
    "`nThe NVIDIA GPU works on Windows, but not inside Docker. The studio runs in hybrid mode: containers on the CPU, GPU AI as Windows programs"
    "(Ollama for Windows, and scripts\start-local-ai.ps1 for ComfyUI and pictures)."
  } else { "`nNVIDIA acceleration is NOT available here; the studio runs in CPU mode (this is expected on a PC without an NVIDIA GPU)." }
}
exit $(if ($ok) { 0 } else { 1 })
