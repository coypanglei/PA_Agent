param([int]$EnginePid=8072)
$ErrorActionPreference="Stop"
$Root=Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$p=Get-CimInstance Win32_Process -Filter "ProcessId=$EnginePid"
if (-not $p) { throw "Expected engine PID is no longer present" }
if ($p.Name -ne "python.exe" -or $p.CommandLine -notmatch "tools/eng_live.py --params v062 --tag v062") { throw "PID command does not match expected v062 engine" }
$stop=Join-Path $Root "logs/engine/STOPPED"
if (Test-Path -LiteralPath $stop) { throw "STOPPED already exists; inspect before modifying" }
Set-Content -LiteralPath $stop -Value "controlled audit deployment"
Stop-Process -Id $EnginePid -Force
Wait-Process -Id $EnginePid -Timeout 15 -ErrorAction SilentlyContinue
$remaining=Get-CimInstance Win32_Process -Filter "Name='python.exe'" | Where-Object { $_.CommandLine -match "eng_live.py" -and $_.CommandLine -match "--tag v062" }
if ($remaining) { throw "A v062 engine remains running" }
Write-Output "Stopped exact v062 instance; watchdog blocked by STOPPED"
