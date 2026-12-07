# Start TUFU AI Studio automatically when you log in to Windows (Task Scheduler, current user, no stored password).
# It waits for Docker Desktop, picks CPU or NVIDIA (verified GPU only) and starts the local services.
# Nothing is exposed publicly (port 8090 is bound to 127.0.0.1). Remove with scripts\remove-autostart.ps1.
param([int]$DelaySeconds = 60, [string]$TaskName = "TUFU AI Studio")
$ErrorActionPreference = "Stop"
$script = Join-Path $PSScriptRoot "start-studio.ps1"
$action = New-ScheduledTaskAction -Execute "powershell.exe" -Argument "-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$script`"" -WorkingDirectory (Split-Path -Parent $PSScriptRoot)
$trigger = New-ScheduledTaskTrigger -AtLogOn -User "$env:USERDOMAIN\$env:USERNAME"
$trigger.Delay = "PT{0}S" -f $DelaySeconds
$principal = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" -LogonType Interactive -RunLevel Limited
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable -ExecutionTimeLimit (New-TimeSpan -Hours 1)
Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Principal $principal -Settings $settings -Force | Out-Null
Write-Host "Installed: '$TaskName' starts TUFU AI Studio $DelaySeconds s after you log in. Log: data\logs\startup.log"
Write-Host "Docker Desktop: also tick 'Start Docker Desktop when you sign in' in its settings (the script starts it otherwise)."
