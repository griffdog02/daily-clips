<#
.SYNOPSIS
  Archive the Daily Clips database and start fresh (for demos). The old data is kept in
  .runtime\data\archive\. Config, publisher sign-in, and generated files are not touched.
.EXAMPLE
  powershell -ExecutionPolicy Bypass -File scripts\reset-demo.ps1 -LookbackHours 72
#>
[CmdletBinding()]
param([ValidateSet(24, 48, 72, 168)][int]$LookbackHours = 48)
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root
& (Join-Path $Root ".venv\Scripts\python.exe") -m app.jobs.reset_data --lookback $LookbackHours --yes
exit $LASTEXITCODE
