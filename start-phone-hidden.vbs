Option Explicit
If WScript.Arguments.Count <> 3 Then WScript.Quit 2

Dim shell, files, launcher, powerShell, command, result
Set shell = CreateObject("WScript.Shell")
Set files = CreateObject("Scripting.FileSystemObject")
launcher = files.BuildPath(files.GetParentFolderName(WScript.ScriptFullName), "start-phone.ps1")
powerShell = "pwsh.exe"
command = Chr(34) & powerShell & Chr(34) & _
    " -NoProfile -NonInteractive -WindowStyle Hidden -ExecutionPolicy Bypass -File " & _
    Chr(34) & launcher & Chr(34) & _
    " -Python " & Chr(34) & WScript.Arguments(0) & Chr(34) & _
    " -Codex " & Chr(34) & WScript.Arguments(1) & Chr(34) & _
    " -ProfilePath " & Chr(34) & WScript.Arguments(2) & Chr(34)
' 창을 만든 뒤 숨기는 대신 처음부터 표시하지 않는다.
result = shell.Run(command, 0, True)
WScript.Quit result
