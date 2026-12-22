# Kills an isolated container twice while it dubs a small test film, and reports what was repeated.
# No network, no ports, no access to .\data. Only the container it created is removed.
param([string]$Image = "tufu-reel-studio:local")
$ErrorActionPreference = "Stop"
$root = Split-Path $PSScriptRoot -Parent
$name = "tufu-dub-check-" + [guid]::NewGuid().ToString("N").Substring(0, 8)
$run = @("run", "-d", "--name", $name, "--network", "none", "--memory", "1500m", "--cpus", "4",
  "-v", "${root}\app:/studio/app:ro", "-v", "${root}\scripts\dubbing_restart_check.py:/studio/check.py:ro",
  "-e", "AUTO_PUBLISH_ENABLED=false", "-e", "TELEGRAM_BOT_ENABLED=false", "-e", "WORKER_MODE=external", "-e", "MIN_FREE_DISK_GB=1",
  "-e", "PYTHONPATH=/studio", $Image, "sh", "-c", "test -f /data/check.json || python check.py seed; exec python check.py work")
function Wait-Takes([string]$pattern, [int]$count) {
  $until = (Get-Date).AddSeconds(150)
  while ((Get-Date) -lt $until) {
    $n = docker exec $name sh -c "grep -c '$pattern' /data/spoken.txt 2>/dev/null || true"
    if ([int]("0" + $n) -ge $count) { return }
    Start-Sleep -Milliseconds 500
  }
  docker logs --tail 30 $name
  throw "Timed out waiting for $pattern"
}
try {
  docker @run | Out-Null
  Wait-Takes "^voice" 8
  docker kill $name | Out-Null
  Write-Output "Killed while speaking"
  docker start $name | Out-Null
  Wait-Takes "^scene" 2
  docker restart -t 10 $name | Out-Null
  Write-Output "Restarted while mixing scenes"
  Wait-Takes "^scene" 6
  docker exec $name sh -c "python check.py report 2>/tmp/report.log || tail -5 /tmp/report.log"
} finally {
  docker rm -f $name | Out-Null
}
