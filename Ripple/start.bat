@echo off
chcp 65001 >nul
setlocal enabledelayedexpansion
title Ripple Memory System

echo.
echo  ¨X¨T¨T¨T¨T¨T¨T¨T¨T¨T¨T¨T¨T¨T¨T¨T¨T¨T¨T¨T¨T¨T¨T¨T¨T¨T¨T¨T¨T¨T¨T¨T¨T¨T¨T¨T¨T¨T¨T¨T¨T¨T¨T¨[
echo  ¨U        Ripple Memory System v3          ¨U
echo  ¨U        Starting up...                    ¨U
echo  ¨^¨T¨T¨T¨T¨T¨T¨T¨T¨T¨T¨T¨T¨T¨T¨T¨T¨T¨T¨T¨T¨T¨T¨T¨T¨T¨T¨T¨T¨T¨T¨T¨T¨T¨T¨T¨T¨T¨T¨T¨T¨T¨T¨a
echo.

:: ©¤©¤ Go to Ripple directory ©¤©¤
cd /d "%~dp0"

:: ©¤©¤ Check Python ©¤©¤
python --version >nul 2>&1
if %errorlevel% neq 0 (
    echo [ERROR] Python not found. Install Python 3.12+ and try again.
    pause
    exit /b 1
)

:: ©¤©¤ Copy .env from parent if missing ©¤©¤
if not exist ".env" (
    if exist "..\.env" (
        echo [INFO] Copying .env from parent project...
        copy "..\.env" ".env" >nul
    )
)

:: ©¤©¤ Frontend check ©¤©¤
if not exist "frontend\dist\index.html" (
    echo [WARN] frontend/dist not found ¡ª building frontend...
    cd frontend
    if exist "package.json" (
        call npm install --silent
        call npm run build --silent
    )
    cd ..
    if not exist "frontend\dist\index.html" (
        echo [WARN] Frontend build failed ¡ª API only mode.
    ) else (
        echo [ OK ] Frontend built.
    )
) else (
    echo [ OK ] Frontend found.
)

:: ©¤©¤ Start API ©¤©¤
echo [INFO] Starting Ripple API on http://localhost:8080 ...
echo [INFO] Press Ctrl+C to stop.
echo.

start "" http://localhost:8080

python api.py

pause
