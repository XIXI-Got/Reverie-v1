@echo off
rem ============================================================
rem  DSH Desktop Widget launcher
rem  1. Install Electron runtime on first run
rem  2. Start DSH service (127.0.0.1:3080) if not running
rem  3. Launch the transparent desktop widget
rem ============================================================
cd /d "%~dp0"

rem ---- 1) install electron on first run ----
if not exist "node_modules\electron\dist\electron.exe" (
  echo [1/3] First run: installing Electron runtime, please wait...
  call npm install --no-audit --no-fund
)

rem ---- 2) check DSH service on 127.0.0.1:3080 ----
powershell -NoProfile -ExecutionPolicy Bypass -Command "try { Invoke-WebRequest -UseBasicParsing 'http://127.0.0.1:3080' -TimeoutSec 2 | Out-Null; exit 0 } catch { exit 1 }"
if errorlevel 1 (
  echo [2/3] DSH service not running, starting it now...
  powershell -NoProfile -ExecutionPolicy Bypass -Command "$f = Get-ChildItem 'F:\AI_Sandbox\Deepseek Harness' -Recurse -Depth 3 -Filter 'DsH start.bat' -File -ErrorAction SilentlyContinue | Select-Object -First 1; if ($f) { Start-Process -FilePath $f.FullName } else { Write-Output 'WARN: DSH launcher not found' }"
  echo       Server window opened. Widget will auto-connect in a few seconds.
) else (
  echo [2/3] DSH service is running.
)

rem ---- 3) launch widget ----
echo [3/3] Launching widget...
start "" "%~dp0node_modules\electron\dist\electron.exe" .
exit /b 0
