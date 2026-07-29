# Reverie one-click installer (Windows PowerShell)
# Run: double-click install.bat (do not run this directly)
# Canonical app code: Ember/

$ErrorActionPreference = "SilentlyContinue"
$root = $PSScriptRoot
$ember = Join-Path $root "Ember"
Set-Location $root

Write-Host "Installing Reverie (Ember)..." -ForegroundColor Cyan

# Step 1 - Python
$python = Get-Command python -ErrorAction SilentlyContinue
if (-not $python) {
    Write-Host "[X] Python not found. Install Python 3.12+: https://www.python.org/downloads/" -ForegroundColor Red
    exit 1
}
$version = python --version 2>&1
Write-Host "[OK] $version" -ForegroundColor Green

# Step 2 - Node.js
$node = Get-Command node -ErrorAction SilentlyContinue
if (-not $node) {
    Write-Host "[X] Node.js not found. Install Node.js 20+: https://nodejs.org/" -ForegroundColor Red
    exit 1
}
$nodeVersion = node --version
Write-Host "[OK] Node.js $nodeVersion" -ForegroundColor Green

# Step 3 - Python deps
Write-Host "`nInstalling Python dependencies..." -ForegroundColor Cyan
pip install -r requirements.txt
if ($LASTEXITCODE -ne 0) {
    Write-Host "[X] Python dependency install failed" -ForegroundColor Red
    exit 1
}
Write-Host "[OK] Python dependencies installed" -ForegroundColor Green

# Step 4 - Frontend deps (Ember)
Write-Host "`nInstalling frontend dependencies..." -ForegroundColor Cyan
Set-Location "$ember\frontend"
npm install
if ($LASTEXITCODE -ne 0) {
    Write-Host "[X] Frontend dependency install failed" -ForegroundColor Red
    Set-Location $root
    exit 1
}
Set-Location $root
Write-Host "[OK] Frontend dependencies installed" -ForegroundColor Green

# Step 5 - Initial config hint
if (-not (Test-Path "$ember\config.ember.yaml")) {
    Write-Host "[!] Ember/config.ember.yaml missing — check out a clean Ember tree" -ForegroundColor Yellow
} else {
    Write-Host "[OK] Ember/config.ember.yaml present" -ForegroundColor Green
}
if (-not (Test-Path "$root\.env") -and (Test-Path "$root\.env.example")) {
    Copy-Item "$root\.env.example" "$root\.env"
    Write-Host "[OK] Generated .env from .env.example (fill REVERIE_API_KEY)" -ForegroundColor Green
}

# Step 6 - Done
Write-Host "`nInstall complete!" -ForegroundColor Green
Write-Host "Next steps:" -ForegroundColor Yellow
Write-Host "  1. Put keys in .env (REVERIE_API_KEY / REVERIE_EMBEDDING_API_KEY)"
Write-Host "  2. Double-click start.bat to launch (API :1314, MCP :8000, UI :5173)"
