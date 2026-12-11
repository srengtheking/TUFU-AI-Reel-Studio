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

function Get-ComposeFiles([switch]$Gpu) {
  $files = @("-f", "compose.yaml")
  if ($Gpu) { $files += @("-f", "compose.gpu.yaml") }
  return $files
}

function Test-GpuVerified {
  # written by check-gpu.ps1 when Docker could really see the NVIDIA GPU
  return (Test-Path (Join-Path (Get-TufuRoot) "data\hardware\gpu-verified.json"))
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
