# Stop pa_engine live. Broker-side SL/TP stay in place; restart resumes from data/engine_state.json.
# Writes logs/engine/STOPPED so the watchdog task does not restart it; start_engine_live.ps1 clears it.
$ErrorActionPreference = "SilentlyContinue"
$Root = Split-Path -Parent $PSScriptRoot
$logDir = Join-Path $Root "logs\engine"
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
Set-Content -Path (Join-Path $logDir "STOPPED") -Value (Get-Date -Format o)
Get-CimInstance Win32_Process -Filter "Name='python.exe'" |
    Where-Object { $_.CommandLine -match "eng_live\.py" } |
    ForEach-Object {
        Write-Host "Stopping pa_engine PID $($_.ProcessId)"
        Stop-Process -Id $_.ProcessId -Force
    }
exit 0
