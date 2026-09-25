# ============================================================
# Module: Common Utilities (utils.py)
# 模块：通用工具函数
#
# Provides config loading, logging init, atomic writes, project-id normalization, etc.
# 提供配置加载、日志初始化、原子写入、项目 ID 归一化等基础能力
#
# Depended on by: api.py, server.py, routers/*, core/*, stores/*
# 被谁依赖：api.py, server.py, routers/*, core/*, stores/*
# ============================================================

from __future__ import annotations

import json
import os
import re
import sys
import time
import yaml
import logging
import contextlib
import tempfile
import threading
from datetime import datetime


def ensure_dotenv() -> None:
    """Load project .env so REVERIE_* vars are in os.environ."""
    try:
        from dotenv import load_dotenv, find_dotenv
        # Find .env from project root (parent of core/), not core/ itself
        env_path = find_dotenv(usecwd=True)
        if not env_path:
            # fallback: project root = parent of this file's directory
            root = os.path.dirname(os.path.abspath(__file__))
            project_root = os.path.dirname(root)  # go up from core/ to Ember/
            env_path = os.path.join(project_root, ".env")
            if not os.path.exists(env_path):
                env_path = os.path.join(os.path.dirname(project_root), ".env")
        load_dotenv(env_path, override=True)
    except ImportError:
        pass


def config_path() -> str:
    """Resolve path to the Ember YAML config file (env override or config.ember.yaml)."""
    _core_dir = os.path.dirname(os.path.abspath(__file__))
    _project_root = os.path.dirname(_core_dir)
    return (
        os.environ.get("EMBER_CONFIG")
        or os.environ.get("REVERIE_CONFIG")
        or os.path.join(_project_root, "config.ember.yaml")
    )


def _try_lock_exclusive(fd: int) -> bool:
    """Non-blocking exclusive lock on fd (Windows msvcrt / Unix fcntl)."""
    if sys.platform == "win32":
        import msvcrt

        os.lseek(fd, 0, os.SEEK_SET)
        try:
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
            return True
        except OSError:
            return False
    import fcntl

    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except BlockingIOError:
        return False


def _unlock_exclusive(fd: int) -> None:
    if sys.platform == "win32":
        import msvcrt

        try:
            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
        except OSError:
            pass
        return
    import fcntl

    try:
        fcntl.flock(fd, fcntl.LOCK_UN)
    except OSError:
        pass


@contextlib.contextmanager
def cross_process_file_lock(
    target_path: str,
    *,
    timeout: float = 30.0,
    poll_interval: float = 0.05,
):
    """Exclusive cross-process lock for file writes/deletes (MCP + REST dual process)."""
    target_path = os.path.abspath(target_path)
    lock_path = target_path + ".lock"
    lock_dir = os.path.dirname(lock_path)
    if lock_dir:
        os.makedirs(lock_dir, exist_ok=True)

    fd = os.open(lock_path, os.O_CREAT | os.O_RDWR)
    try:
        deadline = time.monotonic() + timeout
        while not _try_lock_exclusive(fd):
            if time.monotonic() >= deadline:
                raise TimeoutError(f"Timed out waiting for file lock: {target_path}")
            time.sleep(poll_interval)
        yield
    finally:
        _unlock_exclusive(fd)
        try:
            os.close(fd)
        except OSError:
            pass


def cleanup_stale_file_locks(directory: str) -> int:
    """Remove orphan or unlocked ``*.lock`` files under a card/chains directory."""
    removed = 0
    if not directory or not os.path.isdir(directory):
        return removed
    for name in os.listdir(directory):
        if not name.endswith(".lock"):
            continue
        lock_path = os.path.join(directory, name)
        target_path = lock_path[: -len(".lock")]
        if not os.path.isfile(target_path):
            try:
                os.remove(lock_path)
                removed += 1
            except OSError:
                pass
            continue
        try:
            fd = os.open(lock_path, os.O_RDWR)
        except OSError:
            continue
        try:
            if _try_lock_exclusive(fd):
                _unlock_exclusive(fd)
                try:
                    os.remove(lock_path)
                    removed += 1
                except OSError:
                    pass
            else:
                _unlock_exclusive(fd)
        finally:
            try:
                os.close(fd)
            except OSError:
                pass
    if removed:
        logger = logging.getLogger("ember.utils")
        logger.info("Removed %s stale file lock(s) under %s", removed, directory)
    return removed


