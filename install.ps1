# Reverie one-click installer (Windows PowerShell)
# Run: double-click install.bat (do not run this directly)

$ErrorActionPreference = "SilentlyContinue"
$root = $PSScriptRoot
Set-Location $root

Write-Host "Installing Reverie..." -ForegroundColor Cyan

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

# Step 4 - Frontend deps
Write-Host "`nInstalling frontend dependencies..." -ForegroundColor Cyan
Set-Location "$root\frontend"
npm install
if ($LASTEXITCODE -ne 0) {
    Write-Host "[X] Frontend dependency install failed" -ForegroundColor Red
    Set-Location $root
    exit 1
}
Set-Location $root
Write-Host "[OK] Frontend dependencies installed" -ForegroundColor Green

# Step 5 - Initial config
if (-not (Test-Path "config.yaml")) {
    Copy-Item "config.example.yaml" "config.yaml"
    Write-Host "[OK] Generated config.yaml (copied from config.example.yaml)" -ForegroundColor Green
} else {
    Write-Host "[i] config.yaml already exists, skipping" -ForegroundColor Yellow
}

# Step 6 - Done
Write-Host "`nInstall complete!" -ForegroundColor Green
Write-Host "Next steps:" -ForegroundColor Yellow
Write-Host "  1. Edit config.yaml, fill in your API key at dehydration.api_key (optional)"
Write-Host "  2. Double-click start.bat to launch"
