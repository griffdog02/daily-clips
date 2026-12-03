<# Run the test suite. Extra args pass through to pytest, e.g.  scripts\test.ps1 -k docx #>
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root
& (Join-Path $Root ".venv\Scripts\python.exe") -m pytest @args
exit $LASTEXITCODE
