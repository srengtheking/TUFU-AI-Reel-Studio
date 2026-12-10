# Create a local data backup using the existing PowerShell backup implementation.
[CmdletBinding()]
param([string]$Destination = "backups", [switch]$NoStop)

$ErrorActionPreference = "Stop"
& "$PSScriptRoot\scripts\backup.ps1" @PSBoundParameters
