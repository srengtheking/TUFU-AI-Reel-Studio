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
  Add-Type -AssemblyName System.IO.Compression.FileSystem
  $zip = [System.IO.Compression.ZipFile]::OpenRead((Resolve-Path $out))
  try { $names = $zip.Entries | ForEach-Object { $_.FullName } } finally { $zip.Dispose() }
  $bad = $names | Select-String -Pattern '(^|/)(data|node_modules|\.venv|models)/|\.env$|\.mp4$'
  if ($bad) { Write-Error "Release contains excluded content: $bad"; exit 1 }
  Write-Host "Release: $out ($($names.Count) entries, no data/secrets/videos/node_modules)"
} finally { Pop-Location }
