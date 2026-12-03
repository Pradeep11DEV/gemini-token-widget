Set fso = CreateObject("Scripting.FileSystemObject")
Set WshShell = CreateObject("WScript.Shell")
strPath = fso.GetParentFolderName(WScript.ScriptFullName)

pythonw = ""
If fso.FileExists(strPath & "\.venv\Scripts\pythonw.exe") Then
    pythonw = strPath & "\.venv\Scripts\pythonw.exe"
Else
    On Error Resume Next
    Set execObj = WshShell.Exec("cmd /c where pythonw.exe 2>nul")
    If Err.Number = 0 Then
        Do While Not execObj.StdOut.AtEndOfStream
            candidate = Trim(execObj.StdOut.ReadLine())
            If candidate <> "" And InStr(LCase(candidate), "windowsapps") = 0 And fso.FileExists(candidate) Then
                pythonw = candidate
                Exit Do
            End If
        Loop
    End If
    On Error GoTo 0
End If

If pythonw = "" Then
    pyRoot = WshShell.ExpandEnvironmentStrings("%LOCALAPPDATA%\Programs\Python")
    If fso.FolderExists(pyRoot) Then
        For Each subFolder In fso.GetFolder(pyRoot).SubFolders
            cand = subFolder.Path & "\pythonw.exe"
            If fso.FileExists(cand) Then
                pythonw = cand
            End If
        Next
    End If
End If

If pythonw = "" Then
    pythonw = "pyw.exe"
End If

WshShell.CurrentDirectory = strPath
WshShell.Run """" & pythonw & """ """ & strPath & "\main.py""", 0, False
