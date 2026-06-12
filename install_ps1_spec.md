# Reverie · install.ps1 实现说明
> 给 Cursor 执行。参考 start.ps1 的风格和错误处理方式，保持一致。

---

## 目标

首次运行时安装所有依赖，生成初始配置文件。用户双击 install.bat 完成，之后只需双击 start.bat 启动。

---

## install.ps1 逻辑（按顺序）

### Step 1 · 检查 Python

```powershell
$python = Get-Command python -ErrorAction SilentlyContinue
if (-not $python) {
    Write-Host "❌ 未找到 Python，请先安装 Python 3.12+：https://www.python.org/downloads/" -ForegroundColor Red
    exit 1
}

$version = python --version 2>&1
Write-Host "✅ $version"
```

### Step 2 · 检查 Node.js

```powershell
$node = Get-Command node -ErrorAction SilentlyContinue
if (-not $node) {
    Write-Host "❌ 未找到 Node.js，请先安装 Node.js 20+：https://nodejs.org/" -ForegroundColor Red
    exit 1
}

$nodeVersion = node --version
Write-Host "✅ Node.js $nodeVersion"
```

### Step 3 · 安装 Python 依赖

```powershell
Write-Host "`n📦 安装 Python 依赖..." -ForegroundColor Cyan
pip install -r requirements.txt
if ($LASTEXITCODE -ne 0) {
    Write-Host "❌ Python 依赖安装失败" -ForegroundColor Red
    exit 1
}
Write-Host "✅ Python 依赖安装完成"
```

### Step 4 · 安装前端依赖

```powershell
Write-Host "`n📦 安装前端依赖..." -ForegroundColor Cyan
Set-Location frontend
npm install
if ($LASTEXITCODE -ne 0) {
    Write-Host "❌ 前端依赖安装失败" -ForegroundColor Red
    Set-Location ..
    exit 1
}
Set-Location ..
Write-Host "✅ 前端依赖安装完成"
```

### Step 5 · 生成初始配置

```powershell
if (-not (Test-Path "config.yaml")) {
    Copy-Item "config.example.yaml" "config.yaml"
    Write-Host "✅ 已生成 config.yaml（从 config.example.yaml 复制）" -ForegroundColor Green
} else {
    Write-Host "ℹ️  config.yaml 已存在，跳过"
}
```

### Step 6 · 完成提示

```powershell
Write-Host "`n✨ 安装完成！" -ForegroundColor Green
Write-Host "下一步：" -ForegroundColor Yellow
Write-Host "  1. 编辑 config.yaml，填入 API Key（可留空，留空则向量化不可用）"
Write-Host "  2. 双击 start.bat 启动"
```

---

## 注意

- 错误处理风格与 start.ps1 保持一致（参考 start.ps1 现有写法）
- 颜色和 emoji 风格与 start.ps1 保持一致
- Set-Location 用完记得还原（Step 4 已处理）
- 不需要生成 .env，API Key 写在 config.yaml 里
