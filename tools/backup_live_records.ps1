# Daily backup of live engine records (events/trades/health/state/params) per tag.
# Usage: powershell -File tools/backup_live_records.ps1 [-Tag v059]
param([string]$Tag = "v059")
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root
$day = Get-Date -Format "yyyy-MM-dd"
$src = Join-Path $Root "logs\engine\$Tag"
$dst = Join-Path $Root "backups\live\$Tag\$day"
if (-not (Test-Path -LiteralPath $src)) { Write-Host "no engine logs for $Tag"; exit 0 }
New-Item -ItemType Directory -Force -Path $dst | Out-Null
foreach ($f in @("trades.jsonl", "events.jsonl", "health.json", "stderr.log")) {
    $p = Join-Path $src $f
    if (Test-Path -LiteralPath $p) { Copy-Item -LiteralPath $p -Destination (Join-Path $dst $f) -Force }
}
$state = Join-Path $Root "data\engine_state_$Tag.json"
if (Test-Path -LiteralPath $state) { Copy-Item -LiteralPath $state -Destination (Join-Path $dst "engine_state_$Tag.json") -Force }
$params = Get-ChildItem -Path (Join-Path $Root "config\engine\params") -Filter "v059*.json" -ErrorAction SilentlyContinue
foreach ($p in $params) { Copy-Item -LiteralPath $p.FullName -Destination (Join-Path $dst $p.Name) -Force }
Write-Host "backed up $Tag -> $dst"
