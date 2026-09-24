@echo off
chcp 65001 >nul
setlocal enabledelayedexpansion
title Ember UI :1314

echo.
echo  ========================================
echo   Ember daily start
echo   UI  :1314   API :1315 (one backend)
echo  ========================================
echo.

cd /d "%~dp0"

python --version >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Python not found
    pause
    exit /b 1
)
node --version >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Node.js not found
    pause
    exit /b 1
)

if not exist ".env" if exist "..\.env" copy "..\.env" ".env" >nul

if not exist "frontend\node_modules\" (
    echo [INFO] Installing frontend deps...
    pushd frontend
    call npm install
    popd
)

:: Free ports 1314 / 1315 (dedupe PIDs)
set "_killed= "
for /f "tokens=5" %%a in ('netstat -ano 2^>nul ^| findstr ":1314" ^| findstr "LISTENING"') do (
    echo !_killed! | findstr /C:" %%a " >nul
    if errorlevel 1 (
        echo [WARN] Free 1314, kill PID %%a
        taskkill /PID %%a /F >nul 2>&1
        set "_killed=!_killed!%%a "
    )
)
for /f "tokens=5" %%a in ('netstat -ano 2^>nul ^| findstr ":1315" ^| findstr "LISTENING"') do (
    echo !_killed! | findstr /C:" %%a " >nul
    if errorlevel 1 (
        echo [WARN] Free 1315, kill PID %%a
        taskkill /PID %%a /F >nul 2>&1
        set "_killed=!_killed!%%a "
    )
)
timeout /t 1 /nobreak >nul

:: One API window (minimized). api.py adds its own sys.path.
echo [INFO] Starting API :1315 (minimized)...
start "Ember API :1315" /MIN /D "%~dp0" cmd /c "set API_PORT=1315&& python api.py"

start "" cmd /c "timeout /t 4 /nobreak >nul && start http://localhost:1314"

echo [INFO] Starting UI :1314 (this window, HMR)
echo        Stop UI: close this window
echo        Stop API: close taskbar "Ember API :1315" or run stop.bat
echo.

cd /d "%~dp0frontend"
call npm run dev

echo.
echo UI exited. Run stop.bat to clear leftover API if needed.
pause