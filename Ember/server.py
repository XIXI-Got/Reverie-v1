# ============================================================
# Module: MCP Server Entry Point (server.py)
# 模块：MCP 服务器主入口
#
# Starts the Reverie MCP service and registers memory
# operation tools for Claude to call.
# 启动 Reverie MCP 服务，注册记忆操作工具供 Claude 调用。
#
# Core responsibilities:
# 核心职责：
#   - Initialize config, card store, memory service, card decay
#     初始化配置、卡片库、记忆服务、卡片衰减
#   - Expose MCP tools:
#     暴露 MCP 工具：
#       emerge — 浮现 / 检索记忆卡片（breath 为兼容别名）
#       hold   — 写入一张记忆卡片（长文本自动拆卡；pinned 钉住）
#       grow   — 已并入 hold 的兼容别名
#       trace  — 改卡 / 删卡（浮现测试期间暂停执行）
#       pulse  — 系统状态
#       recall — 读最近卡片供自省
#       tick   — 推进主观时间
#   - Expose additional HTTP endpoints (auth, health, breath-hook, dream-hook):
#     额外 HTTP 端点（streamable-http 模式）
#
# Startup:
# 启动方式：
#   Local:  python server.py
#   Remote: REVERIE_TRANSPORT=streamable-http python server.py
#   Docker: docker-compose up
# ============================================================

import os
import sys
import logging
import asyncio
import hashlib
import hmac
import secrets
import time
import json as _json_lib
import httpx


# --- Ensure same-directory modules can be imported ---
# --- 确保同目录下的模块能被正确导入 ---
_root = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _root)
sys.path.insert(0, os.path.join(_root, "core"))
sys.path.insert(0, os.path.join(_root, "stores"))
sys.path.insert(0, os.path.join(_root, "wander"))
sys.path.insert(0, os.path.join(_root, "routers"))

# --- Load .env early (REVERIE_*) ---
from utils import ensure_dotenv
from tool_formatters import (
    format_breath_text,
    format_hold_text,
    format_pulse_text,
    format_recall_text,
    format_tick_text,
)

ensure_dotenv()

from mcp.server.fastmcp import FastMCP

# --- Shared engine singletons (same wiring as api.py REST) ---
from routers import deps as _deps

config = _deps.config
card_store = _deps.card_store
card_decay = _deps.card_decay
subjective_time = _deps.subjective_time
memory_service = _deps.memory_service

logger = logging.getLogger("vestige")
# --- Runtime env vars (port + webhook) / REVERIE_* ---
from env_config import get_env

try:
    REVERIE_PORT = int(get_env("REVERIE_PORT", "8000") or "8000")
except ValueError:
    logger.warning("REVERIE_PORT 不是合法整数，回退到 8000")
    REVERIE_PORT = 8000
REVERIE_HOOK_URL = get_env("REVERIE_HOOK_URL", "").strip()
REVERIE_HOOK_SKIP = get_env("REVERIE_HOOK_SKIP", "").strip().lower() in ("1", "true", "yes", "on")


async def _fire_webhook(event: str, payload: dict) -> None:
    """
    Fire-and-forget POST to REVERIE_HOOK_URL with the given event payload.
    Failures are logged at WARNING level only — never propagated to the caller.
    """
    if REVERIE_HOOK_SKIP or not REVERIE_HOOK_URL:
        return
    try:
        body = {
            "event": event,
            "timestamp": time.time(),
            "payload": payload,
        }
        async with httpx.AsyncClient(timeout=5.0) as client:
            await client.post(REVERIE_HOOK_URL, json=body)
    except Exception as e:
        logger.warning(f"Webhook push failed ({event} → {REVERIE_HOOK_URL}): {e}")

# --- Create MCP server instance / 创建 MCP 服务器实例 ---
# host="0.0.0.0" so Docker container's SSE is externally reachable
# stdio mode ignores host (no network)
mcp = FastMCP(
    "Reverie",
    host="0.0.0.0",
    port=REVERIE_PORT,
)


# =============================================================
# Dashboard Auth — shared with api.py via dashboard_auth.py
# Sessions persisted to buckets_dir/.dashboard_sessions.json
# =============================================================
import dashboard_auth as _dash_auth


