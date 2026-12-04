# Register Windows Task Scheduler: nightly PA stop / morning start (Beijing local time).
# Run once in elevated PowerShell if registration fails.
$Root = Split-Path -Parent $PSScriptRoot
$Stop = Join-Path $PSScriptRoot "quiet_stop_night.ps1"
$Start = Join-Path $PSScriptRoot "start_pa_live.ps1"

# Flat + stop before TMGM rollover (server 00:00 ≈ Beijing 22:00). 21:00 gives ~1h buffer.
$StopAt = "21:00"
$StartAt = "07:00"

Unregister-ScheduledTask -TaskName "PA_Agent_Quiet_Stop" -Confirm:$false -ErrorAction SilentlyContinue
Unregister-ScheduledTask -TaskName "PA_Agent_Quiet_Start" -Confirm:$false -ErrorAction SilentlyContinue

$stopArgs = "-NoProfile -ExecutionPolicy Bypass -File `"$Stop`""
$startArgs = "-NoProfile -ExecutionPolicy Bypass -File `"$Start`""
$triggerStop = New-ScheduledTaskTrigger -Daily -At $StopAt
$triggerStart = New-ScheduledTaskTrigger -Daily -At $StartAt
$actionStop = New-ScheduledTaskAction -Execute "powershell.exe" -Argument $stopArgs
$actionStart = New-ScheduledTaskAction -Execute "powershell.exe" -Argument $startArgs
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
Register-ScheduledTask -TaskName "PA_Agent_Quiet_Stop" -Action $actionStop -Trigger $triggerStop -Settings $settings -Force | Out-Null
Register-ScheduledTask -TaskName "PA_Agent_Quiet_Start" -Action $actionStart -Trigger $triggerStart -Settings $settings -Force | Out-Null

Write-Host "Registered PA_Agent_Quiet_Stop  daily $StopAt"
Write-Host "Registered PA_Agent_Quiet_Start daily $StartAt"
Write-Host "Edit `$StopAt / `$StartAt in this script and re-run if needed."