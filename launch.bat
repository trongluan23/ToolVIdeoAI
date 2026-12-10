@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Chua co .venv. Hay xem README.md de cai dat.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" main.py gui
if errorlevel 1 pause
