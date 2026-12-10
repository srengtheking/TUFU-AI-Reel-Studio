<#
.SYNOPSIS
  Delegate one task to the OpenAI Codex CLI (assistant developer) with guard rails.

.DESCRIPTION
  Used by Claude Code (lead developer). See "Codex assistant workflow" in CLAUDE.md / AGENTS.md.
  - One Codex run at a time (lock file in .codex-runs/).
  - read-only sandbox by default; workspace-write only with an explicit -Files allow-list.
  - Refuses workspace-write if an allowed file already has uncommitted changes
    (user or lead work in progress) unless -AllowDirty is given.
  - Hashes the working tree before/after and reports every changed file, flagging
    changes outside the allow-list as SCOPE VIOLATION (never auto-reverted: they may be user edits).
  - Never uses --dangerously-bypass-approvals-and-sandbox. Network stays off in the sandbox.
  - Logs prompt, final message and change report to .codex-runs/<stamp>-<name>/ (gitignored).

.EXAMPLE
  .\scripts\codex_task.ps1 -Name review-long -TaskFile task.md
  .\scripts\codex_task.ps1 -Name fix-x -TaskFile task.md -Sandbox workspace-write -Files app/stock.py,tests/test_stock.py
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)][string]$Name,
    [Parameter(Mandatory = $true)][string]$TaskFile,
    [ValidateSet('read-only', 'workspace-write')][string]$Sandbox = 'read-only',
    [string[]]$Files = @(),
    [int]$TimeoutMin = 30,
    [switch]$AllowDirty
)

$ErrorActionPreference = 'Stop'
if ($env:TUFU_AI_BRIDGE_CHILD -and $env:TUFU_AI_BRIDGE_ID -ne $Name) {
    throw 'A bridge subprocess cannot delegate Codex tasks.'
}
$env:TUFU_AI_BRIDGE_ID = $null
$repo = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
Set-Location $repo

if (-not (Get-Command codex -ErrorAction SilentlyContinue)) { throw 'codex CLI not found on PATH' }
if (-not (Test-Path $TaskFile)) { throw "Task file not found: $TaskFile" }
if ($Name -notmatch '^[A-Za-z0-9._-]{1,60}$') { throw 'Name must be [A-Za-z0-9._-], max 60 chars' }

# Normalise allow-list (repo-relative, forward slashes; a trailing / allows a whole folder)
$Files = @($Files | ForEach-Object { $_ -split ',' } | Where-Object { $_ } | ForEach-Object { ($_.Trim() -replace '\\', '/') -replace '^\./', '' })
if ($Sandbox -eq 'workspace-write' -and $Files.Count -eq 0) { throw 'workspace-write needs -Files (allow-list of files/folders Codex may modify)' }

function Test-Allowed([string]$path) {
    foreach ($f in $Files) {
        if ($f.EndsWith('/')) { if ($path.StartsWith($f)) { return $true } }
        elseif ($path -eq $f) { return $true }
    }
    return $false
}

function Get-TreeSnapshot {
    $map = @{}
    $list = git -c core.quotepath=off ls-files -co --exclude-standard
    foreach ($p in $list) {
        $full = Join-Path $repo $p
        if (Test-Path -LiteralPath $full -PathType Leaf) { $map[$p] = (Get-FileHash -LiteralPath $full -Algorithm SHA1).Hash }
        else { $map[$p] = 'MISSING' }
    }
    return $map
}

# ---- lock: one Codex run at a time
$runsDir = Join-Path $repo '.codex-runs'
New-Item -ItemType Directory -Force $runsDir | Out-Null
$lock = Join-Path $runsDir 'codex.lock'
try { $lockStream = [IO.File]::Open($lock, 'OpenOrCreate', 'ReadWrite', 'None') }
catch { throw 'Another Codex task is running (.codex-runs/codex.lock is held). Wait for it to finish.' }