def _replace_with_retry(
    tmp: str,
    path: str,
    *,
    attempts: int = 20,
    delay: float = 0.05,
) -> None:
    """Replace path with tmp.

    On Windows os.replace fails with PermissionError while any other handle
    has the destination open, which readers do without taking the write lock.
    """
    for attempt in range(attempts):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            if attempt == attempts - 1:
                raise
            time.sleep(delay)


def atomic_json_write(
    path: str,
    data: dict,
    *,
    indent: int = 2,
    lock: threading.Lock | None = None,
) -> None:
    """Cross-process safe atomic JSON write (temp file + os.replace)."""
    path = os.path.abspath(path)
    target_dir = os.path.dirname(path) or "."
    os.makedirs(target_dir, exist_ok=True)

    def _write() -> None:
        with cross_process_file_lock(path):
            fd, tmp = tempfile.mkstemp(dir=target_dir, suffix=".json.tmp")
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as f:
                    json.dump(data, f, ensure_ascii=False, indent=indent)
                _replace_with_retry(tmp, path)
            except Exception:
                try:
                    os.remove(tmp)
                except OSError:
                    pass
                raise

    if lock is not None:
        with lock:
            _write()
    else:
        _write()


def atomic_text_write(path: str, text: str, *, lock: threading.Lock | None = None) -> None:
    """Cross-process safe atomic text write (temp file + os.replace)."""
    path = os.path.abspath(path)
    target_dir = os.path.dirname(path) or "."
    os.makedirs(target_dir, exist_ok=True)

    def _write() -> None:
        with cross_process_file_lock(path):
            fd, tmp = tempfile.mkstemp(dir=target_dir, suffix=".tmp")
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as f:
                    f.write(text)
                _replace_with_retry(tmp, path)
            except Exception:
                try:
                    os.remove(tmp)
                except OSError:
                    pass
                raise

    if lock is not None:
        with lock:
            _write()
    else:
        _write()


