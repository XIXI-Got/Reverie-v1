# Reverie one-click launcher (Windows PowerShell)
# Run: double-click start.bat, or: powershell -ExecutionPolicy Bypass -File .\start.ps1
# Canonical backend: Ember/ (root api.py / server.py are compatibility shims).

$ErrorActionPreference = "SilentlyContinue"

$root = $PSScriptRoot
$ember = Join-Path $root "Ember"
Write-Host "Starting Reverie (Ember)..." -ForegroundColor Cyan

# 0. Ollama + embedding model (optional)
Write-Host "Checking Ollama / embedding model..." -ForegroundColor Cyan
Push-Location $ember
try {
    python core\ollama_bootstrap.py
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
    "cd '$ember'; Write-Host '=== Reverie MCP Server (8000) ===' -ForegroundColor Green; python server.py"
) -WindowStyle Normal

# 2. REST API (port 1314; set API_PORT to override)
Start-Process powershell -ArgumentList @(
    "-NoExit",
    "-Command",
    "cd '$ember'; Write-Host '=== Reverie REST API (1314) ===' -ForegroundColor Green; python api.py"
) -WindowStyle Normal

# 3. Frontend (port 5173)
Start-Process powershell -ArgumentList @(
    "-NoExit",
    "-Command",
    "cd '$ember\frontend'; Write-Host '=== Reverie Dashboard (5173) ===' -ForegroundColor Green; npm run dev"
) -WindowStyle Normal

Write-Host ""
Write-Host "Reverie started. Open http://localhost:5173" -ForegroundColor Green
Write-Host "API default http://localhost:1314  |  MCP :8000" -ForegroundColor Green
Write-Host "Three services run in separate windows. Close a window or press Ctrl+C there to stop it." -ForegroundColor Yellow
