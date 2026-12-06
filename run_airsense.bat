@echo off
cd /d "%~dp0"
py -3.13 --version >nul 2>&1
if not errorlevel 1 (
    py -3.13 app.py
) else (
    py -3.12 app.py
)
pause