def _is_setup_needed() -> bool:
    return _dash_auth.is_setup_needed(config)


def _verify_any_password(password: str) -> bool:
    return _dash_auth.verify_any_password(password, config)


def _create_session() -> str:
    return _dash_auth.create_session(config)


def _is_authenticated(request) -> bool:
    return _dash_auth.is_authenticated(request, config)


def _require_auth(request):
    """Return JSONResponse(401) if not authenticated, else None."""
    from starlette.responses import JSONResponse
    if not _is_authenticated(request):
        return JSONResponse(
            {"error": "Unauthorized", "setup_needed": _is_setup_needed()},
            status_code=401,
        )
    return None


def _set_session_cookie(resp, token: str):
    kw = _dash_auth.session_cookie_kwargs()
    resp.set_cookie(kw["key"], token, httponly=kw["httponly"], samesite=kw["samesite"], max_age=kw["max_age"])


# --- Auth endpoints ---
@mcp.custom_route("/auth/status", methods=["GET"])
async def auth_status(request):
    """Return auth state (authenticated, setup_needed)."""
    from starlette.responses import JSONResponse
    return JSONResponse({
        "authenticated": _is_authenticated(request),
        "setup_needed": _is_setup_needed(),
    })


@mcp.custom_route("/auth/setup", methods=["POST"])
async def auth_setup_endpoint(request):
    """Initial password setup (only when no password is configured)."""
    from starlette.responses import JSONResponse
    if not _is_setup_needed():
        return JSONResponse({"error": "Already configured"}, status_code=400)
    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"error": "Invalid JSON"}, status_code=400)
    password = body.get("password", "").strip()
    if len(password) < 6:
        return JSONResponse({"error": "密码不能少于6位"}, status_code=400)
    _dash_auth.save_password_hash(password, config)
    token = _create_session()
    resp = JSONResponse({"ok": True})
    _set_session_cookie(resp, token)
    return resp


@mcp.custom_route("/auth/login", methods=["POST"])
async def auth_login(request):
    """Login with password."""
    from starlette.responses import JSONResponse
    ip = _dash_auth.client_ip(request)
    if _dash_auth.check_login_locked(ip):
        return JSONResponse(
            {"error": "登录尝试过多，请稍后再试 / Too many attempts, try again later"},
            status_code=429,
        )
    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"error": "Invalid JSON"}, status_code=400)
    password = body.get("password", "")
    if _verify_any_password(password):
        _dash_auth.clear_login_failures(ip)
        token = _create_session()
        resp = JSONResponse({"ok": True})
        _set_session_cookie(resp, token)
        return resp
    _dash_auth.record_login_failure(ip)
    return JSONResponse({"error": "密码错误"}, status_code=401)


@mcp.custom_route("/auth/logout", methods=["POST"])
async def auth_logout(request):
    """Invalidate session."""
    from starlette.responses import JSONResponse
    _dash_auth.invalidate_session(request.cookies.get(_dash_auth.SESSION_COOKIE), config)
    resp = JSONResponse({"ok": True})
    resp.delete_cookie(_dash_auth.SESSION_COOKIE)
    return resp


@mcp.custom_route("/auth/change-password", methods=["POST"])
async def auth_change_password(request):
    """Change dashboard password (requires current password)."""
    from starlette.responses import JSONResponse
    err = _require_auth(request)
    if err:
        return err
    if get_env("REVERIE_DASHBOARD_PASSWORD"):
        return JSONResponse({"error": "当前使用环境变量密码，请直接修改 REVERIE_DASHBOARD_PASSWORD"}, status_code=400)
    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"error": "Invalid JSON"}, status_code=400)
    current = body.get("current", "")
    new_pwd = body.get("new", "").strip()
    if not _verify_any_password(current):
        return JSONResponse({"error": "当前密码错误"}, status_code=401)
    if len(new_pwd) < 6:
        return JSONResponse({"error": "新密码不能少于6位"}, status_code=400)
    _dash_auth.save_password_hash(new_pwd, config)
    _dash_auth.clear_all_sessions(config)
    token = _create_session()
    resp = JSONResponse({"ok": True})
    _set_session_cookie(resp, token)
    return resp


