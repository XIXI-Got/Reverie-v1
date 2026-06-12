# Reverie one-click launcher (Windows PowerShell)
# Run: double-click start.bat, or: powershell -ExecutionPolicy Bypass -File .\start.ps1

$ErrorActionPreference = "SilentlyContinue"

$root = $PSScriptRoot
Write-Host "Starting Reverie..." -ForegroundColor Cyan

# 0. Ollama + embedding model (optional)
Write-Host "Checking Ollama / embedding model..." -ForegroundColor Cyan
Push-Location $root
try {
    python ollama_bootstrap.py
    if ($LASTEXITCODE -ne 0) {
        Write-Host "Ollama not ready: vector search may be unavailable; chain text surfacing still works." -ForegroundColor Yellow
    }
} catch {
    Write-Host "Ollama check skipped: $_" -ForegroundColor Yellow
}
Pop-Location

# 1. MCP Server (port 8000)
Start-Process powershell -ArgumentList @(
    "-NoExit",
    "-Command",
    "cd '$root'; Write-Host '=== Reverie MCP Server (8000) ===' -ForegroundColor Green; python server.py"
) -WindowStyle Normal

# 2. REST API (port 8080)
Start-Process powershell -ArgumentList @(
    "-NoExit",
    "-Command",
    "cd '$root'; Write-Host '=== Reverie REST API (8080) ===' -ForegroundColor Green; python api.py"
) -WindowStyle Normal

# 3. Frontend (port 5173)
Start-Process powershell -ArgumentList @(
    "-NoExit",
    "-Command",
    "cd '$root\frontend'; Write-Host '=== Reverie Dashboard (5173) ===' -ForegroundColor Green; npm run dev"
) -WindowStyle Normal

Write-Host ""
Write-Host "Reverie started. Open http://localhost:5173" -ForegroundColor Green
Write-Host "Three services run in separate windows. Close a window or press Ctrl+C there to stop it." -ForegroundColor Yellow