try {
    # ---- refuse to work on files with uncommitted changes
    $dirty = @(git -c core.quotepath=off status --porcelain | ForEach-Object { ($_.Substring(3) -replace '^"|"$', '') -replace '.* -> ', '' })
    if ($Sandbox -eq 'workspace-write' -and -not $AllowDirty) {
        $clash = @($dirty | Where-Object { Test-Allowed $_ })
        if ($clash.Count) { throw "Allowed files have uncommitted changes (user/lead work): $($clash -join ', '). Commit/stash them or pass -AllowDirty if they are the lead's own changes." }
    }

    $stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
    $runDir = Join-Path $runsDir "$stamp-$Name"
    New-Item -ItemType Directory -Force $runDir | Out-Null

    $scope = if ($Sandbox -eq 'workspace-write') { "You MAY modify ONLY these paths (a trailing / means anything inside that folder):`n" + (($Files | ForEach-Object { "- $_" }) -join "`n") } else { 'READ-ONLY task: do not modify, create or delete any file.' }
    $protectedDirty = @($dirty | Where-Object { -not ($AllowDirty -and (Test-Allowed $_)) })
    $dirtyNote = if ($protectedDirty.Count) { "These files have uncommitted user/lead changes. Do not modify them: $($protectedDirty -join ', ')" } else { 'No dirty files outside the approved scope.' }
    $header = @"
You are Codex, the ASSISTANT developer on TUFU AI Reel Studio. Claude Code is the lead developer and will review, integrate and test your work.
Follow AGENTS.md (project rules + "Codex assistant workflow" section).

Rules for this task:
- $scope
- $dirtyNote
- Do not edit PROGRESS.md, TASKS.md, CLAUDE.md, AGENTS.md, .env or anything in data/, unless listed above.
- Do not commit, push, reset, stash or checkout. Do not install packages or download models. No network access.
- Do not start Docker, Ollama, Whisper, VoxCPM, ComfyUI or other heavy AI models. Fast unit tests are fine:
  .\.venv\Scripts\python.exe -m pytest -q backend/tests/<relevant file>   and   .\.venv\Scripts\ruff.exe check backend scripts
- Never print or read secrets (.env, tokens, auth files).
- Keep the repo style (ruff line-length 160; do not reformat unrelated code).
- If something blocks you, stop and explain instead of working around the rules.

Finish with a report in this exact shape:
## Summary
## Files changed
## Tests run (exact commands and results)
## Risks / open questions

=== TASK ===
"@
    $prompt = $header + "`n" + (Get-Content -Raw -Encoding UTF8 $TaskFile)
    $promptFile = Join-Path $runDir 'prompt.md'
    [IO.File]::WriteAllText($promptFile, $prompt, (New-Object Text.UTF8Encoding $false))

    $before = Get-TreeSnapshot
    $outFile = Join-Path $runDir 'output.md'
    $logFile = Join-Path $runDir 'codex.log'
    Write-Host "[codex_task] $Name  sandbox=$Sandbox  run=$runDir"
    $t0 = Get-Date

    $pidFile = Join-Path $runDir 'job.pid'
    $job = Start-Job -ScriptBlock {
        param($repo, $sandbox, $promptFile, $outFile, $logFile, $pidFile)
        Set-Location $repo
        Set-Content -LiteralPath $pidFile -Value $PID
        $OutputEncoding = New-Object Text.UTF8Encoding $false
        Get-Content -Raw -Encoding UTF8 $promptFile | codex exec -s $sandbox --color never -C $repo -o $outFile - *> $logFile
        $LASTEXITCODE
    } -ArgumentList $repo, $Sandbox, $promptFile, $outFile, $logFile, $pidFile

    if (-not (Wait-Job $job -Timeout ($TimeoutMin * 60))) {
        if (Test-Path -LiteralPath $pidFile) {
            $jobPid = Get-Content -LiteralPath $pidFile
            if ($jobPid -match '^\d+$' -and $job.State -eq 'Running') {
                & taskkill.exe /PID $jobPid /T /F 2>&1 | Out-Null
            }
        }
        Stop-Job $job
        $exit = 'TIMEOUT'
    } else { $exit = (Receive-Job $job | Select-Object -Last 1) }
    Remove-Job $job -Force
    $secs = [int]((Get-Date) - $t0).TotalSeconds

    # ---- change report
    $after = Get-TreeSnapshot
    $changed = @()
    foreach ($k in ($before.Keys + $after.Keys | Sort-Object -Unique)) {
        if ($before[$k] -ne $after[$k]) { $changed += $k }
    }
    $leadOwned = @('PROGRESS.md', 'TASKS.md', 'CLAUDE.md', 'AGENTS.md')
    $violations = @($changed | Where-Object { -not (Test-Allowed $_) -and $leadOwned -notcontains $_ })

    $report = @("exit: $exit", "seconds: $secs", "sandbox: $Sandbox", "allowed: $($Files -join ', ')", '', 'changed files:')
    $report += if ($changed.Count) { $changed | ForEach-Object { if (Test-Allowed $_) { "  $_" } elseif ($leadOwned -contains $_) { "  lead-owned doc (concurrent lead edit, check if unexpected): $_" } else { "  SCOPE VIOLATION: $_" } } } else { '  (none)' }
    if ($violations.Count) { $report += '', 'WARNING: files outside the allow-list changed during the run. They may be Codex or concurrent user edits: review, do not blindly revert.' }
    $report | Set-Content -Encoding UTF8 (Join-Path $runDir 'changes.txt')

    Write-Host ($report -join "`n")
    Write-Host "`n===== CODEX FINAL MESSAGE ====="
    if (Test-Path $outFile) { Get-Content -Raw -Encoding UTF8 $outFile } else { Write-Host '(no final message; see codex.log)'; Get-Content $logFile -Tail 30 -ErrorAction SilentlyContinue }
    if ($exit -ne 0 -or $violations.Count) { exit 1 }
}
finally {
    $lockStream.Close()
}
