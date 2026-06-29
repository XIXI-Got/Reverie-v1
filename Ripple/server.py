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
#   - Initialize config, bucket manager, dehydrator, decay engine
#     初始化配置、记忆桶管理器、脱水器、衰减引擎
#   - Expose 10 MCP tools (Phase 5: recall + deprecated dream alias + sleep):
#     暴露 10 个 MCP 工具（Phase 5：recall + dream 兼容别名 + sleep）：
#       breath — Surface unresolved memories or search by keyword
#                浮现未解决记忆 或 按关键词检索
#       hold   — Store a single memory (or write a `feel` reflection)
#                存储单条记忆（或写 feel 反思）
#       grow   — Diary digest, auto-split into multiple buckets
#                日记归档，自动拆分多桶
#       trace  — Modify metadata / resolved / delete
#                修改元数据 / resolved 标记 / 删除
#       pulse  — System status + bucket listing
#                系统状态 + 所有桶列表
#       recall — (Phase 5 canonical) Surface recent memories for self-digestion / introspection
#                （Phase 5 正式名）返回最近记忆供自省消化；旧 dream() 自动转发
#       dream  — (deprecated alias) Same as recall(); returns a deprecation notice then forwards
#                （废弃别名）行为与 recall() 完全一致，仅为兼容旧 prompt
#       context_peek — (Phase 3) Peek in-RAM conversation buffer + last auto-awakened breath result (optional)
#                      （Phase 3）查看内存对话缓冲 + 最近自动唤起检索（可选调用）
#       wander — (Phase 4) Random topic mixing via embedding convex combo (vector roam)
#                （Phase 4）随机话题混合（向量漫游）：从闲置高兴趣记忆合成向量，找语义切线记忆
#       sleep  — (Phase 5) Background vector clustering + discovery of surprising cross-cluster relations
#                （Phase 5）后台向量聚类 + 发现“意外但相关”的跨簇连接，写入 relations（支持 dry_run）
#   - Expose additional HTTP endpoints (auth, health, breath-hook, dream-hook, dashboard, /ingest):
#     额外 HTTP 端点（/ingest 为 Phase 6 外部新闻/知识摄取通道，仅在 streamable-http 模式可用）
#
# Startup:
# 启动方式：
#   Local:  python server.py
#   Remote: REVERIE_TRANSPORT=streamable-http python server.py
#   Docker: docker-compose up
# ============================================================

import os
import sys
import random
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
sys.path.insert(0, os.path.join(_root, "vestige"))
sys.path.insert(0, os.path.join(_root, "routers"))

# --- Load .env early (REVERIE_*) ---
from utils import ensure_dotenv
ensure_dotenv()

from mcp.server.fastmcp import FastMCP

from bucket_manager import BucketManager
from dehydrator import Dehydrator
from decay_engine import DecayEngine
from dedup_engine import _extract_missing_keywords
from embedding_engine import EmbeddingEngine
from import_memory import ImportEngine
from topic_mixer import TopicMixer
from sleep import SleepEngine, discover_sleep_bridges
from ingest_engine import IngestEngine
from subjective_time import SubjectiveTimeEngine, VALID_MODES
from spreading_activation import activate as sa_activate, merge_scores as sa_merge, _sa_cfg, find_cold_spots
from query_expansion import QueryExpander
from llm_rerank import LLMReranker
from name_writeback import write_back_name_if_needed, suggest_name_from_embedding_text

# --- v3 Cognitive pipeline ---
from ripple_embedding import RippleEmbeddingStore
from ripple_store import RippleStore, load_cognitive_config
from utils import (
    load_config,
    setup_logging,
    strip_wikilinks,
    count_tokens_approx,
    is_news_domain,
    # Phase 7
    augment_query_with_context,
    within_max_idle_days,
)

# --- Load config & init logging / 加载配置 & 初始化日志 ---
config = load_config()
setup_logging(config.get("log_level", "INFO"))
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

# --- Initialize core components / 初始化核心组件 ---
embedding_engine = EmbeddingEngine(config)            # Embedding engine first (BucketManager depends on it)
bucket_mgr = BucketManager(config, embedding_engine=embedding_engine)  # Bucket manager / 记忆桶管理器
dehydrator = Dehydrator(config)                      # Dehydrator / 脱水器
subjective_time = SubjectiveTimeEngine(config)       # Phase 8: subjective tick + session mode
decay_engine = DecayEngine(config, bucket_mgr, subjective_time=subjective_time)  # Decay engine / 衰减引擎
import_engine = ImportEngine(config, bucket_mgr, dehydrator, embedding_engine)  # Import engine / 导入引擎
# --- v3 Cognitive pipeline engines ---
ripple_embedding = RippleEmbeddingStore(config)
ripple_store = RippleStore(load_cognitive_config())
try:
    ripple_store.set_embedding_engine(ripple_embedding)
except Exception as e:
    logger.warning("RippleStore embedding engine injection failed: %s", e)

topic_mixer = TopicMixer(
    config, bucket_mgr, embedding_engine,
    ripple_store=ripple_store,
    ripple_embedding=ripple_embedding,
)
try:
    sleep_engine = SleepEngine(
        config, bucket_mgr, embedding_engine,
        ripple_store=ripple_store,
        ripple_embedding=ripple_embedding,
    )
except Exception as e:
    logger.warning(f"Failed to initialize SleepEngine (sleep() tool will be unavailable): {e}")
    sleep_engine = None

ingest_engine = IngestEngine(config, bucket_mgr, embedding_engine)  # Phase 6: external news/knowledge ingestion (HTTP /ingest)

# ── Query expansion + LLM rerank (optional, config-gated) ──
query_expander = QueryExpander(config)
llm_reranker = LLMReranker(config)

# =============================================================
# Phase 3: Conversation Context Buffer (in-RAM only, for auto topic awakening)
# 对话上下文缓冲（纯内存滚动窗口）：最近 N 轮内容，每 K 轮后台自动触发内部 breath
# 检索结果存 RAM，不写盘；通过 context_peek MCP 工具暴露给 Claude（可选调用）
# 所有操作失败静默跳过，绝不阻塞主流程。
# =============================================================
_conv_buffer: list[str] = []          # rolling recent turn texts (trimmed to window_size)
_turn_counter: int = 0                # total turns fed since server start
_last_auto_retrieval: dict | None = None  # last auto breath result: {turn, query_snippet, result, ts}

async def _append_and_maybe_trigger(turn_text: str) -> None:
    """Append dialogue turn to buffer; if turn % trigger_every == 0, fire non-blocking internal breath."""
    global _conv_buffer, _turn_counter, _last_auto_retrieval
    if not turn_text or not str(turn_text).strip():
        return
    try:
        cb_cfg = config.get("context_buffer", {}) or {}
        ws = max(1, int(cb_cfg.get("window_size", 5)))
        te = max(1, int(cb_cfg.get("trigger_every", 3)))
        _conv_buffer.append(str(turn_text).strip())
        if len(_conv_buffer) > ws:
            _conv_buffer = _conv_buffer[-ws:]
        _turn_counter += 1
        if _turn_counter % te == 0:
            query = " ".join(_conv_buffer[-ws:])
            # fire-and-forget, never await here, never raise to caller
            asyncio.create_task(_run_auto_breath(query, _turn_counter))
    except Exception:
        # silent: never break hold/grow/breath
        pass

async def _run_auto_breath(query: str, at_turn: int) -> None:
    """Background internal breath using buffer content as query. Result capped & kept in RAM only."""
    global _last_auto_retrieval
    try:
        # small budget to keep it lightweight background recall
        res = await breath(
            query=(query or "")[:600],
            max_tokens=1200,
            max_results=4,
            include_adjacent_chunks=False,
        )
        summary = (res or "")[:700]
        _last_auto_retrieval = {
            "turn": at_turn,
            "query_snippet": (query or "")[:140],
            "result": summary,
            "ts": time.time(),
        }
        logger.info(f"[Phase3 AUTO-AWAKEN] triggered @turn {at_turn} (buffer-driven), result~{len(summary)}ch")
    except Exception as e:
        # completely silent, as required
        logger.debug(f"[Phase3] auto-breath skipped silently: {e}")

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
    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"error": "Invalid JSON"}, status_code=400)
    password = body.get("password", "")
    if _verify_any_password(password):
        token = _create_session()
        resp = JSONResponse({"ok": True})
        _set_session_cookie(resp, token)
        return resp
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
async def root_redirect(request):
    from starlette.responses import RedirectResponse
    return RedirectResponse(url="/dashboard")


