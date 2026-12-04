# Register / refresh PA_Engine_Live_Watchdog to run every 10 minutes with no console flash.
# Usage: powershell -File tools/register_engine_watchdog.ps1 [-Params v005]
param([string]$Params = "v005", [int]$EveryMinutes = 10)
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$vbs = Join-Path $PSScriptRoot "run_engine_watchdog_silent.vbs"
if (-not (Test-Path -LiteralPath $vbs)) { throw "missing $vbs" }

$wscript = Join-Path $env:SystemRoot "System32\wscript.exe"
$arg = "//B //Nologo `"$vbs`" $Params"
$action = New-ScheduledTaskAction -Execute $wscript -Argument $arg -WorkingDirectory $Root
# Task Scheduler rejects TimeSpan.MaxValue; use ~10 years of repetition.
$trigger = New-ScheduledTaskTrigger -Once -At ((Get-Date).AddMinutes(1)) `
    -RepetitionInterval (New-TimeSpan -Minutes $EveryMinutes) `
    -RepetitionDuration (New-TimeSpan -Days 3650)
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -StartWhenAvailable -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes 5) `
    -Hidden
$principal = New-ScheduledTaskPrincipal -UserId $env:USERNAME -LogonType Interactive -RunLevel Limited

Unregister-ScheduledTask -TaskName "PA_Engine_Live_Watchdog" -Confirm:$false -ErrorAction SilentlyContinue
Register-ScheduledTask -TaskName "PA_Engine_Live_Watchdog" -Action $action -Trigger $trigger `
    -Settings $settings -Principal $principal -Force | Out-Null
Write-Host "Registered PA_Engine_Live_Watchdog: every ${EveryMinutes}m, Params=$Params, silent wscript, Hidden=$true"
Get-ScheduledTask -TaskName "PA_Engine_Live_Watchdog" | ForEach-Object {
    Write-Host "Action:" $_.Actions.Execute $_.Actions.Arguments
    Write-Host "Hidden:" $_.Settings.Hidden "Next:" (Get-ScheduledTaskInfo $_).NextRunTime
}
