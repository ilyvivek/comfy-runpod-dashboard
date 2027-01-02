Set fso = CreateObject("Scripting.FileSystemObject")
Set shell = CreateObject("WScript.Shell")

repoDir = fso.GetParentFolderName(fso.GetParentFolderName(WScript.ScriptFullName))
distDir = fso.BuildPath(repoDir, "dist")
pythonwExe = fso.BuildPath(repoDir, "venv\Scripts\pythonw.exe")
scriptPath = fso.BuildPath(repoDir, "desktop_app.py")

Set env = shell.Environment("PROCESS")
env("CRD_DATA_DIR") = distDir

shell.CurrentDirectory = repoDir
shell.Run """" & pythonwExe & """ """ & scriptPath & """", 0, False