@mcp.custom_route("/health", methods=["GET"])
async def health_check(request):
    from starlette.responses import JSONResponse
    try:
        stats = await bucket_mgr.get_stats()
        return JSONResponse({
            "status": "ok",
            "buckets": stats["permanent_count"] + stats["dynamic_count"],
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
    from starlette.responses import PlainTextResponse
    try:
        surf_cfg = config.get("surfacing", {}) or {}
        if not bool(surf_cfg.get("session_hook_enabled", True)):
            return PlainTextResponse("")

        max_idle = float(surf_cfg.get("max_idle_days", 14))
        all_buckets = await bucket_mgr.list_all(include_archive=False)
        # pinned
        pinned = [b for b in all_buckets if b["metadata"].get("pinned") or b["metadata"].get("protected")]
        # top 2 unresolved by score
        unresolved = [b for b in all_buckets
                      if not b["metadata"].get("resolved", False)
                      and b["metadata"].get("type") not in ("permanent", "feel")
                      and not b["metadata"].get("pinned")
                      and not b["metadata"].get("protected")
                      and not is_news_domain(b["metadata"])  # Phase 6: exclude news from hook surfacing
                      and within_max_idle_days(b["metadata"], max_idle)]
        scored = sorted(unresolved, key=lambda b: decay_engine.calculate_score(b["metadata"]), reverse=True)

        parts = []
        token_budget = 10000
        for b in pinned:
            summary = await dehydrator.dehydrate(strip_wikilinks(b["content"]), {k: v for k, v in b["metadata"].items() if k != "tags"})
            parts.append(f"📌 [核心准则] {summary}")
            token_budget -= count_tokens_approx(summary)

        # Diversity: top-1 fixed + shuffle rest from top-20
        candidates = list(scored)
        if len(candidates) > 1:
            top1 = [candidates[0]]
            pool = candidates[1:min(20, len(candidates))]
            random.shuffle(pool)
            candidates = top1 + pool + candidates[min(20, len(candidates)):]
        # Hard cap: max 20 surfacing buckets in hook
        candidates = candidates[:20]

        for b in candidates:
            if token_budget <= 0:
                break
            summary = await dehydrator.dehydrate(strip_wikilinks(b["content"]), {k: v for k, v in b["metadata"].items() if k != "tags"})
            summary_tokens = count_tokens_approx(summary)
            if summary_tokens > token_budget:
                break
            parts.append(summary)
            token_budget -= summary_tokens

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
    try:
        all_buckets = await bucket_mgr.list_all(include_archive=False)
        candidates = [
            b for b in all_buckets
            if b["metadata"].get("type") not in ("permanent", "feel")
            and not b["metadata"].get("pinned", False)
            and not b["metadata"].get("protected", False)
            and not is_news_domain(b["metadata"])  # Phase 6: news not part of dream/recall flow
        ]
        candidates.sort(key=lambda b: b["metadata"].get("created", ""), reverse=True)
        recent = candidates[:10]

        if not recent:
            return PlainTextResponse("")

        parts = []
        for b in recent:
            meta = b["metadata"]
            resolved_tag = "[已解决]" if meta.get("resolved", False) else "[未解决]"
            parts.append(
                f"{meta.get('name', b['id'])} {resolved_tag} "
                f"V{meta.get('valence', 0.5):.1f}/A{meta.get('arousal', 0.3):.1f}\n"
                f"{strip_wikilinks(b['content'][:200])}"
            )

        body_text = "[Reverie - Dreaming]\n" + "\n---\n".join(parts)
        await _fire_webhook("dream_hook", {"surfaced": len(parts), "chars": len(body_text)})
        return PlainTextResponse(body_text)
    except Exception as e:
        logger.warning(f"Dream hook failed: {e}")
        return PlainTextResponse("")


# =============================================================
# /ingest endpoint (Phase 6): External news / knowledge ingestion
# 外部新闻与知识摄取端点（供 RSS、脚本、自动化工具调用）
#
# POST JSON: { "content": "...", "source_url": "https://...", "domain": "news", "custom_scores": {...} }
# - 自动复用 Phase 2 chunk 分层存储（长内容拆分）
# - 自动补全 custom_scores 默认值（见 SCHEMA §2.7）
# - 写 source 字段，便于追溯
# - 生成 embedding（若启用）
# - news domain 自动被排除出 recall/sleep/自动浮现（仅显式 breath(domain="news") 或关键词命中时可见）
# 返回: { "bucket_id": "...", "chunk_count": N, "status": "ok", ... }
# 仅在 HTTP 模式 (REVERIE_TRANSPORT=streamable-http) 下可用，默认端口 8000。
# =============================================================
@mcp.custom_route("/ingest", methods=["POST"])
async def ingest_endpoint(request):
    from starlette.responses import JSONResponse
    try:
        data = await request.json()
    except Exception:
        return JSONResponse({"status": "error", "error": "Invalid JSON body"}, status_code=400)

    content = data.get("content", "")
    if not content or not str(content).strip():
        return JSONResponse({"status": "error", "error": "content is required"}, status_code=400)

    try:
        result = await ingest_engine.ingest(
            content=str(content),
            source_url=data.get("source_url"),
            domain=data.get("domain", "news"),
            custom_scores=data.get("custom_scores"),
        )
        status_code = 200 if result.get("status") == "ok" else 400
        return JSONResponse(result, status_code=status_code)
    except Exception as e:
        logger.warning(f"/ingest handler unexpected error: {e}")
        return JSONResponse({"status": "error", "error": "internal error"}, status_code=500)


# =============================================================
# Internal helper: merge-or-create
# 内部辅助：检查是否可合并，可以则合并，否则新建
# Shared by hold and grow to avoid duplicate logic
# hold 和 grow 共用，避免重复逻辑
# =============================================================
async def _merge_or_create(
    content: str,
    tags: list,
    importance: int,
    domain: list,
    valence: float,
    arousal: float,
    name: str = "",
) -> tuple[str, bool]:
    """
    Check if a similar bucket exists for merging; merge if so, create if not.
    Returns (bucket_id_or_name, is_merged).
    检查是否有相似桶可合并，有则合并，无则新建。
    返回 (桶ID或名称, 是否合并)。
    """
    try:
        existing = await bucket_mgr.search(content, limit=1, domain_filter=domain or None)
    except Exception as e:
        logger.warning(f"Search for merge failed, creating new / 合并搜索失败，新建: {e}")
        existing = []

    if existing and existing[0].get("score", 0) > config.get("merge_threshold", 75):
        bucket = existing[0]
        # --- Never merge into pinned/protected buckets ---
        # --- 不合并到钉选/保护桶 ---
        if not (bucket["metadata"].get("pinned") or bucket["metadata"].get("protected")):
            try:
                merged = await dehydrator.merge(bucket["content"], content)
                # --- Enrich merged content with missing entities from embedding_text ---
                embed_text = bucket["metadata"].get("embedding_text") or ""
                if embed_text:
                    missing = _extract_missing_keywords(merged, embed_text)
                    if missing:
                        merged = merged.rstrip() + (
                            "\n【补充关键词：" + "、".join(missing) + "】"
                        )
                old_v = bucket["metadata"].get("valence", 0.5)
                old_a = bucket["metadata"].get("arousal", 0.3)
                merged_valence = round((old_v + valence) / 2, 2)
                merged_arousal = round((old_a + arousal) / 2, 2)
                await bucket_mgr.update(
                    bucket["id"],
                    content=merged,
                    tags=list(set(bucket["metadata"].get("tags", []) + tags)),
                    importance=max(bucket["metadata"].get("importance", 5), importance),
                    domain=list(set(bucket["metadata"].get("domain", []) + domain)),
                    valence=merged_valence,
                    arousal=merged_arousal,
                )
                # --- Update embedding after merge (T3: use embedding_text if stored on target) ---
                try:
                    bucket_obj = await bucket_mgr.get(bucket["id"])
                    embed_text = (bucket_obj.get("metadata") or {}).get("embedding_text") if bucket_obj else None
                    await embedding_engine.generate_and_store(bucket["id"], embed_text or merged)
                except Exception:
                    pass

                # ── Name write-back: extract entities from embedding_text ──
                try:
                    if bucket_obj:
                        await write_back_name_if_needed(
                            bucket["id"], bucket_obj, bucket_mgr,
                        )
                except Exception:
                    pass

                return bucket["metadata"].get("name", bucket["id"]), True
            except Exception as e:
                logger.warning(f"Merge failed, creating new / 合并失败，新建: {e}")

    bucket_id = await bucket_mgr.create(
        content=content,
        tags=tags,
        importance=importance,
        domain=domain,
        valence=valence,
        arousal=arousal,
        name=name or None,
        mode=subjective_time.mode,
        created_tick=subjective_time.current_tick_for_memory(),
    )
    subjective_time.advance(1)
    # --- Generate embedding for new bucket (T3: use embedding_text if stored) ---
    try:
        bucket_obj = await bucket_mgr.get(bucket_id)
        embed_text = None
        if bucket_obj:
            embed_text = (bucket_obj.get("metadata") or {}).get("embedding_text")
        embed_for_emb = embed_text if embed_text else content
        await embedding_engine.generate_and_store(bucket_id, embed_for_emb)
    except Exception:
        pass

    # ── Name write-back: extract entities from embedding_text ──
    try:
        if bucket_obj:
            await write_back_name_if_needed(
                bucket_id, bucket_obj, bucket_mgr,
            )
    except Exception:
        pass

    return bucket_id, False


# =============================================================
# Tool 1: breath — Breathe
# 工具 1：breath — 呼吸
#
# No args: surface highest-weight unresolved memories (active push)
# 无参数：浮现权重最高的未解决记忆
# With args: search by keyword + emotion coordinates
# 有参数：按关键词+情感坐标检索记忆
# =============================================================
@mcp.tool()
async def breath(
    query: str = "",
    max_tokens: int = 10000,
    domain: str = "",
    valence: float = -1,
    arousal: float = -1,
    max_results: int = 20,
    importance_min: int = -1,
    include_adjacent_chunks: bool = False,  # Phase 2: when true and hit is chunk, also pull siblings (window from config)
    use_context: bool = True,  # Phase 7: auto-append Phase3 context_buffer last 3 turns to query for richer retrieval (lower weight); set False to disable for this call
) -> str:
    """检索/浮现记忆。不传query或传空=自动浮现,有query=关键词检索。max_tokens控制返回总token上限(默认10000)。domain逗号分隔,valence/arousal 0~1(-1忽略)。max_results控制返回数量上限(默认20,最大50)。importance_min>=1时按重要度批量拉取(不走语义搜索,按importance降序返回最多20条)。include_adjacent_chunks=true 时若命中 chunk 会自动带上同 parent_id 的相邻 chunk（前后各 adjacent_window 个），结果中用 [chunk:parent#idx] 标注来源。
Phase 7 增强：有 query 时默认启用上下文感知（拼接 buffer 最近 3 轮，权重低于主 query，可用 use_context=false 单次关闭）；内部采用 BM25+cosine 加权融合 + 时间激活因子重排（config: retrieval.* 控制），排序优于旧版直接合并。"""
    await decay_engine.ensure_started()
    max_results = min(max_results, 50)
    max_tokens = min(max_tokens, 20000)

    # Phase 3: feed explicit query (if any) into context buffer for auto topic awakening (non-blocking, silent)
    if query and str(query).strip():
        await _append_and_maybe_trigger(query)

    # --- importance_min mode: bulk fetch by importance threshold ---
    # --- 重要度批量拉取模式：跳过语义搜索，按 importance 降序返回 ---
    if importance_min >= 1:
        try:
            all_buckets = await bucket_mgr.list_all(include_archive=False)
        except Exception as e:
            return f"记忆系统暂时无法访问: {e}"
        filtered = [
            b for b in all_buckets
            if int(b["metadata"].get("importance", 0)) >= importance_min
            and b["metadata"].get("type") not in ("feel",)
            and not is_news_domain(b["metadata"])  # Phase 6: news excluded from bulk importance fetch
        ]
        filtered.sort(key=lambda b: int(b["metadata"].get("importance", 0)), reverse=True)
        filtered = filtered[:20]
        if not filtered:
            return f"没有重要度 >= {importance_min} 的记忆。"
        results = []
        token_used = 0
        for b in filtered:
            if token_used >= max_tokens:
                break
            try:
                clean_meta = {k: v for k, v in b["metadata"].items() if k != "tags"}
                summary = await dehydrator.dehydrate(strip_wikilinks(b["content"]), clean_meta)
                t = count_tokens_approx(summary)
                if token_used + t > max_tokens:
                    break
                imp = b["metadata"].get("importance", 0)
                results.append(f"[importance:{imp}] [bucket_id:{b['id']}] {summary}")
                token_used += t
            except Exception as e:
                logger.warning(f"importance_min dehydrate failed: {e}")
        return "\n---\n".join(results) if results else "没有可以展示的记忆。"

    # --- No args or empty query: surfacing mode (weight pool active push) ---
    # --- 无参数或空query：浮现模式（权重池主动推送）---
    if not query or not query.strip():
        try:
            all_buckets = await bucket_mgr.list_all(include_archive=False)
        except Exception as e:
            logger.error(f"Failed to list buckets for surfacing / 浮现列桶失败: {e}")
            return "记忆系统暂时无法访问。"

        # --- Pinned/protected buckets: always surface as core principles ---
        # --- 钉选桶：作为核心准则，始终浮现 ---
        pinned_buckets = [
            b for b in all_buckets
            if b["metadata"].get("pinned") or b["metadata"].get("protected")
        ]
        pinned_results = []
        for b in pinned_buckets:
            try:
                clean_meta = {k: v for k, v in b["metadata"].items() if k != "tags"}
                summary = await dehydrator.dehydrate(strip_wikilinks(b["content"]), clean_meta)
                pinned_results.append(f"📌 [核心准则] [bucket_id:{b['id']}] {summary}")
            except Exception as e:
                logger.warning(f"Failed to dehydrate pinned bucket / 钉选桶脱水失败: {e}")
                continue

        # --- Unresolved buckets: surface top N by weight (recent only) ---
        # --- 未解决桶：按权重浮现前 N 条（仅近期活跃/创建）---
        surf_cfg = config.get("surfacing", {}) or {}
        max_idle = float(surf_cfg.get("max_idle_days", 14))
        unresolved = [
            b for b in all_buckets
            if not b["metadata"].get("resolved", False)
            and b["metadata"].get("type") not in ("permanent", "feel")
            and not b["metadata"].get("pinned", False)
            and not b["metadata"].get("protected", False)
            and not is_news_domain(b["metadata"])  # Phase 6: external news excluded from auto surfacing
            and within_max_idle_days(b["metadata"], max_idle)
        ]

        logger.info(
            f"Breath surfacing: {len(all_buckets)} total, "
            f"{len(pinned_buckets)} pinned, {len(unresolved)} unresolved"
        )

        scored = sorted(
            unresolved,
            key=lambda b: decay_engine.calculate_score(b["metadata"]),
            reverse=True,
        )

        if scored:
            top_scores = [(b["metadata"].get("name", b["id"]), decay_engine.calculate_score(b["metadata"])) for b in scored[:5]]
            logger.info(f"Top unresolved scores: {top_scores}")

        # --- Cold-start detection: never-seen important buckets surface first ---
        # --- 冷启动检测：从未被访问过且重要度>=8的桶优先插入最前面（最多2个）---
        cold_start = [
            b for b in unresolved
            if int(b["metadata"].get("activation_count", 0)) == 0
            and int(b["metadata"].get("importance", 0)) >= 8
        ][:2]
        cold_start_ids = {b["id"] for b in cold_start}
        # Merge: cold_start first, then scored (excluding duplicates)
        scored_deduped = [b for b in scored if b["id"] not in cold_start_ids]
        scored_with_cold = cold_start + scored_deduped

        # --- Token-budgeted surfacing with diversity + hard cap ---
        # --- 按 token 预算浮现，带多样性 + 硬上限 ---
        # Top-1 always surfaces; rest sampled from top-20 for diversity
        token_budget = max_tokens
        for r in pinned_results:
            token_budget -= count_tokens_approx(r)

        candidates = list(scored_with_cold)
        if len(candidates) > 1:
            # Cold-start buckets stay at front; shuffle rest from top-20
            n_cold = len(cold_start)
            non_cold = candidates[n_cold:]
            if len(non_cold) > 1:
                top1 = [non_cold[0]]
                pool = non_cold[1:min(20, len(non_cold))]
                random.shuffle(pool)
                non_cold = top1 + pool + non_cold[min(20, len(non_cold)):]
            candidates = cold_start + non_cold
        # Hard cap: never surface more than max_results buckets
        candidates = candidates[:max_results]

        dynamic_results = []
        for b in candidates:
            if token_budget <= 0:
                break
            try:
                clean_meta = {k: v for k, v in b["metadata"].items() if k != "tags"}
                summary = await dehydrator.dehydrate(strip_wikilinks(b["content"]), clean_meta)
                summary_tokens = count_tokens_approx(summary)
                if summary_tokens > token_budget:
                    break
                # NOTE: no touch() here — surfacing should NOT reset decay timer
                score = decay_engine.calculate_score(b["metadata"])
                dynamic_results.append(f"[权重:{score:.2f}] [bucket_id:{b['id']}] {summary}")
                token_budget -= summary_tokens
            except Exception as e:
                logger.warning(f"Failed to dehydrate surfaced bucket / 浮现脱水失败: {e}")
                continue

        if not pinned_results and not dynamic_results:
            return "权重池平静，没有需要处理的记忆。"

        parts = []
        if pinned_results:
            parts.append("=== 核心准则 ===\n" + "\n---\n".join(pinned_results))
        if dynamic_results:
            parts.append("=== 浮现记忆 ===\n" + "\n---\n".join(dynamic_results))
        return "\n\n".join(parts)

    # --- Feel retrieval: domain="feel" is a special channel ---
    # --- Feel 检索：domain="feel" 是独立入口 ---
    if domain.strip().lower() == "feel":
        try:
            all_buckets = await bucket_mgr.list_all(include_archive=False)
            feels = [b for b in all_buckets if b["metadata"].get("type") == "feel"]
            feels.sort(key=lambda b: b["metadata"].get("created", ""), reverse=True)
            if not feels:
                return "没有留下过 feel。"
            results = []
            for f in feels:
                created = f["metadata"].get("created", "")
                entry = f"[{created}] [bucket_id:{f['id']}]\n{strip_wikilinks(f['content'])}"
                results.append(entry)
                if count_tokens_approx("\n---\n".join(results)) > max_tokens:
                    break
            return "=== 你留下的 feel ===\n" + "\n---\n".join(results)
        except Exception as e:
            logger.error(f"Feel retrieval failed: {e}")
            return "读取 feel 失败。"

    # --- With args: search mode (Phase 7: hybrid BM25+cosine fusion + recency + optional context) ---
    # --- 有参数：检索模式（Phase 7 混合评分：BM25+余弦融合 + 时间激活因子 + 上下文增强）---
    domain_filter = [d.strip() for d in domain.split(",") if d.strip()] or None
    q_valence = valence if 0 <= valence <= 1 else None
    q_arousal = arousal if 0 <= arousal <= 1 else None

    # Phase 7: resolve retrieval config + context-aware query augmentation (only for search mode)
    retrieval_cfg = config.get("retrieval", {}) or {}
    bm25_w = float(retrieval_cfg.get("bm25_weight", 0.3))
    rec_g = float(retrieval_cfg.get("recency_gamma", 0.1))
    ctx_w = float(retrieval_cfg.get("context_weight", 0.3))
    ctx_default = bool(retrieval_cfg.get("use_context_by_default", True))
    effective_use_ctx = bool(use_context) and ctx_default

    retrieval_query = query
    if effective_use_ctx and _conv_buffer:
        try:
            retrieval_query = augment_query_with_context(
                query, _conv_buffer, n=3, context_weight=ctx_w
            ) or query
        except Exception:
            retrieval_query = query  # silent fallback

    # ── Query expansion: LLM synonym queries for recall boost (optional) ──
    expanded_queries: list[str] = []
    if query_expander.enabled:
        try:
            expanded_queries = await query_expander.expand(query)
            if expanded_queries:
                logger.info(f"Query expanded: {query!r} → {expanded_queries}")
        except Exception as e:
            logger.warning(f"Query expansion failed (silent): {e}")

    try:
        # Surfacing search: vector-primary (default) or hybrid legacy
        surf_mode = str((config.get("surfacing", {}) or {}).get("retrieval_mode", "vector_primary"))
        if surf_mode == "vector_primary":
            matches = await bucket_mgr.search_for_surfacing(
                retrieval_query,
                limit=max(max_results, 20),
                domain_filter=domain_filter,
                config=config,
            )
        else:
            matches = await bucket_mgr.hybrid_search(
                retrieval_query,
                limit=max(max_results, 20),
                domain_filter=domain_filter,
                query_valence=q_valence,
                query_arousal=q_arousal,
                alpha=bm25_w,
                gamma=rec_g,
            )
    except Exception as e:
        logger.error(f"Surfacing search failed / 检索失败: {e}")
        return "检索过程出错，请稍后重试。"

    # ── Merge results from expanded queries ──
    if expanded_queries:
        by_id: dict[str, dict] = {b["id"]: b for b in matches}
        for eq in expanded_queries:
            try:
                eq_ctx = eq
                if effective_use_ctx and _conv_buffer:
                    eq_ctx = augment_query_with_context(eq, _conv_buffer, n=3, context_weight=ctx_w) or eq
                if surf_mode == "vector_primary":
                    eq_matches = await bucket_mgr.search_for_surfacing(
                        eq_ctx, limit=max(max_results, 20),
                        domain_filter=domain_filter, config=config,
                    )
                else:
                    eq_matches = await bucket_mgr.hybrid_search(
                        eq_ctx, limit=max(max_results, 20),
                        domain_filter=domain_filter,
                        query_valence=q_valence, query_arousal=q_arousal,
                        alpha=bm25_w, gamma=rec_g,
                    )
                for b in eq_matches:
                    bid = b.get("id", "")
                    if bid in by_id:
                        existing = by_id[bid]
                        if float(b.get("retrieval_score", 0)) > float(existing.get("retrieval_score", 0)):
                            by_id[bid] = b
                    else:
                        by_id[bid] = b
            except Exception as e:
                logger.warning(f"Expanded query search failed for {eq!r}: {e}")
        matches = list(by_id.values())
        matches.sort(key=lambda b: float(b.get("retrieval_score", 0) or 0), reverse=True)

    # --- Exclude pinned/protected from search results (they surface in surfacing mode) ---
    # --- 搜索模式排除钉选桶（它们在浮现模式中始终可见）---
    surf_cfg = config.get("surfacing", {}) or {}
    min_rscore = float(surf_cfg.get("min_retrieval_score") or surf_cfg.get("min_cosine", 0.8))
    matches = [
        b for b in matches
        if not (b.get("metadata", {}).get("pinned") or b.get("metadata", {}).get("protected"))
        and float(b.get("retrieval_score") or 0.0) >= min_rscore
    ]

    # ── Reverie v2: Spreading Activation ─────────────────
    sa_cfg = _sa_cfg(config)
    activation_map: dict = {}
    if bool(sa_cfg.get("enabled", False)) and matches:
        n_seeds = int(sa_cfg.get("seed_count", 5))
        seed_ids = [
            str(b["id"])
            for b in sorted(
                matches,
                key=lambda x: float(x.get("retrieval_score") or 0),
                reverse=True,
            )[:n_seeds]
        ]
        try:
            activation_map = await sa_activate(
                seed_ids, config, bucket_mgr, embedding_engine,
            )
            # Re-rank matches by merged scores
            for b in matches:
                act_info = activation_map.get(b["id"])
                base = float(b.get("retrieval_score") or 0)
                if act_info:
                    b["activation"] = act_info["activation"]
                    b["activation_hops"] = act_info.get("hops", 0)
                    b["activation_source"] = act_info.get("source_paths", [])
                    b["is_seed"] = act_info.get("is_seed", False)
                    b["_merged_score"] = base * (
                        1 + act_info["activation"] * float(sa_cfg.get("activation_weight", 0.3))
                    )
                else:
                    b["activation"] = 0.0
                    b["activation_hops"] = 0
                    b["activation_source"] = []
                    b["is_seed"] = False
                    b["_merged_score"] = base
            matches.sort(
                key=lambda b: float(b.get("_merged_score") or 0), reverse=True
            )
        except Exception as e:
            logger.warning(f"Spreading activation failed (fallback to score-sort): {e}")

    # ── LLM rerank: lightweight relevance re-ranking (optional) ──
    if llm_reranker.enabled and matches and query.strip():
        try:
            rerank_candidates = []
            for b in matches:
                meta = b.get("metadata", {}) or {}
                rerank_candidates.append({
                    "id": b["id"],
                    "title": meta.get("name", b["id"])[:40],
                    "summary": (b.get("content") or "")[:120],
                })
            reranked = await llm_reranker.rerank(query, matches)
            if reranked:
                matches = reranked
                logger.info(f"LLM rerank applied: {len(matches)} items re-ranked for {query!r}")
        except Exception as e:
            logger.warning(f"LLM rerank failed (silent): {e}")

    results = []
    token_used = 0
    adjacent_added: set[str] = set()
    chunk_window = int(config.get("chunk", {}).get("adjacent_window", 1))
    for bucket in matches:
        if token_used >= max_tokens:
            break
        try:
            clean_meta = {k: v for k, v in bucket["metadata"].items() if k != "tags"}
            # --- Memory reconstruction: shift displayed valence by current mood ---
            # --- 记忆重构：根据当前情绪微调展示层 valence（±0.1）---
            if q_valence is not None and "valence" in clean_meta:
                original_v = float(clean_meta.get("valence", 0.5))
                shift = (q_valence - 0.5) * 0.2  # ±0.1 max shift
                clean_meta["valence"] = max(0.0, min(1.0, original_v + shift))
            summary = await dehydrator.dehydrate(strip_wikilinks(bucket["content"]), clean_meta)
            summary_tokens = count_tokens_approx(summary)
            if token_used + summary_tokens > max_tokens:
                break
            await bucket_mgr.touch(bucket["id"])
            decay_engine.record_engagement(bucket["id"], bucket.get("metadata", {}))

            # Phase 2: annotate chunk source (parent_id + chunk_index) if applicable
            m = bucket["metadata"]
            chunk_prefix = ""
            if m.get("type") == "chunk" and m.get("parent_id"):
                pid = m.get("parent_id")
                ci = m.get("chunk_index", "?")
                cc = m.get("chunk_count", "?")
                chunk_prefix = f"[chunk:{pid}#{ci}/{cc}] "

            if bucket.get("vector_match"):
                summary = f"[语义关联] {chunk_prefix}[bucket_id:{bucket['id']}] {summary}"
            else:
                summary = f"{chunk_prefix}[bucket_id:{bucket['id']}] {summary}"

            # ── Reverie v2: activation breadcrumbs ──
            activation_hops = int(bucket.get("activation_hops") or 0)
            activation_sources = bucket.get("activation_source") or []
            if activation_hops > 0 and activation_sources:
                src_display = ",".join(activation_sources[:3])
                summary = f"[↗{src_display}_{activation_hops}hop] {summary}"
            elif bool(bucket.get("is_seed")):
                summary = f"[⊙seed] {summary}"

            results.append(summary)
            token_used += summary_tokens

            # Phase 2: optionally pull adjacent chunks for this hit
            if include_adjacent_chunks and m.get("type") == "chunk" and m.get("parent_id"):
                pid = m["parent_id"]
                try:
                    ci = int(m.get("chunk_index", 0))
                    adjs = await bucket_mgr.get_adjacent_chunks(pid, ci, chunk_window)
                    for adj in adjs:
                        aid = adj["id"]
                        if aid in adjacent_added:
                            continue
                        adjacent_added.add(aid)
                        a_clean = {k: v for k, v in adj["metadata"].items() if k != "tags"}
                        a_sum = await dehydrator.dehydrate(strip_wikilinks(adj["content"]), a_clean)
                        a_m = adj["metadata"]
                        a_pid = a_m.get("parent_id", pid)
                        a_ci = a_m.get("chunk_index", "?")
                        a_cc = a_m.get("chunk_count", "?")
                        a_sum = f"[adjacent_chunk:{a_pid}#{a_ci}/{a_cc}] [bucket_id:{aid}] {a_sum}"
                        a_tok = count_tokens_approx(a_sum)
                        if token_used + a_tok > max_tokens:
                            break
                        results.append(a_sum)
                        token_used += a_tok
                        try:
                            await bucket_mgr.touch(aid)
                            decay_engine.record_engagement(aid, adj.get("metadata", {}))
                        except Exception:
                            pass
                except Exception as e:
                    logger.warning(f"adjacent chunk fetch failed for {pid}: {e}")
        except Exception as e:
            logger.warning(f"Failed to dehydrate search result / 检索结果脱水失败: {e}")
            continue

    # --- Random surfacing: when search returns < 3, 40% chance to float old memories ---
    # --- 随机浮现：检索结果不足 3 条时，40% 概率从低权重旧桶里漂上来 ---
    if len(matches) < 3 and random.random() < 0.4:
        try:
            all_buckets = await bucket_mgr.list_all(include_archive=False)
            matched_ids = {b["id"] for b in matches}
            low_weight = [
                b for b in all_buckets
                if b["id"] not in matched_ids
                and decay_engine.calculate_score(b["metadata"]) < 2.0
            ]
            if low_weight:
                drifted = random.sample(low_weight, min(random.randint(1, 3), len(low_weight)))
                drift_results = []
                for b in drifted:
                    clean_meta = {k: v for k, v in b["metadata"].items() if k != "tags"}
                    summary = await dehydrator.dehydrate(strip_wikilinks(b["content"]), clean_meta)
                    drift_results.append(f"[surface_type: random]\n{summary}")
                results.append("--- 忽然想起来 ---\n" + "\n---\n".join(drift_results))
        except Exception as e:
            logger.warning(f"Random surfacing failed / 随机浮现失败: {e}")

    if not results:
        await _fire_webhook("breath", {"mode": "empty", "matches": 0})
        return "未找到相关记忆。"

    final_text = "\n---\n".join(results)
    await _fire_webhook("breath", {"mode": "ok", "matches": len(matches), "chars": len(final_text)})
    return final_text


# =============================================================
# Tool 2: hold — Hold on to this
# 工具 2：hold — 握住，留下来
# =============================================================
@mcp.tool()
async def hold(
    content: str,
    tags: str = "",
    importance: int = 5,
    pinned: bool = False,
    feel: bool = False,
    source_bucket: str = "",    valence: float = -1,
    arousal: float = -1,
) -> str:
    """存储单条记忆,自动打标+合并。tags逗号分隔,importance 1-10。pinned=True创建永久钉选桶。feel=True存储你的第一人称感受(不参与普通浮现)。source_bucket=被消化的记忆桶ID(feel模式下,标记源记忆为已消化)。"""
    await decay_engine.ensure_started()

    # --- Input validation / 输入校验 ---
    if not content or not content.strip():
        return "内容为空，无法存储。"

    # Phase 3: feed user-provided content into context buffer (for auto-awakening)
    await _append_and_maybe_trigger(content)

    importance = max(1, min(10, importance))
    extra_tags = [t.strip() for t in tags.split(",") if t.strip()]

    # --- Feel mode: store as feel type, minimal metadata ---
    # --- Feel 模式：存为 feel 类型，最少元数据 ---
    if feel:
        # Feel valence/arousal = model's own perspective
        feel_valence = valence if 0 <= valence <= 1 else 0.5
        feel_arousal = arousal if 0 <= arousal <= 1 else 0.3
        bucket_id = await bucket_mgr.create(
            content=content,
            tags=[],
            importance=5,
            domain=[],
            valence=feel_valence,
            arousal=feel_arousal,
            name=None,
            bucket_type="feel",
            mode=subjective_time.mode,
            created_tick=subjective_time.current_tick_for_memory(),
        )
        subjective_time.advance(1)
        try:
            bucket_obj = await bucket_mgr.get(bucket_id)
            embed_text = (bucket_obj.get("metadata") or {}).get("embedding_text") if bucket_obj else None
            await embedding_engine.generate_and_store(bucket_id, embed_text or content)
        except Exception:
            pass

        # ── Name write-back for feel buckets ──
        try:
            if bucket_obj:
                await write_back_name_if_needed(bucket_id, bucket_obj, bucket_mgr)
        except Exception:
            pass

        # --- Mark source memory as digested + store model's valence perspective ---
        # --- 标记源记忆为已消化 + 存储模型视角的 valence ---
        if source_bucket and source_bucket.strip():
            try:
                update_kwargs = {"digested": True}
                if 0 <= valence <= 1:
                    update_kwargs["model_valence"] = feel_valence
                await bucket_mgr.update(source_bucket.strip(), **update_kwargs)
            except Exception as e:
                logger.warning(f"Failed to mark source as digested / 标记已消化失败: {e}")
        return f"🫧feel→{bucket_id}"

    # --- Step 1: auto-tagging / 自动打标 ---
    try:
        analysis = await dehydrator.analyze(content)
    except Exception as e:
        logger.warning(f"Auto-tagging failed, using defaults / 自动打标失败: {e}")
        analysis = {
            "domain": ["未分类"], "valence": 0.5, "arousal": 0.3,
            "tags": [], "suggested_name": "",
        }

    domain = analysis["domain"]
    auto_valence = analysis["valence"]
    auto_arousal = analysis["arousal"]
    auto_tags = analysis["tags"]
    suggested_name = analysis.get("suggested_name", "")

    # --- User-supplied valence/arousal takes priority over analyze() result ---
    # --- 用户显式传入的 valence/arousal 优先，analyze() 结果作为 fallback ---
    final_valence = valence if 0 <= valence <= 1 else auto_valence
    final_arousal = arousal if 0 <= arousal <= 1 else auto_arousal

    all_tags = list(dict.fromkeys(auto_tags + extra_tags))

    # Phase 2: long content (>chunk.max_chars) is auto-split by bucket_mgr.create into semantic chunks
    # (parent_id + chunk_index hierarchy); first chunk keeps full custom_scores.

    # --- Pinned buckets bypass merge and are created directly in permanent dir ---
    # --- 钉选桶跳过合并，直接新建到 permanent 目录 ---
    if pinned:
        bucket_id = await bucket_mgr.create(
            content=content,
            tags=all_tags,
            importance=10,
            domain=domain,
            valence=final_valence,
            arousal=final_arousal,
            name=suggested_name or None,
            bucket_type="permanent",
            pinned=True,
            mode=subjective_time.mode,
            created_tick=subjective_time.current_tick_for_memory(),
        )
        subjective_time.advance(1)
        try:
            bucket_obj = await bucket_mgr.get(bucket_id)
            embed_text = (bucket_obj.get("metadata") or {}).get("embedding_text") if bucket_obj else None
            await embedding_engine.generate_and_store(bucket_id, embed_text or content)
        except Exception:
            pass

        # ── Name write-back for pinned buckets ──
        try:
            if bucket_obj:
                await write_back_name_if_needed(bucket_id, bucket_obj, bucket_mgr)
        except Exception:
            pass

        return f"📌钉选→{bucket_id} {','.join(domain)}"

    # --- Step 2: merge or create / 合并或新建 ---
    result_name, is_merged = await _merge_or_create(
        content=content,
        tags=all_tags,
        importance=importance,
        domain=domain,
        valence=final_valence,
        arousal=final_arousal,
        name=suggested_name,
    )

    action = "合并→" if is_merged else "新建→"
    return f"{action}{result_name} {','.join(domain)}"


# =============================================================
# Tool 3: grow — Grow, fragments become memories
# 工具 3：grow — 生长，一天的碎片长成记忆
# =============================================================
@mcp.tool()
async def grow(content: str) -> str:
    """日记归档,自动拆分为多桶。短内容(<30字)走快速路径。"""
    await decay_engine.ensure_started()

    if not content or not content.strip():
        return "内容为空，无法整理。"

    # Phase 3: feed diary/journal content into context buffer for auto topic awakening
    await _append_and_maybe_trigger(content)

    # Phase 2: long content (>chunk.max_chars) auto-split on create path into chunk files (hold/grow write logic)
    # dehydrator.enabled=false bypasses digest/analyze LLM entirely.

    # --- Short content fast path: skip digest, use hold logic directly ---
    # --- 短内容快速路径：跳过 digest 拆分，直接走 hold 逻辑省一次 API ---
    # For very short inputs (like "1"), calling digest is wasteful:
    # it sends the full DIGEST_PROMPT (~800 tokens) to DeepSeek for nothing.
    # Instead, run analyze + create directly.
    if len(content.strip()) < 30:
        logger.info(f"grow short-content fast path: {len(content.strip())} chars")
        try:
            analysis = await dehydrator.analyze(content)
        except Exception as e:
            logger.warning(f"Fast-path analyze failed / 快速路径打标失败: {e}")
            analysis = {
                "domain": ["未分类"], "valence": 0.5, "arousal": 0.3,
                "tags": [], "suggested_name": "",
            }
        result_name, is_merged = await _merge_or_create(
            content=content.strip(),
            tags=analysis.get("tags", []),
            importance=analysis.get("importance", 5) if isinstance(analysis.get("importance"), int) else 5,
            domain=analysis.get("domain", ["未分类"]),
            valence=analysis.get("valence", 0.5),
            arousal=analysis.get("arousal", 0.3),
            name=analysis.get("suggested_name", ""),
        )
        action = "合并" if is_merged else "新建"
        return f"{action} → {result_name} | {','.join(analysis.get('domain', []))} V{analysis.get('valence', 0.5):.1f}/A{analysis.get('arousal', 0.3):.1f}"

    # --- Step 1: let API split and organize / 让 API 拆分整理 ---
    try:
        items = await dehydrator.digest(content)
    except Exception as e:
        logger.error(f"Diary digest failed / 日记整理失败: {e}")
        return f"日记整理失败: {e}"

    if not items:
        return "内容为空或整理失败。"

    results = []
    created = 0
    merged = 0

    # --- Step 2: merge or create each item (with per-item error handling) ---
    # --- 逐条合并或新建（单条失败不影响其他）---
    for item in items:
        try:
            result_name, is_merged = await _merge_or_create(
                content=item["content"],
                tags=item.get("tags", []),
                importance=item.get("importance", 5),
                domain=item.get("domain", ["未分类"]),
                valence=item.get("valence", 0.5),
                arousal=item.get("arousal", 0.3),
                name=item.get("name", ""),
            )

            if is_merged:
                results.append(f"📎{result_name}")
                merged += 1
            else:
                results.append(f"📝{item.get('name', result_name)}")
                created += 1
        except Exception as e:
            logger.warning(
                f"Failed to process diary item / 日记条目处理失败: "
                f"{item.get('name', '?')}: {e}"
            )
            results.append(f"⚠️{item.get('name', '?')}")

    return f"{len(items)}条|新{created}合{merged}\n" + "\n".join(results)


# =============================================================
# Tool 4: trace — Trace, redraw the outline of a memory
# 工具 4：trace — 描摹，重新勾勒记忆的轮廓
# Also handles deletion (delete=True)
# 同时承接删除功能
# =============================================================
@mcp.tool()
async def trace(
    bucket_id: str,
    name: str = "",
    domain: str = "",
    valence: float = -1,
    arousal: float = -1,
    importance: int = -1,
    tags: str = "",
    resolved: int = -1,
    pinned: int = -1,
    digested: int = -1,
    content: str = "",
    ref: str = "",
    delete: bool = False,
) -> str:
    """修改记忆元数据或内容。resolved=1沉底/0激活,pinned=1钉选/0取消,digested=1隐藏(保留但不浮现)/0取消隐藏,content=替换桶正文,ref=可引用标识(如love-letter),delete=True删除。只传需改的,-1或空=不改。"""

    if not bucket_id or not bucket_id.strip():
        return "请提供有效的 bucket_id。"

    # --- Delete mode / 删除模式 ---
    if delete:
        success = await bucket_mgr.delete(bucket_id)
        if success:
            embedding_engine.delete_embedding(bucket_id)
        return f"已遗忘记忆桶: {bucket_id}" if success else f"未找到记忆桶: {bucket_id}"

    bucket = await bucket_mgr.get(bucket_id)
    if not bucket:
        return f"未找到记忆桶: {bucket_id}"

    # --- Collect only fields actually passed / 只收集用户实际传入的字段 ---
    updates = {}
    if name:
        updates["name"] = name
    if domain:
        updates["domain"] = [d.strip() for d in domain.split(",") if d.strip()]
    if 0 <= valence <= 1:
        updates["valence"] = valence
    if 0 <= arousal <= 1:
        updates["arousal"] = arousal
    if 1 <= importance <= 10:
        updates["importance"] = importance
    if tags:
        updates["tags"] = [t.strip() for t in tags.split(",") if t.strip()]
    if resolved in (0, 1):
        updates["resolved"] = bool(resolved)
    if pinned in (0, 1):
        updates["pinned"] = bool(pinned)
        if pinned == 1:
            updates["importance"] = 10  # pinned → lock importance
    if digested in (0, 1):
        updates["digested"] = bool(digested)
    if content:
        updates["content"] = content
    if ref and str(ref).strip():
        updates["ref"] = str(ref).strip()

    if not updates:
        return "没有任何字段需要修改。"

    success = await bucket_mgr.update(bucket_id, **updates)
    if not success:
        return f"修改失败: {bucket_id}"

    # Re-generate embedding if content changed
    if "content" in updates:
        try:
            await embedding_engine.generate_and_store(bucket_id, updates["content"])
        except Exception:
            pass

    changed = ", ".join(f"{k}={v}" for k, v in updates.items() if k != "content")
    if "content" in updates:
        changed += (", content=已替换" if changed else "content=已替换")
    # Explicit hint about resolved state change semantics
    # 特别提示 resolved 状态变化的语义
    if "resolved" in updates:
        if updates["resolved"]:
            changed += " → 已沉底，只在关键词触发时重新浮现"
        else:
            changed += " → 已重新激活，将参与浮现排序"
    if "digested" in updates:
        if updates["digested"]:
            changed += " → 已隐藏，保留但不再浮现"
        else:
            changed += " → 已取消隐藏，重新参与浮现"
    return f"已修改记忆桶 {bucket_id}: {changed}"


# =============================================================
# Tool 5: pulse — Heartbeat, system status + memory listing
# 工具 5：pulse — 脉搏，系统状态 + 记忆列表
# =============================================================
@mcp.tool()
async def pulse(include_archive: bool = False) -> str:
    """系统状态+记忆桶列表。include_archive=True含归档。"""
    try:
        stats = await bucket_mgr.get_stats()
    except Exception as e:
        return f"获取系统状态失败: {e}"

    status = (
        f"=== Reverie 记忆系统 ===\n"
        f"固化记忆桶: {stats['permanent_count']} 个\n"
        f"动态记忆桶: {stats['dynamic_count']} 个\n"
        f"归档记忆桶: {stats['archive_count']} 个\n"
        f"总存储大小: {stats['total_size_kb']:.1f} KB\n"
        f"衰减引擎: {'运行中' if decay_engine.is_running else '已停止'}\n"
    )

    # --- List all bucket summaries / 列出所有桶摘要 ---
    try:
        buckets = await bucket_mgr.list_all(include_archive=include_archive)
    except Exception as e:
        return status + f"\n列出记忆桶失败: {e}"

    if not buckets:
        return status + "\n记忆库为空。"

    lines = []
    for b in buckets:
        meta = b.get("metadata", {})
        if meta.get("pinned") or meta.get("protected"):
            icon = "📌"
        elif meta.get("type") == "permanent":
            icon = "📦"
        elif meta.get("type") == "feel":
            icon = "🫧"
        elif meta.get("type") == "archived":
            icon = "🗄️"
        elif meta.get("resolved", False):
            icon = "✅"
        else:
            icon = "💭"
        try:
            score = decay_engine.calculate_score(meta)
        except Exception:
            score = 0.0
        domains = ",".join(meta.get("domain", []))
        val = meta.get("valence", 0.5)
        aro = meta.get("arousal", 0.3)
        resolved_tag = " [已解决]" if meta.get("resolved", False) else ""
        lines.append(
            f"{icon} [{meta.get('name', b['id'])}]{resolved_tag} "
            f"bucket_id:{b['id']} "
            f"主题:{domains} "
            f"情感:V{val:.1f}/A{aro:.1f} "
            f"重要:{meta.get('importance', '?')} "
            f"权重:{score:.2f} "
            f"标签:{','.join(meta.get('tags', []))}"
        )

    return status + "\n=== 记忆列表 ===\n" + "\n".join(lines)


# =============================================================
# Tool 6: recall — Recalling / digest recent memories (canonical name)
# 工具 6：recall — 回忆，消化最近的记忆（正式名称；dream 为兼容别名）
#
# Reads recent surface-level buckets (≤10), returns them for
# Claude to introspect under prompt guidance.
# 读取最近新增的表层桶（≤10个），返回给 Claude 在提示词引导下自主思考。
# Claude then decides: resolve some, write feels, or do nothing.
# =============================================================
@mcp.tool()
async def recall() -> str:
    """回忆——读取最近新增的记忆桶,供你自省。读完后可以trace(resolved=1)放下,或hold(feel=True)写感受。
    （dream() 已更名为 recall()，旧调用会自动转发并提示更新。）"""
    await decay_engine.ensure_started()

    try:
        all_buckets = await bucket_mgr.list_all(include_archive=False)
    except Exception as e:
        logger.error(f"Dream failed to list buckets: {e}")
        return "记忆系统暂时无法访问。"

    # --- Filter: recent surface-level dynamic buckets (not permanent/pinned/feel) ---
    candidates = [
        b for b in all_buckets
        if b["metadata"].get("type") not in ("permanent", "feel")
        and not b["metadata"].get("pinned", False)
        and not b["metadata"].get("protected", False)
        and not is_news_domain(b["metadata"])  # Phase 6: news excluded from recall/dream self-reflection
    ]

    # --- Sort by creation time desc, take top 10 ---
    candidates.sort(key=lambda b: b["metadata"].get("created", ""), reverse=True)
    recent = candidates[:10]

    if not recent:
        return "没有需要消化的新记忆。"

    parts = []
    for b in recent:
        meta = b["metadata"]
        resolved_tag = " [已解决]" if meta.get("resolved", False) else " [未解决]"
        domains = ",".join(meta.get("domain", []))
        val = meta.get("valence", 0.5)
        aro = meta.get("arousal", 0.3)
        created = meta.get("created", "")
        parts.append(
            f"[{meta.get('name', b['id'])}]{resolved_tag} "
            f"主题:{domains} V{val:.1f}/A{aro:.1f} "
            f"创建:{created}\n"
            f"ID: {b['id']}\n"
            f"{strip_wikilinks(b['content'][:500])}"
        )

    header = (
        "=== Dreaming ===\n"
        "以下是你最近的记忆。用第一人称想：\n"
        "- 这些东西里有什么在你这里留下了重量？\n"
        "- 有什么还没想清楚？\n"
        "- 有什么可以放下了？\n"
        "想完之后：值得放下的用 trace(bucket_id, resolved=1)；\n"
        "有沉淀的用 hold(content=\"...\", feel=True, source_bucket=\"bucket_id\", valence=你的感受) 写下来。\n"
        "valence 是你对这段记忆的感受，不是事件本身的情绪。\n"
        "没有沉淀就不写，不强迫产出。\n"
    )

    # --- Connection hint: find most similar pair via embeddings ---
    connection_hint = ""
    if embedding_engine and embedding_engine.enabled and len(recent) >= 2:
        try:
            best_pair = None
            best_sim = 0.0
            ids = [b["id"] for b in recent]
            names = {b["id"]: b["metadata"].get("name", b["id"]) for b in recent}
            embeddings = {}
            for bid in ids:
                emb = await embedding_engine.get_embedding(bid)
                if emb is not None:
                    embeddings[bid] = emb
            for i, id_a in enumerate(ids):
                for id_b in ids[i+1:]:
                    if id_a in embeddings and id_b in embeddings:
                        sim = embedding_engine._cosine_similarity(embeddings[id_a], embeddings[id_b])
                        if sim > best_sim:
                            best_sim = sim
                            best_pair = (id_a, id_b)
            if best_pair and best_sim > 0.5:
                connection_hint = (
                    f"\n💭 [{names[best_pair[0]]}] 和 [{names[best_pair[1]]}] "
                    f"似乎有关联 (相似度:{best_sim:.2f})——不替你下结论，你自己想。\n"
                )
        except Exception as e:
            logger.warning(f"Dream connection hint failed: {e}")

    # --- Feel crystallization hint: detect repeated feel themes ---
    crystal_hint = ""
    if embedding_engine and embedding_engine.enabled:
        try:
            feels = [b for b in all_buckets if b["metadata"].get("type") == "feel"]
            if len(feels) >= 3:
                feel_embeddings = {}
                for f in feels:
                    emb = await embedding_engine.get_embedding(f["id"])
                    if emb is not None:
                        feel_embeddings[f["id"]] = emb
                # Find clusters: feels with similarity > 0.7 to at least 2 others
                for fid, femb in feel_embeddings.items():
                    similar_feels = []
                    for oid, oemb in feel_embeddings.items():
                        if oid != fid:
                            sim = embedding_engine._cosine_similarity(femb, oemb)
                            if sim > 0.7:
                                similar_feels.append(oid)
                    if len(similar_feels) >= 2:
                        feel_bucket = next((f for f in feels if f["id"] == fid), None)
                        if feel_bucket and not feel_bucket["metadata"].get("pinned"):
                            content_preview = strip_wikilinks(feel_bucket["content"][:80])
                            crystal_hint = (
                                f"\n🔮 你已经写过 {len(similar_feels)+1} 条相似的 feel "
                                f"（围绕「{content_preview}…」）。"
                                f"如果这已经是确信而不只是感受了，"
                                f"你可以用 hold(content=\"...\", pinned=True) 升级它。"
                                f"不急，你自己决定。\n"
                            )
                            break
        except Exception as e:
            logger.warning(f"Dream crystallization hint failed: {e}")

    final_text = header + "\n---\n".join(parts) + connection_hint + crystal_hint
    await _fire_webhook("dream", {"recent": len(recent), "chars": len(final_text)})
    return final_text


# =============================================================
# Deprecated alias: dream (for backward compat with old prompts / CLAUDE_PROMPT)
# 废弃别名：dream —— 仅为兼容旧 prompt，不硬崩
# 调用时打印提示后透明转发给 recall()
# =============================================================
@mcp.tool()
async def dream() -> str:
    """[DEPRECATED] dream() 已更名为 recall()。请更新你的调用方式。
    为兼容旧 prompt，本次调用已自动转发至 recall()，行为完全一致。
    未来版本可能移除 dream 别名。"""
    logger.warning("dream() is deprecated and will be removed in a future version. Please migrate to recall().")
    try:
        return await recall()
    except Exception as e:
        logger.error(f"dream alias forwarding to recall failed: {e}")
        return "记忆系统暂时无法访问（recall 转发失败）。"


# =============================================================
# Tool (Phase 3): context_peek — peek at auto-awakened conversation context
# 工具（Phase 3）：context_peek — 查看自动唤起的对话上下文缓冲
#
# Optional tool for Claude: returns current rolling buffer of recent turns
# + the most recent auto-triggered internal breath result (RAM only).
# Use only when you suspect high relevance; weave naturally if so, otherwise ignore.
# 仅在相关性高时自然融入；不相关则静默忽略。失败永远返回空串。
# =============================================================
@mcp.tool()
async def context_peek() -> str:
    """（可选调用）返回当前对话上下文 buffer（最近 N 轮用户/日记/检索内容） + 最近一次自动话题唤起（internal breath）的检索结果摘要。
    仅当你判断相关性高时，才自然地像“忽然想起”一样融入你的回复或后续 hold/feel 里；若不相关或不确定，直接忽略本结果即可，切勿生硬引用或强制提及。
    设计目的是悄无声息地帮助长对话中自动连通几轮前的话题（例如 AI、哲学相关记忆），而非强制上下文注入。"""
    try:
        cb_cfg = config.get("context_buffer", {}) or {}
        ws = cb_cfg.get("window_size", 5)
        turns = _conv_buffer[-ws:] if _conv_buffer else []
        buf_lines = []
        for i, t in enumerate(turns, 1):
            short = t if len(t) <= 220 else t[:220] + "…"
            buf_lines.append(f"[{i}] {short}")
        buf_part = "\n".join(buf_lines) if buf_lines else "(缓冲区为空，尚未积累足够对话轮次)"

        if _last_auto_retrieval:
            la = _last_auto_retrieval
            auto_part = (
                f"触发轮次: 第 {la.get('turn')} 轮\n"
                f"触发时 query 片段: {la.get('query_snippet', '')}\n"
                f"内部 breath 检索摘要:\n{la.get('result', '(无结果)')}"
            )
        else:
            auto_part = "尚无自动唤起记录（需积累至少 trigger_every 轮对话内容后首次触发）"

        return (
            f"=== Phase 3 对话上下文 Buffer (window={ws}, 当前积累 {len(turns)} 轮) ===\n"
            f"{buf_part}\n\n"
            f"=== 最近一次自动唤起 (in-RAM) ===\n{auto_part}\n\n"
            f"提示: 本结果仅供参考。若高度相关，可自然融入对话；否则请忽略。"
        )
    except Exception:
        # silent fail as required
        return ""


# =============================================================
# Tool (Phase 8): tick — advance subjective time counter
# 工具（Phase 8）：tick — 推进主观时间计数器
# =============================================================
@mcp.tool()
async def tick(n: int = 1) -> str:
    """推进主观时间 tick 计数器（默认 +1）。用于对话轮次驱动的"主观时间"而非墙钟。
    返回当前 tick、mode 与折算的主观天数。"""
    try:
        state = subjective_time.advance(max(1, int(n)))
        return (
            f"tick={state['tick']} mode={state['mode']} "
            f"subjective_days≈{state['subjective_days']}"
        )
    except Exception as e:
        return f"tick failed: {e}"


# =============================================================
# Tool (Phase 8): session_mode — get/set companion/playful/transient
# =============================================================
@mcp.tool()
async def session_mode(mode: str = "") -> str:
    """获取或设置当前会话 mode：companion（默认长期陪伴）/ playful（轻松）/ transient（短暂）。
    留空 mode 则只查询；传入合法值则切换并持久化。"""
    try:
        if mode and str(mode).strip():
            state = subjective_time.set_mode(str(mode).strip())
        else:
            state = subjective_time.get_state()
        return (
            f"mode={state['mode']} tick={state['tick']} "
            f"subjective_days≈{state['subjective_days']} "
            f"(valid: {', '.join(VALID_MODES)})"
        )
    except ValueError as e:
        return str(e)
    except Exception as e:
        return f"session_mode failed: {e}"


# =============================================================
# Tool (Phase 4): wander — vector roaming via random topic mixing
# 工具（Phase 4）：wander — 随机话题混合（向量漫游）
#
# 无参数必填。可选 top_k（默认5，1~20）控制返回数量；force_noise=true 强制对
# softmax 权重施加高斯噪声（增加结果随机性/探索性）。
#
# 机制：
#   1. 从 embeddings.db 筛选：interest>=0.3（可配）、last_active 闲置>=3天（可配）、
#      非 resolved、非 feel/子chunk，且已有向量。
#   2. 随机取 N 个种子（sample_size 可配）。
#   3. 兴趣分数 softmax + 可选噪声 → 归一化权重 → 凸组合合成单位向量。
#   4. 用合成向量做余弦检索（min_cosine 0.55 可配），命中结果标注 [wander:seed1,seed2]
#   5. 自动 touch 命中的桶（计入激活）。
#
# 用途：当对话陷入循环、需要“灵感跳跃”或探索意料之外的关联时调用。
# Claude 应仅在结果确实提供新视角时自然引用，否则忽略。
# 失败永远安全返回提示串。
# =============================================================
@mcp.tool()
async def wander(top_k: int = 5, force_noise: bool = False, strategy: str = "random", multi_hop: bool = False) -> str:
    """(Optional) Vector wander: randomly sample idle high-interest memories, mix their embeddings
    into a synthetic query vector, and retrieve semantically adjacent "tangent" memories.
    Result format: [wander:seed_ids] annotated. v3: new params strategy(random|context_biased|diversity), multi_hop.
    Call only when you need to break thought loops or find unexpected memory associations."""
    try:
        if not embedding_engine or not embedding_engine.enabled:
            return "Vector wandering not enabled (embedding.enabled=false or missing API key)."

        tk = max(1, min(int(top_k or 5), 20))
        fn = bool(force_noise)
        strat = str(strategy or "random").strip().lower()
        mh = bool(multi_hop)

        res = await topic_mixer.run_wander(
            top_k=tk, force_noise=fn, strategy=strat, multi_hop=mh,
        )
        if not res.seed_ids:
            return "No eligible wander candidates (check min_interest, min_idle_days, or embedding availability)."

        if not res.hits:
            seed_preview = ",".join(res.seed_ids[:3])
            return f"Sampled {len(res.seed_ids)} wander seeds ({seed_preview}...), but no results met similarity threshold."

        token_budget = 12000
        seed_tag = f"[wander:{','.join(res.seed_ids)}] "
        results: list[str] = []

        for h in res.hits:
            if token_budget <= 0:
                break
            try:
                bucket = await bucket_mgr.get(h.item_id)
                if bucket:
                    meta = bucket.get("metadata", {}) or {}
                    if meta.get("pinned") or meta.get("protected"):
                        continue
                    clean_meta = {k: v for k, v in meta.items() if k != "tags"}
                    summary = await dehydrator.dehydrate(strip_wikilinks(bucket.get("content", "")), clean_meta)
                    stoks = count_tokens_approx(summary)
                    if stoks > token_budget:
                        break
                    line = f"{seed_tag}[sim:{h.similarity:.3f}] [bucket_id:{h.item_id}] {summary}"
                    results.append(line)
                    token_budget -= stoks
                    try:
                        await bucket_mgr.touch(h.item_id)
                        decay_engine.record_engagement(h.item_id, bucket.get("metadata", {}))
                    except Exception:
                        pass
                else:
                    # Fallback: use WanderHit excerpt (no full bucket)
                    line = f"{seed_tag}[sim:{h.similarity:.3f}] [{h.item_id}] {h.title}: {h.excerpt[:300]}"
                    results.append(line)
                    token_budget -= count_tokens_approx(line)
            except Exception as e:
                logger.warning("wander tool hit processing failed for %s: %s", h.item_id, e)

        if not results:
            return f"Wander seeds ready but no results after filter (seeds: {','.join(res.seed_ids[:2])}...)."

        hdr = f"=== Vector Wander (seeds={len(res.seed_ids)}, strategy={strat}, multi_hop={mh}, noise={'on' if fn else 'cfg'}) ===\n"
        return hdr + "\n---\n".join(results)
    except Exception as e:
        logger.warning("wander tool failed: %s", e)
        return ""


@mcp.tool()
async def spread(seed_ids_str: str = "") -> str:
    """(Optional v3) Run spreading activation from comma-separated seed IDs.
    Returns activated nodes with activation strength, hops, and source paths."""
    try:
        ids = [s.strip() for s in (seed_ids_str or "").split(",") if s.strip()]
        if not ids:
            return "No seed IDs provided. Usage: spread(\"id1,id2,id3\")"

        result = await sa_activate(
            ids, config, bucket_mgr, embedding_engine,
            ripple_store=ripple_store,
            ripple_embedding=ripple_embedding,
        )
        if not result.activated:
            return "No nodes activated (graph may be empty or seeds not found)."

        lines = [f"=== Spreading Activation ({len(result.activated)} nodes, max_hops={result.max_hops}, decay={result.effective_decay:.2f}) ==="]
        for node in result.activated[:15]:
            paths_str = " -> ".join(str(p) for p in node.source_paths[:3]) if node.source_paths else "seed"
            lines.append(f"[act:{node.activation:.3f}|hops:{node.hops}|{'seed' if node.is_seed else 'linked'}] {node.title} (via {paths_str})")
        return "\n".join(lines)
    except Exception as e:
        logger.warning("spread tool failed: %s", e)
        return ""


# =============================================================
# Tool (Phase 5): sleep — background memory clustering + surprising connections
# 工具（Phase 5）：sleep — 后台记忆聚类 + 发现意外关联
#
# Pure vector operation (no LLM calls ever). Clusters memories by cosine on embeddings,
# finds high-similarity pairs across different clusters, appends them (idempotently)
# to the buckets' frontmatter.relations via the BucketManager helper.
# Long-running CPU work is offloaded via run_in_executor so the MCP event loop is not blocked.
# dry_run=true: discover and report only, do not write anything.
# Failures are completely silent (return "") — sleep is always "nice to have".
# =============================================================
@mcp.tool()
async def sleep(dry_run: bool = False) -> str:
    """(Optional, call during idle) Run sleep mode: discover time-distant but semantically
    similar memory bridges. v3: time-aware semantic bridge discovery, read-only.
    dry_run=true previews only. Zero LLM cost, failures are silent."""
    if sleep_engine is None:
        return "Sleep engine not initialized, skipping."

    try:
        dr = bool(dry_run)
        loop = asyncio.get_running_loop()

        def _run_sleep_in_worker():
            worker_loop = asyncio.new_event_loop()
            try:
                asyncio.set_event_loop(worker_loop)
                return worker_loop.run_until_complete(sleep_engine.run_sleep(dry_run=dr))
            finally:
                worker_loop.close()

        result = await loop.run_in_executor(None, _run_sleep_in_worker)
        return result
    except Exception as e:
        logger.warning("sleep tool failed: %s", e)
        return ""


# =============================================================
# Dashboard API endpoints (for lightweight Web UI)
# 仪表板 API（轻量 Web UI 用）
# =============================================================
@mcp.custom_route("/api/buckets", methods=["GET"])
async def api_buckets(request):
    """List all buckets with metadata (no content for efficiency)."""
    from starlette.responses import JSONResponse
    err = _require_auth(request)
    if err: return err
    try:
        all_buckets = await bucket_mgr.list_all(include_archive=True)
        result = []
        for b in all_buckets:
            meta = b.get("metadata", {})
            result.append({
                "id": b["id"],
                "name": meta.get("name", b["id"]),
                "type": meta.get("type", "dynamic"),
                "domain": meta.get("domain", []),
                "tags": meta.get("tags", []),
                "valence": meta.get("valence", 0.5),
                "arousal": meta.get("arousal", 0.3),
                "model_valence": meta.get("model_valence"),
                "importance": meta.get("importance", 5),
                "resolved": meta.get("resolved", False),
                "pinned": meta.get("pinned", False),
                "digested": meta.get("digested", False),
                "created": meta.get("created", ""),
                "last_active": meta.get("last_active", ""),
                "activation_count": meta.get("activation_count", 1),
                "score": decay_engine.calculate_score(meta),
                "content_preview": strip_wikilinks(b.get("content", ""))[:200],
            })
        result.sort(key=lambda x: x["score"], reverse=True)
        return JSONResponse(result)
    except Exception as e:
        return JSONResponse({"error": str(e)}, status_code=500)


@mcp.custom_route("/api/bucket/{bucket_id}", methods=["GET"])
async def api_bucket_detail(request):
    """Get full bucket content by ID."""
    from starlette.responses import JSONResponse
    err = _require_auth(request)
    if err: return err
    bucket_id = request.path_params["bucket_id"]
    bucket = await bucket_mgr.get(bucket_id)
    if not bucket:
        return JSONResponse({"error": "not found"}, status_code=404)
    meta = bucket.get("metadata", {})
    return JSONResponse({
        "id": bucket["id"],
        "metadata": meta,
        "content": strip_wikilinks(bucket.get("content", "")),
        "score": decay_engine.calculate_score(meta),
    })


@mcp.custom_route("/api/search", methods=["GET"])
async def api_search(request):
    """Search buckets by query."""
    from starlette.responses import JSONResponse
    err = _require_auth(request)
    if err: return err
    query = request.query_params.get("q", "")
    if not query:
        return JSONResponse({"error": "missing q parameter"}, status_code=400)
    try:
        matches = await bucket_mgr.search(query, limit=10)
        result = []
        for b in matches:
            meta = b.get("metadata", {})
            result.append({
                "id": b["id"],
                "name": meta.get("name", b["id"]),
                "score": b.get("score", 0),
                "domain": meta.get("domain", []),
                "valence": meta.get("valence", 0.5),
                "arousal": meta.get("arousal", 0.3),
                "content_preview": strip_wikilinks(b.get("content", ""))[:200],
            })
        return JSONResponse(result)
    except Exception as e:
        return JSONResponse({"error": str(e)}, status_code=500)


@mcp.custom_route("/api/network", methods=["GET"])
async def api_network(request):
    """Get embedding similarity network for visualization."""
    from starlette.responses import JSONResponse
    err = _require_auth(request)
    if err: return err
    try:
        all_buckets = await bucket_mgr.list_all(include_archive=False)
        nodes = []
        edges = []
        embeddings = {}

        for b in all_buckets:
            meta = b.get("metadata", {})
            bid = b["id"]
            nodes.append({
                "id": bid,
                "name": meta.get("name", bid),
                "type": meta.get("type", "dynamic"),
                "domain": meta.get("domain", []),
                "valence": meta.get("valence", 0.5),
                "arousal": meta.get("arousal", 0.3),
                "score": decay_engine.calculate_score(meta),
                "resolved": meta.get("resolved", False),
                "pinned": meta.get("pinned", False),
                "digested": meta.get("digested", False),
            })
            if embedding_engine and embedding_engine.enabled:
                emb = await embedding_engine.get_embedding(bid)
                if emb is not None:
                    embeddings[bid] = emb

        # Build edges from embeddings (similarity > 0.5)
        ids = list(embeddings.keys())
        for i, id_a in enumerate(ids):
            for id_b in ids[i+1:]:
                sim = embedding_engine._cosine_similarity(embeddings[id_a], embeddings[id_b])
                if sim > 0.5:
                    edges.append({"source": id_a, "target": id_b, "similarity": round(sim, 3)})

        return JSONResponse({"nodes": nodes, "edges": edges})
    except Exception as e:
        return JSONResponse({"error": str(e)}, status_code=500)


@mcp.custom_route("/api/breath-debug", methods=["GET"])
async def api_breath_debug(request):
    """Debug endpoint: simulate breath scoring and return per-bucket breakdown."""
    from starlette.responses import JSONResponse
    err = _require_auth(request)
    if err: return err
    query = request.query_params.get("q", "")
    q_valence = request.query_params.get("valence")
    q_arousal = request.query_params.get("arousal")
    q_valence = float(q_valence) if q_valence else None
    q_arousal = float(q_arousal) if q_arousal else None

    try:
        all_buckets = await bucket_mgr.list_all(include_archive=False)
        results = []
        w = {
            "topic": bucket_mgr.w_topic,
            "emotion": bucket_mgr.w_emotion,
            "time": bucket_mgr.w_time,
            "importance": bucket_mgr.w_importance,
        }
        w_sum = sum(w.values())

        for bucket in all_buckets:
            meta = bucket.get("metadata", {})
            bid = bucket["id"]
            try:
                topic = bucket_mgr._calc_topic_score(query, bucket) if query else 0.0
                emotion = bucket_mgr._calc_emotion_score(q_valence, q_arousal, meta)
                time_s = bucket_mgr._calc_time_score(meta)
                imp = max(1, min(10, int(meta.get("importance", 5)))) / 10.0

                raw_total = (
                    topic * w["topic"]
                    + emotion * w["emotion"]
                    + time_s * w["time"]
                    + imp * w["importance"]
                )
                normalized = (raw_total / w_sum) * 100 if w_sum > 0 else 0
                resolved = meta.get("resolved", False)
                if resolved:
                    normalized *= 0.3

                results.append({
                    "id": bid,
                    "name": meta.get("name", bid),
                    "domain": meta.get("domain", []),
                    "type": meta.get("type", "dynamic"),
                    "resolved": resolved,
                    "pinned": meta.get("pinned", False),
                    "scores": {
                        "topic": round(topic, 4),
                        "emotion": round(emotion, 4),
                        "time": round(time_s, 4),
                        "importance": round(imp, 4),
                    },
                    "weights": w,
                    "raw_total": round(raw_total, 4),
                    "normalized": round(normalized, 2),
                    "passed_threshold": normalized >= bucket_mgr.fuzzy_threshold,
                })
            except Exception:
                continue

        results.sort(key=lambda x: x["normalized"], reverse=True)
        passed = [r for r in results if r["passed_threshold"]]
        return JSONResponse({
            "query": query,
            "valence": q_valence,
            "arousal": q_arousal,
            "weights": w,
            "threshold": bucket_mgr.fuzzy_threshold,
            "total_candidates": len(results),
            "passed_count": len(passed),
            "results": results[:50],  # top 50 for debug
        })
    except Exception as e:
        return JSONResponse({"error": str(e)}, status_code=500)


@mcp.custom_route("/dashboard", methods=["GET"])
async def dashboard(request):
    """Serve the dashboard HTML page."""
    from starlette.responses import HTMLResponse
    import os
    dashboard_path = os.path.join(os.path.dirname(__file__), "dashboard.html")
    try:
        with open(dashboard_path, "r", encoding="utf-8") as f:
            return HTMLResponse(f.read())
    except FileNotFoundError:
        return HTMLResponse("<h1>dashboard.html not found</h1>", status_code=404)


@mcp.custom_route("/api/config", methods=["GET"])
async def api_config_get(request):
    """Get current runtime config (safe fields only, API key masked)."""
    from starlette.responses import JSONResponse
    err = _require_auth(request)
    if err: return err
    dehy = config.get("dehydration", {})
    emb = config.get("embedding", {})
    api_key = dehy.get("api_key", "")
    masked_key = f"{api_key[:4]}...{api_key[-4:]}" if len(api_key) > 8 else ("***" if api_key else "")
    return JSONResponse({
        "dehydration": {
            "model": dehy.get("model", ""),
            "base_url": dehy.get("base_url", ""),
            "api_key_masked": masked_key,
            "max_tokens": dehy.get("max_tokens", 1024),
            "temperature": dehy.get("temperature", 0.1),
        },
        "embedding": {
            "enabled": emb.get("enabled", False),
            "model": emb.get("model", ""),
        },
        "merge_threshold": config.get("merge_threshold", 75),
        "transport": config.get("transport", "stdio"),
        "buckets_dir": config.get("buckets_dir", ""),
    })


@mcp.custom_route("/api/config", methods=["POST"])
async def api_config_update(request):
    """Hot-update runtime config. Optionally persist to config.yaml."""
    from starlette.responses import JSONResponse
    import yaml
    err = _require_auth(request)
    if err: return err
    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"error": "invalid JSON"}, status_code=400)

    updated = []

    # --- Dehydration config ---
    if "dehydration" in body:
        d = body["dehydration"]
        dehy = config.setdefault("dehydration", {})
        for key in ("model", "base_url", "max_tokens", "temperature"):
            if key in d:
                dehy[key] = d[key]
                updated.append(f"dehydration.{key}")
        if "api_key" in d and d["api_key"]:
            dehy["api_key"] = d["api_key"]
            updated.append("dehydration.api_key")
        # Hot-reload dehydrator
        dehydrator.model = dehy.get("model", "deepseek-chat")
        dehydrator.base_url = dehy.get("base_url", "")
        dehydrator.api_key = dehy.get("api_key", "")
        if hasattr(dehydrator, "client") and dehydrator.api_key:
            from openai import AsyncOpenAI
            dehydrator.client = AsyncOpenAI(
                api_key=dehydrator.api_key,
                base_url=dehydrator.base_url,
            )

    # --- Embedding config ---
    if "embedding" in body:
        e = body["embedding"]
        emb = config.setdefault("embedding", {})
        if "enabled" in e:
            emb["enabled"] = bool(e["enabled"])
            embedding_engine.enabled = emb["enabled"]
            updated.append("embedding.enabled")
        if "model" in e:
            emb["model"] = e["model"]
            embedding_engine.model = emb["model"]
            updated.append("embedding.model")

    # --- Merge threshold ---
    if "merge_threshold" in body:
        config["merge_threshold"] = int(body["merge_threshold"])
        updated.append("merge_threshold")

    # --- Persist to config.yaml if requested ---
    if body.get("persist", False):
        config_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "config.yaml")
        try:
            save_config = {}
            if os.path.exists(config_path):
                with open(config_path, "r", encoding="utf-8") as f:
                    save_config = yaml.safe_load(f) or {}

            if "dehydration" in body:
                sc_dehy = save_config.setdefault("dehydration", {})
                for key in ("model", "base_url", "max_tokens", "temperature"):
                    if key in body["dehydration"]:
                        sc_dehy[key] = body["dehydration"][key]
                # Never persist api_key to yaml (use env var)

            if "embedding" in body:
                sc_emb = save_config.setdefault("embedding", {})
                for key in ("enabled", "model"):
                    if key in body["embedding"]:
                        sc_emb[key] = body["embedding"][key]

            if "merge_threshold" in body:
                save_config["merge_threshold"] = int(body["merge_threshold"])

            with open(config_path, "w", encoding="utf-8") as f:
                yaml.dump(save_config, f, default_flow_style=False, allow_unicode=True)
            updated.append("persisted_to_yaml")
        except Exception as e:
            return JSONResponse({"error": f"persist failed: {e}", "updated": updated}, status_code=500)

    return JSONResponse({"updated": updated, "ok": True})


