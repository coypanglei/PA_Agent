# Full PA signal export for KhQuant (159607, daily @ 15m close, chained continuity).
# Requires provider.api_key in config/settings.json, DEEPSEEK_API_KEY, or WorkBuddy login.
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
Set-Location $Root
$LogDir = Join-Path $Root "logs"
New-Item -ItemType Directory -Force -Path $LogDir | Out-Null
$Log = Join-Path $LogDir "export_kh_signals_full.log"
$Out = "D:\project\py_project\dsh plun\CSkhQuant-main\CSkhQuant-main\strategies\data\pa_signals_159607.csv"

Write-Host "Logging to $Log"
python tools/export_kh_signals.py `
  --symbol 159607 --code 159607.SZ `
  --start 20250211 --end 20260429 `
  --cadence daily --chained --resume `
  --duckdata D:\duckdata `
  --warmup-start 20241101 `
  --out $Out `
  2>&1 | Tee-Object -FilePath $Log -Append
