# Remove the Windows login autostart created by install-autostart.ps1 (the studio itself is not stopped).
param([string]$TaskName = "TUFU AI Studio")
if (Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue) {
  Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
  Write-Host "Removed '$TaskName'."
} else { Write-Host "No task named '$TaskName'." }
