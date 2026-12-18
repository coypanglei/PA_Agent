# Start pa_engine live (idempotent). Usage: start_engine_live.ps1 [-Params v001] [-Dry] [-Watchdog]
# -Watchdog (scheduled task): honours logs/engine/STOPPED, restarts a hung process
# (health.json older than -StaleSec) and pushes a P0 alert whenever it had to (re)start.
# Also ensures MT5 terminal64 is running (starts it if closed) before launching the engine.
param([string]$Params = "v001", [string]$Tag = "", [switch]$Dry, [switch]$Watchdog, [int]$StaleSec = 300)
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

if (-not $Tag) { $Tag = $Params }
$logDir = Join-Path $Root "logs\engine"
$instDir = Join-Path $logDir $Tag
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
New-Item -ItemType Directory -Force -Path $instDir | Out-Null
$stopFlag = Join-Path $logDir "STOPPED"
$health = Join-Path $instDir "health.json"
$Mt5ExeDefault = "C:\Program Files\TMGM MT5 Terminal\terminal64.exe"

function Import-DotEnv([string]$Path) {
    if (-not (Test-Path $Path)) { return }
    Get-Content -LiteralPath $Path -Encoding UTF8 | ForEach-Object {
        $line = $_.Trim()
        if (-not $line -or $line.StartsWith("#")) { return }
        $i = $line.IndexOf("=")
        if ($i -lt 1) { return }
        $k = $line.Substring(0, $i).Trim()
        $v = $line.Substring($i + 1).Trim()
        if (($v.StartsWith('"') -and $v.EndsWith('"')) -or ($v.StartsWith("'") -and $v.EndsWith("'"))) {
            $v = $v.Substring(1, $v.Length - 2)
        }
        Set-Item -Path "Env:$k" -Value $v
    }
}

function Ensure-Mt5 {
    $procs = @(Get-Process -Name "terminal64" -ErrorAction SilentlyContinue)
    if ($procs.Count -gt 0) { return $null }
    $exe = $env:PA_ENGINE_MT5_EXE
    if (-not $exe) { $exe = $Mt5ExeDefault }
    if (-not (Test-Path -LiteralPath $exe)) {
        return "MT5 未运行且找不到 $exe"
    }
    Start-Process -FilePath $exe
    $deadline = (Get-Date).AddSeconds(45)
    while ((Get-Date) -lt $deadline) {
        Start-Sleep -Seconds 3
        if (Get-Process -Name "terminal64" -ErrorAction SilentlyContinue) {
            Start-Sleep -Seconds 8  # allow auto-login / trade server connect
            return "MT5 已关闭，已重新启动 terminal64"
        }
    }
    return "已尝试启动 MT5，但 45 秒内未见 terminal64 进程"
}

function Send-Alert([string]$Title, [string[]]$Lines) {
    $a = @("tools/eng_notify.py", "--level", "P0", "--title", $Title)
    foreach ($l in $Lines) { $a += @("--line", $l) }
    & python @a | Out-Null
}

Import-DotEnv (Join-Path $Root ".env")
if (-not $env:PA_ENGINE_LLM_MODEL) {
    $env:PA_ENGINE_LLM_MODEL = "aggregate/deepseek-v4-1-flash"
}

# XAUUSD weekend close (Fri 21:00 UTC .. Sun 23:00 UTC): do not (re)start live.
$weekend = & python -c "from pa_engine.live.market_hours import is_weekend_closed; raise SystemExit(0 if is_weekend_closed() else 1)"
if ($LASTEXITCODE -eq 0) {
    if (-not $Watchdog) { Write-Host "weekend market closed; not starting tag=$Tag" }
    exit 0
}

if ($Watchdog) {
    if (Test-Path $stopFlag) { exit 0 }
} else {
    Remove-Item $stopFlag -ErrorAction SilentlyContinue
}

$mt5Note = Ensure-Mt5

$running = Get-CimInstance Win32_Process -Filter "Name='python.exe'" |
    Where-Object { $_.CommandLine -match "eng_live\.py" -and $_.CommandLine -match ("--tag\s+" + [regex]::Escape($Tag)) }
$reason = $null
$tail = ""
if ($running) {
    if (-not $Watchdog) {
        Write-Host "pa_engine already running: PID $($running.ProcessId -join ',')"
        if ($mt5Note) { Write-Host $mt5Note }
        exit 0
    }
    $age = if (Test-Path $health) { ((Get-Date) - (Get-Item $health).LastWriteTime).TotalSeconds } else { 1e9 }
    # If we just relaunched MT5, bounce the engine so MetaTrader5.initialize() reconnects.
    if ($mt5Note) {
        $running | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }
        $reason = $mt5Note + "，已重启引擎以重连"
        $running = $null
    } elseif ($age -lt $StaleSec) {
        exit 0
    } else {
        $running | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }
        $reason = "引擎卡住(health.json $([int]$age) 秒没更新)，已强制重启"
        $running = $null
    }
}
if (-not $running -and $Watchdog -and -not $reason) {
    $err = Join-Path $instDir "stderr.log"
    if (Test-Path $err) { $tail = (Get-Content $err -Tail 1 -ErrorAction SilentlyContinue) -join "" }
    $reason = "引擎进程不在，已自动重启"
}

$args = @("tools/eng_live.py", "--params", $Params, "--tag", $Tag)
if ($Dry) { $args += "--dry" }
$p = Start-Process -FilePath "python" -ArgumentList $args -WorkingDirectory $Root -WindowStyle Hidden -PassThru `
    -RedirectStandardOutput (Join-Path $instDir "stdout.log") -RedirectStandardError (Join-Path $instDir "stderr.log")
Write-Host "Started pa_engine PID $($p.Id) params=$Params tag=$Tag dry=$Dry model=$($env:PA_ENGINE_LLM_MODEL)"
if ($mt5Note) { Write-Host $mt5Note }
if ($reason -or $mt5Note) {
    $lines = @()
    if ($reason) { $lines += $reason }
    if ($mt5Note) { $lines += $mt5Note }
    $lines += "新 PID $($p.Id) 参数 $Params"
    if ($tail) { $lines += "stderr: $($tail.Substring(0, [Math]::Min(200, $tail.Length)))" }
    Send-Alert "引擎看门狗重启" $lines
}
exit 0
