<#
.SYNOPSIS
  One command, no internet: import the fixture feed, apply the sample AI response, and generate
  all outputs for an edition date (default 2026-12-01).
#>
[CmdletBinding()]
param([string]$Date = "2026-12-01")
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root
$venvPy = Join-Path $Root ".venv\Scripts\python.exe"
if (-not (Test-Path $venvPy)) { throw "Not installed. Run scripts\install.ps1 first." }
& $venvPy -m app.jobs.run_edition --demo --date $Date
exit $LASTEXITCODE
