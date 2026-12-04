# Before TMGM swap (~Beijing 22:00): flat PA exposure, then stop headless + serve.
# If flattening fails (twice), do NOT stop serve: positions would lose trailing/TP1 management.
# Only stop the headless loop (no new entries) and leave serve alive; log for the health check.
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

function Invoke-Flat {
    $p = Start-Process -FilePath "python" `
        -ArgumentList @("tools/quiet_eod_flat.py") `
        -WorkingDirectory $Root `
        -Wait -PassThru -NoNewWindow
    return $p.ExitCode
}

$code = Invoke-Flat
if ($code -ne 0) {
    Write-Host "quiet_eod_flat failed exit=$code; retry in 45s"
    Start-Sleep -Seconds 45
    $code = Invoke-Flat
}

if ($code -ne 0) {
    $logDir = Join-Path $Root "logs\health"
    New-Item -ItemType Directory -Force -Path $logDir | Out-Null
    $msg = "{0} QUIET_STOP_FLAT_FAILED exit={1}: headless stopped, serve kept alive, positions NOT flat - check MT5" -f (Get-Date -Format "yyyy-MM-dd HH:mm:ss"), $code
    Add-Content -LiteralPath (Join-Path $logDir "quiet_stop_failed.log") -Value $msg
    Write-Host $msg
    $ErrorActionPreference = "SilentlyContinue"
    Get-CimInstance Win32_Process -Filter "Name='python.exe'" |
        Where-Object { $_.CommandLine -match "pa_headless" } |
        ForEach-Object { Stop-Process -Id $_.ProcessId -Force }
    exit 2
}

& (Join-Path $PSScriptRoot "stop_pa_live.ps1")
exit $LASTEXITCODE
