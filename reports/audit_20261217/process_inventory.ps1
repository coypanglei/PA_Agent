$ErrorActionPreference = "Stop"
$rows = Get-CimInstance Win32_Process | Where-Object { $_.Name -in @("python.exe", "pythonw.exe", "terminal64.exe") } | Select-Object ProcessId,ParentProcessId,Name,ExecutablePath,CommandLine
$tasks = Get-ScheduledTask | Where-Object { ($_.Actions.Execute -join " ") -match "engine|python|powershell|wscript" -and (($_.Actions.Arguments -join " ") -match "engine|eng_live|PA_Agent") } | Select-Object TaskName,TaskPath,State,@{Name="Actions";Expression={$_.Actions | Select-Object Execute,Arguments,WorkingDirectory}}
[PSCustomObject]@{processes=@($rows);tasks=@($tasks)} | ConvertTo-Json -Depth 6
