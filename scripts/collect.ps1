<# Live collection for today (or -Date YYYY-MM-DD). Same as the "Collect today's coverage" button. #>
[CmdletBinding()]
param([string]$Date = "", [string]$FeedUrl = "")
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root
$args2 = @("-m", "app.jobs.run_edition", "--live")
if ($Date) { $args2 += @("--date", $Date) }
if ($FeedUrl) { $args2 += @("--feed-url", $FeedUrl) }
& (Join-Path $Root ".venv\Scripts\python.exe") @args2
exit $LASTEXITCODE
