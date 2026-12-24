@echo off
REM Double-click to launch HIRO as a tray app (no console window, no login).
cd /d "%~dp0"
if exist ".venv\Scripts\pythonw.exe" (
  start "" ".venv\Scripts\pythonw.exe" "desktop\launcher.py"
) else (
  start "" pythonw "desktop\launcher.py"
)
