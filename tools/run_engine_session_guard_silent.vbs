' Silent launcher for the live session guard (no console flash).
' Usage: wscript.exe //B //Nologo run_engine_session_guard_silent.vbs [paramsVersion] [tag]
Option Explicit
Dim sh, fso, toolsDir, py, params, tag, cmd
Set sh = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")
toolsDir = fso.GetParentFolderName(WScript.ScriptFullName)
params = "v065"
If WScript.Arguments.Count >= 1 Then params = WScript.Arguments(0)
tag = params
If WScript.Arguments.Count >= 2 Then tag = WScript.Arguments(1)
py = "python"
cmd = "cmd.exe /c cd /d """ & fso.GetParentFolderName(toolsDir) & """ && " & py & " tools\engine_session_guard.py --params " & params & " --tag " & tag
sh.Run cmd, 0, False