# =============================================================
# /api/host-vault — read/write the host-side REVERIE_HOST_VAULT_DIR
# 用于在 Dashboard 设置 docker-compose 挂载的宿主机记忆桶目录。
# 写入项目根目录的 .env 文件，需 docker compose down/up 才能生效。
# =============================================================

def _project_env_path() -> str:
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env")


def _read_env_var(name: str) -> str:
    """Return env value for REVERIE_* names."""
    from env_config import canonical_env_name, resolve_env
    canonical = canonical_env_name(name)
    return resolve_env(canonical, _project_env_path(), "")


def _write_env_var(name: str, value: str) -> None:
    """
    Idempotent upsert of `NAME=value` in project .env. Creates the file if missing.
    Preserves other entries verbatim. Quotes values containing spaces.
    """
    env_path = _project_env_path()
    quoted = f'"{value}"' if value and (" " in value or "#" in value) else value
    new_line = f"{name}={quoted}\n"

    lines: list[str] = []
    if os.path.exists(env_path):
        with open(env_path, "r", encoding="utf-8") as f:
            lines = f.readlines()

    replaced = False
    for i, raw in enumerate(lines):
        stripped = raw.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        k, _, _v = stripped.partition("=")
        if k.strip() == name:
            lines[i] = new_line
            replaced = True
            break
    if not replaced:
        if lines and not lines[-1].endswith("\n"):
            lines[-1] += "\n"
        lines.append(new_line)

    with open(env_path, "w", encoding="utf-8") as f:
        f.writelines(lines)