def load_config(path: str = None) -> dict:
    """
    Load configuration file.
    加载配置文件。

    Priority: environment variables > config.ember.yaml > built-in defaults.
    优先级：环境变量 > config.ember.yaml > 内置默认值。
    """
    ensure_dotenv()

    # --- Built-in defaults (fallback so it runs even without config.ember.yaml) ---
    # --- 内置默认配置（兜底，保证即使没有 config.ember.yaml 也能跑）---
    defaults = {
        "transport": "stdio",
        "log_level": "INFO",
        "buckets_dir": os.path.join(os.path.dirname(os.path.abspath(__file__)), "buckets"),
        "dehydration": {
            "model": "deepseek-chat",
            "base_url": "https://api.deepseek.com/v1",
            "api_key": "",
            "max_tokens": 1024,
            "temperature": 0.1,
        },
        "decay": {
            "lambda": 0.05,
            "check_interval_hours": 24,
            "archive_threshold": 0.1,
        },
        "dehydrator": {
            "enabled": False,
        },
        "embedding": {
            "enabled": True,
            "model": "nomic-embed-text",
            "base_url": "http://localhost:11434/v1",
            "api_key": "ollama",
            "auto_start_ollama": True,
            "pull_on_startup": True,
            "warmup_on_startup": True,
            "startup_wait_seconds": 90,
        },
        "chunk": {
            "embedding_chunk_tokens": 8192,
            "embedding_overlap": 64,
        },
        # --- Phase 3: Conversation context buffer for automatic topic awakening ---
        # Rolling window of recent dialogue turns; every N turns auto-construct query and
        # fire internal emerge (in RAM only). Claude may optionally call context_peek().
        # --- Chunk mode: baseline | contextual | late_window ---
        "chunking": {
            "mode": "baseline",
            "contextual": {
                "contextualizer_model": "deepseek-chat",
                "provider": "litellm",
                "context_window_turns": 15,
            },
            "late_window": {
                "context_window_turns": 15,
            },
        },
        "context_buffer": {
            "window_size": 5,      # keep last N turns in buffer
            "trigger_every": 3,    # every K turns, auto-trigger internal emerge from buffer content
        },
        # --- Phase 4: Vector wander / random topic mixing (topic_mixer) ---
        # Samples idle high-interest memories, mixes their embeddings (softmax+noise) into a
        # synthetic query vector, then retrieves semantically related "tangent" memories.
        # Used by wander() MCP tool for creative exploration / breaking thought loops.
        "wander": {
            "min_interest": 0.3,     # only memories with custom_scores.interest >= this are eligible
            "min_idle_days": 3,      # last_active must be at least this many days ago (idle filter)
            "sample_size": 5,        # how many seed memories to randomly draw for mixing
            "noise_sigma": 0.01,     # stddev of gaussian noise added to softmax weights (for variety)
            "min_cosine": 0.55,      # similarity threshold for synthetic-vector search results
        },
        # --- Sleep mode (time-aware semantic bridge discovery over cards) ---
        # Read-only: walks prev/next card links on ember_embeddings.db and reports
        # semantically similar but temporally distant pairs (no LLM, no writes).
        # Intended to be called during idle time or on explicit user request.
        "sleep": {
            "cluster_threshold": 0.75,           # min cosine for two memories to be in same cluster (threshold NN)
            "cross_cluster_threshold": 0.70,     # min cosine for "unexpected but related" cross-cluster connection
            "min_cluster_size": 2,               # ignore tiny clusters (noise)
            "max_connections_per_run": 20,       # safety cap on how many new relations to write in one sleep()
        },
        # --- Phase 7: Retrieval optimization (hybrid BM25+cosine, recency boost, context-aware) ---
        # bm25_weight: alpha for final = alpha*bm25 + (1-alpha)*cosine (0.3 balances keyword precision + semantic)
        # recency_gamma: controls exp(-gamma * days) recency bonus multiplier on fused score (higher = stronger preference for recently activated)
        # context_weight: proportion hint for how much Phase3 buffer context influences augmented query (lower = context has less pull)
        # use_context_by_default: whether emerge(query) auto-enriches with recent buffer turns (Claude can override per-call with use_context=False)
        "retrieval": {
            "bm25_weight": 0.3,
            "recency_gamma": 0.1,
            "context_weight": 0.3,
            "use_context_by_default": True,
        },
        "topic_slicing": {
            "model": "deepseek-v4-pro",
            "base_url": "https://api.deepseek.com/v1",
            "max_tokens": 8192,
            "temperature": 0,
            "timeout_seconds": 600,
            "thinking_enabled": False,
            "max_nodes_per_card": 5,
            "max_chars_per_card": 3100,
            "auto_split_oversized": True,
        },
        "cards": {
            "enabled": True,
            "adjacent_pull": 1,
            "adjacent_pull_intent": 0,
            "adjacent_pull_retrospective": 1,
            "full_chain_on_strong_match": True,
            "full_chain_ref_only": True,
            "full_chain_match_score": 55,
            "timeline_tail_enabled": True,
            "timeline_tail_on_greeting": True,
            "timeline_tail_count": 1,
            "timeline_tail_include_prev": True,
            "timeline_tail_with_match": False,
            "topic_switch_min_score": 18,
            "fuzzy_group_min_cards": 3,
            "category_decay": {
                "技术知识": {"lambda_multiplier": 2.5},
                "观点讨论": {"lambda_multiplier": 2.0},
                "个人记忆": {"lambda_multiplier": 1.0},
                "未分类": {"lambda_multiplier": 1.0},
            },
        },
        # Web chat auto-surface + weight-pool surfacing (path A/B) tuning
        "chains": {
            "enabled": True,
            "default_surface_mode": "narrative",
            "extraction_sort": "narrative",
            "narrative_context_before": 1,
            "narrative_context_after": 1,
            "narrative_window_max": 2,
            "narrative_window_ai_select": True,
            "narrative_max_chars": 2400,
            "timeline_max_nodes": 12,
            "timeline_max_chars": 3200,
            "continuity_enabled": True,
            "continuity_context_turns": 3,
            "continuity_backfill_nodes": 1,
            "continuity_forward_nodes": 2,
            "continuity_ttl_messages": 4,
            "topic_fallback_tail_nodes": 4,
            "surfacing": {
                "topic_keywords": {},
            },
        },
        "memory_match": {
            "default_mode": "fuzzy",
            "use_static_associations": True,
            "semantic_associations": True,
            "semantic_min_cosine": 0.55,
            "content_anchor_enabled": True,
            "content_anchor_penalty": 0.15,
            "associations": {},
        },
        "surfacing": {
            "min_card_retrieval_score": 0.45,
            "surface_persist_turns": 5,
            "surface_persist_grace_turns": 2,
            "max_idle_days": 14,
            "session_hook_enabled": True,
            "use_session_context": True,
            "auto_surface_on_message": True,
            "history_gap_turns": 1,
            "match_mode": "fuzzy",
            "chain_text_match_score": 0.92,
            "retrieval_mode": "vector_primary",
            "min_cosine": 0.65,
            "cosine_bypass": 0.75,
            "use_tag_gate": False,
            "tag_coarse_fuzz": 28,
            "recency_weight": 0.05,
            "min_retrieval_score": 0.75,
            "max_per_message": 3,
            "min_query_chars": 6,
            "query_patterns": {
                "detail": [
                    "怎么", "如何", "哪一", "哪句", "具体", "细节", "原文", "什么意思", "解释一下", "步骤",
                ],
                "retrospective": [
                    "之前", "还记得", "有没有", "提到过", "聊过", "回忆", "追溯", "那次", "当时", "回溯",
                    "有没有说过", "你还记得",
                ],
                "retrospective_followup": ["之前", "上次", "那时"],
                "retrospective_verbs": ["聊", "说", "提到"],
                "emotion_intent": [
                    r"i\s*love\s*u", "表白", "喜欢你", "爱你", "想念", "好可爱", "生气", "难过", "开心", "感动",
                ],
                "continuation": [
                    "嗯", "好的", "好", "ok", "继续", "然后呢", "对了", "还有", "后来", "接下来",
                    "是的", "行", "可以", "明白", "懂了",
                ],
                "generic_greeting": [
                    "你好", "嗨", "哈喽", "hello", "hi", "早上好", "晚上好", "在吗",
                ],
            },
        },
        # --- Phase 8: Subjective time tick counter + session mode ---
        "subjective_time": {
            "enabled": True,
            "ticks_per_subjective_day": 48,
            "default_mode": "companion",
        },
    }

    # --- Load user config from YAML file ---
    # --- 从 YAML 文件加载用户自定义配置 ---
    resolved_path = path if path is not None else config_path()

    config = defaults.copy()
    if os.path.exists(resolved_path):
        try:
            with open(resolved_path, "r", encoding="utf-8") as f:
                file_config = yaml.safe_load(f) or {}
            if isinstance(file_config, dict):
                config = _deep_merge(defaults, file_config)
            else:
                logging.warning(
                    f"Config file is not a valid YAML dict, using defaults / "
                    f"配置文件不是有效的 YAML 字典，使用默认配置: {resolved_path}"
                )
        except yaml.YAMLError as e:
            logging.warning(
                f"Failed to parse config file, using defaults / "
                f"配置文件解析失败，使用默认配置: {e}"
            )

    # --- Environment variable overrides (REVERIE_*) ---
    from env_config import get_env

    env_api_key = get_env("REVERIE_API_KEY")
    if env_api_key:
        config.setdefault("dehydration", {})["api_key"] = env_api_key

    env_base_url = get_env("REVERIE_BASE_URL")
    if env_base_url:
        config.setdefault("dehydration", {})["base_url"] = env_base_url

    env_transport = get_env("REVERIE_TRANSPORT")
    if env_transport:
        config["transport"] = env_transport

    env_buckets_dir = get_env("REVERIE_BUCKETS_DIR")
    if env_buckets_dir:
        config["buckets_dir"] = env_buckets_dir

    try:
        from lab_store import is_lab_store
        config["lab_store"] = bool(is_lab_store(config))
    except Exception:
        config["lab_store"] = bool(
            os.environ.get("EMBER_LAB_STORE", "").strip().lower()
            in ("1", "true", "yes", "on")
        )

    env_dehy_model = get_env("REVERIE_DEHYDRATION_MODEL")
    if env_dehy_model:
        config.setdefault("dehydration", {})["model"] = env_dehy_model

    env_dehy_base_url = get_env("REVERIE_DEHYDRATION_BASE_URL")
    if env_dehy_base_url:
        config.setdefault("dehydration", {})["base_url"] = env_dehy_base_url

    env_embed_model = get_env("REVERIE_EMBEDDING_MODEL")
    if env_embed_model:
        config["embedding"]["model"] = config["embedding"].get("model") or env_embed_model

    env_embed_base_url = get_env("REVERIE_EMBEDDING_BASE_URL")
    if env_embed_base_url:
        config["embedding"]["base_url"] = config["embedding"].get("base_url") or env_embed_base_url

    # Separate embedding API key (e.g. Alibaba Bailian/DashScope) when the
    # embedding provider differs from the LLM provider. Falls back to
    # REVERIE_API_KEY inside EmberEmbeddingStore when left unset.
    env_embed_api_key = get_env("REVERIE_EMBEDDING_API_KEY")
    if env_embed_api_key:
        config.setdefault("embedding", {})["api_key"] = env_embed_api_key

    # Test-only A/B switch for summary-split vector fusion (0/1), leaves prod config untouched.
    env_sum_split = os.environ.get("EMBER_TEST_SUM_SPLIT", "").strip().lower()
    if env_sum_split in ("0", "1", "false", "true"):
        config.setdefault("surfacing", {})["emb_summary_split"] = env_sum_split in ("1", "true")

    from llm_providers import apply_active_chat_role
    apply_active_chat_role(config)

    return config


