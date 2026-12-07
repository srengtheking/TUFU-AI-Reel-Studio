# Stop TUFU AI Studio gracefully (running jobs are re-queued and resume on the next start). Data is kept.
param([switch]$All)
$ErrorActionPreference = "Stop"
. "$PSScriptRoot\lib\tufu-common.ps1"
Push-Location (Get-TufuRoot)
try {
  if ($All) { & docker compose --profile voxcpm --profile imagegen stop } else { & docker compose stop studio worker telegram }
  Write-TufuLog "TUFU AI Studio stopped" "startup"
} finally { Pop-Location }