@mcp.custom_route("/api/host-vault", methods=["GET"])
async def api_host_vault_get(request):
    """Read the current REVERIE_HOST_VAULT_DIR (process env > project .env)."""
    from starlette.responses import JSONResponse
    err = _require_auth(request)
    if err: return err
    value = _read_env_var("REVERIE_HOST_VAULT_DIR")
    return JSONResponse({
        "value": value,
        "source": "env" if get_env("REVERIE_HOST_VAULT_DIR") else ("file" if value else ""),
        "env_file": _project_env_path(),
    })


@mcp.custom_route("/api/host-vault", methods=["POST"])
async def api_host_vault_set(request):
    """
    Persist REVERIE_HOST_VAULT_DIR to the project .env file.
    Body: {"value": "/path/to/vault"}  (empty string clears the entry)
    Note: container restart is required for docker-compose to pick up the new mount.
    """
    from starlette.responses import JSONResponse
    err = _require_auth(request)
    if err: return err
    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"error": "invalid JSON"}, status_code=400)

    raw = body.get("value", "")
    if not isinstance(raw, str):
        return JSONResponse({"error": "value must be a string"}, status_code=400)
    value = raw.strip()

    # Reject characters that would break .env / shell parsing
    if "\n" in value or "\r" in value or '"' in value or "'" in value:
        return JSONResponse({"error": "value must not contain quotes or newlines"}, status_code=400)

    try:
        _write_env_var("REVERIE_HOST_VAULT_DIR", value)
    except Exception as e:
        return JSONResponse({"error": f"failed to write .env: {e}"}, status_code=500)

    return JSONResponse({
        "ok": True,
        "value": value,
        "env_file": _project_env_path(),
        "note": "已写入 .env；需在宿主机执行 `docker compose down && docker compose up -d` 让新挂载生效。",
    })


