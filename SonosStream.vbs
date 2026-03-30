' SonosStream – silent launcher (no console window).
' Double-click this file, or point the Windows startup shortcut at it.

Dim fso, appDir, pythonw, script

Set fso = CreateObject("Scripting.FileSystemObject")
appDir = fso.GetParentFolderName(WScript.ScriptFullName)

' Prefer the virtual-environment pythonw so deps are guaranteed available
pythonw = appDir & "\.venv\Scripts\pythonw.exe"
If Not fso.FileExists(pythonw) Then
    ' Fall back to whatever pythonw is on PATH
    pythonw = "pythonw"
End If

script = appDir & "\main.py"

' Run hidden (window style 0), don't wait for it to finish
CreateObject("WScript.Shell").Run _
    Chr(34) & pythonw & Chr(34) & " " & Chr(34) & script & Chr(34), _
    0, False
