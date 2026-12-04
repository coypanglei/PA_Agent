# Start headless loop + MT5 serve (same as manual: loop --delay 20 --with-serve).
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root
$LogOut = Join-Path $Root "logs\headless_live_session.out.log"
$LogErr = Join-Path $Root "logs\headless_live_session.err.log"
$running = Get-CimInstance Win32_Process -Filter "Name='python.exe'" |
    Where-Object { $_.CommandLine -match "pa_headless\.py.*loop" }
if ($running) {
    Write-Host "Headless already running PID $($running.ProcessId)"
    exit 0
}
$p = Start-Process -FilePath "python" `
    -ArgumentList @("tools/pa_headless.py", "loop", "--delay", "20.0", "--with-serve") `
    -WorkingDirectory $Root `
    -WindowStyle Hidden `
    -RedirectStandardOutput $LogOut `
    -RedirectStandardError $LogErr `
    -PassThru
Start-Sleep -Seconds 4
Write-Host "Started headless PID $($p.Id); log=$LogOut"
exit 0