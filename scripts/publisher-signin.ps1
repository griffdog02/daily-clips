<# Opens the dedicated Daily Clips Edge window so PR can sign in to publisher subscriptions. #>
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root
& (Join-Path $Root ".venv\Scripts\python.exe") -m app.jobs.publisher_signin
exit $LASTEXITCODE
