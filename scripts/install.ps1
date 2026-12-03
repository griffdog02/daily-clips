<#
.SYNOPSIS
  Install Daily Clips into a local virtual environment and initialize the database.
.DESCRIPTION
  Idempotent: safe to re-run after pulling changes. Never overwrites an existing .env or config.
  Run from anywhere:  powershell -ExecutionPolicy Bypass -File scripts\install.ps1
#>
[CmdletBinding()]
param(
    [string]$Python = "py",
    [switch]$Dev  # also install test tooling (pytest/httpx are already in requirements.lock)
)
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

Write-Host "== Daily Clips install ($Root)" -ForegroundColor Cyan

# 1. Python 3.12
$pyArgs = @()
if ($Python -eq "py") { $pyArgs = @("-3.12") }
$version = & $Python @pyArgs -c "import sys; print('%d.%d' % sys.version_info[:2])" 2>$null
if ($LASTEXITCODE -ne 0 -or $version -ne "3.12") {
    throw "Python 3.12 is required (found '$version'). Install it from python.org, then re-run."
}
Write-Host "Python $version OK"

# 2. Virtual environment
$venvPy = Join-Path $Root ".venv\Scripts\python.exe"
if (-not (Test-Path $venvPy)) {
    Write-Host "Creating .venv"
    & $Python @pyArgs -m venv .venv
    if ($LASTEXITCODE -ne 0) { throw "venv creation failed" }
}

# 3. Dependencies (pinned lock first, then the app itself without re-resolving)
& $venvPy -m pip install --upgrade pip --quiet
& $venvPy -m pip install -r requirements.lock --quiet
if ($LASTEXITCODE -ne 0) { throw "Dependency install failed" }
& $venvPy -m pip install -e . --no-deps --quiet
if ($LASTEXITCODE -ne 0) { throw "App install failed" }
Write-Host "Dependencies installed"

# 4. Local config (never overwrite)
if (-not (Test-Path ".env")) { Copy-Item ".env.example" ".env"; Write-Host "Created .env from .env.example" }
foreach ($name in @("config", "sources")) {
    $target = "config\$name.yaml"
    if (-not (Test-Path $target)) { Copy-Item "config\$name.example.yaml" $target; Write-Host "Created $target" }
}

# Warn when local config predates new example settings (install never overwrites your copy).
$sourcesLocal = "config\sources.yaml"
if ((Test-Path $sourcesLocal) -and ((Get-FileHash $sourcesLocal).Hash -ne (Get-FileHash "config\sources.example.yaml").Hash)) {
    Write-Host "NOTE: config\sources.yaml differs from config\sources.example.yaml." -ForegroundColor Yellow
    Write-Host "      If you haven't customized it, copy the example over it to get the latest source settings." -ForegroundColor Yellow
}

# 5. Database
& $venvPy -m alembic upgrade head
if ($LASTEXITCODE -ne 0) { throw "Database migration failed" }

Write-Host "== Install complete. Start the app with: powershell -ExecutionPolicy Bypass -File scripts\start.ps1" -ForegroundColor Green