# =============================================================
# Import API — conversation history import
# 导入 API — 对话历史导入
# =============================================================

@mcp.custom_route("/api/import/upload", methods=["POST"])
async def api_import_upload(request):
    """Upload a conversation file and start import."""
    from starlette.responses import JSONResponse
    err = _require_auth(request)
    if err: return err

    if import_engine.is_running:
        return JSONResponse({"error": "Import already running"}, status_code=409)

    content_type = request.headers.get("content-type", "")
    filename = ""

    try:
        if "multipart/form-data" in content_type:
            form = await request.form()
            file_field = form.get("file")
            if not file_field:
                return JSONResponse({"error": "No file field"}, status_code=400)
            raw_bytes = await file_field.read()
            filename = getattr(file_field, "filename", "upload")
            raw_content = raw_bytes.decode("utf-8", errors="replace")
        else:
            body = await request.body()
            raw_content = body.decode("utf-8", errors="replace")
            # Try to get filename from query params
            filename = request.query_params.get("filename", "upload")

        if not raw_content.strip():
            return JSONResponse({"error": "Empty file"}, status_code=400)

        preserve_raw = request.query_params.get("preserve_raw", "").lower() in ("1", "true")
        resume = request.query_params.get("resume", "").lower() in ("1", "true")

    except Exception as e:
        return JSONResponse({"error": f"Failed to read upload: {e}"}, status_code=400)

    # Start import in background
    async def _run_import():
        try:
            await import_engine.start(raw_content, filename, preserve_raw, resume)
        except Exception as e:
            logger.error(f"Import failed: {e}")

    asyncio.create_task(_run_import())

    return JSONResponse({
        "status": "started",
        "filename": filename,
        "size_bytes": len(raw_content.encode()),
    })