def derived_dir(config: dict | None = None) -> str:
    """Path to buckets/derived (rebuildable derived artifacts)."""
    cfg = config or load_config()
    return os.path.join(cfg["buckets_dir"], "derived")


def _deep_merge(base: dict, override: dict) -> dict:
    """
    Deep-merge two dicts; override values take precedence.
    深度合并两个字典，override 的值覆盖 base。
    """
    result = base.copy()
    for key, value in override.items():
        if key in result and isinstance(result[key], dict) and isinstance(value, dict):
            result[key] = _deep_merge(result[key], value)
        else:
            result[key] = value
    return result


def setup_logging(level: str = "INFO") -> None:
    """
    Initialize logging system.
    初始化日志系统。

    Note: In MCP stdio mode, stdout is occupied by the protocol;
    logs must go to stderr.
    注意：MCP stdio 模式下 stdout 被协议占用，日志只能走 stderr。
    """
    log_level = getattr(logging, level.upper(), None)
    if not isinstance(log_level, int):
        log_level = logging.INFO

    logging.basicConfig(
        level=log_level,
        format="[%(asctime)s] %(name)s %(levelname)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
        handlers=[logging.StreamHandler()],  # StreamHandler defaults to stderr
    )


def count_tokens_approx(text: str) -> int:
    """
    Rough token count estimate.
    粗略估算 token 数。

    Chinese ≈ 1 char = 1.5 tokens, English ≈ 1 word = 1.3 tokens.
    Used to decide whether dehydration is needed; precision not required.
    中文 ≈ 1字=1.5token，英文 ≈ 1词=1.3token。
    用于判断是否需要脱水压缩，不追求精确。
    """
    if not text:
        return 0
    chinese_chars = len(re.findall(r"[\u4e00-\u9fff]", text))
    english_words = len(re.findall(r"[a-zA-Z]+", text))
    return int(chinese_chars * 1.5 + english_words * 1.3 + len(text) * 0.05)



