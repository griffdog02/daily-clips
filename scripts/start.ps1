<#
.SYNOPSIS
  Start the Daily Clips web app on the configured host/port (default http://127.0.0.1:8501).
#>
[CmdletBinding()]
param([switch]$NoBrowser)
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

$venvPy = Join-Path $Root ".venv\Scripts\python.exe"
if (-not (Test-Path $venvPy)) { throw "Not installed. Run: powershell -ExecutionPolicy Bypass -File scripts\install.ps1" }

& $venvPy -m alembic upgrade head
if ($LASTEXITCODE -ne 0) { throw "Database migration failed" }

$hostPort = & $venvPy -c "from app.settings import get_config as g; c=g().app; print(f'{c.bind_host}:{c.bind_port}')"
Write-Host "Daily Clips starting at http://$hostPort  (Ctrl+C to stop)" -ForegroundColor Cyan
if (-not $NoBrowser) { Start-Job -ScriptBlock { param($u) Start-Sleep 2; Start-Process $u } -ArgumentList "http://$hostPort" | Out-Null }
& $venvPy -m app