@mcp.custom_route("/api/import/status", methods=["GET"])
async def api_import_status(request):
    """Get current import progress."""
    from starlette.responses import JSONResponse
    err = _require_auth(request)
    if err: return err
    return JSONResponse(import_engine.get_status())


@mcp.custom_route("/api/import/pause", methods=["POST"])
async def api_import_pause(request):
    """Pause the running import."""
    from starlette.responses import JSONResponse
    err = _require_auth(request)
    if err: return err
    if not import_engine.is_running:
        return JSONResponse({"error": "No import running"}, status_code=400)
    import_engine.pause()
    return JSONResponse({"status": "pause_requested"})


@mcp.custom_route("/api/import/patterns", methods=["GET"])
async def api_import_patterns(request):
    """Detect high-frequency patterns after import."""
    from starlette.responses import JSONResponse
    err = _require_auth(request)
    if err: return err
    try:
        patterns = await import_engine.detect_patterns()
        return JSONResponse({"patterns": patterns})
    except Exception as e:
        return JSONResponse({"error": str(e)}, status_code=500)


@mcp.custom_route("/api/import/results", methods=["GET"])
async def api_import_results(request):
    """List recently imported/created buckets for review."""
    from starlette.responses import JSONResponse
    err = _require_auth(request)
    if err: return err
    try:
        limit = int(request.query_params.get("limit", "50"))
        all_buckets = await bucket_mgr.list_all(include_archive=False)
        # Sort by created time, newest first
        all_buckets.sort(key=lambda b: b["metadata"].get("created", ""), reverse=True)
        results = []
        for b in all_buckets[:limit]:
            results.append({
                "id": b["id"],
                "name": b["metadata"].get("name", ""),
                "content": b["content"][:300],
                "type": b["metadata"].get("type", ""),
                "domain": b["metadata"].get("domain", []),
                "tags": b["metadata"].get("tags", []),
                "importance": b["metadata"].get("importance", 5),
                "created": b["metadata"].get("created", ""),
            })
        return JSONResponse({"buckets": results, "total": len(all_buckets)})
    except Exception as e:
        return JSONResponse({"error": str(e)}, status_code=500)