def now_iso() -> str:
    """
    Return current time as ISO format string.
    返回当前时间的 ISO 格式字符串。
    """
    return datetime.now().isoformat(timespec="seconds")


def normalize_project_id(project_id: str | None) -> str:
    """Normalize project_id: lowercase, trimmed. Empty string = unscoped (legacy)."""
    if not project_id:
        return ""
    return str(project_id).strip().lower()


class MemoryImmutableError(Exception):
    """Raised when a write targets an immutable memory bucket, card, or group."""

    def __init__(self, item_id: str, item_type: str = "bucket"):
        self.item_id = item_id
        self.item_type = item_type
        if item_type == "card":
            msg = f"Memory card {item_id} is immutable and cannot be modified or deleted"
        elif item_type == "group":
            msg = f"Memory group {item_id} is locked and cannot be modified or deleted"
        else:
            msg = f"Memory bucket {item_id} is immutable and cannot be modified or deleted"
        super().__init__(msg)


# ============================================================
# Retrieval helpers (language detect + context augment)
# 检索辅助：纯函数，无副作用。
# ============================================================

from typing import Literal

_CJK_CHAR_RE = re.compile(r"[\u4e00-\u9fff]")
_LATIN_CHAR_RE = re.compile(r"[a-zA-Z]")


def detect_text_language(
    text: str,
    *,
    default: Literal["zh", "en"] = "zh",
) -> Literal["zh", "en"]:
    """
    Lightweight zh/en detection via CJK vs Latin character ratio.
    Defaults to zh for empty or ambiguous mixed text (backward compatible).
    """
    if not text or not str(text).strip():
        return default
    cjk = len(_CJK_CHAR_RE.findall(text))
    latin = len(_LATIN_CHAR_RE.findall(text))
    total = cjk + latin
    if total == 0:
        return default
    if cjk == 0 and latin > 0:
        return "en"
    if latin == 0 and cjk > 0:
        return "zh"
    ratio = cjk / total
    if ratio >= 0.3:
        return "zh"
    if ratio <= 0.1:
        return "en"
    return default