# =============================================================
# /health endpoint: lightweight keepalive
# 轻量保活接口
# For Cloudflare Tunnel or reverse proxy to ping, preventing idle timeout
# 供 Cloudflare Tunnel 或反代定期 ping，防止空闲超时断连
# =============================================================
@mcp.custom_route("/", methods=["GET"])
async def root_status(request):
    from starlette.responses import JSONResponse
    return JSONResponse({
        "service": "Reverie MCP",
        "status": "ok",
        "health": "/health",
        "mcp": "stdio or streamable-http",
        "rest_api": "Use api.py on port 1314 for dashboard REST",
    })


@mcp.custom_route("/health", methods=["GET"])
async def health_check(request):
    from starlette.responses import JSONResponse
    try:
        card_count = len([
            cid for cid in card_store.list_ids()
            if cid and not str(cid).startswith("_")
        ])
        return JSONResponse({
            "status": "ok",
            "buckets": card_count,
            "cards": card_count,
            "decay_mode": "natural",
        })
    except Exception as e:
        return JSONResponse({"status": "error", "detail": str(e)}, status_code=500)


# =============================================================
# /breath-hook endpoint: Dedicated hook for SessionStart
# 会话启动专用挂载点
# =============================================================
@mcp.custom_route("/breath-hook", methods=["GET"])
async def breath_hook(request):
    from starlette.responses import PlainTextResponse, JSONResponse
    auth_err = _require_auth(request)
    if auth_err:
        return auth_err
    try:
        surf_cfg = config.get("surfacing", {}) or {}
        if not bool(surf_cfg.get("session_hook_enabled", True)):
            return PlainTextResponse("")

        if card_decay:
            await card_decay.ensure_started()
        data = await memory_service.breath_data(
            "",
            max_tokens=10000,
            max_results=20,
            for_chat=False,
        )
        parts = list(data.get("pinned_lines") or []) + list(data.get("dynamic_lines") or [])
        if not parts and data.get("lines"):
            parts = list(data.get("lines") or [])

        if not parts:
            await _fire_webhook("breath_hook", {"surfaced": 0})
            return PlainTextResponse("")
        body_text = "[Reverie - 记忆浮现]\n" + "\n---\n".join(parts)
        await _fire_webhook("breath_hook", {"surfaced": len(parts), "chars": len(body_text)})
        return PlainTextResponse(body_text)
    except Exception as e:
        logger.warning(f"Breath hook failed: {e}")
        return PlainTextResponse("")


# =============================================================
# /dream-hook endpoint: Dedicated hook for Dreaming
# Dreaming 专用挂载点
# =============================================================
@mcp.custom_route("/dream-hook", methods=["GET"])
async def dream_hook(request):
    from starlette.responses import PlainTextResponse
    auth_err = _require_auth(request)
    if auth_err:
        return auth_err
    try:
        data = await memory_service.recall_data()
        if data.get("mode") in ("empty", "error"):
            return PlainTextResponse("")

        parts = []
        for p in data.get("parts") or []:
            title = p.get("title") or p.get("name") or p.get("card_id") or ""
            preview = (p.get("content_preview") or "")[:200]
            cat = p.get("category") or "未分类"
            parts.append(f"{title} [{cat}]\n{preview}")

        if not parts:
            return PlainTextResponse("")

        body_text = "[Reverie - Dreaming]\n" + "\n---\n".join(parts)
        await _fire_webhook("dream_hook", {"surfaced": len(parts), "chars": len(body_text)})
        return PlainTextResponse(body_text)
    except Exception as e:
        logger.warning(f"Dream hook failed: {e}")
        return PlainTextResponse("")


