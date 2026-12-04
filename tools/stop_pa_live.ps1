# Stop headless loop + MT5 serve (PA live). Trail stops until restarted.
$ErrorActionPreference = "SilentlyContinue"
Get-CimInstance Win32_Process -Filter "Name='python.exe'" |
    Where-Object { $_.CommandLine -match "pa_headless|pa_mt5_bridge\.py.*serve" } |
    ForEach-Object {
        Write-Host "Stopping PID $($_.ProcessId)"
        Stop-Process -Id $_.ProcessId -Force
    }
Start-Sleep -Seconds 2
$left = Get-CimInstance Win32_Process -Filter "Name='python.exe'" |
    Where-Object { $_.CommandLine -match "pa_headless|pa_mt5_bridge" }
if ($left) {
    Write-Host "WARN: still running: $($left.ProcessId -join ',')"
    exit 1
}
Write-Host "PA live stopped OK"
exit 0