def get_recent_context_turns(buffer: list[str] | None, n: int = 3) -> str:
    """Return last n turns joined for query augmentation."""
    if not buffer:
        return ""
    recent = [str(t).strip() for t in buffer[-max(1, int(n)):] if str(t).strip()]
    return " ".join(recent)


def augment_query_with_context(
    query: str,
    buffer: list[str] | None,
    n: int = 3,
    context_weight: float = 0.3,
) -> str:
    """
    Append recent context turns to main query.
    context_weight (0~1) hints lower influence for appended part (we simply concat;
    caller can use it to truncate snippet length or scale in future scoring).
    """
    q = (query or "").strip()
    if not q:
        return ""
    ctx = get_recent_context_turns(buffer, n)
    if not ctx:
        return q
    # Use context_weight to limit appended length (lower weight = shorter context pull)
    max_ctx = max(50, int(400 * max(0.0, min(1.0, context_weight))))
    ctx_short = ctx[:max_ctx]
    return f"{q} {ctx_short}".strip()


def projects_enabled(cfg: dict | None) -> bool:
    return bool((cfg or {}).get("projects", {}).get("enabled", True))


def cognitive_enabled(cfg: dict | None) -> bool:
    return bool((cfg or {}).get("cognitive", {}).get("enabled", True))


def persona_enabled(cfg: dict | None) -> bool:
    return bool((cfg or {}).get("persona", {}).get("enabled", True))


def wander_track_enabled(cfg: dict | None) -> bool:
    return bool((cfg or {}).get("wander", {}).get("enabled", True))


def sleep_track_enabled(cfg: dict | None) -> bool:
    return bool((cfg or {}).get("sleep", {}).get("enabled", True))


def spreading_enabled(cfg: dict | None) -> bool:
    return bool((cfg or {}).get("spreading_activation", {}).get("enabled", True))

