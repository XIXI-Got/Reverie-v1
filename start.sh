#!/usr/bin/env bash
# ============================================================
# Reverie 一键启动脚本 (Mac / Linux / WSL)
# Canonical backend: Ember/ (root api.py / server.py are shims).
# 用法：chmod +x start.sh && ./start.sh
# ============================================================

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
EMBER="$SCRIPT_DIR/Ember"
cd "$EMBER"

echo "正在后台启动 Reverie (Ember) 服务..."

# 1. MCP Server (8000)
python server.py > "$SCRIPT_DIR/server.log" 2>&1 &
SERVER_PID=$!

# 2. REST API (default 1314)
python api.py > "$SCRIPT_DIR/api.log" 2>&1 &
API_PID=$!

# 3. Frontend (5173)
cd "$EMBER/frontend"
npm run dev > "$SCRIPT_DIR/frontend.log" 2>&1 &
FRONTEND_PID=$!

echo ""
echo "Reverie 已启动，请打开 http://localhost:5173"
echo "API 默认 http://localhost:1314  |  MCP :8000"
echo "服务 PID: server=$SERVER_PID, api=$API_PID, frontend=$FRONTEND_PID"
echo "日志文件: server.log, api.log, frontend.log"
echo "停止服务: kill $SERVER_PID $API_PID $FRONTEND_PID  或直接关闭终端"
echo ""
echo "提示：如需前台查看日志，可 tail -f $SCRIPT_DIR/server.log"