@mcp.custom_route("/api/import/review", methods=["POST"])
async def api_import_review(request):
    """Apply review decisions: mark buckets as important/noise/pinned."""
    from starlette.responses import JSONResponse
    err = _require_auth(request)
    if err: return err
    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"error": "Invalid JSON"}, status_code=400)

    decisions = body.get("decisions", [])
    if not decisions:
        return JSONResponse({"error": "No decisions provided"}, status_code=400)

    applied = 0
    errors = 0
    for d in decisions:
        bid = d.get("bucket_id", "")
        action = d.get("action", "")
        if not bid or not action:
            continue
        try:
            if action == "important":
                await bucket_mgr.update(bid, importance=9)
            elif action == "pin":
                await bucket_mgr.update(bid, pinned=True)
            elif action == "noise":
                await bucket_mgr.update(bid, resolved=True, importance=1)
            elif action == "delete":
                file_path = bucket_mgr._find_bucket_file(bid)
                if file_path:
                    os.remove(file_path)
            applied += 1
        except Exception as e:
            logger.warning(f"Review action failed for {bid}: {e}")
            errors += 1

    return JSONResponse({"applied": applied, "errors": errors})


# =============================================================
# /api/status — system status for Dashboard settings tab
# /api/status — Dashboard 设置页用系统状态
# =============================================================
@mcp.custom_route("/api/status", methods=["GET"])
async def api_system_status(request):
    """Return detailed system status for the settings panel."""
    from starlette.responses import JSONResponse
    err = _require_auth(request)
    if err: return err
    try:
        stats = await bucket_mgr.get_stats()
        return JSONResponse({
            "decay_mode": "natural",
            "embedding_enabled": embedding_engine.enabled,
            "buckets": {
                "permanent": stats.get("permanent_count", 0),
                "dynamic": stats.get("dynamic_count", 0),
                "archive": stats.get("archive_count", 0),
                "total": stats.get("permanent_count", 0) + stats.get("dynamic_count", 0),
            },
            "using_env_password": bool(get_env("REVERIE_DASHBOARD_PASSWORD")),
            "version": "1.0.0",
        })
    except Exception as e:
        return JSONResponse({"error": str(e)}, status_code=500)


