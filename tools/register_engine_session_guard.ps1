# Register the live session guard (every 5 min, silent).
# Usage: powershell -File tools/register_engine_session_guard.ps1 -Params v065 -Tag v062
param([string]$Params = "v065", [string]$Tag = "v062", [int]$EveryMinutes = 5)
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$vbs = Join-Path $PSScriptRoot "run_engine_session_guard_silent.vbs"
if (-not (Test-Path -LiteralPath $vbs)) { throw "missing $vbs" }
$taskName = "PA_Engine_Session_Guard_" + $Tag
$wscript = Join-Path $env:SystemRoot "System32\wscript.exe"
$arg = "//B //Nologo " + [char]34 + $vbs + [char]34 + " " + $Params + " " + $Tag
$action = New-ScheduledTaskAction -Execute $wscript -Argument $arg -WorkingDirectory $Root
$trigger = New-ScheduledTaskTrigger -Once -At ((Get-Date).AddMinutes(1)) `
    -RepetitionInterval (New-TimeSpan -Minutes $EveryMinutes) `
    -RepetitionDuration (New-TimeSpan -Days 3650)
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -StartWhenAvailable -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes 5) -Hidden
$principal = New-ScheduledTaskPrincipal -UserId $env:USERNAME -LogonType Interactive -RunLevel Limited
Unregister-ScheduledTask -TaskName $taskName -Confirm:$false -ErrorAction SilentlyContinue
Register-ScheduledTask -TaskName $taskName -Action $action -Trigger $trigger -Settings $settings -Principal $principal -Force | Out-Null
Write-Host "Registered $taskName every ${EveryMinutes}m params=$Params tag=$Tag"
