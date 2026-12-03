@echo off
rem Stops the Highlight Studio page that runs in the background.
powershell -NoProfile -Command "Get-CimInstance Win32_Process -Filter \"Name='pythonw.exe' OR Name='python.exe'\" | Where-Object CommandLine -match 'studio\\server.py' | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }"
echo Highlight Studio to'xtatildi.
timeout /t 2 >nul
