@echo off
chcp 65001 >nul
setlocal enabledelayedexpansion
title Ember Stop

echo 停止 Ember 日常进程（:1314 UI / :1315 API）...
set "_killed="
for /f "tokens=5" %%a in ('netstat -ano 2^>nul ^| findstr /R ":1314 .*LISTENING :1315 .*LISTENING"') do (
    echo !_killed! | findstr /C:" %%a " >nul
    if errorlevel 1 (
        echo   kill PID %%a
        taskkill /PID %%a /F >nul 2>&1
        set "_killed=!_killed! %%a "
    )
)
echo 完成。
timeout /t 2 /nobreak >nul
