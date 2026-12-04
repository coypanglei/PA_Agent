' Silent launcher for PA_Engine_Live_Watchdog (no console flash).
' Usage: wscript.exe //B //Nologo run_engine_watchdog_silent.vbs [paramsVersion]
Option Explicit
Dim sh, fso, toolsDir, ps1, params, cmd
Set sh = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")
toolsDir = fso.GetParentFolderName(WScript.ScriptFullName)
ps1 = toolsDir & "\start_engine_live.ps1"
params = "v005"
If WScript.Arguments.Count >= 1 Then params = WScript.Arguments(0)
cmd = "powershell.exe -NoLogo -NoProfile -NonInteractive -ExecutionPolicy Bypass -WindowStyle Hidden -File """ & ps1 & """ -Params " & params & " -Watchdog"
' 0 = hide window; False = do not wait
sh.Run cmd, 0, False
