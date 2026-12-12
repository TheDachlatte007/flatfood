@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Bitte zuerst die lokale Installation aus README.md ausfuehren.
  pause
  exit /b 1
)
echo Flatfood: http://127.0.0.1:8080
echo Dieses Fenster waehrend der Abrechnung offen lassen.
".venv\Scripts\python.exe" -m uvicorn app.main:app --host 127.0.0.1 --port 8080
if errorlevel 1 pause
