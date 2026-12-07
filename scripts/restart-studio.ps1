# Restart TUFU AI Studio (same options as start-studio.ps1).
param([switch]$Gpu, [switch]$Cpu, [switch]$Build)
& "$PSScriptRoot\stop-studio.ps1"
& "$PSScriptRoot\start-studio.ps1" -Gpu:$Gpu -Cpu:$Cpu -Build:$Build
exit $LASTEXITCODE
