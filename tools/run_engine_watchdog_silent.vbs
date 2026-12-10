' Silent launcher for PA engine watchdog (no console flash).
' Usage: wscript.exe //B //Nologo run_engine_watchdog_silent.vbs [paramsVersion] [tag]
Option Explicit
Dim sh, fso, toolsDir, ps1, params, tag, cmd
Set sh = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")
toolsDir = fso.GetParentFolderName(WScript.ScriptFullName)
ps1 = toolsDir & "\start_engine_live.ps1"
params = "v005"
If WScript.Arguments.Count >= 1 Then params = WScript.Arguments(0)
tag = params
If WScript.Arguments.Count >= 2 Then tag = WScript.Arguments(1)
cmd = "powershell.exe -NoLogo -NoProfile -NonInteractive -ExecutionPolicy Bypass -WindowStyle Hidden -File """ & ps1 & """ -Params " & params & " -Tag " & tag & " -Watchdog"
' 0 = hide window; False = do not wait
sh.Run cmd, 0, False