# --- Entry point / 启动入口 ---
if __name__ == "__main__":
    transport = config.get("transport", "stdio")
    logger.info(f"Reverie starting | transport: {transport}")

    if transport in ("sse", "streamable-http"):
        import threading
        import uvicorn
        from starlette.middleware.cors import CORSMiddleware

        # --- Application-level keepalive: ping /health every 60s ---
        # --- 应用层保活：每 60 秒 ping 一次 /health，防止 Cloudflare Tunnel 空闲断连 ---
        async def _keepalive_loop():
            await asyncio.sleep(10)  # Wait for server to fully start
            async with httpx.AsyncClient() as client:
                while True:
                    try:
                        await client.get(f"http://localhost:{REVERIE_PORT}/health", timeout=5)
                        logger.debug("Keepalive ping OK / 保活 ping 成功")
                    except Exception as e:
                        logger.warning(f"Keepalive ping failed / 保活 ping 失败: {e}")
                    await asyncio.sleep(60)

        def _start_keepalive():
            loop = asyncio.new_event_loop()
            loop.run_until_complete(_keepalive_loop())

        t = threading.Thread(target=_start_keepalive, daemon=True)
        t.start()

        # --- Add CORS middleware so remote clients (Cloudflare Tunnel / ngrok) can connect ---
        # --- 添加 CORS 中间件，让远程客户端（Cloudflare Tunnel / ngrok）能正常连接 ---
        if transport == "streamable-http":
            _app = mcp.streamable_http_app()
        else:
            _app = mcp.sse_app()
        _app.add_middleware(
            CORSMiddleware,
            allow_origins=["*"],
            allow_methods=["*"],
            allow_headers=["*"],
            expose_headers=["*"],
        )
        logger.info("CORS middleware enabled for remote transport / 已启用 CORS 中间件")
        uvicorn.run(_app, host="0.0.0.0", port=REVERIE_PORT)
    else:
        mcp.run(transport=transport)
