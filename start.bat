@echo off
REM Reverie launcher (Windows) - double-click this file, not start.ps1
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0start.ps1"
echo.
pause
