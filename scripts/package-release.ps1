# Create a source release zip from the committed tree. git archive only includes tracked files, so
# data/, .env, node_modules, virtual environments, model weights and generated videos are excluded.
param([string]$Version = "0.2.0")
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Push-Location $root
try {
  if (git status --porcelain) { Write-Warning "Uncommitted changes are NOT included in the release." }
  New-Item -ItemType Directory -Force -Path release | Out-Null
  $out = "release\tufu-ai-reel-studio-$Version.zip"
  git archive --format=zip --prefix="tufu-ai-reel-studio-$Version/" -o $out HEAD
  $bad = tar -tf $out | Select-String -Pattern '(^|/)(data|node_modules|\.venv|models)/|\.env$|\.mp4$'
  if ($bad) { Write-Error "Release contains excluded content: $bad"; exit 1 }
  Write-Host "Release: $out"
} finally { Pop-Location }
