@echo off
rem Starts Highlight Studio in the background (no window to keep open) and opens the page.
cd /d "%~dp0"
powershell -NoProfile -Command "if (Get-CimInstance Win32_Process -Filter \"Name='pythonw.exe' OR Name='python.exe'\" | Where-Object CommandLine -match 'studio\\server.py') { exit 1 } else { exit 0 }"
if %errorlevel%==0 (
  start "" pythonw studio\server.py --no-browser
  timeout /t 2 /nobreak >nul
)
start "" http://localhost:8765