# =============================================================
# Tool 1: emerge — surface memory cards
# 工具 1：emerge — 浮现记忆卡片（breath 为兼容别名）
# =============================================================
@mcp.tool()
async def emerge(
    query: str = "",
    max_tokens: int = 10000,
    max_results: int = 20,
    importance_min: int = -1,
    project_id: str = "",
) -> str:
    """检索/浮现记忆卡片。query 空=按衰减分（score）浮现；有 query=按标题/摘要/正文/标签检索。返回 [权重:] [card_id:] [分类] 标题：摘要。project_id 做项目过滤；importance_min 为 1–10 的卡片重要度下限；max_results/max_tokens 控制条数与长度。不要用它改写或删除卡片。"""
    if card_decay:
        await card_decay.ensure_started()

    data = await memory_service.breath_data(
        query,
        max_tokens=max_tokens,
        max_results=max_results,
        importance_min=importance_min,
        for_chat=False,
        project_id=project_id,
    )

    webhook = data.get("webhook")
    if webhook:
        await _fire_webhook("breath", webhook)

    return format_breath_text(data)


@mcp.tool()
async def breath(
    query: str = "",
    max_tokens: int = 10000,
    domain: str = "",
    valence: float = -1,
    arousal: float = -1,
    max_results: int = 20,
    importance_min: int = -1,
    include_adjacent_chunks: bool = False,
    use_context: bool = True,
    project_id: str = "",
) -> str:
    """[已废弃] breath 已更名为 emerge。本次调用已转发。旧参数 domain/valence/arousal/include_adjacent_chunks 已忽略。请改用 emerge。"""
    logger.warning("breath() is deprecated; use emerge().")
    return await emerge(
        query=query,
        max_tokens=max_tokens,
        max_results=max_results,
        importance_min=importance_min,
        project_id=project_id,
    )


# Tool 2: hold — write a memory card
# 工具 2：hold — 写入一张（或拆成多张）记忆卡片
# =============================================================
@mcp.tool()
async def hold(
    content: str,
    tags: str = "",
    importance: int = 5,
    pinned: bool = False,
    project_id: str = "",
) -> str:
    """把一条信息写成记忆卡片。tags 逗号分隔主题标签；importance 1–10，写入后映射为卡片 0–1，影响衰减强度（越大越不容易淡）；pinned=True 钉住，衰减时保持高分并优先浮现。超过约 1500 字会自动拆成多张卡片。project_id 绑定项目。"""
    if card_decay:
        await card_decay.ensure_started()
    if not content or not content.strip():
        return "内容为空，无法存储。"
    data = await memory_service.hold_data(
        content=content.strip(),
        tags=tags,
        importance=importance,
        pinned=pinned,
        project_id=project_id,
    )
    return format_hold_text(data)


# =============================================================
# Tool 3: grow — deprecated alias of hold
# 工具 3：grow — 已并入 hold（长文本自动拆卡）
# =============================================================
@mcp.tool()
async def grow(content: str) -> str:
    """[已废弃] grow 已并入 hold。长文本会在 hold 内自动拆成多张卡片。本次调用已转发。"""
    logger.warning("grow() is deprecated; use hold(). Long text is auto-split.")
    return await hold(content)


# =============================================================
# Tool 4: trace — edit/delete a card (PAUSED during emerge tests)
# 工具 4：trace — 改卡/删卡（浮现测试期间暂停执行）
# =============================================================
@mcp.tool()
async def trace(
    card_id: str = "",
    bucket_id: str = "",
    title: str = "",
    category: str = "",
    topic_labels: str = "",
    importance: int = -1,
    pinned: int = -1,
    excerpt: str = "",
    ref: str = "",
    delete: bool = False,
) -> str:
    """[已暂停] 修改或删除记忆卡片，当前为避免干扰 emerge 浮现测试而不执行写入。对齐后的参数：card_id（必填，旧名 bucket_id 仍接受）；title 标题；category=个人记忆|工作记忆|技术记忆；topic_labels 逗号分隔标签；importance 1–10（影响衰减）；pinned=1 钉住/0 取消；excerpt 替换正文；ref 可引用标识；delete=True 删除。旧桶字段 valence/arousal/digested/resolved 已不再使用。"""
    cid = (card_id or bucket_id or "").strip()
    return (
        "trace 已暂停：避免在 emerge 浮现测试期间改写或删除卡片。\n"
        f"收到 card_id={cid or '（空）'} title={title or '（空）'} "
        f"category={category or '（空）'} delete={delete}。\n"
        "恢复后生效的字段：card_id（或旧名 bucket_id）、title、category"
        "（个人记忆|工作记忆|技术记忆）、topic_labels、importance 1-10、"
        "pinned、excerpt、ref、delete。\n"
        "现在请用记忆库 UI 改卡片，或只用 emerge / hold。"
    )


