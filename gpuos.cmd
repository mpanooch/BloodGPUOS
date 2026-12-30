@echo off
rem gpuos for Windows: double-click to start (run install-windows.ps1 once first).
set "HERE=%~dp0"
if not exist "%HERE%.venv\Scripts\pythonw.exe" (
  echo gpuos isn't installed yet. Right-click install-windows.ps1 and choose "Run with PowerShell".
  pause
  exit /b 1
)
start "" "%HERE%.venv\Scripts\pythonw.exe" "%HERE%shell\gpuos_shell.py" %*
