#!/usr/bin/env bash
# ============================================================
# Reverie 一键启动脚本 (Mac / Linux / WSL)
# 用法：chmod +x start.sh && ./start.sh
# 三个服务后台运行，日志分别写入 server.log / api.log / frontend.log
# ============================================================

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

echo "正在后台启动 Reverie 服务..."

# 1. MCP Server (8000)
python server.py > server.log 2>&1 &
SERVER_PID=$!

# 2. REST API (8080)
python api.py > api.log 2>&1 &
API_PID=$!

# 3. Frontend (5173)
cd frontend
npm run dev > ../frontend.log 2>&1 &
FRONTEND_PID=$!
cd "$SCRIPT_DIR"

echo ""
echo "Reverie 已启动，请打开 http://localhost:5173"
echo "服务 PID: server=$SERVER_PID, api=$API_PID, frontend=$FRONTEND_PID"
echo "日志文件: server.log, api.log, frontend.log"
echo "停止服务: kill $SERVER_PID $API_PID $FRONTEND_PID  或直接关闭终端"
echo ""
echo "提示：如需前台查看日志，可 tail -f server.log"