# =============================================================
# Tool 5: pulse — Heartbeat, system status + memory listing
# 工具 5：pulse — 脉搏，系统状态 + 记忆列表
# =============================================================
@mcp.tool()
async def pulse(include_archive: bool = False) -> str:
    """系统状态+记忆桶列表。include_archive=True含归档。"""
    decay_running = bool(getattr(card_decay, "_running", False)) if card_decay else False
    data = await memory_service.pulse_data(
        include_archive, decay_running=decay_running,
    )
    return format_pulse_text(data)


# =============================================================
# Tool: recall — recent cards for introspection
# 工具：recall — 读取最近写入的记忆卡片，供自省（不含改写）
# =============================================================
@mcp.tool()
async def recall() -> str:
    """读取最近新增的记忆卡片，供你自省。只读，不改卡片。若有沉淀请用 hold 另写一张；不要用本工具删除或改写。"""
    data = await memory_service.recall_data()
    text = format_recall_text(data)
    webhook = data.get("webhook")
    if webhook:
        await _fire_webhook("recall", {**webhook, "chars": len(text)})
    return text


# =============================================================
# Tool: tick — advance subjective time counter
# =============================================================
@mcp.tool()
async def tick(n: int = 1) -> str:
    """推进主观时间 tick 计数器（默认 +1）。用于对话轮次驱动的主观时间而非墙钟。返回当前 tick 与折算天数。"""
    return format_tick_text(memory_service.tick_data(n))


# =============================================================
# File tools: sandboxed project workspace（探索-8：MCP 暴露文件工具）
# 与 chat_engine 的 file_* 工具共用 FileWorkspace（changelog 记录一致）
# =============================================================
def _workspace(project_id: str):
    from file_workspace import FileWorkspace, FileWorkspaceError

    pid = (project_id or "").strip()
    if not pid:
        raise FileWorkspaceError("project_id 必填（文件工具按项目沙盒隔离）")
    return FileWorkspace(pid, config)


@mcp.tool()
async def file_list(project_id: str, path: str = "", recursive: bool = False) -> str:
    """列出项目工作区文件（沙盒）。project_id 项目 ID（必填）；path 相对目录默认根；recursive 递归。"""
    return _workspace(project_id).list(path, recursive=recursive)


@mcp.tool()
async def file_read(project_id: str, path: str) -> str:
    """读取项目工作区文件内容。project_id 项目 ID（必填）；path 相对路径。"""
    return _workspace(project_id).read(path)


@mcp.tool()
async def file_write(project_id: str, path: str, content: str) -> str:
    """写入项目工作区文件（覆盖前自动快照，可 file_restore 回滚；changelog 自动记录）。"""
    return _workspace(project_id).write(path, content)


@mcp.tool()
async def file_mkdir(project_id: str, path: str) -> str:
    """在项目工作区创建目录。"""
    return _workspace(project_id).mkdir(path)


@mcp.tool()
async def file_restore(project_id: str, path: str, snapshot: str = "") -> str:
    """从快照回滚项目工作区文件。snapshot 留空用该文件最近一次快照。"""
    return _workspace(project_id).restore(path, snapshot)


# Dashboard REST is served by api.py. server.py: MCP tools, hooks, auth only.
if __name__ == "__main__":
    # 与文件头文档一致：REVERIE_TRANSPORT=streamable-http 时走 HTTP（默认 stdio）
    _transport = os.environ.get("REVERIE_TRANSPORT", "stdio").strip().lower()
    if _transport not in ("stdio", "sse", "streamable-http"):
        logger.warning("未知 REVERIE_TRANSPORT=%s，回退 stdio", _transport)
        _transport = "stdio"
    mcp.run(transport=_transport)
