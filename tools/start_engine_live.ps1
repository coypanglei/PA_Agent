# Start pa_engine live (idempotent). Usage: start_engine_live.ps1 [-Params v001] [-Dry] [-Watchdog]
# -Watchdog (scheduled task): honours logs/engine/STOPPED, restarts a hung process
# (health.json older than -StaleSec) and pushes a P0 alert whenever it had to (re)start.
param([string]$Params = "v001", [switch]$Dry, [switch]$Watchdog, [int]$StaleSec = 300)
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

$logDir = Join-Path $Root "logs\engine"
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
$stopFlag = Join-Path $logDir "STOPPED"
$health = Join-Path $logDir "health.json"

function Send-Alert([string]$Title, [string[]]$Lines) {
    $a = @("tools/eng_notify.py", "--level", "P0", "--title", $Title)
    foreach ($l in $Lines) { $a += @("--line", $l) }
    & python @a | Out-Null
}

if ($Watchdog) {
    if (Test-Path $stopFlag) { exit 0 }
} else {
    Remove-Item $stopFlag -ErrorAction SilentlyContinue
}

$running = Get-CimInstance Win32_Process -Filter "Name='python.exe'" |
    Where-Object { $_.CommandLine -match "eng_live\.py" }
$reason = $null
if ($running) {
    if (-not $Watchdog) {
        Write-Host "pa_engine already running: PID $($running.ProcessId -join ',')"
        exit 0
    }
    $age = if (Test-Path $health) { ((Get-Date) - (Get-Item $health).LastWriteTime).TotalSeconds } else { 1e9 }
    if ($age -lt $StaleSec) { exit 0 }
    $running | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }
    $reason = "引擎卡住(health.json $([int]$age) 秒没更新)，已强制重启"
} elseif ($Watchdog) {
    $tail = ""
    $err = Join-Path $logDir "stderr.log"
    if (Test-Path $err) { $tail = (Get-Content $err -Tail 1 -ErrorAction SilentlyContinue) -join "" }
    $reason = "引擎进程不在，已自动重启"
}

$args = @("tools/eng_live.py", "--params", $Params)
if ($Dry) { $args += "--dry" }
$p = Start-Process -FilePath "python" -ArgumentList $args -WorkingDirectory $Root -WindowStyle Hidden -PassThru `
    -RedirectStandardOutput (Join-Path $logDir "stdout.log") -RedirectStandardError (Join-Path $logDir "stderr.log")
Write-Host "Started pa_engine PID $($p.Id) params=$Params dry=$Dry"
if ($reason) {
    $lines = @($reason, "新 PID $($p.Id) 参数 $Params")
    if ($tail) { $lines += "stderr: $($tail.Substring(0, [Math]::Min(200, $tail.Length)))" }
    Send-Alert "引擎看门狗重启" $lines
}
exit 0
